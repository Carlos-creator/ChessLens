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
            if N.sum() == 0:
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--games", type=int, default=512)
    ap.add_argument("--parallel", type=int, default=256)
    ap.add_argument("--sims", type=int, default=128)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    model, _ = load_checkpoint(a.ckpt, dev)
    ev = TorchEvaluator(model, dev)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.seed)
    sf = chess.engine.SimpleEngine.popen_uci(find_stockfish())

    def adjudicate(b: chess.Board) -> float:
        s = sf.analyse(b, chess.engine.Limit(nodes=50_000))["score"].white()
        e = s.wdl(model="lichess").expectation()
        return 1.0 if e > 0.8 else (-1.0 if e < 0.2 else 0.0)

    t0 = time.time()
    played, shard = 0, 0
    stats = {1.0: 0, 0.0: 0, -1.0: 0}
    while played < a.games:
        n = min(a.parallel, a.games - played)
        X, PI, PP, V, res = play_batch(ev, n, a.sims, rng, adjudicate)
        for r in res:
            stats[r] = stats.get(r, 0) + 1
        np.savez_compressed(out / f"sp_{shard:03d}.npz", x=np.stack(X), pi_i=np.stack(PI), pi_p=np.stack(PP),
                            v=np.array(V, np.float32))
        played += n
        shard += 1
        print(f"{played}/{a.games} partidas · {len(V)} posiciones en el lote · "
              f"blancas {stats[1.0]} / tablas {stats[0.0]} / negras {stats[-1.0]} · {time.time() - t0:.0f}s",
              flush=True)
    sf.quit()


if __name__ == "__main__":
    main()
