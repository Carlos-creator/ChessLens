"""CLI.

    python -m chess_overlay                                    # ventana con botones
    python -m chess_overlay calibrate [--region x,y,tamaño]   # con la posición inicial en pantalla
    python -m chess_overlay fen                                # imprime el FEN visto (depuración)
    python -m chess_overlay run [--engine auto|stockfish|minimax|uci:"cmd"] [--movetime 300]
    python -m chess_overlay review partida.pgn [--movetime 800]   # análisis profesor de un PGN
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="chess_overlay")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("gui", help="ventana con botones (por defecto)")

    c = sub.add_parser("calibrate", help="detecta el tablero y aprende el tema (posición inicial)")
    c.add_argument("--region", help="x,y,tamaño en píxeles de pantalla si la detección automática falla")
    c.add_argument("--delay", type=float, default=3.0, help="segundos para cambiar a la ventana del tablero")
    c.add_argument("--monitor", type=int, default=1)

    sub.add_parser("fen", help="captura una vez e imprime el FEN reconocido")

    r = sub.add_parser("run", help="overlay en vivo")
    r.add_argument("--engine", default="auto")
    r.add_argument("--movetime", type=int, default=300, help="ms de pensamiento por posición")
    r.add_argument("--interval", type=int, default=150, help="ms entre capturas")
    r.add_argument("--show-in-capture", action="store_true",
                   help="no excluir el overlay de la captura (para grabar con OBS/Zoom)")

    v = sub.add_parser("review", help="análisis post-partida de un PGN")
    v.add_argument("pgn")
    v.add_argument("--engine", default="auto")
    v.add_argument("--movetime", type=int, default=800)

    args = ap.parse_args(argv)

    if args.cmd in (None, "gui"):
        from .launcher import run_launcher
        return run_launcher()

    if args.cmd == "calibrate":
        from .calibration import calibrate_screen
        region = tuple(int(t) for t in args.region.split(",")) if args.region else None
        print(f"Pon el tablero en la POSICIÓN INICIAL. Capturando en {args.delay:.0f} s…")
        time.sleep(args.delay)
        calib, dbg = calibrate_screen(args.monitor, region)
        g = calib.geometry
        print(f"Tablero en x={g.x} y={g.y} tamaño={g.size}px · "
              f"{'negras' if g.flipped else 'blancas'} abajo")
        print(f"Revisa la cuadrícula en {dbg}")
        return 0

    if args.cmd == "fen":
        from .calibration import Calibration
        from .capture import ScreenCapture
        calib = Calibration.load()
        g = calib.geometry
        with ScreenCapture() as cap:
            t = time.perf_counter()
            img = cap.grab_region(g.x, g.y, g.size, g.size)
            res = calib.classifier.classify(img, g.flipped)
            ms = (time.perf_counter() - t) * 1000
        print(res.placement_fen(), f"(confianza mín. {res.min_confidence:.2f}, {ms:.0f} ms)")
        return 0

    if args.cmd == "run":
        from .overlay import run_app
        return run_app(args.engine, args.movetime, args.interval, not args.show_in_capture)

    if args.cmd == "review":
        import chess.pgn
        from .engines import make_engine
        from .review.game_review import review_game
        from .review.report import save_report
        with open(args.pgn, encoding="utf-8") as fh:
            game = chess.pgn.read_game(fh)
        moves = list(game.mainline_moves())
        with make_engine(args.engine) as engine:
            print(f"Analizando {len(moves)} jugadas con {engine.name}…")
            rv = review_game(engine, moves, game.board(), args.movetime,
                             progress=lambda i, n: print(f"\r{i}/{n}", end="", flush=True))
        rv.headers = dict(game.headers)
        out_html, out_pgn = save_report(rv, Path(__file__).resolve().parents[1] / "reports", Path(args.pgn).stem)
        print(f"\nReporte: {out_html}\nPGN anotado: {out_pgn}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
