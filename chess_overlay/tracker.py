"""Reconstruye la partida a partir de la colocación de piezas que entrega la visión.

La imagen no dice de quién es el turno, ni enroques ni al paso. Lo resolvemos siguiendo
la partida: si la nueva colocación se alcanza con una o dos jugadas legales desde la
posición anterior, aplicamos esas jugadas y así sabemos turno, derechos y la jugada misma
(que luego se clasifica en vivo).

Lecturas que NO se alcanzan con jugadas legales (pieza arrastrándose, animación,
puntitos de jugadas posibles, un frame mal leído) se IGNORAN: el tablero anterior se
conserva. Solo si la lectura rara se mantiene `resync_seconds` seguidos se acepta como
posición nueva, y el turno se deduce del resaltado de la última jugada.

Tolerancia a una casilla mal leída: si la lectura coincide con el resultado de una jugada
legal salvo en UNA casilla (p. ej. una dama leída como caballo por un resaltado o una
flecha encima), se acepta esa jugada. Y una lectura que difiere del tablero actual en una
sola casilla se trata como "sin cambios". Nunca se resincroniza a una posición ilegal.

Chess960: una posición inicial de Fischer empieza una partida con chess960=True; así los
enroques (el rey "captura" su torre en python-chess) se reconocen como jugadas legales.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import chess


def _cells(placement: str) -> str:
    """Colocación FEN -> 64 caracteres ('.' = vacía), para comparar casilla a casilla."""
    out = []
    for ch in placement:
        if ch.isdigit():
            out.append("." * int(ch))
        elif ch != "/":
            out.append(ch)
    return "".join(out)


def _dist(a: str, b: str) -> int:
    return sum(x != y for x, y in zip(a, b))


CHESS960_STARTS = {chess.Board.from_chess960_pos(n).board_fen(): n for n in range(960)}


def start_position(placement: str) -> chess.Board | None:
    """Tablero inicial si `placement` es una posición inicial: la clásica o una de Chess960."""
    if placement == chess.STARTING_BOARD_FEN:
        return chess.Board()
    n = CHESS960_STARTS.get(placement)
    return chess.Board.from_chess960_pos(n) if n is not None else None


def guess_board(placement: str, turn: chess.Color, chess960: bool = False) -> chess.Board:
    """Tablero 'mejor esfuerzo' cuando no podemos seguir la partida."""
    b = chess.Board(None, chess960=chess960)
    b.set_board_fen(placement)
    b.turn = turn
    if chess960:  # se supone que rey y torres de la fila de atrás aún no se movieron
        for color, rank in ((chess.WHITE, chess.BB_RANK_1), (chess.BLACK, chess.BB_RANK_8)):
            if b.kings & b.occupied_co[color] & rank:
                b.castling_rights |= b.rooks & b.occupied_co[color] & rank
        b.castling_rights = b.clean_castling_rights()
        return b
    rights = ""
    if b.piece_at(chess.E1) == chess.Piece(chess.KING, chess.WHITE):
        if b.piece_at(chess.H1) == chess.Piece(chess.ROOK, chess.WHITE):
            rights += "K"
        if b.piece_at(chess.A1) == chess.Piece(chess.ROOK, chess.WHITE):
            rights += "Q"
    if b.piece_at(chess.E8) == chess.Piece(chess.KING, chess.BLACK):
        if b.piece_at(chess.H8) == chess.Piece(chess.ROOK, chess.BLACK):
            rights += "k"
        if b.piece_at(chess.A8) == chess.Piece(chess.ROOK, chess.BLACK):
            rights += "q"
    b.set_castling_fen(rights or "-")
    return b


@dataclass
class TrackUpdate:
    board: chess.Board
    move: chess.Move | None    # última jugada detectada (para clasificarla)
    new_game: bool             # se perdió la historia (posición inicial o resincronización)
    changed: bool              # hay algo nuevo que analizar
    status: str = ""


class GameTracker:
    def __init__(self, default_turn: chess.Color = chess.WHITE, resync_seconds: float = 2.0,
                 clock=time.monotonic):
        self.default_turn = default_turn
        self.resync_seconds = resync_seconds
        self.clock = clock
        self.board: chess.Board | None = None
        self.synced = False  # True si seguimos la partida jugada a jugada desde el inicio
        self._pending: str | None = None
        self._pending_since = 0.0

    def reset(self) -> None:
        self.board = None
        self.synced = False
        self._pending = None

    def flip_turn(self) -> chess.Board | None:
        """Corrección manual: cambia de quién es el turno (pierde la historia)."""
        if self.board is None:
            return None
        b = guess_board(self.board.board_fen(), not self.board.turn, self.board.chess960)
        self.board = b
        self.synced = False
        return b.copy()

    def _search(self, placement: str) -> list[chess.Move] | None:
        """Jugadas (1 o 2) que llevan del tablero actual a `placement`. Si no hay coincidencia
        exacta, acepta la única jugada cuyo resultado difiere en una sola casilla."""
        b = self.board
        target = _cells(placement)
        near: list[list[chess.Move]] = []
        for mv in b.legal_moves:
            b.push(mv)
            fen = b.board_fen()
            b.pop()
            if fen == placement:
                return [mv]
            if _dist(_cells(fen), target) == 1:
                near.append([mv])
        if len(near) == 1:
            return near[0]
        near2: list[list[chess.Move]] = []
        for mv1 in list(b.legal_moves):
            b.push(mv1)
            for mv2 in b.legal_moves:
                b.push(mv2)
                fen = b.board_fen()
                b.pop()
                if fen == placement:
                    b.pop()
                    return [mv1, mv2]
                if not near and _dist(_cells(fen), target) == 1:
                    near2.append([mv1, mv2])
            b.pop()
        if len(near2) == 1:
            return near2[0]
        return None

    def update(self, placement: str, last_mover: chess.Color | None = None) -> TrackUpdate:
        """`last_mover`: color de quien movió según el resaltado de la plataforma (o None)."""
        if self.board is not None and self.board.board_fen() == placement:
            self._pending = None
            # Sin historia, el turno era una suposición: si el resaltado lo contradice, corrige.
            if not self.synced and last_mover is not None and last_mover == self.board.turn:
                self.board = guess_board(placement, not last_mover)
                return TrackUpdate(self.board.copy(), None, True, True, "Turno corregido por el resaltado")
            return TrackUpdate(self.board.copy(), None, False, False)

        # Una sola casilla distinta del tablero actual: lectura ruidosa, no una jugada.
        start = start_position(placement)
        if self.board is not None and start is None \
                and _dist(_cells(self.board.board_fen()), _cells(placement)) <= 1:
            self._pending = None
            return TrackUpdate(self.board.copy(), None, False, False)

        if start is not None:
            self.board = start
            self.synced = True
            self._pending = None
            return TrackUpdate(self.board.copy(), None, True, True)

        if self.board is not None:
            moves = self._search(placement)
            if moves is not None:
                for mv in moves:
                    self.board.push(mv)
                self._pending = None
                # Con dos jugadas de golpe solo clasificamos si es la única (no hay "antes" fiable).
                return TrackUpdate(self.board.copy(), moves[-1] if len(moves) == 1 else None, False, True)

            # Lectura no alcanzable: esperar a que se mantenga antes de creerla.
            now = self.clock()
            if placement != self._pending:
                self._pending, self._pending_since = placement, now
            if now - self._pending_since < self.resync_seconds:
                return TrackUpdate(self.board.copy(), None, False, False, "Lectura dudosa, esperando…")

        # Posición nueva sin historia (primera vez o resincronización).
        if last_mover is not None:
            turn = not last_mover
        elif self.board is not None:
            turn = not self.board.turn
        else:
            turn = self.default_turn
        c960 = self.board is not None and self.board.chess960
        guess = guess_board(placement, turn, c960)
        if not guess.is_valid() and guess_board(placement, not turn, c960).is_valid():
            guess = guess_board(placement, not turn, c960)  # el que no mueve no puede estar en jaque
        if not guess.is_valid() and self.board is not None:
            # Nunca cambiar una partida válida por una posición imposible (mala lectura persistente).
            return TrackUpdate(self.board.copy(), None, False, False, "Lectura dudosa, esperando…")
        self.board = guess
        self.synced = False
        self._pending = None
        how = "por el resaltado" if last_mover is not None else "supuesto (usa Cambiar turno si está mal)"
        return TrackUpdate(self.board.copy(), None, True, True,
                           f"Posición nueva; turno de {'blancas' if turn else 'negras'} {how}")
