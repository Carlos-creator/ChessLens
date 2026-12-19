"""Captura de pantalla rápida (BGR, numpy).

- Windows y Linux con X11: mss. mss guarda handles por hilo, así que cada hilo debe crear su
  propio ScreenCapture.
- Linux con Wayland: portal ScreenCast + PipeWire (ver portal.py); mss ahí solo ve negro.
  CHESSLENS_CAPTURE=mss fuerza mss (por ejemplo dentro de una sesión X11 anidada).
"""
from __future__ import annotations

import os
import sys

import numpy as np

import mss


def using_portal() -> bool:
    if not sys.platform.startswith("linux") or os.environ.get("CHESSLENS_CAPTURE") == "mss":
        return False
    return bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"


def prefer_xwayland() -> None:
    """En Wayland, abre las ventanas Qt por XWayland: "siempre encima" y "click-through" del overlay
    solo funcionan ahí, y las coordenadas coinciden con las de la captura. Llamar antes de QApplication."""
    if using_portal():
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")


def monitors() -> list[dict]:
    """Monitores en coordenadas absolutas de pantalla (left, top, width, height)."""
    if using_portal():
        from .portal import PortalScreenCast
        return PortalScreenCast.get().monitors()
    with mss.mss() as s:
        return s.monitors[1:]


def grab(mon: dict) -> np.ndarray:
    """Captura única de un monitor (BGR)."""
    with ScreenCapture() as cap:
        return cap.grab_region(mon["left"], mon["top"], mon["width"], mon["height"])


class ScreenCapture:
    def __init__(self, monitor_index: int = 1):
        self.monitor_index = monitor_index
        if using_portal():
            from .portal import PortalScreenCast
            self._portal, self._sct = PortalScreenCast.get(), None
        else:
            self._portal, self._sct = None, mss.mss()

    @property
    def monitor(self) -> dict:
        if self._portal is not None:
            return self._portal.monitors()[self.monitor_index - 1]
        return self._sct.monitors[self.monitor_index]

    def grab_monitor(self) -> tuple[np.ndarray, tuple[int, int]]:
        """Captura el monitor completo. Devuelve (imagen BGR, offset (left, top))."""
        mon = self.monitor
        return self.grab_region(mon["left"], mon["top"], mon["width"], mon["height"]), (mon["left"], mon["top"])

    def grab_region(self, x: int, y: int, w: int, h: int) -> np.ndarray:
        """Captura una región en coordenadas absolutas de pantalla (píxeles físicos)."""
        if self._portal is not None:
            return self._portal.grab(x, y, w, h)
        return self._to_bgr(self._sct.grab({"left": x, "top": y, "width": w, "height": h}))

    @staticmethod
    def _to_bgr(shot) -> np.ndarray:
        # mss entrega BGRA; descartamos alfa sin copiar dos veces.
        return np.ascontiguousarray(np.asarray(shot)[:, :, :3])

    def close(self) -> None:
        if self._sct is not None:  # el portal es compartido: sigue vivo para el resto de la app
            self._sct.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
