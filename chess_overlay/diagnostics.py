"""Diagnóstico: cuando se pierde el tablero guarda una captura de la pantalla y el registro reciente
en <datos>/diagnostico, para poder ver qué pasó. Como mucho una cada 10 s y las últimas 12."""
from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path

from .paths import DATA_DIR

log = logging.getLogger("chesslens")
DIAG_DIR = DATA_DIR / "diagnostico"
_last = 0.0


def save_diagnostic(reason: str, monitors: list[dict] | None = None, geometry=None) -> Path | None:
    global _last
    now = time.time()
    if now - _last < 10:
        log.info("diagnóstico: %s", reason)
        return None
    _last = now
    try:
        import cv2
        import mss
        import numpy as np
        DIAG_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        with mss.mss() as s:
            mons = monitors or s.monitors[1:]
            for i, m in enumerate(mons):
                img = np.array(s.grab(m))[:, :, :3]
                if geometry is not None:
                    x, y = geometry.x - m["left"], geometry.y - m["top"]
                    cv2.rectangle(img, (x, y), (x + geometry.size, y + geometry.size), (0, 0, 255), 3)
                if img.shape[1] > 1600:
                    img = cv2.resize(img, None, fx=0.5, fy=0.5)
                cv2.imwrite(str(DIAG_DIR / f"{stamp}-pantalla{i + 1}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        (DIAG_DIR / f"{stamp}.txt").write_text(f"{reason}\ntablero (rojo): {geometry}\n", encoding="utf-8")
        logf = DATA_DIR / "calibration" / "overlay.log"
        if logf.exists():
            lines = logf.read_text(encoding="utf-8", errors="replace").splitlines()[-300:]
            (DIAG_DIR / "registro.txt").write_text("\n".join(lines), encoding="utf-8")
        shots = sorted(DIAG_DIR.glob("*.txt"))
        for old in [p for p in shots if p.name != "registro.txt"][:-12]:
            for f in DIAG_DIR.glob(old.stem + "*"):
                f.unlink(missing_ok=True)
        log.info("diagnóstico guardado: %s", reason)
        return DIAG_DIR
    except Exception:
        log.exception("No se pudo guardar el diagnóstico")
        return None


def make_zip() -> Path | None:
    """Empaqueta el diagnóstico en un .zip en el Escritorio, listo para enviar."""
    if not DIAG_DIR.exists() or not any(DIAG_DIR.iterdir()):
        return None
    logf = DATA_DIR / "calibration" / "overlay.log"
    if logf.exists():
        lines = logf.read_text(encoding="utf-8", errors="replace").splitlines()[-300:]
        (DIAG_DIR / "registro.txt").write_text("\n".join(lines), encoding="utf-8")
    desk = Path.home() / "Desktop"
    if not desk.exists():
        desk = DATA_DIR
    out = shutil.make_archive(str(desk / "chesslens-diagnostico"), "zip", DIAG_DIR)
    return Path(out)
