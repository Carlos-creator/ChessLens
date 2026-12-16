"""Fase 1 (destilación): genera posiciones etiquetadas por Stockfish.

Cada worker juega partidas variadas (aperturas aleatorias + muestreo entre las mejores
jugadas) y, en cada posición, guarda:
  - planos del tablero (uint8),
  - política objetivo: softmax sobre las 4 mejores jugadas de Stockfish (multipv 4),
  - valor objetivo: puntos esperados (WDL) de Stockfish, en -1..1 desde el que mueve.

    python -m chess_overlay.rl.datagen --positions 600000 --workers 14
"""
from __future__ import annotations

import argparse
import multiprocessing as mp
import random
import time
from pathlib import Path

import chess
import chess.engine
import numpy as np

from ..engines.uci import find_stockfish
from .encoding import encode, move_index

DATA_DIR = Path(__file__).resolve().parents[2] / "rl_data"
K = 4  # jugadas por posición en la política objetivo


def _targets(board: chess.Board, infos: list[dict], temp_cp: float = 60.0):
    turn = board.turn
    idx, cps = [], []
    for info in infos:
        if not info.get("pv"):
            continue
        mv = info["pv"][0]
        if mv.promotion not in (None, chess.QUEEN):
            continue
        idx.append(move_index(mv, turn))
        cps.append(info["score"].pov(turn).score(mate_score=3000))
    if not idx:
        return None
    cps = np.array(cps, np.float32)
    w = np.exp((cps - cps.max()) / temp_cp)
    w /= w.sum()
    pi_idx = np.full(K, -1, np.int16)
    pi_p = np.zeros(K, np.float32)
    pi_idx[:len(idx)] = idx[:K]
    pi_p[:len(idx)] = w[:K]
    v = infos[0]["score"].pov(turn).wdl(model="lichess").expectation() * 2 - 1
    return pi_idx, pi_p, np.float32(v)


def worker(args):
    wid, n_positions, nodes, out_dir, seed = args
    rnd = random.Random(seed)
    eng = chess.engine.SimpleEngine.popen_uci(find_stockfish())
    eng.configure({"Threads": 1, "Hash": 32})
    X, PI_I, PI_P, V = [], [], [], []
    shard = 0
    t0 = time.time()

    def flush():
        nonlocal shard, X, PI_I, PI_P, V
        if not X:
            return
        np.savez_compressed(out_dir / f"w{wid:02d}_{shard:03d}.npz", x=np.stack(X), pi_i=np.stack(PI_I),
                            pi_p=np.stack(PI_P), v=np.array(V, np.float32))
        shard += 1
        X, PI_I, PI_P, V = [], [], [], []

    done = 0
    while done < n_positions:
        board = chess.Board()
        for _ in range(rnd.randint(0, 8)):  # apertura aleatoria para variedad
            moves = list(board.legal_moves)
            if not moves:
                break
            board.push(rnd.choice(moves))
        while not board.is_game_over(claim_draw=True) and board.ply() < 220 and done < n_positions:
            infos = eng.analyse(board, chess.engine.Limit(nodes=nodes), multipv=K)
            t = _targets(board, infos)
            if t is not None:
                x = encode(board)
                x[17] *= 100  # halfmove como entero para guardar en uint8
                X.append(x.astype(np.uint8))
                PI_I.append(t[0])
                PI_P.append(t[1])
                V.append(t[2])
                done += 1
                if len(X) >= 20000:
                    flush()
            # Siguiente jugada: muestreo entre las mejores al principio, a veces una "humana".
            good = [i["pv"][0] for i in infos if i.get("pv")]
            if not good:
                break
            if rnd.random() < 0.04:
                mv = rnd.choice(list(board.legal_moves))
            elif board.ply() < 30:
                mv = rnd.choice(good[:3])
            else:
                mv = good[0] if rnd.random() < 0.8 else rnd.choice(good)
            board.push(mv)
        if wid == 0 and done // 1000 != getattr(worker, "_last", -1):
            worker._last = done // 1000
            rate = done / max(1e-6, time.time() - t0)
            print(f"[w0] {done}/{n_positions} posiciones · {rate:.0f}/s", flush=True)
    flush()
    eng.quit()
    return done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--positions", type=int, default=600_000)
    ap.add_argument("--workers", type=int, default=max(1, mp.cpu_count() - 4))
    ap.add_argument("--nodes", type=int, default=20_000)
    ap.add_argument("--out", default=str(DATA_DIR / "distill"))
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    per = a.positions // a.workers
    t = time.time()
    with mp.Pool(a.workers) as pool:
        total = sum(pool.map(worker, [(w, per, a.nodes, out, a.seed * 1000 + w) for w in range(a.workers)]))
    print(f"Listo: {total} posiciones en {time.time() - t:.0f} s -> {out}")


if __name__ == "__main__":
    main()
