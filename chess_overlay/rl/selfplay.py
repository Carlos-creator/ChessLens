"""Fase 2 (aprendizaje por refuerzo): el agente juega contra sí mismo con MCTS.

Por cada posición se guarda:
  - política objetivo = distribución de visitas del MCTS (mejor que la política cruda:
    es la "mejora de política" de AlphaZero),
  - valor objetivo = resultado final de la partida (z) desde el que mueve, mezclado con
    el valor de búsqueda de la raíz para reducir ruido.

Se juegan muchas partidas en paralelo y todas las hojas se evalúan en un solo lote en la GPU.

    python -m chess_overlay.rl.selfplay --ckpt models/ckpt/gen0.pt --games 512 --sims 128 --out rl_data/selfplay/it01
"""
from __future__ import annotations

import argparse
import random
import sys
import time
from pathlib import Path

import chess
import chess.engine
import numpy as np
import torch

from ..engines.uci import find_stockfish
from . import mcts
from .encoding import encode, masked_policy, move_index
from .model import load_checkpoint

MAX_K = 32


class TorchEvaluator:
    def __init__(self, model, device):
        self.model, self.device = model, device

    @torch.no_grad()
    def __call__(self, boards):
        x = torch.from_numpy(np.stack([encode(b) for b in boards])).to(self.device)
        with torch.autocast(self.device, dtype=torch.float16, enabled=self.device == "cuda"):
            logits, values = self.model(x)
        logits = logits.float().cpu().numpy()
        values = values.float().cpu().numpy()
        return [masked_policy(l, b) for l, b in zip(logits, boards)], values


def play_batch(evaluator, n_games: int, sims: int, rng: random.Random, adjudicator=None,
               temp_plies: int = 24, max_plies: int = 200):
    trees = [mcts.Tree(chess.Board()) for _ in range(n_games)]
    # Variedad: 0-4 jugadas aleatorias al inicio.
    for t in trees:
        for _ in range(rng.randint(0, 4)):
            t.board.push(rng.choice(list(t.board.legal_moves)))
    records = [[] for _ in range(n_games)]  # (planos, pi_idx, pi_p, turno, q_raíz)
    results: list[float | None] = [None] * n_games
    active = list(range(n_games))
    while active:
        live = [trees[i] for i in active]
        mcts.run(live, 0, evaluator)  # expande raíces
        for t in live:
            t.add_noise(rng=np.random)
        mcts.run(live, sims, evaluator)
        still = []
        for i in active:
            t = trees[i]
            N = t.root.N
            if N is None or N.sum() == 0:
                results[i] = 0.0
                continue
            # Objetivo de política: visitas normalizadas (las MAX_K más visitadas).
            order = np.argsort(-N)[:MAX_K]
            idx = np.full(MAX_K, -1, np.int16)
            p = np.zeros(MAX_K, np.float32)
            for j, k in enumerate(order):
                mv = t.root.moves[k]
                if N[k] > 0 and mv.promotion in (None, chess.QUEEN):
                    idx[j] = move_index(mv, t.board.turn)
                    p[j] = N[k]
            if p.sum() > 0:
                x = encode(t.board)
                x[17] *= 100
                q = float(t.root.W.sum() / max(1, N.sum()))
                records[i].append((x.astype(np.uint8), idx, p / p.sum(), t.board.turn, q))
            # Elegir jugada: proporcional a visitas al principio, luego la más visitada.
            if t.board.ply() < temp_plies:
                k = rng.choices(range(len(N)), weights=N.tolist())[0]
            else:
                k = int(np.argmax(N))
            t.advance(t.root.moves[k])
            b = t.board
            if b.is_game_over(claim_draw=True):
                res = b.result(claim_draw=True)
                results[i] = {"1-0": 1.0, "0-1": -1.0}.get(res, 0.0)
            elif b.ply() >= max_plies:
                results[i] = adjudicator(b) if adjudicator else 0.0
            else:
                still.append(i)
        active = still
    X, PI, PP, V = [], [], [], []
    for recs, z_white in zip(records, results):
        for x, idx, p, turn, q in recs:
            z = z_white if turn == chess.WHITE else -z_white
            X.append(x)
            PI.append(idx)
            PP.append(p)
            V.append(0.75 * z + 0.25 * q)
    return X, PI, PP, V, results


def _worker(args):
    """Un proceso de self-play: su propia copia de la red en la GPU y su propio Stockfish
    para adjudicar. Varios procesos en paralelo ocupan los núcleos de la CPU (el árbol
    está en Python) mientras la GPU evalúa los lotes de todos."""
    wid, ckpt, games, parallel, sims, out, seed, q = args
    torch.set_num_threads(1)
    if sys.platform == "win32":  # prioridad baja: la app y el resto del PC siguen fluidos
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    model, _ = load_checkpoint(ckpt, dev)
    ev = TorchEvaluator(model, dev)
    rng = random.Random(seed * 1000 + wid)
    np.random.seed(seed * 1000 + wid)
    sf = chess.engine.SimpleEngine.popen_uci(find_stockfish())
    sf.configure({"Threads": 1})

    def adjudicate(b: chess.Board) -> float:
        s = sf.analyse(b, chess.engine.Limit(nodes=50_000))["score"].white()
        e = s.wdl(model="lichess").expectation()
        return 1.0 if e > 0.8 else (-1.0 if e < 0.2 else 0.0)

    played, shard = 0, 0
    try:
        while played < games:
            n = min(parallel, games - played)
            X, PI, PP, V, res = play_batch(ev, n, sims, rng, adjudicate)
            np.savez_compressed(Path(out) / f"sp_w{wid:02d}_{shard:03d}.npz", x=np.stack(X), pi_i=np.stack(PI),
                                pi_p=np.stack(PP), v=np.array(V, np.float32))
            played += n
            shard += 1
            q.put((n, len(V), res))
    finally:
        sf.quit()


def main():
    import multiprocessing as mp
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--games", type=int, default=512)
    ap.add_argument("--parallel", type=int, default=128, help="partidas simultáneas por proceso")
    ap.add_argument("--procs", type=int, default=10, help="procesos en paralelo")
    ap.add_argument("--sims", type=int, default=128)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    procs = max(1, min(a.procs, a.games))
    per = [a.games // procs + (1 if i < a.games % procs else 0) for i in range(procs)]
    ctx = mp.get_context("spawn")
    q = ctx.Manager().Queue()
    t0 = time.time()
    stats = {1.0: 0, 0.0: 0, -1.0: 0}
    played = positions = 0
    with ctx.Pool(procs) as pool:
        job = pool.map_async(_worker, [(i, a.ckpt, per[i], a.parallel, a.sims, str(out), a.seed, q)
                                       for i in range(procs) if per[i] > 0])
        while played < a.games:
            try:
                n, npos, res = q.get(timeout=5)
            except Exception:
                if job.ready():
                    job.get()  # propaga el error de un proceso
                    break
                continue
            played += n
            positions += npos
            for r in res:
                stats[r] = stats.get(r, 0) + 1
            print(f"{played}/{a.games} partidas · {positions} posiciones · blancas {stats[1.0]} / "
                  f"tablas {stats[0.0]} / negras {stats[-1.0]} · {time.time() - t0:.0f}s", flush=True)
        job.get()


if __name__ == "__main__":
    main()
