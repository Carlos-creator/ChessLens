"""Calibración: encontrar el tablero en pantalla y aprender el tema de piezas/casillas.

Pon la partida en la POSICIÓN INICIAL y ejecuta `python -m chess_overlay calibrate`.
"""
from __future__ import annotations
from .paths import DATA_DIR

import json
from dataclasses import dataclass
from pathlib import Path

import chess
import cv2
import numpy as np

from .capture import ScreenCapture
from .geometry import BoardGeometry
from .vision import TemplateClassifier, locate_board

CALIB_DIR = DATA_DIR / "calibration"


@dataclass
class Calibration:
    geometry: BoardGeometry       # coordenadas absolutas de pantalla (píxeles físicos)
    classifier: TemplateClassifier
    reused: bool = False          # True si solo se reubicó el tablero con las piezas ya aprendidas

    def save(self, folder: Path | None = None) -> None:
        folder = folder or CALIB_DIR
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "calib.json").write_text(json.dumps(self.geometry.to_dict(), indent=2))
        self.classifier.save(folder / "templates.npz")

    @classmethod
    def load(cls, folder: Path | None = None) -> "Calibration":
        folder = folder or CALIB_DIR
        geo = BoardGeometry.from_dict(json.loads((folder / "calib.json").read_text()))
        return cls(geo, TemplateClassifier.load(folder / "templates.npz"))


def calibrate_from_image(screen: np.ndarray, offset: tuple[int, int] = (0, 0),
                         region: tuple[int, int, int] | None = None) -> tuple[Calibration, np.ndarray]:
    """`screen` es una captura con la posición inicial. Devuelve la calibración y una imagen
    de depuración con la cuadrícula dibujada."""
    if region is None:
        found = locate_board(screen)
        if found is None:
            raise RuntimeError("No encontré el tablero. Usa --region x,y,tamaño.")
        x, y, size = found
    else:
        x, y, size = region[0] - offset[0], region[1] - offset[1], region[2]
    crop = screen[y:y + size, x:x + size]
    flipped = TemplateClassifier.detect_flipped(crop)
    clf = TemplateClassifier.calibrate(crop, flipped)
    geo = BoardGeometry(x + offset[0], y + offset[1], size, flipped)

    debug = crop.copy()
    for k in range(9):
        p = round(k * size / 8)
        cv2.line(debug, (p, 0), (p, size), (0, 0, 255), 1)
        cv2.line(debug, (0, p), (size, p), (0, 0, 255), 1)
    return Calibration(geo, clf), debug


def calibrate_area(x: int, y: int, w: int, h: int) -> tuple[Calibration, Path]:
    """Calibra buscando el tablero SOLO dentro del área elegida por el usuario.

    Si la detección automática no lo encuentra, toma el área como el tablero (cuadrada).
    """
    with ScreenCapture() as cap:
        area = cap.grab_region(x, y, w, h)
    found = locate_board(area, min_size=min(120, int(min(w, h) * 0.5)))
    region = (x + found[0], y + found[1], found[2]) if found else (x, y, min(w, h))
    calib = _relocate(area, (x, y), region)
    if calib is not None:  # partida a medias: reubicar sin volver a aprender las piezas
        crop = area[region[1] - y:region[1] - y + region[2], region[0] - x:region[0] - x + region[2]]
        debug = crop.copy()
    else:
        calib, debug = calibrate_from_image(area, (x, y), region)
    calib.save()
    debug_path = CALIB_DIR / "debug_grid.png"
    cv2.imwrite(str(debug_path), debug)
    return calib, debug_path


def auto_detect(monitors: list[dict]) -> tuple[Calibration, Path, int] | None:
    """Busca el tablero en las pantallas, sin que el usuario marque nada.

    Prueba cada monitor (en el orden dado). Acepta el hallazgo solo si, ya calibrado, se lee un
    tablero con un rey por bando (posición inicial o, si ya había calibración, una partida a
    medias). Devuelve (calibración, imagen de depuración, índice del monitor) o None.
    """
    import chess
    with ScreenCapture() as cap:
        for i, mon in enumerate(monitors):
            x, y, w, h = mon["left"], mon["top"], mon["width"], mon["height"]
            area = cap.grab_region(x, y, w, h)
            found = locate_board(area)
            if found is None:
                continue
            region = (x + found[0], y + found[1], found[2])
            calib = _relocate(area, (x, y), region)
            if calib is None:
                calib, debug = calibrate_from_image(area, (x, y), region)
                crop = area[found[1]:found[1] + found[2], found[0]:found[0] + found[2]]
                if calib.classifier.classify(crop, calib.geometry.flipped).placement_fen() != chess.STARTING_BOARD_FEN:
                    continue  # no era un tablero en la posición inicial
            else:
                crop = area[found[1]:found[1] + found[2], found[0]:found[0] + found[2]]
                debug = crop.copy()
            calib.save()
            debug_path = CALIB_DIR / "debug_grid.png"
            cv2.imwrite(str(debug_path), debug)
            return calib, debug_path, i
    return None


def relocate_live(monitors: list[dict], classifier: TemplateClassifier, flipped: bool,
                  cap=None, accept=None) -> BoardGeometry | None:
    """En plena partida: vuelve a encontrar el tablero (si la ventana se movió o cambió de
    tamaño) usando las piezas ya aprendidas. No recalibra nada. None si no lo encuentra."""
    own = cap is None
    cap = cap or ScreenCapture()
    try:
        for mon in monitors:
            x, y, w, h = mon["left"], mon["top"], mon["width"], mon["height"]
            area = cap.grab_region(x, y, w, h)
            found = None
            if classifier.bg_light is not None and classifier.bg_dark is not None:
                from .vision.locator import locate_by_colors
                found = locate_by_colors(area, classifier.bg_light, classifier.bg_dark)
            found = found or locate_board(area)
            if found is None:
                continue
            fx, fy, size = found
            crop = area[fy:fy + size, fx:fx + size]
            for fl in (flipped, not flipped):
                fen = classifier.classify(crop, fl).placement_fen()
                if fen.count("K") == 1 and fen.count("k") == 1 and not _back_rank_pawns(fen):
                    # accept: ¿calza con la partida en curso? (evita saltar a otro tablero o a un falso positivo)
                    if accept is None or accept(fen):
                        return BoardGeometry(x + fx, y + fy, size, fl)
        return None
    finally:
        if own:
            cap.close()


def _relocate(area: np.ndarray, offset: tuple[int, int], region: tuple[int, int, int]) -> Calibration | None:
    """Si ya hay una calibración y el tablero NO está en la posición inicial (p. ej. la ventana
    se movió a mitad de partida), reutiliza las plantillas aprendidas y solo cambia la ubicación.
    Calibrar de cero en ese caso aprendería mal las piezas."""
    import chess
    try:
        old = Calibration.load()
    except Exception:
        return None
    x, y, size = region[0] - offset[0], region[1] - offset[1], region[2]
    crop = area[y:y + size, x:x + size]
    if crop.shape[0] < 64 or crop.shape[1] < 64:
        return None
    best = None
    for flipped in (old.geometry.flipped, not old.geometry.flipped):
        fen = old.classifier.classify(crop, flipped).placement_fen()
        if fen == chess.STARTING_BOARD_FEN:
            return None  # partida nueva (con cualquier color): calibrar de cero detecta la orientación
        if fen.count("K") == 1 and fen.count("k") == 1:
            bad = _back_rank_pawns(fen)
            if best is None or bad < best[0]:
                best = (bad, flipped)
    if best is None:
        return None
    return Calibration(BoardGeometry(region[0], region[1], size, best[1]), old.classifier, reused=True)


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


def calibrate_screen(monitor: int = 1, region: tuple[int, int, int] | None = None) -> tuple[Calibration, Path]:
    with ScreenCapture(monitor) as cap:
        screen, offset = cap.grab_monitor()
    calib, debug = calibrate_from_image(screen, offset, region)
    calib.save()
    debug_path = CALIB_DIR / "debug_grid.png"
    cv2.imwrite(str(debug_path), debug)
    return calib, debug_path
