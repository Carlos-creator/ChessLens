"""Bucle de aprendizaje por refuerzo: self-play -> entrenar -> medir Elo, varias veces.

Cada generación parte de la anterior, juega contra sí misma, se reentrena con sus propias
partidas (más un poco de los datos de destilación para no olvidar) y se mide contra
Stockfish limitado. Si mejora, pasa a ser `models/chesslens_best.onnx` (el que usa la app).

    python -m chess_overlay.rl.loop --start 1 --iters 4
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
DATA = ROOT / "rl_data"


def _run(*args: str) -> None:
    cmd = [sys.executable, "-u", "-m", *args]
    print(">>", " ".join(args), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _last_elo(label: str) -> float | None:
    m = json.loads((MODELS / "metrics.json").read_text())
    for e in reversed(m["elo"]):
        if e["label"] == label:
            return e["elo"]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=1, help="número de la primera generación nueva")
    ap.add_argument("--iters", type=int, default=3)
    ap.add_argument("--games", type=int, default=1280)
    ap.add_argument("--sims", type=int, default=160)
    ap.add_argument("--procs", type=int, default=10)
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--lr", type=float, default=5e-4)
    ap.add_argument("--window", type=int, default=3, help="iteraciones de self-play que se usan al entrenar")
    ap.add_argument("--levels", nargs="+", default=["1500", "1700", "1900", "2100"])
    ap.add_argument("--eval-games", type=int, default=24)
    a = ap.parse_args()

    for g in range(a.start, a.start + a.iters):
        prev = f"gen{g - 1}"
        sp = DATA / f"sp{g}"
        _run("chess_overlay.rl.selfplay", "--ckpt", str(MODELS / "ckpt" / f"{prev}.pt"), "--games", str(a.games),
             "--sims", str(a.sims), "--procs", str(a.procs), "--out", str(sp), "--seed", str(g))
        sp_dirs = [str(DATA / f"sp{k}") for k in range(max(1, g - a.window + 1), g + 1) if (DATA / f"sp{k}").exists()]
        _run("chess_overlay.rl.train", "--data", str(DATA / "distill"), *sp_dirs, "--init",
             str(MODELS / "ckpt" / f"{prev}.pt"), "--name", f"gen{g}", "--epochs", str(a.epochs), "--lr", str(a.lr))
        _run("chess_overlay.rl.evaluate", "--model", str(MODELS / f"chesslens_gen{g}.onnx"), "--label", f"gen{g}",
             "--levels", *a.levels, "--games", str(a.eval_games))
        new, best_file = _last_elo(f"gen{g}"), MODELS / "best.json"
        best = json.loads(best_file.read_text()) if best_file.exists() else {"label": None, "elo": -1e9}
        if new is not None and new >= best["elo"]:
            shutil.copyfile(MODELS / f"chesslens_gen{g}.onnx", MODELS / "chesslens_best.onnx")
            best_file.write_text(json.dumps({"label": f"gen{g}", "elo": new}))
            print(f"gen{g} es la nueva mejor ({new} Elo)", flush=True)
        _run("chess_overlay.rl.progress")


if __name__ == "__main__":
    main()
