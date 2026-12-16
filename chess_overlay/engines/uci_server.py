"""Expone cualquier `Engine` propio como un motor UCI por stdin/stdout.

    python -m chess_overlay.engines.uci_server --engine minimax

Así el agente RL propio se puede cargar en cualquier GUI (Arena, CuteChess, Lichess
bots) y en este mismo overlay con `--engine uci:"python -m ..."`, igual que Stockfish.
"""
from __future__ import annotations

import argparse
import sys

import chess

from . import make_engine


def _send(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def serve(engine_spec: str) -> None:
    engine = make_engine(engine_spec)
    board = chess.Board()
    for raw in sys.stdin:
        parts = raw.strip().split()
        if not parts:
            continue
        cmd = parts[0]
        if cmd == "uci":
            _send(f"id name {engine.name}")
            _send("id author chess_overlay")
            _send("option name MultiPV type spin default 1 min 1 max 10")
            _send("uciok")
        elif cmd == "isready":
            _send("readyok")
        elif cmd == "ucinewgame":
            board = chess.Board()
        elif cmd == "position":
            board = _parse_position(parts[1:])
        elif cmd == "go":
            movetime = _parse_movetime(parts[1:], board.turn)
            analysis = engine.analyse(board, movetime, 1)
            best = analysis.best
            score = best.score.pov(board.turn)
            score_txt = f"mate {score.mate()}" if score.is_mate() else f"cp {score.score()}"
            pv = " ".join(m.uci() for m in best.pv)
            _send(f"info depth {analysis.depth or 1} score {score_txt} multipv 1 pv {pv}")
            _send(f"bestmove {best.move.uci()}")
        elif cmd == "quit":
            break
        # setoption, stop, etc. se ignoran: la búsqueda es síncrona.
    engine.close()


def _parse_position(args: list[str]) -> chess.Board:
    if not args:
        return chess.Board()
    if args[0] == "startpos":
        board, rest = chess.Board(), args[1:]
    elif args[0] == "fen":
        fen_parts = []
        rest = args[1:]
        while rest and rest[0] != "moves":
            fen_parts.append(rest.pop(0))
        board = chess.Board(" ".join(fen_parts))
    else:
        return chess.Board()
    if rest and rest[0] == "moves":
        for uci in rest[1:]:
            board.push_uci(uci)
    return board


def _parse_movetime(args: list[str], turn: chess.Color) -> int:
    opts = dict(zip(args[::2], args[1::2]))
    if "movetime" in opts:
        return int(opts["movetime"])
    clock = opts.get("wtime" if turn == chess.WHITE else "btime")
    if clock:
        return max(50, int(clock) // 40)
    return 500


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="minimax")
    serve(ap.parse_args().engine)


if __name__ == "__main__":
    main()
