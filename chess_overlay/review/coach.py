"""El "profesor": explica cada jugada en español, con reglas sobre la evaluación del motor
y los motivos tácticos. Determinista y sin LLM, así que es reproducible en la defensa.

(Extensión opcional: pasar estos mismos datos a un LLM para redactar un párrafo más
natural; la lógica de qué decir ya está aquí.)
"""
from __future__ import annotations

import chess
import chess.engine

from . import motifs
from .classes import MoveClass
from .classify import MoveReview


def fmt_score(score: chess.engine.PovScore | None, color: chess.Color = chess.WHITE) -> str:
    if score is None:
        return "?"
    s = score.pov(color)
    if s.is_mate():
        m = s.mate()
        if m == 0:
            return "jaque mate"
        return f"M{abs(m)}" if m > 0 else f"-M{abs(m)}"
    return f"{s.score() / 100:+.2f}"


def _piece_on(board: chess.Board, sq: chess.Square) -> str:
    p = board.piece_at(sq)
    return f"{motifs.NAME[p.piece_type]} en {chess.square_name(sq)}" if p else chess.square_name(sq)


def comment_for(review: MoveReview, board_before: chess.Board) -> str:
    after = board_before.copy(stack=False)
    after.push(review.move)
    best = f"**{review.best_san}**" if review.best_san else "otra jugada"
    pv = " ".join(review.best_pv_san[:5]) if len(review.best_pv_san) > 1 else ""
    pct = f"{review.ep_loss * 100:.0f}%"
    eval_txt = fmt_score(review.score_after_white)
    opp_mate = None
    if review.score_after_white is not None:
        s = review.score_after_white.pov(review.color)
        if s.is_mate() and s.mate() < 0:
            opp_mate = abs(s.mate())

    hanging = motifs.hanging_pieces(after, review.color)
    hang_txt = f" Deja colgando el {_piece_on(after, hanging[0][0])}." if hanging and not after.is_checkmate() else ""
    fork = motifs.fork_targets(board_before, review.move)
    fork_txt = ("Horquilla sobre " + " y ".join(_piece_on(after, s) for s in fork[:2]) + ".") if fork else ""

    c = review.cls
    if c == MoveClass.BOOK:
        return "Jugada de libro: sigue la teoría de aperturas."
    if c == MoveClass.FORCED:
        return "Forzada: era la única jugada legal."
    if c == MoveClass.BRILLIANT:
        return (f"¡Brillante! Sacrificas material y aun así la posición queda a tu favor ({eval_txt}). "
                f"Si el rival acepta, la idea sigue con {pv}." if pv else
                f"¡Brillante! Un sacrificio correcto que mantiene la ventaja ({eval_txt}).")
    if c == MoveClass.GREAT:
        return f"¡Genial! Era prácticamente la única jugada que mantenía la posición ({eval_txt}). {fork_txt}".strip()
    if c == MoveClass.BEST:
        return f"La mejor jugada según el motor ({eval_txt}). {fork_txt}".strip()
    if c == MoveClass.EXCELLENT:
        return f"Excelente, casi tan buena como {best} ({eval_txt})."
    if c == MoveClass.GOOD:
        return f"Buena jugada, aunque {best} era algo más precisa ({eval_txt})."
    if c == MoveClass.TRICKY:
        kind = ("un sacrificio" if "sacrificio" in review.motifs else
                "una horquilla" if "horquilla" in review.motifs else "una amenaza de mate")
        return (f"Engañosa: planteas {kind} que obliga al rival a encontrar la única respuesta correcta. "
                f"Objetivamente {best} era mejor, pero en la práctica es difícil de defender. {fork_txt}").strip()
    if c == MoveClass.INACCURACY:
        return f"Imprecisión: pierdes {pct} de probabilidad de ganar. Mejor era {best}{f' ({pv})' if pv else ''}.{hang_txt}"
    if c == MoveClass.MISTAKE:
        return f"Error: pierdes {pct} de probabilidad de ganar ({eval_txt}). Había que jugar {best}{': ' + pv if pv else ''}.{hang_txt}"
    if c == MoveClass.MISS:
        return (f"Omisión: tu rival se había equivocado y {best} te daba ventaja decisiva{f' ({pv})' if pv else ''}. "
                f"Con {review.san} se escapa la oportunidad.{hang_txt}")
    if c == MoveClass.BLUNDER:
        mate_txt = f" Permite mate en {opp_mate}." if opp_mate else ""
        return f"Error grave: la evaluación cae a {eval_txt}.{mate_txt}{hang_txt} Lo correcto era {best}{': ' + pv if pv else ''}."
    return ""
