"""Las pruebas nunca escriben en las carpetas reales del usuario."""
import pytest


@pytest.fixture(autouse=True)
def _isolate_user_folders(tmp_path, monkeypatch):
    monkeypatch.setattr("chess_overlay.history.GAMES_DIR", tmp_path / "partidas")
    monkeypatch.setattr("chess_overlay.pipeline.REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr("chess_overlay.calibration.CALIB_DIR", tmp_path / "calibration")
