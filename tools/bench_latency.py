"""Mide la latencia del overlay de PC de punta a punta, sin pantalla real.

Simula una partida en la que tú juegas y el rival (un bot) responde casi al instante. Una
"pantalla" falsa va cambiando según el reloj y el Worker real del overlay la captura.

Mide, para cada jugada del rival:
  - detección: desde que aparece en pantalla hasta que la app la reconoce,
  - flecha: desde que aparece hasta que la app muestra la sugerencia para tu turno.

Uso:  python -m tools.bench_latency --engine stockfish --movetime 1000
"""
from __future__ import annotations

import argparse
import statistics
import threading
import time

import chess
from PySide6.QtCore import QCoreApplication, Qt

from chess_overlay import overlay as ov
from chess_overlay.calibration import calibrate_from_image
from tests.synth import render_board, render_screen

SQ = 60
OFF = (200, 120)
GAME = "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d4 exd4 cxd4 Bb4 Nc3 Nxe4 O-O Bxc3".split()


class FakeScreen:
    """Pantalla cuyo tablero cambia en los instantes programados."""

    def __init__(self):
        self.lock = threading.Lock()
        self.img = None
        self.board = chess.Board()
        self.set(self.board, None)

    def set(self, board, last):
        hl = (last.from_square, last.to_square) if last else None
        img = render_screen(render_board(board, SQ, highlight=hl), offset=OFF)
        with self.lock:
            self.img, self.board = img, board.copy()

    def grab_region(self, x, y, w, h):
        with self.lock:
            return self.img[y:y + h, x:x + w].copy()

    def close(self):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="stockfish")
    ap.add_argument("--movetime", type=int, default=1000)
    ap.add_argument("--reply", type=float, default=0.3, help="segundos que tarda el bot en responder")
    ap.add_argument("--interval", type=int, default=50, help="ms entre capturas")
    ap.add_argument("--think", type=float, default=2.5, help="segundos que tardas tú en jugar")
    args = ap.parse_args()

    app = QCoreApplication.instance() or QCoreApplication([])
    screen = FakeScreen()
    calib, _ = calibrate_from_image(screen.img)
    ov.ScreenCapture = lambda: screen  # el Worker captura de la pantalla falsa
    import tempfile, pathlib
    from chess_overlay import history
    history.GAMES_DIR = pathlib.Path(tempfile.mkdtemp())

    events = []  # (t, fen, tiene_flecha)

    def on_result(res):
        an = getattr(res, "analysis", None)
        arrow = bool(an and an.lines) and getattr(res, "my_turn", True)
        events.append((time.perf_counter(), res.board.board_fen(), arrow))

    w = ov.Worker(calib, args.engine, args.movetime, args.interval)
    w.result.connect(on_result, Qt.DirectConnection)
    w.start()
    time.sleep(3.0)  # motor cargado y posición inicial vista

    board = chess.Board()
    shown = []  # (t, fen) de cada jugada del rival
    for i, san in enumerate(GAME):
        mv = board.parse_san(san)
        board.push(mv)
        screen.set(board, mv)
        if i % 2 == 1:  # jugada del rival
            shown.append((time.perf_counter(), board.board_fen()))
            time.sleep(args.think)
        else:
            time.sleep(args.reply)
    time.sleep(args.movetime / 1000 + 1.5)
    w.stop()
    w.wait(10000)
    app.processEvents()

    det, arr, lost = [], [], 0
    for t, fen in shown:
        seen = [e for e in events if e[1] == fen and e[0] >= t]
        if not seen:
            lost += 1
            continue
        det.append((seen[0][0] - t) * 1000)
        withar = [e for e in seen if e[2]]
        if withar:
            arr.append((withar[0][0] - t) * 1000)
    fmt = lambda xs: f"media {statistics.mean(xs):.0f} ms, peor {max(xs):.0f} ms" if xs else "—"
    print(f"Jugadas del rival: {len(shown)} · no vistas: {lost}")
    print(f"Detección de la jugada del rival: {fmt(det)}")
    print(f"Flecha para tu turno:             {fmt(arr)}")


if __name__ == "__main__":
    main()
