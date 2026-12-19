"""Ventana principal con botones (sin terminal).

    1. Seleccionar región  -> arrastras un recuadro sobre el tablero en la pantalla
    2. Calibrar            -> con la posición inicial visible dentro del recuadro
    3. Iniciar / Detener   -> overlay en vivo (solo mira dentro de la región)
    4. Análisis post-partida

Se abre con doble clic en "Overlay Ajedrez.bat" o con `python -m chess_overlay gui`.
"""
from __future__ import annotations
from .paths import APP_DIR

import json
import logging
import sys

import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt, QThread, QUrl, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QGuiApplication, QImage, QPainter, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from . import capture
from .calibration import CALIB_DIR, Calibration, auto_detect, calibrate_area
from .overlay import OverlayWindow, Worker
from . import history
from .pipeline import report_for_saved

SETTINGS = CALIB_DIR / "settings.json"
log = logging.getLogger("chess_overlay")


def _monitors() -> list[dict]:
    return capture.monitors()


def _open_path(path) -> None:
    """Abre una carpeta o archivo con la app predeterminada (Explorador, Dolphin, navegador…)."""
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def _screen_for(mon: dict):
    """QScreen que corresponde a un monitor de la captura (coordenadas físicas)."""
    for scr in QGuiApplication.screens():
        g, dpr = scr.geometry(), scr.devicePixelRatio()
        if round(g.x() * dpr) == mon["left"] and round(g.y() * dpr) == mon["top"]:
            return scr
    return QGuiApplication.primaryScreen()


class RegionSelector(QWidget):
    """Captura congelada del monitor a pantalla completa; arrastra para elegir el área."""

    selected = Signal(int, int, int, int)  # x, y, w, h en píxeles físicos absolutos

    def __init__(self, mon: dict):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.mon = mon
        shot = capture.grab(mon)
        h, w = shot.shape[:2]
        rgb = np.ascontiguousarray(shot[:, :, ::-1])
        self.pix = QPixmap.fromImage(QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy())
        scr = _screen_for(mon)
        self.dpr = scr.devicePixelRatio()
        self.setGeometry(scr.geometry())
        self.setCursor(Qt.CrossCursor)
        self.origin: QPoint | None = None
        self.current: QPoint | None = None

    def paintEvent(self, _):
        p = QPainter(self)
        p.drawPixmap(self.rect(), self.pix)
        p.fillRect(self.rect(), QColor(0, 0, 0, 110))
        if self.origin and self.current:
            r = QRect(self.origin, self.current).normalized()
            src = QRect(int(r.x() * self.dpr), int(r.y() * self.dpr), int(r.width() * self.dpr),
                        int(r.height() * self.dpr))
            p.drawPixmap(r, self.pix, src)  # zona elegida sin oscurecer
            p.setPen(QPen(QColor(34, 162, 71), 3))
            p.drawRect(r)
        p.setPen(QColor("white"))
        p.setFont(QFont("Segoe UI", 16, QFont.Bold))
        p.drawText(self.rect().adjusted(0, 30, 0, 0), Qt.AlignHCenter | Qt.AlignTop,
                   "Arrastra un recuadro alrededor del tablero  ·  Esc para cancelar")

    def mousePressEvent(self, e):
        self.origin = self.current = e.position().toPoint()
        self.update()

    def mouseMoveEvent(self, e):
        if self.origin:
            self.current = e.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, e):
        if not self.origin:
            return
        r = QRect(self.origin, e.position().toPoint()).normalized()
        self.close()
        if r.width() > 40 and r.height() > 40:
            self.selected.emit(self.mon["left"] + int(r.x() * self.dpr), self.mon["top"] + int(r.y() * self.dpr),
                               int(r.width() * self.dpr), int(r.height() * self.dpr))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()


class ReportThread(QThread):
    """Análisis del profesor de una partida guardada (sin necesidad del overlay)."""
    done = Signal(str)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, game: history.SavedGame, engine_spec: str, movetime_ms: int):
        super().__init__()
        self.game, self.engine_spec, self.movetime_ms = game, engine_spec, movetime_ms

    def run(self):
        from .engines import make_engine
        try:
            with make_engine(self.engine_spec) as eng:
                out = report_for_saved(eng, self.game, max(self.movetime_ms * 2, 600),
                                       lambda i, n: self.progress.emit(f"Analizando jugada {i}/{n}…"))
            if out is None:
                self.failed.emit("Esa partida no tiene jugadas.")
            else:
                self.done.emit(str(out))
        except Exception as exc:
            log.exception("Error en el análisis de %s", self.game.game_id)
            self.failed.emit(f"Error al generar el análisis: {exc}")


class Launcher(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ChessLens")
        self.settings = self._load_settings()
        self.worker: Worker | None = None
        self.overlay: OverlayWindow | None = None
        self.selector: RegionSelector | None = None

        lay = QVBoxLayout(self)
        title = QLabel("ChessLens · overlay de ajedrez con IA")
        title.setFont(QFont("Segoe UI", 14, QFont.Bold))
        lay.addWidget(title)

        # Paso 1: región
        g1 = QGroupBox("1. Abre tu partida en la posición inicial y pulsa Detectar")
        l1 = QVBoxLayout(g1)
        self.btn_auto = QPushButton("🔍 Detectar tablero automáticamente")
        self.btn_auto.setToolTip("Busca el tablero en tus pantallas y lo calibra solo")
        self.btn_auto.setStyleSheet("font-weight: bold; padding: 8px;")
        self.btn_auto.clicked.connect(self.auto_detect)
        l1.addWidget(self.btn_auto)
        l1.addWidget(QLabel("¿No lo encuentra? Márcalo a mano:"))
        row = QHBoxLayout()
        self.monitor_box = QComboBox()
        for i, m in enumerate(_monitors(), start=1):
            self.monitor_box.addItem(f"Pantalla {i} ({m['width']}x{m['height']})", i)
        self.monitor_box.setCurrentIndex(max(0, self.settings.get("monitor", 1) - 1))
        row.addWidget(self.monitor_box)
        self.btn_region = QPushButton("Seleccionar región…")
        self.btn_region.clicked.connect(self.select_region)
        row.addWidget(self.btn_region)
        l1.addLayout(row)
        self.region_lbl = QLabel()
        l1.addWidget(self.region_lbl)
        lay.addWidget(g1)

        # Paso 2: calibrar
        g2 = QGroupBox("2. Calibrar a mano (solo si marcaste la región)")
        l2 = QVBoxLayout(g2)
        self.btn_calib = QPushButton("Calibrar")
        self.btn_calib.clicked.connect(self.calibrate)
        l2.addWidget(self.btn_calib)
        self.preview = QLabel("Sin calibrar")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(180)
        l2.addWidget(self.preview)
        lay.addWidget(g2)

        # Paso 3: jugar
        g3 = QGroupBox("3. Overlay en vivo")
        l3 = QVBoxLayout(g3)
        row = QHBoxLayout()
        row.addWidget(QLabel("Motor:"))
        self.engine_box = QComboBox()
        for label, spec in (("Stockfish (auto)", "auto"), ("Agente RL (propio)", "rl"), ("Minimax (respaldo)", "minimax")):
            self.engine_box.addItem(label, spec)
        try:
            from .rl.agent import default_model
            has_rl = default_model() is not None
        except Exception:  # onnxruntime no instalado
            has_rl = False
        if not has_rl:
            item = self.engine_box.model().item(1)
            item.setEnabled(False)
            item.setToolTip("Falta el modelo: copia chesslens_best.onnx en la carpeta models/")
        idx = self.engine_box.findData(self.settings.get("engine", "auto"))
        if idx >= 0 and self.engine_box.model().item(idx).isEnabled():
            self.engine_box.setCurrentIndex(idx)
        self.engine_box.currentIndexChanged.connect(
            lambda _i: (self.settings.__setitem__("engine", self.engine_box.currentData()), self._save_settings()))
        row.addWidget(self.engine_box)
        row.addWidget(QLabel("ms/jugada:"))
        self.movetime = QSpinBox()
        self.movetime.setRange(50, 5000)
        self.movetime.setSingleStep(50)
        self.movetime.setValue(self.settings.get("movetime", 300))
        row.addWidget(self.movetime)
        l3.addLayout(row)
        row_f = QHBoxLayout()
        row_f.addWidget(QLabel("Fuerza:"))
        for name, ms, tip in (("Rápido", 300, "0,3 s por jugada"), ("Normal", 1000, "1 s por jugada"),
                              ("Máximo", 3000, "3 s por jugada: nivel de Stockfish 8 de Lichess")):
            b = QPushButton(name)
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, ms=ms: (self.movetime.setValue(ms), self._save_settings()))
            row_f.addWidget(b)
        l3.addLayout(row_f)
        self.chk_arrow = QCheckBox("Flecha sugerida")
        self.chk_arrow.setChecked(True)
        self.chk_badge = QCheckBox("Clasificación en vivo")
        self.chk_badge.setChecked(True)
        self.mode_box = QComboBox()
        self.mode_box.addItem("Modo directo (flecha)", "direct")
        self.mode_box.addItem("Modo asistente (🔍 pistas)", "assist")
        self.mode_box.setToolTip("Asistente: sin flecha; el botón 🔍 Pista marca la pieza y, si lo pulsas de nuevo, la jugada")
        self.mode_box.setCurrentIndex(1 if self.settings.get("mode") == "assist" else 0)
        self.hint_box = QComboBox()
        self.hint_box.addItem("Pista: iluminar pieza", "glow")
        self.hint_box.addItem("Pista: encuadrar pieza", "frame")
        self.hint_box.setCurrentIndex(1 if self.settings.get("hint_style") == "frame" else 0)
        self.hint_box.setVisible(self.mode_box.currentData() == "assist")

        def _mode_changed(*_):
            self.settings["mode"] = self.mode_box.currentData()
            self.settings["hint_style"] = self.hint_box.currentData()
            self.hint_box.setVisible(self.mode_box.currentData() == "assist")
            self._save_settings()
            self._apply_toggles()
        self.mode_box.currentIndexChanged.connect(_mode_changed)
        self.hint_box.currentIndexChanged.connect(_mode_changed)
        self.chk_opp = QCheckBox("Flecha del rival (naranja)")
        self.chk_opp.setToolTip("Muestra también la mejor jugada del rival en su turno")
        self.chk_opp.setChecked(bool(self.settings.get("opp_arrow", False)))
        self.chk_opp.toggled.connect(lambda v: (self.settings.__setitem__("opp_arrow", v), self._save_settings(),
                                                self._apply_toggles()))
        self.chk_brill = QCheckBox("✨ Buscar brillantes")
        self.chk_brill.setToolTip("En tu turno revisa más jugadas y, si hay un sacrificio que mantiene la ventaja "
                                  "(una Brillante), lo marca en turquesa además de la mejor")
        self.chk_brill.setChecked(bool(self.settings.get("seek_brilliant", False)))
        self.chk_brill.toggled.connect(lambda v: (self.settings.__setitem__("seek_brilliant", v), self._save_settings(),
                                                  self._apply_toggles()))
        self.chk_record = QCheckBox("Que el overlay salga en grabaciones (OBS/Zoom)")
        row2 = QHBoxLayout()
        row2.addWidget(self.chk_arrow)
        row2.addWidget(self.chk_badge)
        row2.addWidget(self.chk_opp)
        row2.addWidget(self.chk_brill)
        row_mode = QHBoxLayout()
        row_mode.addWidget(self.mode_box)
        row_mode.addWidget(self.hint_box)
        row_mode.addStretch(1)
        self.chk_pin = QCheckBox("📌 Fijar encima")
        self.chk_pin.setToolTip("Mantiene esta ventana encima del navegador aunque hagas clic en el tablero")
        self.chk_pin.setChecked(bool(self.settings.get("pinned", False)))
        self.chk_pin.toggled.connect(self._set_pinned)
        row_mode.addWidget(self.chk_pin)
        self._set_pinned(self.chk_pin.isChecked(), save=False)
        l3.addLayout(row2)
        l3.addLayout(row_mode)
        l3.addWidget(self.chk_record)
        self.chk_arrow.toggled.connect(self._apply_toggles)
        self.chk_badge.toggled.connect(self._apply_toggles)
        row3 = QHBoxLayout()
        self.btn_start = QPushButton("▶ Iniciar")
        self.btn_start.clicked.connect(self.toggle_run)
        self.btn_reset = QPushButton("Nueva partida")
        self.btn_reset.clicked.connect(lambda: self.worker and self.worker.request_reset())
        self.btn_flip = QPushButton("⇄ Cambiar turno")
        self.btn_flip.setToolTip("Si la flecha sugiere al bando equivocado, corrige el turno")
        self.btn_flip.clicked.connect(lambda: self.worker and self.worker.request_flip())
        row3.addWidget(self.btn_start)
        row3.addWidget(self.btn_flip)
        row3.addWidget(self.btn_reset)
        l3.addLayout(row3)
        self.btn_join = QPushButton("⏯ Unirme a partida en curso")
        self.btn_join.setToolTip("Para empezar a ayudar a mitad de partida: lee la posición actual y sigue desde ahí")
        self.btn_join.clicked.connect(self.join_game)
        l3.addWidget(self.btn_join)
        self.btn_report = QPushButton("📋 Análisis post-partida (profesor)")
        self.btn_report.clicked.connect(self.request_report)
        l3.addWidget(self.btn_report)
        lay.addWidget(g3)

        # Historial
        g4 = QGroupBox("4. Partidas pasadas")
        l4 = QVBoxLayout(g4)
        self.games_list = QListWidget()
        self.games_list.setMinimumHeight(130)
        self.games_list.itemDoubleClicked.connect(lambda _: self.open_selected())
        l4.addWidget(self.games_list)
        row4 = QHBoxLayout()
        self.btn_view = QPushButton("Ver análisis")
        self.btn_view.clicked.connect(self.open_selected)
        self.btn_folder = QPushButton("Abrir carpeta")
        self.btn_folder.clicked.connect(self.open_selected_folder)
        btn_reload = QPushButton("↻")
        btn_reload.setFixedWidth(36)
        btn_reload.clicked.connect(self.load_history)
        row4.addWidget(self.btn_view)
        row4.addWidget(self.btn_folder)
        row4.addWidget(btn_reload)
        l4.addLayout(row4)
        row5 = QHBoxLayout()
        btn_import = QPushButton("📥 Importar partida…")
        btn_import.setToolTip("Pega un PGN, un FEN o un enlace de Lichess")
        btn_import.clicked.connect(self.import_game)
        btn_famous = QPushButton("⭐ Partidas célebres…")
        btn_famous.setToolTip("Morphy, Anderssen, Fischer, Kasparov, Carlsen…")
        btn_famous.clicked.connect(self.import_famous)
        btn_diag = QPushButton("📤 Diagnóstico")
        btn_diag.setToolTip("Junta las capturas guardadas cuando se perdió el tablero en un .zip en el Escritorio")
        btn_diag.clicked.connect(self.share_diagnostic)
        row5.addWidget(btn_import)
        row5.addWidget(btn_famous)
        row5.addWidget(btn_diag)
        l4.addLayout(row5)
        lay.addWidget(g4)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.resize(440, 820)
        self.report_thread: ReportThread | None = None
        self.load_history()
        self._refresh()
        if self._calibrated():
            self.status.setText("Listo. Pulsa ▶ Iniciar ANTES de empezar la partida.")
        else:
            self.status.setText("Primera vez: abre tu partida en la posición inicial y pulsa 🔍 Detectar.")

    # --- estado ----------------------------------------------------------------------
    def _load_settings(self) -> dict:
        try:
            return json.loads(SETTINGS.read_text())
        except (OSError, ValueError):
            return {}

    def _save_settings(self):
        CALIB_DIR.mkdir(parents=True, exist_ok=True)
        self.settings.update(monitor=self.monitor_box.currentData(), movetime=self.movetime.value())
        SETTINGS.write_text(json.dumps(self.settings, indent=2))

    def _set_pinned(self, on: bool, save: bool = True):
        """📌 Mantener la ventana siempre encima (p. ej. del navegador) aunque se haga clic fuera."""
        visible = self.isVisible()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, bool(on))
        if visible:
            self.show()  # cambiar las banderas oculta la ventana; se vuelve a mostrar en su sitio
        if save:
            self.settings["pinned"] = bool(on)
            self._save_settings()

    def _on_board(self, geo) -> bool:
        """¿La ventana tapa el tablero? Un borde de menos de un cuarto de casilla no molesta."""
        board = QRect(int(geo.x), int(geo.y), int(geo.size), int(geo.size))
        hit = self.frameGeometry().intersected(board)
        return min(hit.width(), hit.height()) > geo.size / 32

    def _move_off_board(self, geo):
        """Si la ventana (sobre todo fijada encima) tapa el tablero, la captura lee la ventana en vez de
        las piezas y el tablero "se pierde". La movemos al lado libre más amplio de la pantalla."""
        if geo is None or not self._on_board(geo):
            return
        fg = self.frameGeometry()
        screen = (QGuiApplication.screenAt(QPoint(int(geo.x + geo.size / 2), int(geo.y + geo.size / 2)))
                  or QGuiApplication.primaryScreen()).availableGeometry()
        right = screen.right() - (geo.x + geo.size)
        left = geo.x - screen.left()
        x = int(geo.x + geo.size + 8) if right >= left else int(geo.x - fg.width() - 8)
        x = max(screen.left(), min(x, screen.right() - fg.width()))
        y = max(screen.top(), min(fg.y(), screen.bottom() - fg.height()))
        self.move(x, y)
        if self._on_board(geo):
            log.info("La ventana tapa el tablero y no cabe al lado")
            self.status.setText("⚠ La ventana de ChessLens tapa el tablero: muévela o desmarca 📌 Fijar encima.")
        else:
            log.info("Ventana movida para no tapar el tablero")

    def _calibrated(self) -> bool:
        return (CALIB_DIR / "calib.json").exists() and (CALIB_DIR / "templates.npz").exists()

    def _refresh(self):
        reg = self.settings.get("region")
        self.region_lbl.setText(f"Región: x={reg[0]} y={reg[1]} · {reg[2]}x{reg[3]} px" if reg
                                else "Aún no eliges la región.")
        running = self.worker is not None
        self.btn_calib.setEnabled(bool(reg) and not running)
        self.btn_region.setEnabled(not running)
        self.btn_auto.setText("🔍 Volver a ubicar el tablero" if running else "🔍 Detectar tablero automáticamente")
        self.btn_start.setEnabled(self._calibrated())
        self.btn_start.setText("■ Detener" if running else "▶ Iniciar")
        self.btn_reset.setEnabled(running)
        self.btn_flip.setEnabled(running)
        self.btn_report.setEnabled(running)
        dbg = CALIB_DIR / "debug_grid.png"
        if self._calibrated() and dbg.exists():
            self.preview.setPixmap(QPixmap(str(dbg)).scaled(180, 180, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    # --- acciones --------------------------------------------------------------------
    def select_region(self):
        mon = _monitors()[self.monitor_box.currentData() - 1]
        self.hide()
        QApplication.processEvents()
        self.selector = RegionSelector(mon)
        self.selector.selected.connect(self._on_region)
        self.selector.destroyed.connect(self.show)
        self.selector.setAttribute(Qt.WA_DeleteOnClose)
        self.selector.show()
        self.selector.activateWindow()

    def _on_region(self, x, y, w, h):
        self.settings["region"] = [x, y, w, h]
        self._save_settings()
        self.status.setText("Región guardada. Pulsa Calibrar (la primera vez, con la posición inicial; a mitad de partida solo reubica el tablero).")
        self.show()
        self._refresh()

    def _on_geometry(self, g):
        m = max(8, g.size // 25)
        self.settings["region"] = [g.x - m, g.y - m, g.size + 2 * m, g.size + 2 * m]
        self._save_settings()
        self._refresh()
        self._move_off_board(g)

    def auto_detect(self):
        """Detección y calibración en un solo paso (sin marcar la región).
        En plena partida solo vuelve a ubicar el tablero y sigue la misma partida."""
        if self.worker is not None:
            self.status.setText("Buscando el tablero…")
            self.worker.request_relocate()
            return
        mons = _monitors()
        sel = self.monitor_box.currentData() - 1
        order = [sel] + [i for i in range(len(mons)) if i != sel]
        self.status.setText("Buscando el tablero en tus pantallas…")
        QApplication.processEvents()
        try:
            found = auto_detect([mons[i] for i in order])
        except Exception as exc:
            log.exception("Detección automática")
            found = None
            self.status.setText(f"Error al detectar: {exc}")
        if found is None:
            self.status.setText("No encontré un tablero en la posición inicial. Ábrelo bien visible (sin "
                                "ventanas encima) y vuelve a intentar, o márcalo a mano con Seleccionar región.")
            return
        calib, _dbg, k = found
        g = calib.geometry
        m = max(8, g.size // 25)
        self.settings["region"] = [g.x - m, g.y - m, g.size + 2 * m, g.size + 2 * m]
        self.monitor_box.setCurrentIndex(order[k])
        self._save_settings()
        self._refresh()
        self.status.setText(f"Tablero encontrado en la pantalla {order[k] + 1} ({g.size}px, "
                            f"{'negras' if g.flipped else 'blancas'} abajo). Pulsa ▶ Iniciar.")

    def calibrate(self):
        x, y, w, h = self.settings["region"]
        try:
            calib, _ = calibrate_area(x, y, w, h)
        except Exception as exc:
            QMessageBox.warning(self, "Calibración", f"No pude calibrar: {exc}")
            return
        g = calib.geometry
        if calib.reused:
            self.status.setText(f"Tablero reubicado ({g.size}px) usando las piezas ya aprendidas: puedes "
                                "seguir la partida con ⏯ Unirme a partida en curso.")
            self._save_settings()
            self._refresh()
            return
        self.status.setText(f"Calibrado: tablero de {g.size}px, {'negras' if g.flipped else 'blancas'} abajo. "
                            "Revisa que la cuadrícula roja calce con las casillas.")
        dropped = getattr(calib.classifier, "dropped", 0)
        if dropped:
            self.status.setText(self.status.text() + f"\nOjo: {dropped} casillas no estaban como en la posición "
                                "inicial (¿ya se había movido una pieza?). Las ignoré; si lee mal, calibra antes "
                                "de la primera jugada.")
        self._save_settings()
        self._refresh()

    def join_game(self):
        import chess
        box = QMessageBox(self)
        box.setWindowTitle("Unirme a partida en curso")
        box.setText("¿A quién le toca mover ahora en el tablero?")
        b_auto = box.addButton("Detectar solo", QMessageBox.AcceptRole)
        b_white = box.addButton("Blancas", QMessageBox.AcceptRole)
        b_black = box.addButton("Negras", QMessageBox.AcceptRole)
        box.addButton("Cancelar", QMessageBox.RejectRole)
        box.exec()
        pick = box.clickedButton()
        if pick not in (b_auto, b_white, b_black):
            return
        turn = None if pick is b_auto else (chess.WHITE if pick is b_white else chess.BLACK)
        if self.worker is None:
            self.toggle_run()
        if self.worker is not None:
            self.worker.request_join(turn)

    def toggle_run(self):
        if self.worker:
            self.stop()
            return
        self._save_settings()
        calib = Calibration.load()
        self.overlay = OverlayWindow(calib.geometry, exclude_from_capture=not self.chk_record.isChecked())
        self.worker = Worker(calib, self.engine_box.currentData(), self.movetime.value(), 50)
        self.worker.result.connect(self.overlay.set_result)
        self.worker.geometry_changed.connect(self.overlay.set_geo)
        self.worker.geometry_changed.connect(self._on_geometry)
        self.worker.result.connect(self._on_result)
        self.worker.status.connect(self.overlay.set_status)
        self.worker.status.connect(self.status.setText)
        self.worker.report_ready.connect(self._on_report)
        self.overlay.on_hint = self.worker.add_hint
        self.worker.report_failed.connect(lambda msg: QMessageBox.information(self, "Análisis post-partida", msg))
        self._apply_toggles()
        self._move_off_board(calib.geometry)
        if set("PNBRQKpnbrqk") - set(calib.classifier.template_labels):
            self.status.setText("⚠ La calibración se hizo a mitad de partida y le faltan piezas (puede leer un caballo "
                                "como torre). Vuelve a calibrar una vez con la posición inicial.")
        self.overlay.show()
        self.worker.start()
        log.info("Overlay iniciado: motor=%s movetime=%s geo=%s", self.engine_box.currentData(),
                 self.movetime.value(), calib.geometry)
        self._refresh()

    def stop(self):
        if self.worker:
            self.worker.stop()
            self.worker.wait(5000)
            self.worker = None
        if self.overlay:
            self.overlay.close()
            self.overlay = None
        self.status.setText("Detenido. La partida quedó guardada en el historial (sección 4).")
        self.load_history()
        self._refresh()

    def request_report(self):
        if self.worker:
            self.worker.request_report()

    # --- historial -------------------------------------------------------------------
    def load_history(self):
        self.games_list.clear()
        for g in history.list_games():
            item = QListWidgetItem(g.label)
            item.setData(Qt.UserRole, g)
            self.games_list.addItem(item)
        if self.games_list.count():
            self.games_list.setCurrentRow(0)
        else:
            self.games_list.addItem("Todavía no hay partidas guardadas.")

    def _selected_game(self) -> history.SavedGame | None:
        item = self.games_list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def open_selected(self):
        g = self._selected_game()
        if g is None:
            return
        if g.has_report and 'id="lista-jugadas"' in g.report_path.read_text(encoding="utf-8", errors="ignore"):
            self._on_report(str(g.report_path))
            return  # (los análisis de versiones anteriores se regeneran con el formato nuevo)
        if self.report_thread and self.report_thread.isRunning():
            self.status.setText("Ya se está generando un análisis, espera un momento…")
            return
        self.status.setText(f"Generando análisis de {g.game_id}…")
        self.report_thread = ReportThread(g, "auto", self.movetime.value())  # el profesor usa Stockfish
        self.report_thread.progress.connect(self.status.setText)
        self.report_thread.done.connect(self._on_report)
        self.report_thread.failed.connect(lambda m: QMessageBox.information(self, "Análisis", m))
        self.report_thread.finished.connect(self.load_history)
        self.report_thread.start()

    def _add_and_analyse(self, games) -> None:
        from .importer import save_imported
        saved = [save_imported(g) for g in games]
        self.load_history()
        for i in range(self.games_list.count()):
            it = self.games_list.item(i)
            g = it.data(Qt.UserRole)
            if g is not None and g.game_id == saved[-1].game_id:
                self.games_list.setCurrentRow(i)
        n = len(saved)
        self.status.setText(f"{n} partida{'s' if n > 1 else ''} importada{'s' if n > 1 else ''} al historial.")
        if saved[-1].moves:
            self.open_selected()  # genera el análisis del profesor de la última

    def import_game(self):
        from PySide6.QtWidgets import QInputDialog
        from .importer import ImportErrorMsg, parse_games
        text, ok = QInputDialog.getMultiLineText(
            self, "Importar partida",
            "Pega un PGN (una o varias partidas), un FEN, o un enlace o código de partida de Lichess.\n"
            "Desde Chess.com: en la partida usa Compartir → PGN y pega el texto.", "")
        if not ok or not text.strip():
            return
        try:
            games = parse_games(text)
        except ImportErrorMsg as exc:
            QMessageBox.warning(self, "Importar partida", str(exc))
            return
        self._add_and_analyse(games)

    def share_diagnostic(self):
        from .diagnostics import make_zip
        z = make_zip()
        if z is None:
            QMessageBox.information(self, "Diagnóstico", "Aún no hay diagnósticos. Se guardan solos cuando se pierde el tablero.")
            return
        QMessageBox.information(self, "Diagnóstico", f"Listo: {z}\nEnvíalo para revisar qué pasó.")
        _open_path(z.parent)

    def import_famous(self):
        from PySide6.QtWidgets import QInputDialog
        from .famous import FAMOUS
        names = [f"{f.title} — {f.white} vs {f.black} ({f.date[:4]})" for f in FAMOUS]
        pick, ok = QInputDialog.getItem(self, "Partidas célebres", "Elige una partida para analizarla:",
                                        names, 0, False)
        if ok and pick:
            self._add_and_analyse([FAMOUS[names.index(pick)].game()])

    def open_selected_folder(self):
        g = self._selected_game()
        if g is not None:
            _open_path(g.folder)

    def _apply_toggles(self):
        if self.overlay:
            self.overlay.show_arrow = self.chk_arrow.isChecked()
            self.overlay.show_badge = self.chk_badge.isChecked()
            self.overlay.show_opp_arrow = self.chk_opp.isChecked()
            self.overlay.set_assist(self.mode_box.currentData() == "assist", self.hint_box.currentData() == "frame")
            self.overlay.update()
        if self.worker:
            self.worker.opp_arrow = self.chk_opp.isChecked()
            self.worker.seek_brilliant = self.chk_brill.isChecked()
            if getattr(self.worker, "pipe", None) is not None:
                self.worker.pipe.seek_brilliant = self.chk_brill.isChecked()

    def _on_result(self, res):
        if res.review is not None and res.review.ply <= 2:
            self.load_history()  # apareció una partida nueva en el historial
        t = res.timings_ms
        self.status.setText(f"{res.status or 'Analizando'} · visión {t.get('vision', 0):.0f} ms · "
                            f"motor {t.get('engine', 0):.0f} ms")

    def _on_report(self, path: str):
        self.status.setText(f"Análisis listo: {path}")
        self.load_history()
        _open_path(path)  # abre con el navegador predeterminado

    def closeEvent(self, e):
        self.stop()
        super().closeEvent(e)


def run_launcher() -> int:
    from PySide6.QtCore import QLockFile
    from .log import setup_logging
    setup_logging()
    capture.prefer_xwayland()
    app = QApplication.instance() or QApplication(sys.argv)
    app.setFont(QFont("Segoe UI", 10))
    icon = APP_DIR / "assets" / "chesslens.ico"
    if icon.exists():
        from PySide6.QtGui import QIcon
        app.setWindowIcon(QIcon(str(icon)))
    if sys.platform == "win32":  # ícono propio en la barra de tareas (no el de Python)
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ChessLens.Overlay")
    CALIB_DIR.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(CALIB_DIR / "app.lock"))
    if not lock.tryLock(200):
        QMessageBox.information(None, "ChessLens",
                                "La app ya está abierta. Búscala en la barra de tareas.")
        return 0
    app._lock = lock  # una sola ventana de la app a la vez
    log.info("App abierta")
    w = Launcher()
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(run_launcher())

