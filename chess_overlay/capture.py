"""Captura de pantalla rápida con mss (BGR, numpy).

mss guarda handles por hilo, así que cada hilo debe crear su propio ScreenCapture.
"""
from __future__ import annotations

import numpy as np

import mss


class ScreenCapture:
    def __init__(self, monitor_index: int = 1):
        self._sct = mss.mss()
        self.monitor_index = monitor_index

    @property
    def monitor(self) -> dict:
        return self._sct.monitors[self.monitor_index]

    def grab_monitor(self) -> tuple[np.ndarray, tuple[int, int]]:
        """Captura el monitor completo. Devuelve (imagen BGR, offset (left, top))."""
        mon = self.monitor
        return self._to_bgr(self._sct.grab(mon)), (mon["left"], mon["top"])

    def grab_region(self, x: int, y: int, w: int, h: int) -> np.ndarray:
        """Captura una región en coordenadas absolutas de pantalla (píxeles físicos)."""
        return self._to_bgr(self._sct.grab({"left": x, "top": y, "width": w, "height": h}))

    @staticmethod
    def _to_bgr(shot) -> np.ndarray:
        # mss entrega BGRA; descartamos alfa sin copiar dos veces.
        return np.ascontiguousarray(np.asarray(shot)[:, :, :3])

    def close(self) -> None:
        self._sct.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
