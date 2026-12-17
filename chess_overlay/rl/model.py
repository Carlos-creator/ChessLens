"""Red policy-value (ResNet pequeña al estilo AlphaZero). Solo se usa para entrenar;
la app carga la versión exportada a ONNX y no necesita PyTorch."""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F

from .encoding import N_MOVES, N_PLANES


class ResBlock(nn.Module):
    def __init__(self, ch: int):
        super().__init__()
        self.c1 = nn.Conv2d(ch, ch, 3, padding=1, bias=False)
        self.b1 = nn.BatchNorm2d(ch)
        self.c2 = nn.Conv2d(ch, ch, 3, padding=1, bias=False)
        self.b2 = nn.BatchNorm2d(ch)
        # Squeeze-excitation ligero: ayuda a "ver" todo el tablero con pocos parámetros.
        self.se1 = nn.Linear(ch, ch // 4)
        self.se2 = nn.Linear(ch // 4, ch)

    def forward(self, x):
        y = F.relu(self.b1(self.c1(x)))
        y = self.b2(self.c2(y))
        w = torch.sigmoid(self.se2(F.relu(self.se1(y.mean((2, 3))))))
        return F.relu(x + y * w[:, :, None, None])


class PolicyValueNet(nn.Module):
    def __init__(self, blocks: int = 8, ch: int = 96):
        super().__init__()
        self.config = {"blocks": blocks, "ch": ch}
        self.stem = nn.Sequential(nn.Conv2d(N_PLANES, ch, 3, padding=1, bias=False), nn.BatchNorm2d(ch), nn.ReLU())
        self.body = nn.Sequential(*[ResBlock(ch) for _ in range(blocks)])
        self.p_conv = nn.Sequential(nn.Conv2d(ch, 32, 1, bias=False), nn.BatchNorm2d(32), nn.ReLU())
        self.p_fc = nn.Linear(32 * 64, N_MOVES)
        self.v_conv = nn.Sequential(nn.Conv2d(ch, 8, 1, bias=False), nn.BatchNorm2d(8), nn.ReLU())
        self.v_fc = nn.Sequential(nn.Linear(8 * 64, 128), nn.ReLU(), nn.Linear(128, 1))

    def forward(self, x):
        h = self.body(self.stem(x))
        policy = self.p_fc(self.p_conv(h).flatten(1))
        value = torch.tanh(self.v_fc(self.v_conv(h).flatten(1))).squeeze(1)
        return policy, value


def save_checkpoint(model: PolicyValueNet, path, **meta) -> None:
    torch.save({"config": model.config, "state": model.state_dict(), "meta": meta}, path)


def load_checkpoint(path, device="cpu") -> tuple[PolicyValueNet, dict]:
    ck = torch.load(path, map_location=device, weights_only=False)
    model = PolicyValueNet(**ck["config"]).to(device)
    model.load_state_dict(ck["state"])
    model.eval()
    return model, ck.get("meta", {})


def export_onnx(model: PolicyValueNet, path) -> None:
    model = model.cpu().eval()
    dummy = torch.zeros(1, N_PLANES, 8, 8)
    torch.onnx.export(model, dummy, str(path), input_names=["planes"], output_names=["policy", "value"],
                      dynamic_axes={"planes": {0: "batch"}, "policy": {0: "batch"}, "value": {0: "batch"}},
                      opset_version=17, dynamo=False)
