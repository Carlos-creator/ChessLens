"""Entrenamiento de la red (supervisado con datos de Stockfish y/o de self-play).

    python -m chess_overlay.rl.train --data rl_data/distill --name gen0 --epochs 8
    python -m chess_overlay.rl.train --data rl_data/distill rl_data/selfplay/it01 --init models/ckpt/gen0.pt --name gen1

Guarda models/ckpt/<name>.pt, exporta models/chesslens_<name>.onnx y agrega las mÃ©tricas
a models/metrics.json (precisiÃ³n de polÃ­tica, error de valor) para la curva de aprendizaje.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

from .model import PolicyValueNet, export_onnx, load_checkpoint, save_checkpoint

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"


def load_shards(dirs: list[str], max_k: int = 32, limit: int | None = None):
    xs, pis, pps, vs = [], [], [], []
    for d in dirs:
        for f in sorted(Path(d).glob("*.npz")):
            z = np.load(f)
            k = z["pi_i"].shape[1]
            pi = np.full((len(z["v"]), max_k), -1, np.int16)
            pp = np.zeros((len(z["v"]), max_k), np.float32)
            pi[:, :min(k, max_k)] = z["pi_i"][:, :max_k]
            pp[:, :min(k, max_k)] = z["pi_p"][:, :max_k]
            xs.append(z["x"])
            pis.append(pi)
            pps.append(pp)
            vs.append(z["v"])
    x = np.concatenate(xs)
    pi = np.concatenate(pis)
    pp = np.concatenate(pps)
    v = np.concatenate(vs)
    if limit:
        x, pi, pp, v = x[-limit:], pi[-limit:], pp[-limit:], v[-limit:]
    return x, pi, pp, v


def losses(model, x, pi, pp, v):
    logits, value = model(x)
    logp = F.log_softmax(logits.float(), dim=1)
    mask = pi >= 0
    gathered = logp.gather(1, pi.clamp(min=0).long()) * mask
    p_loss = -(gathered * pp).sum(1).mean()
    v_loss = F.mse_loss(value.float(), v)
    top1 = (logits.argmax(1) == pi[:, 0].long()).float().mean()
    return p_loss, v_loss, top1


def to_tensor(x_u8: torch.Tensor) -> torch.Tensor:
    x = x_u8.float()
    x[:, 17] = x[:, 17] / 100.0
    return x


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", nargs="+", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--init", default=None, help="checkpoint desde el que continuar")
    ap.add_argument("--epochs", type=int, default=8)
    ap.add_argument("--batch", type=int, default=2048)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--blocks", type=int, default=8)
    ap.add_argument("--ch", type=int, default=96)
    ap.add_argument("--value-weight", type=float, default=1.0)
    ap.add_argument("--limit", type=int, default=None, help="usar solo las N posiciones mÃ¡s recientes")
    a = ap.parse_args()

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    torch.manual_seed(0)
    x, pi, pp, v = load_shards(a.data, limit=a.limit)
    n = len(v)
    perm = np.random.default_rng(0).permutation(n)
    n_val = min(max(2000, n // 50), n // 5)
    val_idx, tr_idx = perm[:n_val], perm[n_val:]
    X = torch.from_numpy(x).to(dev)
    PI = torch.from_numpy(pi).to(dev)
    PP = torch.from_numpy(pp).to(dev)
    V = torch.from_numpy(v).to(dev)
    print(f"{n} posiciones ({len(tr_idx)} entrenamiento / {n_val} validaciÃ³n) en {dev}")

    if a.init:
        model, _ = load_checkpoint(a.init, dev)
        model.train()
    else:
        model = PolicyValueNet(a.blocks, a.ch).to(dev)
    params = sum(p.numel() for p in model.parameters())
    print(f"Red: {model.config} Â· {params / 1e6:.2f} M parÃ¡metros")

    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-4)
    steps = a.epochs * (len(tr_idx) // a.batch)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=a.lr, total_steps=max(1, steps), pct_start=0.1)
    scaler = torch.amp.GradScaler(enabled=dev == "cuda")
    tr = torch.from_numpy(tr_idx).to(dev)
    va = torch.from_numpy(val_idx).to(dev)
    history = []
    t0 = time.time()
    for ep in range(a.epochs):
        model.train()
        order = tr[torch.randperm(len(tr), device=dev)]
        tot = np.zeros(3)
        nb = 0
        for i in range(0, len(order) - a.batch + 1, a.batch):
            b = order[i:i + a.batch]
            with torch.autocast(dev, dtype=torch.float16, enabled=dev == "cuda"):
                pl, vl, top1 = losses(model, to_tensor(X[b]), PI[b], PP[b], V[b])
                loss = pl + a.value_weight * vl
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            scaler.step(opt)
            scaler.update()
            sched.step()
            tot += [pl.item(), vl.item(), top1.item()]
            nb += 1
        model.eval()
        with torch.no_grad():
            vals = np.zeros(3)
            m = 0
            for i in range(0, len(va), 4096):
                b = va[i:i + 4096]
                pl, vl, top1 = losses(model, to_tensor(X[b]), PI[b], PP[b], V[b])
                vals += [pl.item() * len(b), vl.item() * len(b), top1.item() * len(b)]
                m += len(b)
            vals /= m
        tot /= max(1, nb)
        rec = {"epoch": ep + 1, "train_policy_loss": tot[0], "train_value_mse": tot[1], "train_top1": tot[2],
               "val_policy_loss": vals[0], "val_value_mse": vals[1], "val_top1": vals[2]}
        history.append(rec)
        print(f"Ã©poca {ep + 1}/{a.epochs} Â· polÃ­tica {vals[0]:.3f} Â· valor MSE {vals[1]:.3f} Â· "
              f"acierta la jugada de Stockfish {vals[2] * 100:.1f}% Â· {time.time() - t0:.0f}s", flush=True)

    (MODELS / "ckpt").mkdir(parents=True, exist_ok=True)
    ck = MODELS / "ckpt" / f"{a.name}.pt"
    save_checkpoint(model, ck, name=a.name, data=a.data, epochs=a.epochs)
    onnx_path = MODELS / f"chesslens_{a.name}.onnx"
    export_onnx(model, onnx_path)
    metrics_path = MODELS / "metrics.json"
    metrics = json.loads(metrics_path.read_text()) if metrics_path.exists() else {"training": [], "elo": []}
    metrics["training"].append({"name": a.name, "date": datetime.now().isoformat(timespec="seconds"),
                                "positions": n, "init": a.init, "history": history})
    metrics_path.write_text(json.dumps(metrics, indent=2))
    print(f"Guardado {ck} y {onnx_path}")


if __name__ == "__main__":
    main()
