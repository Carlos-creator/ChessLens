"""Mide la fuerza del agente: partidas contra Stockfish limitado (UCI_Elo) y estimación de Elo.

    python -m chess_overlay.rl.evaluate --model models/chesslens_gen0.onnx --levels 1320 1500 1700 --games 40

Cada nivel juega `games` partidas (mitad con cada color, aperturas variadas). El Elo se
estima por máxima verosimilitud con el modelo logístico. Los resultados se agregan a
models/metrics.json para la curva de Elo.
"""
from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import random
import time
from datetime import datetime
from pathlib import Path

import chess
import chess.engine

from ..engines.uci import find_stockfish
from ..review.book import _LINES

ROOT = Path(__file__).resolve().parents[2]
METRICS = ROOT / "models" / "metrics.json"


def _opening(seed: int) -> chess.Board:
    rnd = random.Random(seed)
    lines = _LINES.strip().splitlines()
    sans = rnd.choice(lines).split()[: rnd.randint(2, 6)]
    b = chess.Board()
    for s in sans:
        b.push_san(s)
    return b


def _play(args):
    model, sims, level, sf_ms, seed, agent_white = args
    from .agent import RLAgentEngine
    agent = RLAgentEngine(model, max_sims=sims, leaves=8, threads=1)
    sf = chess.engine.SimpleEngine.popen_uci(find_stockfish())
    sf.configure({"Threads": 1, "Hash": 16, "UCI_LimitStrength": True, "UCI_Elo": level})
    board = _opening(seed)
    try:
        while not board.is_game_over(claim_draw=True) and board.ply() < 300:
            if (board.turn == chess.WHITE) == agent_white:
                mv = agent.analyse(board, movetime_ms=60_000).best.move
            else:
                mv = sf.play(board, chess.engine.Limit(time=sf_ms / 1000)).move
            board.push(mv)
    finally:
        sf.quit()
    res = board.result(claim_draw=True)
    if res == "*":
        score = 0.5
    else:
        white_score = {"1-0": 1.0, "0-1": 0.0}.get(res, 0.5)
        score = white_score if agent_white else 1 - white_score
    return level, score


def estimate_elo(results: list[tuple[int, float]]) -> tuple[float, float]:
    """Máxima verosimilitud sobre una grilla. Devuelve (elo, error aprox. ±)."""
    def ll(r):
        s = 0.0
        for opp, score in results:
            p = 1 / (1 + 10 ** ((opp - r) / 400))
            p = min(max(p, 1e-6), 1 - 1e-6)
            s += score * math.log(p) + (1 - score) * math.log(1 - p)
        return s
    grid = [r for r in range(200, 3401, 5)]
    lls = [ll(r) for r in grid]
    best = max(range(len(grid)), key=lambda i: lls[i])
    # Intervalo donde la log-verosimilitud cae 0.5 (≈ 1 desviación estándar).
    lo = next((grid[i] for i in range(best, -1, -1) if lls[i] < lls[best] - 0.5), grid[0])
    hi = next((grid[i] for i in range(best, len(grid)) if lls[i] < lls[best] - 0.5), grid[-1])
    return grid[best], (hi - lo) / 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--levels", type=int, nargs="+", default=[1320, 1500, 1700, 1900])
    ap.add_argument("--games", type=int, default=40, help="partidas por nivel")
    ap.add_argument("--sims", type=int, default=400)
    ap.add_argument("--sf-ms", type=int, default=100)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--label", default=None)
    a = ap.parse_args()
    jobs = []
    for level in a.levels:
        for g in range(a.games):
            jobs.append((a.model, a.sims, level, a.sf_ms, level * 1000 + g // 2, g % 2 == 0))
    t = time.time()
    with mp.Pool(a.workers) as pool:
        results = pool.map(_play, jobs)
    per_level = {}
    for level, score in results:
        per_level.setdefault(level, []).append(score)
    for level, scores in sorted(per_level.items()):
        print(f"vs Stockfish {level}: {sum(scores):.1f}/{len(scores)} ({100 * sum(scores) / len(scores):.0f}%)")
    elo, err = estimate_elo(results)
    print(f"Elo estimado: {elo} ± {err:.0f}  ({len(results)} partidas, {time.time() - t:.0f}s)")
    METRICS.parent.mkdir(parents=True, exist_ok=True)
    metrics = json.loads(METRICS.read_text()) if METRICS.exists() else {"training": [], "elo": []}
    metrics["elo"].append({"label": a.label or Path(a.model).stem, "model": str(a.model),
                           "date": datetime.now().isoformat(timespec="seconds"), "sims": a.sims,
                           "elo": elo, "err": err,
                           "per_level": {str(k): [sum(v), len(v)] for k, v in per_level.items()}})
    METRICS.write_text(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
