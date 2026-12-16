"""Página de progreso del agente para la demo: curva de Elo por generación (con su margen
de error) y tabla de entrenamiento, a partir de models/metrics.json.

    python -m chess_overlay.rl.progress          -> models/progreso.html
"""
from __future__ import annotations

import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
METRICS = ROOT / "models" / "metrics.json"
OUT = ROOT / "models" / "progreso.html"

W, H, PAD_L, PAD_R, PAD_T, PAD_B = 760, 360, 56, 24, 24, 48


def _elo_svg(points: list[dict]) -> str:
    if not points:
        return "<p class='muted'>Aún no hay mediciones de Elo.</p>"
    lo = min(p["elo"] - p["err"] for p in points)
    hi = max(p["elo"] + p["err"] for p in points)
    lo, hi = (int(lo // 200) * 200, int(hi // 200 + 1) * 200)
    pw, ph = W - PAD_L - PAD_R, H - PAD_T - PAD_B
    n = len(points)
    xs = [PAD_L + (pw * (i + 0.5) / n) for i in range(n)]
    y = lambda v: PAD_T + ph * (1 - (v - lo) / (hi - lo))  # noqa: E731
    out = [f"<svg viewBox='0 0 {W} {H}' role='img' aria-label='Elo estimado por generación'>"]
    for v in range(lo, hi + 1, 200):
        out.append(f"<line class='grid' x1='{PAD_L}' x2='{W - PAD_R}' y1='{y(v):.1f}' y2='{y(v):.1f}'/>"
                   f"<text class='axis' x='{PAD_L - 8}' y='{y(v) + 4:.1f}' text-anchor='end'>{v}</text>")
    for x, p in zip(xs, points):
        out.append(f"<text class='axis' x='{x:.1f}' y='{H - PAD_B + 20}' text-anchor='middle'>{html.escape(p['label'])}</text>")
        out.append(f"<line class='err' x1='{x:.1f}' x2='{x:.1f}' y1='{y(p['elo'] - p['err']):.1f}' y2='{y(p['elo'] + p['err']):.1f}'/>")
    path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y(p['elo']):.1f}" for i, (x, p) in enumerate(zip(xs, points)))
    out.append(f"<path class='line' d='{path}'/>")
    for x, p in zip(xs, points):
        lv = ", ".join(f"vs SF {k}: {v[0]:g}/{v[1]}" for k, v in sorted(p.get("per_level", {}).items()))
        tip = html.escape(f"{p['label']}: {p['elo']} ± {p['err']:.0f} Elo · {lv}")
        out.append(f"<g class='pt'><circle class='hit' cx='{x:.1f}' cy='{y(p['elo']):.1f}' r='14'/>"
                   f"<circle class='dot' cx='{x:.1f}' cy='{y(p['elo']):.1f}' r='5'/><title>{tip}</title></g>")
    last = points[-1]
    out.append(f"<text class='lbl' x='{xs[-1] - 12:.1f}' y='{y(last['elo']) - 8:.1f}' text-anchor='end'>{last['elo']}</text>")
    out.append(f"<text class='axis' x='14' y='{PAD_T + ph / 2}' transform='rotate(-90 14 {PAD_T + ph / 2})' "
               f"text-anchor='middle'>Elo estimado</text></svg>")
    return "".join(out)


def build(metrics: dict) -> str:
    elo = metrics.get("elo", [])
    train = metrics.get("training", [])
    head = elo[-1] if elo else None
    hero = (f"<div class='hero'><span class='num'>{head['elo']}</span><span class='muted'> Elo ± {head['err']:.0f} "
            f"· {html.escape(head['label'])} · {head['sims']} simulaciones MCTS por jugada</span></div>") if head else ""
    rows_e = "".join(
        f"<tr><td>{html.escape(p['label'])}</td><td>{p['date'][:16].replace('T', ' ')}</td><td class='n'>{p['elo']}</td>"
        f"<td class='n'>± {p['err']:.0f}</td><td>{html.escape(', '.join(f'{k}: {v[0]:g}/{v[1]}' for k, v in sorted(p.get('per_level', {}).items())))}</td></tr>"
        for p in elo)
    rows_t = "".join(
        f"<tr><td>{html.escape(t['name'])}</td><td>{t.get('date', '')[:16].replace('T', ' ')}</td>"
        f"<td class='n'>{t.get('positions', '')}</td><td class='n'>{t['history'][-1].get('val_top1', 0) * 100:.1f}%</td>"
        f"<td class='n'>{t['history'][-1].get('val_value_mse', 0):.3f}</td></tr>"
        for t in train if t.get("history"))
    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><title>ChessLens · progreso del agente RL</title>
<style>
:root{{--bg:#fff;--fg:#191919;--muted:#666;--grid:#e6e6e6;--s1:#257de0;color-scheme:light dark}}
@media (prefers-color-scheme:dark){{:root{{--bg:#191919;--fg:#efefef;--muted:#9c9c9c;--grid:#333;--s1:#338ced}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.5 "Segoe UI",system-ui,sans-serif;max-width:820px;margin:32px auto;padding:0 16px}}
h1{{font-size:22px;margin:0 0 4px}} h2{{font-size:16px;margin:28px 0 8px}} .muted{{color:var(--muted)}}
.hero{{margin:16px 0}} .num{{font-size:44px;font-weight:600}}
svg{{width:100%;height:auto}} .grid{{stroke:var(--grid)}} .axis{{fill:var(--muted);font-size:12px}}
.line{{fill:none;stroke:var(--s1);stroke-width:2}} .err{{stroke:var(--s1);stroke-width:2;opacity:.35;stroke-linecap:round}}
.dot{{fill:var(--s1);stroke:var(--bg);stroke-width:2}} .hit{{fill:transparent}} .pt:hover .dot{{r:7}}
.lbl{{fill:var(--fg);font-size:13px;font-weight:600}}
table{{border-collapse:collapse;width:100%;font-size:14px}} th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid var(--grid)}}
th{{color:var(--muted);font-weight:500}} .n{{text-align:right;font-variant-numeric:tabular-nums}}
</style></head><body>
<h1>ChessLens · agente RL propio</h1>
<div class="muted">Red residual pequeña + búsqueda MCTS. Arranca imitando a Stockfish (destilación) y luego mejora jugando contra sí misma (self-play). El Elo se mide jugando contra Stockfish con fuerza limitada.</div>
{hero}
<h2>Elo por generación</h2>
{_elo_svg(elo)}
<div class="muted">Las barras verticales son el margen de error (±1 desviación). Pasa el mouse por un punto para ver el detalle.</div>
<h2>Mediciones</h2>
<table><tr><th>Modelo</th><th>Fecha</th><th class="n">Elo</th><th class="n">Error</th><th>Resultado por nivel de Stockfish</th></tr>{rows_e}</table>
<h2>Entrenamiento</h2>
<table><tr><th>Generación</th><th>Fecha</th><th class="n">Posiciones</th><th class="n">Acierto de jugada (val.)</th><th class="n">Error de valor (val.)</th></tr>{rows_t}</table>
</body></html>"""


def main():
    metrics = json.loads(METRICS.read_text()) if METRICS.exists() else {"training": [], "elo": []}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(build(metrics), encoding="utf-8")
    print(f"Escribí {OUT}")


if __name__ == "__main__":
    main()
