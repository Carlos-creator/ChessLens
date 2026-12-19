"""Núcleo del pipeline, sin interfaz gráfica (testeable):

    imagen del tablero -> clasificador -> colocación (FEN) -> tracker (turno + jugada)
    -> motor (multipv 2) -> revisor en vivo (clasificación + comentario)
"""
from __future__ import annotations
from .paths import DATA_DIR

import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import chess
import chess.pgn
import numpy as np

from .engines.base import Analysis, Engine, Line
from .geometry import BoardGeometry
from .review.classify import MoveReview, find_brilliant, terminal_analysis
from .review.game_review import GameReview, LiveReviewer, review_game
from .review.report import save_report
from . import history
from .tracker import GameTracker, TrackUpdate, guess_board, start_position
from .vision import TemplateClassifier

log = logging.getLogger("chess_overlay")


def _back_rank_pawns(placement: str) -> int:
    """Señales de un tablero leído al revés: peones en la 1.ª u 8.ª fila (imposible), o los
    peones blancos por delante de los negros (al revés del sentido en que avanzan)."""
    b = chess.Board(placement + " w - - 0 1")
    rows = placement.split("/")
    bad = sum(rows[i].lower().count("p") for i in (0, 7))
    wp = [chess.square_rank(s) for s in b.pieces(chess.PAWN, chess.WHITE)]
    bp = [chess.square_rank(s) for s in b.pieces(chess.PAWN, chess.BLACK)]
    if len(wp) >= 3 and len(bp) >= 3 and sum(wp) / len(wp) > sum(bp) / len(bp) + 1:
        bad += 1
    return bad

REPORTS_DIR = DATA_DIR / "reports"


def report_from_moves(engine: Engine, start: chess.Board, moves: list[chess.Move], movetime_ms: int = 800,
                      progress=None, out_dir: Path | None = None, stem: str | None = None, hints: dict | None = None
                      ) -> tuple[Path, Path] | None:
    if not moves:
        return None
    review: GameReview = review_game(engine, moves, start, movetime_ms, None, progress)
    review.headers = {"Event": "Overlay chess", "White": "Blancas", "Black": "Negras"}
    review.hints = hints
    return save_report(review, out_dir or REPORTS_DIR, stem)


def report_for_saved(engine: Engine, game: history.SavedGame, movetime_ms: int = 800,
                     progress=None) -> Path | None:
    start, moves = game.load()
    hints = None
    hf = game.folder / "pistas.json"
    if hf.exists():
        import json
        try:
            hints = json.loads(hf.read_text(encoding="utf-8"))
        except Exception:
            hints = None
    out = report_from_moves(engine, start, moves, movetime_ms, progress, game.folder, "analisis", hints)
    return out[0] if out else None


@dataclass
class FrameResult:
    board: chess.Board
    analysis: Analysis | None
    review: MoveReview | None
    new_game: bool
    timings_ms: dict = field(default_factory=dict)
    status: str = ""
    flipped: bool | None = None  # orientación actual (cambia si se detecta el tablero girado)
    my_turn: bool = True         # False = turno del rival (no se dibuja la flecha)
    brilliant: Line | None = None  # ✨ jugada Brillante disponible (si se pide buscarlas)


@dataclass
class Observation:
    """Lo que se vio en el tablero (rápido, sin motor). `analyse`: hay una posición nueva."""
    board: chess.Board
    move: chess.Move | None
    new_game: bool
    status: str
    flipped: bool
    analyse: bool
    vision_ms: float = 0.0
    hidden: bool = False


def _expand(placement: str) -> str:
    out = []
    for ch in placement:
        if ch == "/":
            continue
        out.append("." * int(ch) if ch.isdigit() else ch)
    return "".join(out)


def repair_placement(placement: str, board: chess.Board | None) -> str | None:
    """Lectura con un rey de menos o de más (jaque resaltado, pieza arrastrada con el mouse, algo que
    tapa una casilla): si se parece a la posición actual o a una jugada legal desde ella en a lo más
    2 casillas, devuelve esa posición. Así no se "pierde" el tablero por un detalle."""
    if board is None:
        return None
    seen = _expand(placement)
    if len(seen) != 64:
        return None

    def diff(fen: str) -> int:
        return sum(a != b for a, b in zip(_expand(fen), seen))

    b = board.copy(stack=False)
    current = b.board_fen()
    best, best_d, tie = current, diff(current), False
    for m in b.legal_moves:
        b.push(m)
        f = b.board_fen()
        b.pop()
        d = diff(f)
        if d < best_d:
            best, best_d, tie = f, d, False
        elif d == best_d and f != best:
            tie = True
    return best if best_d <= 2 and not (tie and best != current) else None


class Pipeline:
    def __init__(self, classifier: TemplateClassifier, geometry: BoardGeometry, engine: Engine,
                 movetime_ms: int = 300, stable_frames: int = 2):
        self.classifier = classifier
        self.geometry = geometry
        self.engine = engine
        self.movetime_ms = movetime_ms
        self.stable_frames = stable_frames
        self.tracker = GameTracker()
        self.reviewer = LiveReviewer()
        self._candidate: str | None = None
        self._candidate_count = 0
        self._force = False
        self.hints = {"pistas": 0, "reveladas": 0}
        self.seek_brilliant = False  # ✨ buscar jugadas brillantes en tu turno
        self._last_game: tuple[chess.Board, list[chess.Move]] | None = None
        self.game_id: str | None = None          # id de la partida actual (fecha y hora)
        self.last_game_id: str | None = None
        self.games_dir: Path | None = None       # None = history.GAMES_DIR
        self.game_start: chess.Board | None = None
        self._last_status_hidden = False
        self._join: object = None  # pedido de "unirse a partida en curso": 'auto' o un color
        self._review_lock = threading.Lock()

    def reset(self) -> None:
        self.tracker.reset()
        self.reviewer.reset()
        self._force = False
        self.game_start = None

    def step(self, board_img: np.ndarray) -> FrameResult | None:
        """Visión + motor en una sola llamada (para pruebas y uso simple)."""
        obs = self.observe(board_img)
        if obs is None:
            return None
        if not obs.analyse:
            return FrameResult(obs.board, None, None, obs.new_game, {"vision": obs.vision_ms},
                               status=obs.status, flipped=obs.flipped)
        return self.analyse(obs, self.movetime_ms)

    def observe(self, board_img: np.ndarray) -> Observation | None:
        """Lee el tablero y actualiza la partida (sin motor). None si no hay nada nuevo."""
        t0 = time.perf_counter()
        cls = self.classifier.classify(board_img, self.geometry.flipped)
        placement = cls.placement_fen()
        flip_note = ""
        if _back_rank_pawns(placement):
            # ¿Tablero girado? (p. ej. calibraste jugando con negras y ahora juegas con blancas)
            alt = self.classifier.classify(board_img, not self.geometry.flipped)
            alt_fen = alt.placement_fen()
            if (not _back_rank_pawns(alt_fen) and alt_fen.count("K") == 1 and alt_fen.count("k") == 1):
                self.geometry = self.geometry.with_flipped(not self.geometry.flipped)
                cls, placement = alt, alt_fen
                self.tracker = GameTracker()
                self._candidate, self._candidate_count = None, 0
                flip_note = "Tablero girado detectado: ajusté la orientación."
                log.info(flip_note)
        vision_ms = (time.perf_counter() - t0) * 1000
        flipped = self.geometry.flipped

        self.last_placement = placement
        if placement.count("K") != 1 or placement.count("k") != 1:
            fixed = repair_placement(placement, self.tracker.board)
            if fixed:
                placement = fixed

        # Sin exactamente un rey por bando no es un tablero: la ventana está tapada, se movió
        # o se cerró. No se toca la partida (no cuenta como jugada ni como partida nueva).
        if placement.count("K") != 1 or placement.count("k") != 1:
            self._candidate, self._candidate_count = None, 0
            if self._last_status_hidden:
                return None
            self._last_status_hidden = True
            last = self.tracker.board.copy() if self.tracker.board is not None else chess.Board(None)
            return Observation(last, None, False, "No veo el tablero en la región: ¿lo tapa otra ventana o se movió?",
                               flipped, analyse=False, vision_ms=vision_ms, hidden=True)
        if self._last_status_hidden:
            self._force = True  # al volver a ver el tablero, redibujar la sugerencia
        self._last_status_hidden = False

        # Antirrebote: la misma colocación en N capturas seguidas (evita frames de animación).
        if placement == self._candidate:
            self._candidate_count += 1
        else:
            self._candidate, self._candidate_count = placement, 1
        if self._candidate_count < self.stable_frames and not self._force:
            return None

        before = self._current_game()
        if self._join is not None:
            upd = self._join_here(placement, cls.last_mover())
        else:
            upd = self.tracker.update(placement, cls.last_mover())
        if upd.new_game:
            self.hints = {"pistas": 0, "reveladas": 0}
            if before:
                self._last_game = before  # guarda la partida anterior para el análisis
                self.last_game_id = self.game_id
            self.game_id = None
            if start_position(placement) is None:
                upd = self._try_resume(placement, upd)
        if not upd.changed and not self._force:
            if upd.status:
                return Observation(upd.board, None, False, upd.status, flipped, analyse=False, vision_ms=vision_ms)
            return None
        self._force = False
        board, move, new_game = upd.board, upd.move, upd.new_game
        if new_game:
            self.reviewer.reset()
            self.game_start = board.root()
        if not board.is_valid():
            return Observation(board, None, new_game, "Posición inválida (¿pieza mal reconocida?)", flipped,
                               analyse=False, vision_ms=vision_ms)
        status = " ".join(x for x in (flip_note, upd.status) if x)
        self._autosave(board)
        return Observation(board, move, new_game, status, flipped, analyse=True, vision_ms=vision_ms)

    def analyse(self, obs: Observation, movetime_ms: int, my_turn: bool = True) -> FrameResult:
        """Motor + clasificación de la jugada que llevó a la posición observada."""
        board = obs.board
        t1 = time.perf_counter()
        if board.is_game_over(claim_draw=True):
            analysis = terminal_analysis(board)
        else:
            analysis = self.engine.analyse(board, movetime_ms, multipv=4 if (self.seek_brilliant and my_turn) else 2)
        t2 = time.perf_counter()
        brilliant = None
        if self.seek_brilliant and my_turn and not board.is_game_over():
            brilliant = find_brilliant(board, analysis)
        with self._review_lock:
            review = self.reviewer.on_position(board, analysis, obs.move)
        t3 = time.perf_counter()
        return FrameResult(board, analysis, review, obs.new_game,
                           {"vision": obs.vision_ms, "engine": (t2 - t1) * 1000, "review": (t3 - t2) * 1000},
                           status=obs.status, flipped=obs.flipped, my_turn=my_turn, brilliant=brilliant)

    def matches_game(self, placement: str) -> bool:
        """¿Lo que se ve calza con la partida en curso (o con una jugada desde ella)?"""
        b = self.tracker.board
        return b is None or placement == b.board_fen() or repair_placement(placement, b) is not None

    def set_geometry(self, geometry: BoardGeometry) -> None:
        """El tablero se movió: nueva ubicación, misma partida y mismas piezas aprendidas."""
        self.geometry = geometry
        self._candidate, self._candidate_count = None, 0
        self._last_status_hidden = False

    def join_now(self, turn: chess.Color | None = None) -> None:
        """Botón "Unirme a partida en curso": toma la posición de la pantalla como punto de
        partida. `turn` = a quién le toca (None = deducirlo del resaltado de la última jugada)."""
        self._join = "auto" if turn is None else turn
        self._candidate, self._candidate_count = None, 0

    def _join_here(self, placement: str, last_mover: chess.Color | None) -> TrackUpdate:
        join, self._join = self._join, None
        if self._current_game():
            self.last_game_id = self.game_id
        self.game_id = None
        if join == "auto":
            resumed = self._try_resume(placement, None)
            if resumed is not None:
                return resumed
            turn = (not last_mover) if last_mover is not None else chess.WHITE
            how = "por el resaltado" if last_mover is not None else "supuesto (usa Cambiar turno si está mal)"
        else:
            turn, how = join, "elegido por ti"
        c960 = self.tracker.board is not None and self.tracker.board.chess960
        b = guess_board(placement, turn, c960)
        if not b.is_valid() and guess_board(placement, not turn, c960).is_valid() and join == "auto":
            b = guess_board(placement, not turn, c960)
        self.tracker.board, self.tracker.synced, self.tracker._pending = b, True, None
        return TrackUpdate(b.copy(), None, True, True,
                           f"Unido a la partida en curso; turno de {'blancas' if b.turn else 'negras'} {how}")

    def _try_resume(self, placement: str, upd: TrackUpdate) -> TrackUpdate:
        """Al empezar a mirar una partida ya comenzada (o tras reabrir la app), busca entre las
        partidas guardadas recientes una cuya posición final llegue a la actual en 0 a 2
        jugadas. Si la encuentra, la continúa en el mismo archivo del historial."""
        base = self.games_dir or history.GAMES_DIR
        now = time.time()
        for g in history.list_games(base)[:8]:
            try:
                if g.result != "*" or now - g.pgn_path.stat().st_mtime > 6 * 3600:
                    continue
                start, moves = g.load()
            except Exception:
                continue
            b = start.copy()
            for mv in moves:
                b.push(mv)
            probe = GameTracker()
            probe.board = b
            path = [] if b.board_fen() == placement else probe._search(placement)
            if path is None:
                continue
            for mv in path:
                b.push(mv)
            self.tracker.board, self.tracker.synced, self.tracker._pending = b, True, None
            self.game_id = g.game_id
            return TrackUpdate(b.copy(), path[-1] if len(path) == 1 else None, True, True,
                               f"Partida {g.game_id} reanudada")
        return upd

    def _autosave(self, board: chess.Board) -> None:
        """Guarda la partida en partidas/<id>/partida.pgn en cada jugada."""
        if not board.move_stack:
            return
        base = self.games_dir or history.GAMES_DIR
        if self.game_id is None:
            self.game_id = history.new_game_id(base=base)
        history.save_game(self.game_id, board.root(), list(board.move_stack), base)
        self._save_hints()

    def add_hint(self, level: int) -> None:
        """Modo asistente: nivel 1 = se marcó la pieza, 2 = se mostró la jugada."""
        if level == 1:
            self.hints["pistas"] += 1
        else:
            self.hints["reveladas"] += 1
        self._save_hints()

    def _save_hints(self) -> None:
        if not self.hints["pistas"] or self.game_id is None:
            return
        import json
        base = self.games_dir or history.GAMES_DIR
        folder = base / self.game_id
        if folder.exists():
            (folder / "pistas.json").write_text(json.dumps(self.hints), encoding="utf-8")

    def flip_turn(self) -> None:
        """Corrección manual del turno; el próximo frame se vuelve a analizar."""
        if self.tracker.flip_turn() is not None:
            self.reviewer.reset()
            # La historia se pierde: lo que siga se guarda como otra partida (no pisa la anterior).
            if self.game_id:
                self.last_game_id = self.game_id
            self.game_id = None
            self._force = True

    # --- post-partida --------------------------------------------------------------
    def _current_game(self) -> tuple[chess.Board, list[chess.Move]] | None:
        board = self.tracker.board
        if board is None or not board.move_stack:
            return None
        # root() = posición inicial, o la posición desde la que se retomó si se perdió el hilo.
        return board.root(), list(board.move_stack)

    def game_moves(self) -> tuple[chess.Board, list[chess.Move]]:
        """Partida actual; si está vacía (p. ej. ya empezó otra), la última terminada."""
        cur = self._current_game()
        if cur:
            return cur
        return self._last_game or (chess.Board(), [])

    def post_game_report(self, movetime_ms: int = 800, progress=None) -> Path | None:
        """Análisis de la partida actual (o la última terminada), guardado en su carpeta."""
        base = self.games_dir or history.GAMES_DIR
        gid = self.game_id if self._current_game() else self.last_game_id
        if gid is None:
            return None
        saved = next((g for g in history.list_games(base) if g.game_id == gid), None)
        if saved is None:
            return None
        # El análisis usa su propio motor: si el del overlay se cierra o se cae a mitad
        # (p. ej. al pulsar Detener justo al terminar la partida), el análisis no se pierde.
        from .engines import make_engine
        try:
            with make_engine("auto") as eng:
                return report_for_saved(eng, saved, movetime_ms, progress)
        except Exception:
            log.exception("Análisis con motor propio falló; reintento con el del overlay")
            return report_for_saved(self.engine, saved, movetime_ms, progress)

