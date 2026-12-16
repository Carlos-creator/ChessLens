"""Detección de motivos tácticos con reglas: sacrificio, horquilla, amenaza de mate,
piezas colgando, retirada y recaptura simple. Lo usan Brillante, Engañosa y el profesor.
"""
from __future__ import annotations

import chess

VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}
NAME = {chess.PAWN: "peón", chess.KNIGHT: "caballo", chess.BISHOP: "alfil", chess.ROOK: "torre",
        chess.QUEEN: "dama", chess.KING: "rey"}


def see(board: chess.Board, square: chess.Square) -> int:
    """Static Exchange Evaluation: ganancia (en peones) para el bando que mueve si inicia
    la secuencia de capturas en `square`. Ignora clavadas; recalcula ataques en cada paso
    así que sí considera rayos X."""
    target = board.piece_at(square)
    if target is None:
        return 0
    b = board.copy(stack=False)
    gains: list[int] = []
    side = b.turn
    on_square = VALUE[target.piece_type]
    while True:
        attackers = [s for s in b.attackers(side, square) if b.piece_at(s)]
        if not attackers:
            break
        frm = min(attackers, key=lambda s: VALUE[b.piece_type_at(s)])
        gains.append(on_square)
        mover = b.remove_piece_at(frm)
        b.set_piece_at(square, mover)
        on_square = VALUE[mover.piece_type]
        if mover.piece_type == chess.KING and b.attackers(not side, square):
            gains.pop()  # el rey no puede capturar hacia jaque
            break
        side = not side
    # Minimax hacia atrás: cada bando puede parar de capturar.
    total = 0
    for g in reversed(gains):
        total = max(0, g - total)
    return total


def is_sacrifice(board: chess.Board, move: chess.Move, min_loss: int = 2) -> bool:
    """¿La jugada entrega material (pieza menor o más) que el rival puede ganar de inmediato?"""
    piece = board.piece_at(move.from_square)
    if piece is None or piece.piece_type in (chess.PAWN, chess.KING):
        return False
    captured = board.piece_at(move.to_square)
    gain_now = VALUE[captured.piece_type] if captured else 0
    if board.is_en_passant(move):
        gain_now = 1
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        return False
    lost = see(after, move.to_square)
    # También cuenta dejar colgando OTRA pieza que antes estaba protegida.
    before_hanging = set()
    if not board.is_check():
        passed = board.copy(stack=False)
        passed.push(chess.Move.null())
        before_hanging = {sq for sq, _ in hanging_pieces(passed, piece.color)}
    newly = [g for sq, g in hanging_pieces(after, piece.color)
             if sq != move.to_square and sq not in before_hanging]
    return max([lost] + newly) - gain_now >= min_loss


def see_piece(board: chess.Board, square: chess.Square) -> int:
    p = board.piece_at(square)
    if p is None or p.piece_type == chess.KING or p.color == board.turn:
        return 0
    return see(board, square)


def hanging_pieces(board_after: chess.Board, color: chess.Color) -> list[tuple[chess.Square, int]]:
    """Piezas de `color` que el rival (que mueve) gana con capturas. -> [(casilla, ganancia)]"""
    out = []
    for sq in chess.SquareSet(board_after.occupied_co[color]):
        if board_after.piece_type_at(sq) == chess.KING:
            continue
        g = see(board_after, sq)
        if g >= 1:
            out.append((sq, g))
    return sorted(out, key=lambda t: -t[1])


def fork_targets(board: chess.Board, move: chess.Move) -> list[chess.Square]:
    """Piezas valiosas atacadas a la vez por la pieza que mueve (horquilla)."""
    after = board.copy(stack=False)
    after.push(move)
    mover = after.piece_at(move.to_square)
    if mover is None:
        return []
    targets = []
    for sq in after.attacks(move.to_square):
        p = after.piece_at(sq)
        if p and p.color != mover.color:
            if p.piece_type == chess.KING or VALUE[p.piece_type] > VALUE[mover.piece_type] or not after.attackers(p.color, sq):
                if p.piece_type != chess.PAWN:
                    targets.append(sq)
    return targets if len(targets) >= 2 else []


def threatens_mate(board: chess.Board, move: chess.Move) -> bool:
    """Tras la jugada, si el rival "pasara", ¿habría mate en 1?"""
    after = board.copy(stack=False)
    after.push(move)
    if after.is_check() or after.is_game_over():
        return False
    after.push(chess.Move.null())
    for m in after.legal_moves:
        after.push(m)
        mate = after.is_checkmate()
        after.pop()
        if mate:
            return True
    return False


def is_retreat(board: chess.Board, move: chess.Move) -> bool:
    if board.is_capture(move) or board.gives_check(move):
        return False
    d = chess.square_rank(move.to_square) - chess.square_rank(move.from_square)
    return d < 0 if board.turn == chess.WHITE else d > 0


def is_simple_recapture(board: chess.Board, move: chess.Move) -> bool:
    if not board.move_stack or not board.is_capture(move):
        return False
    last = board.peek()
    return last.to_square == move.to_square and board.is_capture(move)


def tactical_kind(board: chess.Board, move: chess.Move) -> set[str]:
    """Etiquetas de amenaza táctica de una jugada: {'sacrificio','horquilla','amenaza_mate','jaque'}."""
    kinds = set()
    if is_sacrifice(board, move):
        kinds.add("sacrificio")
    if fork_targets(board, move):
        kinds.add("horquilla")
    if threatens_mate(board, move):
        kinds.add("amenaza_mate")
    if board.gives_check(move):
        kinds.add("jaque")
    return kinds
