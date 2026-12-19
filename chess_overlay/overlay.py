"""Overlay transparente (PySide6) + hilo de trabajo + panel de control.

- La ventana del overlay es "click-through" (no roba clics al tablero) y siempre encima.
- En Windows 10 2004+ se excluye de la captura de pantalla (WDA_EXCLUDEFROMCAPTURE), así la
  flecha que dibujamos no confunde a la visión. OJO: por lo mismo tampoco aparece en OBS/Zoom;
  para grabar la demo usa `--show-in-capture` (y el antirrebote evita la mayoría de falsos FEN).
"""
from __future__ import annotations

import ctypes
import logging
import sys
import time

import chess
from PySide6.QtCore import QPointF, QRectF, Qt, QThread, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen, QPolygonF,
                           QRadialGradient)
from PySide6.QtWidgets import (QApplication, QCheckBox, QLabel, QPushButton, QVBoxLayout, QWidget)

from .diagnostics import save_diagnostic
from .calibration import Calibration
from .capture import ScreenCapture
from .engines import make_engine
from .engines.base import expected_points
from .geometry import BoardGeometry
from .pipeline import FrameResult, Pipeline
from .review.coach import fmt_score

WDA_EXCLUDEFROMCAPTURE = 0x11
# Encima de todo. En Linux (X11/XWayland) además sin gestor de ventanas: si no, KWin pone por encima
# el navegador a pantalla completa en cuanto se le da clic.
ON_TOP = Qt.WindowStaysOnTopHint | (Qt.X11BypassWindowManagerHint if sys.platform.startswith("linux") else Qt.Widget)
log = logging.getLogger("chess_overlay")
PANEL_H = 104
BAR_W = 14


class Worker(QThread):
    result = Signal(object)        # FrameResult
    status = Signal(str)
    report_ready = Signal(str)
    report_failed = Signal(str)
    geometry_changed = Signal(object)  # BoardGeometry: el tablero se volvió a ubicar

    def __init__(self, calib: Calibration, engine_spec: str, movetime_ms: int, interval_ms: int):
        super().__init__()
        self.calib = calib
        self.engine_spec = engine_spec
        self.movetime_ms = movetime_ms
        self.interval_ms = interval_ms
        self.paused = False
        self._stop = False
        self._want_report = False
        self._want_reset = False
        self._want_flip = False
        self._want_join: object = None
        self._want_relocate = False
        self.auto_report = True
        self.opp_arrow = False  # mostrar también la mejor jugada del rival
        self.seek_brilliant = False  # ✨ buscar jugadas brillantes en tu turno
        self.pipe = None

    def _make_report(self, pipe):
        self.status.emit("Generando análisis post-partida…")
        try:
            out = pipe.post_game_report(
                max(self.movetime_ms * 2, 600),
                progress=lambda i, n: self.status.emit(f"Analizando jugada {i}/{n}…"))
        except Exception as exc:  # que un error no mate el hilo
            log.exception("Error en el análisis post-partida")
            self.report_failed.emit(f"Error al generar el análisis: {exc}")
            return
        if out:
            self.report_ready.emit(str(out))
        else:
            self.report_failed.emit("Todavía no hay jugadas registradas. Juega al menos una jugada "
                                    "con el overlay iniciado.")

    def add_hint(self, level: int):
        """Modo asistente: cuenta la pista en la partida actual (para el análisis)."""
        pipe = getattr(self, "pipe", None)
        if pipe is not None:
            try:
                pipe.add_hint(level)
            except Exception:
                log.exception("Contar pista")

    def request_flip(self):
        self._want_flip = True

    def request_relocate(self):
        """Botón Detectar en plena partida: volver a ubicar el tablero sin perder la partida."""
        self._want_relocate = True

    def _relocate(self, pipe, why: str) -> bool:
        from .calibration import relocate_live
        from .capture import monitors
        mons = monitors()
        g = pipe.geometry
        # primero la pantalla donde estaba el tablero
        mons.sort(key=lambda m: not (m["left"] <= g.x < m["left"] + m["width"] and m["top"] <= g.y < m["top"] + m["height"]))
        try:
            new = relocate_live(mons, pipe.classifier, g.flipped, accept=pipe.matches_game)
        except Exception:
            log.exception("Reubicar tablero")
            new = None
        if new is None:
            save_diagnostic(f"{why} no lo encontré (lectura: {getattr(pipe, 'last_placement', '')})", mons, g)
            self.status.emit(f"{why} No lo encuentro: deja el tablero a la vista.")
            return False
        log.info("Tablero reubicado (%s): %s -> %s", why, g, new)
        pipe.set_geometry(new)
        self.calib.geometry = new
        self.geometry_changed.emit(new)
        pipe.join_now(None)  # sigue la misma partida (la retoma del historial)
        self.status.emit(f"{why} Lo volví a ubicar y sigo la partida.")
        return True

    def request_join(self, turn=None):
        """Unirse a la partida que está en pantalla (turn: chess.WHITE/BLACK o None = detectar)."""
        self._want_join = "auto" if turn is None else turn

    def stop(self):
        self._stop = True

    def request_report(self):
        self._want_report = True

    def request_reset(self):
        self._want_reset = True

    # --- motor en segundo plano -----------------------------------------------------
    # La visión mira la pantalla sin parar; el motor piensa en otro hilo. Cuando aparece una
    # posición nueva se corta la búsqueda anterior al instante. En el turno del rival solo se
    # hace un análisis corto (para clasificar su jugada); el tiempo completo es para tu turno.

    OPP_MS = 350

    def _engine_loop(self, engine, pipe):
        while not self._stop:
            with self._cv:
                while self._job is None and not self._stop:
                    self._cv.wait(0.2)
                if self._stop:
                    return
                gen, obs = self._job
                self._job = None
            my_turn = obs.board.turn == self._my_color(pipe)
            # Con la flecha del rival encendida su turno recibe un análisis útil; si juega antes, se corta igual.
            opp_ms = 800 if self.opp_arrow else self.OPP_MS
            ms = self.movetime_ms if my_turn else min(self.movetime_ms, opp_ms)
            try:
                res = pipe.analyse(obs, ms, my_turn)
            except Exception as exc:
                log.exception("Error del motor")
                self.status.emit(f"Error del motor: {exc}")
                continue
            if gen != self._gen:
                continue  # llegó otra posición mientras pensaba
            log.info("FEN %s | jugada %s %s | partida %s | motor %.0f ms (%s)", res.board.fen(),
                     res.review.san if res.review else "-", res.review.cls.label if res.review else "",
                     pipe.game_id, res.timings_ms.get("engine", 0), "tu turno" if my_turn else "rival")
            self.result.emit(res)
            if res.board.is_game_over() and res.board.move_stack and self.auto_report and not self._reported:
                self._reported = True
                self._make_report(pipe)

    @staticmethod
    def _my_color(pipe) -> chess.Color:
        # Juegas con las piezas de abajo.
        return chess.BLACK if pipe.geometry.flipped else chess.WHITE

    def _submit(self, engine, obs):
        with self._cv:
            self._gen += 1
            self._job = (self._gen, obs)
            self._cv.notify()
        engine.stop()  # corta lo que estuviera pensando

    def run(self):
        import threading
        engine = make_engine(self.engine_spec)
        self.status.emit(f"Motor: {engine.name}")
        g = self.calib.geometry
        pipe = self.pipe = Pipeline(self.calib.classifier, g, engine, self.movetime_ms, stable_frames=2)
        pipe.seek_brilliant = self.seek_brilliant
        cap = ScreenCapture()
        self._cv = threading.Condition()
        self._job, self._gen, self._reported = None, 0, False
        eng_thread = threading.Thread(target=self._engine_loop, args=(engine, pipe), daemon=True)
        eng_thread.start()
        lost_since, bad_reads, last_try = None, 0, 0.0
        try:
            while not self._stop:
                t = time.perf_counter()
                if self._want_relocate:
                    self._want_relocate = False
                    self._relocate(pipe, "Buscando el tablero…")
                    lost_since, bad_reads, last_try = None, 0, time.perf_counter()
                # Se pierde el tablero (ventana movida o tapada) o se leen varias posiciones
                # imposibles seguidas: se vuelve a buscar solo, sin perder la partida.
                lost = (lost_since is not None and t - lost_since > 1.5) or bad_reads >= 3
                if lost and not self.paused and t - last_try > 3.0:
                    last_try = t
                    if self._relocate(pipe, "Se me perdió el tablero."):
                        lost_since, bad_reads = None, 0
                if self._want_reset:
                    self._want_reset = False
                    pipe.reset()
                    self.status.emit("Partida reiniciada")
                if self._want_flip:
                    self._want_flip = False
                    pipe.flip_turn()
                    self.status.emit("Turno cambiado a mano")
                if self._want_join is not None:
                    join, self._want_join = self._want_join, None
                    pipe.join_now(None if join == "auto" else join)
                    self.status.emit("Leyendo la partida en curso…")
                if self._want_report:
                    self._want_report = False
                    self._make_report(pipe)
                if not self.paused:
                    g = pipe.geometry
                    img = cap.grab_region(g.x, g.y, g.size, g.size)
                    try:
                        obs = pipe.observe(img)
                    except Exception as exc:  # que un frame malo no tumbe la demo
                        log.exception("Error en un frame")
                        self.status.emit(f"Error: {exc}")
                        obs = None
                    if obs is not None:
                        if obs.hidden and not lost_since:
                            save_diagnostic(f"no veo el tablero (lectura: {getattr(pipe, 'last_placement', '')})", None, pipe.geometry)
                        lost_since = (lost_since or t) if obs.hidden else None
                        bad_reads = bad_reads + 1 if obs.status.startswith("Posición inválida") else 0
                        if obs.new_game:
                            self._reported = False
                        my_turn = obs.board.turn == self._my_color(pipe)
                        status = obs.status or ("Tu turno: pensando…" if my_turn else "Turno del rival…")
                        # Al instante: se borra la flecha vieja y se avisa (el motor responde después).
                        self.result.emit(FrameResult(obs.board, None, None, obs.new_game,
                                                     {"vision": obs.vision_ms}, status=status,
                                                     flipped=obs.flipped, my_turn=my_turn))
                        if obs.analyse:
                            self._submit(engine, obs)
                dt = (time.perf_counter() - t) * 1000
                self.msleep(max(5, int(self.interval_ms - dt)))
        finally:
            log.info("Overlay detenido; partida %s", pipe.game_id or pipe.last_game_id)
            with self._cv:
                self._cv.notify_all()
            engine.stop()
            eng_thread.join(timeout=3)
            cap.close()
            engine.close()


class OverlayWindow(QWidget):
    def __init__(self, geo: BoardGeometry, exclude_from_capture: bool = True):
        super().__init__(None, Qt.FramelessWindowHint | ON_TOP | Qt.Tool | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.geo = geo
        dpr = QGuiApplication.primaryScreen().devicePixelRatio()
        self.scale = 1.0 / dpr  # píxeles físicos (mss) -> lógicos (Qt)
        s = geo.size * self.scale
        self.board_rect = QRectF(BAR_W + 4, 0, s, s)
        self.setGeometry(int(geo.x * self.scale - BAR_W - 4), int(geo.y * self.scale), int(s + BAR_W + 4),
                         int(s + PANEL_H))
        self.exclude = exclude_from_capture
        self.res: FrameResult | None = None
        self.status = "Esperando posición…"
        self.show_arrow = True
        self.show_opp_arrow = False
        self.show_badge = True
        self.last_analysis = None
        # Modo asistente: sin flecha en tu turno; botón 🔍 Pista (1.ª: pieza, 2.ª: jugada).
        self.assist = False
        self.hint_frame = False
        self.hint_level = 0
        self._hint_key = None
        self.on_hint = None  # callback(nivel) para contar las pistas
        self.hint_btn = HintButton(self)

    def set_geo(self, geo: BoardGeometry):
        """El tablero cambió de lugar o tamaño: mover la capa encima."""
        self.geo = geo
        s = geo.size * self.scale
        self.board_rect = QRectF(BAR_W + 4, 0, s, s)
        self.setGeometry(int(geo.x * self.scale - BAR_W - 4), int(geo.y * self.scale), int(s + BAR_W + 4),
                         int(s + PANEL_H))
        self.hint_btn.place()
        self.update()

    def set_assist(self, on: bool, frame: bool):
        self.assist, self.hint_frame = on, frame
        self.hint_btn.setVisible(on and self.isVisible())
        self.hint_btn.place()
        self.update()

    def request_hint(self):
        res = self.res
        an = (res.analysis if res else None) or self.last_analysis
        if res is None or an is None or not an.best.move:
            self.set_status("La pista sale cuando ChessLens ya está mirando la partida.")
            return
        if not res.my_turn:
            self.set_status("La pista es para tu turno.")
            return
        if self.hint_level >= 2:
            return
        self.hint_level += 1
        if self.on_hint:
            self.on_hint(self.hint_level)
        self.update()

    def hideEvent(self, e):
        self.hint_btn.hide()
        super().hideEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
        if self.assist:
            self.hint_btn.place()
            self.hint_btn.show()
        if self.exclude and sys.platform == "win32":
            ok = ctypes.windll.user32.SetWindowDisplayAffinity(int(self.winId()), WDA_EXCLUDEFROMCAPTURE)
            if not ok:
                self.status = "Aviso: no se pudo excluir el overlay de la captura"

    def set_result(self, res: FrameResult):
        if res.analysis is not None:
            self.last_analysis = res.analysis
        elif res.new_game:
            self.last_analysis = None
        key = (res.board.board_fen(), res.board.turn)
        if key != self._hint_key:
            self._hint_key, self.hint_level = key, 0
        self.res = res
        if res.status:
            self.status = res.status
        self.update()

    def set_status(self, text: str):
        self.status = text
        self.update()

    # --- dibujo -------------------------------------------------------------------
    def _center(self, sq: chess.Square) -> QPointF:
        cx, cy = self.geo.square_center_local(sq)
        return QPointF(self.board_rect.x() + cx * self.scale, self.board_rect.y() + cy * self.scale)

    def _square_rect(self, sq: chess.Square) -> QRectF:
        x0, y0, x1, y1 = self.geo.square_rect_local(sq)
        return QRectF(self.board_rect.x() + x0 * self.scale, self.board_rect.y() + y0 * self.scale,
                      (x1 - x0) * self.scale, (y1 - y0) * self.scale)

    def _arrow(self, p: QPainter, move: chess.Move, color: QColor):
        a, b = self._center(move.from_square), self._center(move.to_square)
        sq = self.board_rect.width() / 8
        dx, dy = b.x() - a.x(), b.y() - a.y()
        length = max(1e-6, (dx * dx + dy * dy) ** 0.5)
        ux, uy = dx / length, dy / length
        head = sq * 0.42
        w = sq * 0.16
        tip = QPointF(b.x() - ux * sq * 0.18, b.y() - uy * sq * 0.18)
        base = QPointF(tip.x() - ux * head, tip.y() - uy * head)
        p.setPen(QPen(color, w, Qt.SolidLine, Qt.FlatCap))
        p.drawLine(a, base)
        nx, ny = -uy, ux
        poly = QPolygonF([tip, QPointF(base.x() + nx * head * 0.6, base.y() + ny * head * 0.6),
                          QPointF(base.x() - nx * head * 0.6, base.y() - ny * head * 0.6)])
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(color))
        p.drawPolygon(poly)

    def _hint(self, p: QPainter, sq: chess.Square):
        r = self._square_rect(sq)
        if self.hint_frame:
            w = r.width() * 0.08
            p.setPen(QPen(QColor(255, 202, 40), w))
            p.setBrush(Qt.NoBrush)
            m = r.width() * 0.06
            p.drawRoundedRect(r.adjusted(m, m, -m, -m), r.width() * 0.1, r.width() * 0.1)
        else:
            c = r.center()
            g = QRadialGradient(c, r.width() * 0.7)
            g.setColorAt(0.0, QColor(255, 214, 64, 200))
            g.setColorAt(0.55, QColor(255, 214, 64, 130))
            g.setColorAt(1.0, QColor(255, 214, 64, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(g))
            p.drawEllipse(c, r.width() * 0.7, r.width() * 0.7)

    def _badge(self, p: QPainter, review):
        r = self._square_rect(review.move.to_square)
        d = r.width() * 0.42
        circle = QRectF(r.right() - d * 0.75, r.top() - d * 0.25, d, d)
        p.setPen(QPen(QColor(20, 20, 20), 2))
        p.setBrush(QColor(review.cls.color))
        p.drawEllipse(circle)
        p.setPen(QColor("white"))
        f = QFont("Segoe UI Symbol", max(7, int(d * 0.38)))
        f.setBold(True)
        p.setFont(f)
        p.drawText(circle, Qt.AlignCenter, review.cls.symbol)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        res = self.res
        # Barra de evaluación a la izquierda.
        bar = res.analysis if res and res.analysis else self.last_analysis
        if bar:
            ep = expected_points(bar.best.score, chess.WHITE)
            h = self.board_rect.height()
            p.fillRect(QRectF(0, 0, BAR_W, h), QColor(40, 40, 40, 220))
            white_h = h * ep
            if self.geo.flipped:
                p.fillRect(QRectF(0, 0, BAR_W, white_h), QColor(240, 240, 240, 230))
            else:
                p.fillRect(QRectF(0, h - white_h, BAR_W, white_h), QColor(240, 240, 240, 230))
        mine_ok = not self.assist or self.hint_level >= 2
        if res and res.analysis and self.show_arrow and res.analysis.best.move and (
                (res.my_turn and mine_ok) or (not res.my_turn and self.show_opp_arrow)):
            if not res.board.is_game_over():
                color = QColor(34, 162, 71, 170) if res.my_turn else QColor(235, 110, 30, 170)
                if res.my_turn and res.brilliant is not None and res.brilliant.move != res.analysis.best.move:
                    # ✨ Brillante (turquesa) además de la mejor (verde, más tenue).
                    self._arrow(p, res.analysis.best.move, QColor(34, 162, 71, 90))
                    self._arrow(p, res.brilliant.move, QColor(27, 172, 166, 200))
                else:
                    self._arrow(p, res.analysis.best.move,
                                QColor(27, 172, 166, 200) if res.my_turn and res.brilliant is not None else color)
        if (res and res.analysis and res.my_turn and self.assist and self.hint_level == 1
                and res.analysis.best.move and not res.board.is_game_over()):
            self._hint(p, res.analysis.best.move.from_square)
        last = self.last_review()
        if last and self.show_badge:
            self._badge(p, last)
        # Panel de texto bajo el tablero.
        panel = QRectF(self.board_rect.x(), self.board_rect.bottom() + 4, self.board_rect.width(), PANEL_H - 8)
        path = QPainterPath()
        path.addRoundedRect(panel, 8, 8)
        p.fillPath(path, QColor(25, 25, 25, 215))
        p.setPen(QColor("white"))
        p.setFont(QFont("Segoe UI", 10))
        lines = []
        if res and res.analysis:
            turn = "Blancas" if res.board.turn else "Negras"
            best = res.analysis.best
            if res.my_turn and self.assist and self.hint_level == 0:
                lines.append(f"Juegan {turn} (tú) · {fmt_score(best.score)} · Pulsa 🔍 Pista si quieres ayuda")
            elif res.my_turn and self.assist and self.hint_level == 1:
                lines.append(f"Juegan {turn} (tú) · Pista: mueve la pieza marcada (🔍 otra vez = la jugada)")
            elif res.my_turn:
                best_san = res.board.san(best.move) if best.move in res.board.legal_moves else "-"
                lines.append(f"Juegan {turn} · Sugerencia: {best_san} ({fmt_score(best.score)})")
                if res.brilliant is not None and res.brilliant.move in res.board.legal_moves:
                    lines.append(f"✨ Brillante posible: {res.board.san(res.brilliant.move)}!! "
                                 f"({fmt_score(res.brilliant.score)}), un sacrificio que mantiene la ventaja")
            elif self.show_opp_arrow and best.move in res.board.legal_moves:
                lines.append(f"Juegan {turn} (rival) · Su mejor: {res.board.san(best.move)} ({fmt_score(best.score)})")
            else:
                lines.append(f"Juegan {turn} (rival) · Evaluación {fmt_score(best.score)}")
        if last:
            num = f"{last.move_number}{'.' if last.color else '...'}"
            lines.append(f"{last.cls.symbol} {num} {last.san} — {last.comment.replace('**', '')}")
        lines.append(self.status)
        p.drawText(panel.adjusted(10, 6, -10, -6), Qt.TextWordWrap, "\n".join(lines))
        p.end()

    def last_review(self):
        if self.res and self.res.review:
            self._last = self.res.review
        if self.res and self.res.new_game:
            self._last = None
        return getattr(self, "_last", None)


class HintButton(QWidget):
    """Botón flotante 🔍 Pista junto al tablero (la capa del tablero no recibe clics)."""

    def __init__(self, overlay: "OverlayWindow"):
        super().__init__(None, Qt.FramelessWindowHint | ON_TOP | Qt.Tool)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.overlay = overlay
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.btn = QPushButton("🔍\nPista")
        self.btn.setToolTip("1.ª vez: marca la pieza que conviene mover. 2.ª vez: muestra la jugada.")
        self.btn.setFixedSize(64, 64)
        self.btn.setStyleSheet("QPushButton{background:#2b2d31;color:white;border:2px solid #ffca28;"
                               "border-radius:12px;font-size:13px;font-weight:600}"
                               "QPushButton:hover{background:#3a3d42}")
        self.btn.clicked.connect(overlay.request_hint)
        lay.addWidget(self.btn)
        self.setFixedSize(64, 64)

    def place(self):
        ov = self.overlay
        br = ov.board_rect
        x = ov.x() + int(br.right()) + 8
        scr = QGuiApplication.screenAt(ov.geometry().center()) or QGuiApplication.primaryScreen()
        if x + self.width() > scr.geometry().right():
            x = ov.x() - self.width() - 8  # sin espacio a la derecha: a la izquierda
        self.move(x, ov.y())


class ControlPanel(QWidget):
    def __init__(self, worker: Worker, overlay: OverlayWindow):
        super().__init__(None, Qt.WindowStaysOnTopHint)
        self.setWindowTitle("Overlay ajedrez")
        self.worker, self.overlay = worker, overlay
        lay = QVBoxLayout(self)
        self.info = QLabel("Iniciando…")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        pause = QPushButton("Pausar / reanudar")
        pause.clicked.connect(self.toggle_pause)
        lay.addWidget(pause)
        flip = QPushButton("Cambiar turno")
        flip.clicked.connect(worker.request_flip)
        lay.addWidget(flip)
        reset = QPushButton("Nueva partida")
        reset.clicked.connect(worker.request_reset)
        lay.addWidget(reset)
        report = QPushButton("Análisis post-partida (profesor)")
        report.clicked.connect(worker.request_report)
        lay.addWidget(report)
        arrow = QCheckBox("Mostrar flecha sugerida")
        arrow.setChecked(True)
        arrow.toggled.connect(lambda v: (setattr(overlay, "show_arrow", v), overlay.update()))
        lay.addWidget(arrow)
        badge = QCheckBox("Mostrar clasificación en vivo")
        badge.setChecked(True)
        badge.toggled.connect(lambda v: (setattr(overlay, "show_badge", v), overlay.update()))
        lay.addWidget(badge)
        quit_btn = QPushButton("Salir")
        quit_btn.clicked.connect(QApplication.quit)
        lay.addWidget(quit_btn)
        self.resize(280, 260)

    def toggle_pause(self):
        self.worker.paused = not self.worker.paused
        self.overlay.set_status("En pausa" if self.worker.paused else "Analizando…")

    def on_result(self, res: FrameResult):
        if res.flipped is not None and res.flipped != self.geo.flipped:
            self.geo = self.geo.with_flipped(res.flipped)  # tablero girado: flechas en la orientación nueva
        t = res.timings_ms
        self.info.setText(f"FEN: {res.board.fen()}\nVisión {t.get('vision', 0):.0f} ms · "
                          f"Motor {t.get('engine', 0):.0f} ms")

    def on_report(self, path: str):
        import webbrowser
        self.overlay.set_status(f"Reporte listo: {path}")
        from pathlib import Path
        webbrowser.open(Path(path).as_uri())


def run_app(engine_spec: str = "auto", movetime_ms: int = 300, interval_ms: int = 50,
            exclude_from_capture: bool = True) -> int:
    from .capture import prefer_xwayland
    prefer_xwayland()
    app = QApplication.instance() or QApplication(sys.argv)
    calib = Calibration.load()
    overlay = OverlayWindow(calib.geometry, exclude_from_capture)
    worker = Worker(calib, engine_spec, movetime_ms, interval_ms)
    panel = ControlPanel(worker, overlay)
    worker.result.connect(overlay.set_result)
    worker.geometry_changed.connect(overlay.set_geo)
    worker.result.connect(panel.on_result)
    worker.status.connect(overlay.set_status)
    worker.report_ready.connect(panel.on_report)
    overlay.show()
    panel.show()
    worker.start()
    code = app.exec()
    worker.stop()
    worker.wait(5000)
    return code
