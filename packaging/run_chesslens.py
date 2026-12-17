"""Punto de entrada del ejecutable de Windows (lo usa el instalador)."""
import multiprocessing
import sys


def selftest() -> int:
    """ChessLens.exe --selftest: comprueba que el motor y el modelo vienen incluidos."""
    import chess
    from chess_overlay.engines import make_engine
    from chess_overlay.paths import DATA_DIR
    from chess_overlay.rl.agent import default_model
    lines = []
    for spec in ("auto", "rl"):
        try:
            e = make_engine(spec)
            a = e.analyse(chess.Board(), 300, 1)
            lines.append(f"{spec}: {e.name} -> {a.lines[0].move}")
            e.close()
        except Exception as exc:
            lines.append(f"{spec}: ERROR {exc!r}")
    lines.append(f"modelo: {default_model()}")
    (DATA_DIR / "selftest.txt").write_text("\n".join(lines), encoding="utf-8")
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    from chess_overlay.launcher import run_launcher
    sys.exit(run_launcher())
