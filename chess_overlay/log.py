"""Registro en archivo (la app corre con pythonw, sin consola): calibration/overlay.log"""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from .calibration import CALIB_DIR


def setup_logging() -> None:
    CALIB_DIR.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(CALIB_DIR / "overlay.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(threadName)s %(message)s"))
    root = logging.getLogger("chess_overlay")
    root.setLevel(logging.INFO)
    root.addHandler(handler)

    def hook(exc_type, exc, tb):
        root.error("Excepción no capturada", exc_info=(exc_type, exc, tb))
    sys.excepthook = hook
