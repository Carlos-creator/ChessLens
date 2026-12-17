"""Reporte post-partida en HTML autocontenido (abre con doble clic) + PGN anotado."""
from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path

import chess
import chess.svg

from ..engines.base import expected_points
from .classes import DISPLAY_ORDER, MoveClass
from .coach import fmt_score
from .game_review import GameReview


def _badge(cls: MoveClass, size: int = 22) -> str:
    return (f'<span class="badge" title="{cls.label}" style="background:{cls.color};width:{size}px;'
            f'height:{size}px;line-height:{size}px">{html.escape(cls.symbol)}</span>')


def _eval_graph(review: GameReview, w: int = 760, h: int = 160) -> str:
    pts = [0.5]
    for r in review.reviews:
        pts.append(expected_points(r.score_after_white, chess.WHITE) if r.score_after_white else pts[-1])
    n = max(1, len(pts) - 1)
    xy = [(i * w / n, h - p * h) for i, p in enumerate(pts)]
    area = f"0,{h} " + " ".join(f"{x:.1f},{y:.1f}" for x, y in xy) + f" {w},{h}"
    dots = []
    for i, r in enumerate(review.reviews, start=1):
        if r.cls in (MoveClass.BLUNDER, MoveClass.MISTAKE, MoveClass.MISS, MoveClass.BRILLIANT,
                     MoveClass.GREAT, MoveClass.TRICKY):
            x, y = xy[i]
            dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.5" fill="{r.cls.color}" stroke="#222">'
                        f'<title>{r.move_number}{"." if r.color else "..."} {html.escape(r.san)}: {r.cls.label}</title></circle>')
    return (f'<svg viewBox="0 0 {w} {h}" class="graph"><rect width="{w}" height="{h}" fill="#3a3936"/>'
            f'<polygon points="{area}" fill="#f2f2f2"/>'
            f'<line x1="0" y1="{h/2}" x2="{w}" y2="{h/2}" stroke="#888" stroke-dasharray="4 4"/>'
            + "".join(dots) + "</svg>")


_FIG = {chess.WHITE: dict(zip("KQRBN", "♔♕♖♗♘")), chess.BLACK: dict(zip("KQRBN", "♚♛♜♝♞"))}


def _figurine(san: str, color: chess.Color) -> str:
    """SAN con el ícono de la pieza en vez de la letra (Cxe5 -> ♘xe5), como en Chess.com."""
    if san and san[0] in "KQRBN":
        return f'<span class="fig">{_FIG[color][san[0]]}</span>{html.escape(san[1:])}'
    return html.escape(san)


def _move_list(review: GameReview) -> str:
    """Lista de jugadas en dos columnas (blancas | negras) con el ícono de clasificación,
    y debajo el resumen de categorías de cada bando."""
    rows: dict[int, list] = {}
    for r in review.reviews:
        rows.setdefault(r.move_number, [None, None])[0 if r.color == chess.WHITE else 1] = r
    last = review.reviews[-1] if review.reviews else None
    body = []
    for num in sorted(rows):
        cells = []
        for r in rows[num]:
            if r is None:
                cells.append("<td class='mv'></td>")
                continue
            cur = " cur" if r is last else ""
            cells.append(f"<td class='mv{cur}' title='{r.cls.label}'>{_badge(r.cls, 16)} "
                         f"{_figurine(r.san, r.color)}</td>")
        body.append(f"<tr><td class='num'>{num}.</td>{''.join(cells)}</tr>")

    def chips(color: chess.Color) -> str:
        c = review.counts(color)
        items = [f"<div class='chip'>{_badge(k, 20)} <b>{c[k]}</b><span style='color:{k.color}'>{k.label}</span></div>"
                 for k in DISPLAY_ORDER if c[k]]
        return "".join(items) or "<span class='muted'>Sin jugadas</span>"

    return (f"<div class='mlist'><table>{''.join(body)}</table>"
            f"<div class='sum'><div class='side'>Blancas</div><div class='chips'>{chips(chess.WHITE)}</div>"
            f"<div class='side'>Negras</div><div class='chips'>{chips(chess.BLACK)}</div></div></div>")


def _hints_line(review) -> str:
    h = getattr(review, "hints", None)
    if not h or not h.get("pistas"):
        return ""
    return (f"<p>🔍 Modo asistente: usaste <b>{h['pistas']}</b> pistas "
            f"({h.get('reveladas', 0)} con la jugada completa).</p>")


def render_html(review: GameReview, title: str = "Análisis de la partida") -> str:
    W, B = chess.WHITE, chess.BLACK
    cw, cb = review.counts(W), review.counts(B)
    rows = "".join(
        f"<tr><td class='n'>{cw[c]}</td><td>{_badge(c)} {c.label}</td><td class='n'>{cb[c]}</td></tr>"
        for c in DISPLAY_ORDER)

    moments = []
    board = review.start.copy()
    boards = []
    for r in review.reviews:
        boards.append(board.copy())
        board.push(r.move)
    for r in review.key_moments():
        b = boards[r.ply - 1 - (review.start.ply())]
        # Compatibilidad entre versiones de python-chess: flechas como tuplas (verde por defecto).
        arrows = [(r.best_move.from_square, r.best_move.to_square)] if r.best_move and r.best_move != r.move else []
        svg = chess.svg.board(b, lastmove=r.move, arrows=arrows, size=260, orientation=r.color,
                              fill={r.move.to_square: r.cls.color + "aa"})
        moments.append(
            f"<div class='moment'>{svg}<div><h3>{_badge(r.cls)} {r.move_number}{'.' if r.color else '...'} "
            f"{html.escape(r.san)} — {r.cls.label}</h3><p>{_md(r.comment)}</p>"
            f"<p class='muted'>Casilla coloreada: tu jugada · Flecha: la mejor del motor.</p></div></div>")

    moves_html = []
    for r in review.reviews:
        num = f"{r.move_number}." if r.color == W else f"{r.move_number}..."
        moves_html.append(
            f"<tr><td class='muted'>{num}</td><td>{_badge(r.cls, 18)} <b>{html.escape(r.san)}</b></td>"
            f"<td class='muted'>{fmt_score(r.score_after_white)}</td><td>{_md(r.comment)}</td></tr>")

    tips = "".join(f"<li>{html.escape(t)}</li>" for t in review.teacher_summary())
    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>
body{{font-family:Segoe UI,system-ui,sans-serif;background:#262421;color:#e8e6e3;max-width:980px;margin:24px auto;padding:0 16px}}
h1{{margin:0 0 4px}} h2{{margin-top:32px;border-bottom:1px solid #444;padding-bottom:4px}}
.badge{{display:inline-block;border-radius:50%;color:#fff;text-align:center;font-weight:700;font-size:12px;vertical-align:middle}}
table{{border-collapse:collapse;width:100%}} td{{padding:5px 8px;border-bottom:1px solid #333;vertical-align:top}}
.n{{text-align:center;font-weight:700;width:60px}} .muted{{color:#9a9894;font-size:13px}}
.acc{{display:flex;gap:16px}} .acc div{{flex:1;background:#312e2b;border-radius:8px;padding:14px;text-align:center}}
.acc b{{font-size:32px;display:block}} .graph{{width:100%;border-radius:6px}}
.moment{{display:flex;gap:16px;background:#312e2b;border-radius:8px;padding:12px;margin:12px 0}}
.moment h3{{margin:0 0 8px}}
.mlist{{background:#1f2b1f;background:linear-gradient(#22301f,#1b2419);border-radius:8px;padding:8px 0 0}}
.mlist table td{{border:none;padding:4px 10px}} .mlist tr:nth-child(odd){{background:#ffffff08}}
.num{{color:#9a9894;width:44px;text-align:right}} .mv{{font-weight:700;font-size:15px;width:45%}}
.mv .badge{{margin-right:4px}} .cur{{background:#ffffff1f;border-radius:4px}}
.fig{{font-size:19px;margin-right:2px;font-family:"Segoe UI Symbol",sans-serif}}
.sum{{border-top:1px solid #ffffff22;margin-top:6px;padding:10px 14px;display:grid;grid-template-columns:70px 1fr;gap:8px;align-items:center}}
.side{{color:#9a9894;font-size:13px}} .chips{{display:flex;flex-wrap:wrap;gap:6px 18px}}
.chip{{display:flex;align-items:center;gap:6px}} .chip span{{font-weight:600}}
</style></head><body>
<h1>{html.escape(title)}</h1><div class="muted">Generado {datetime.now():%Y-%m-%d %H:%M} · {len(review.reviews)} jugadas</div>{_hints_line(review)}
<h2>Precisión</h2><div class="acc"><div>Blancas<b>{review.accuracy(W):.1f}</b></div><div>Negras<b>{review.accuracy(B):.1f}</b></div></div>
<h2>Gráfica de evaluación</h2>{_eval_graph(review)}
<h2>Clasificación de jugadas</h2><table><tr><th>Blancas</th><th></th><th>Negras</th></tr>{rows}</table>
<h2>El profesor dice</h2><ul>{tips}</ul>
<h2>Momentos clave</h2>{''.join(moments) or '<p class="muted">Sin momentos críticos.</p>'}
<h2 id="lista-jugadas">Partida</h2>{_move_list(review)}
<h2>Jugada a jugada</h2><table>{''.join(moves_html)}</table>
</body></html>"""


def _md(text: str) -> str:
    """Mini-markdown: **negrita**."""
    parts = html.escape(text).split("**")
    return "".join(f"<b>{p}</b>" if i % 2 else p for i, p in enumerate(parts))


def save_report(review: GameReview, out_dir: Path, stem: str | None = None) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = stem or f"partida_{datetime.now():%Y%m%d_%H%M%S}"
    html_path = out_dir / f"{stem}.html"
    pgn_path = out_dir / f"{stem}.pgn"
    html_path.write_text(render_html(review), encoding="utf-8")
    pgn_path.write_text(review.to_pgn(), encoding="utf-8")
    return html_path, pgn_path
