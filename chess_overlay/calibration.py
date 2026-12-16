"""Calibración: encontrar el tablero en pantalla y aprender el tema de piezas/casillas.

Pon la partida en la POSICIÓN INICIAL y ejecuta `python -m chess_overlay calibrate`.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .capture import ScreenCapture
from .geometry import BoardGeometry
from .vision import TemplateClassifier, locate_board

CALIB_DIR = Path(__file__).resolve().parents[1] / "calibration"


@dataclass
class Calibration:
    geometry: BoardGeometry       # coordenadas absolutas de pantalla (píxeles físicos)
    classifier: TemplateClassifier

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
    calib, debug = calibrate_from_image(area, (x, y), region)
    calib.save()
    debug_path = CALIB_DIR / "debug_grid.png"
    cv2.imwrite(str(debug_path), debug)
    return calib, debug_path


def calibrate_screen(monitor: int = 1, region: tuple[int, int, int] | None = None) -> tuple[Calibration, Path]:
    with ScreenCapture(monitor) as cap:
        screen, offset = cap.grab_monitor()
    calib, debug = calibrate_from_image(screen, offset, region)
    calib.save()
    debug_path = CALIB_DIR / "debug_grid.png"
    cv2.imwrite(str(debug_path), debug)
    return calib, debug_path
