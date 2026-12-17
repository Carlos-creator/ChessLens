package com.chesslens.core

/**
 * Reconstruye la partida a partir de la colocación que entrega la visión (port del
 * GameTracker de la versión de PC): sigue jugadas legales de 1 o 2 en 2, tolera una casilla
 * mal leída, ignora lecturas raras pasajeras y deduce el turno por el resaltado.
 */
private fun cells(placement: String): String {
    val sb = StringBuilder()
    for (ch in placement) when {
        ch.isDigit() -> repeat(ch - '0') { sb.append('.') }
        ch != '/' -> sb.append(ch)
    }
    return sb.toString()
}

private fun dist(a: String, b: String): Int = a.indices.count { a[it] != b[it] }

fun guessBoard(placement: String, turn: Boolean): Board {
    val sq = Board.placementToSquares(placement)
    var rights = ""
    if (sq[4] == KING) { if (sq[7] == ROOK) rights += "K"; if (sq[0] == ROOK) rights += "Q" }
    if (sq[60] == -KING) { if (sq[63] == -ROOK) rights += "k"; if (sq[56] == -ROOK) rights += "q" }
    return Board.fromFen("$placement ${if (turn) "w" else "b"} ${rights.ifEmpty { "-" }} - 0 1")
}

data class TrackUpdate(val board: Board, val move: Move?, val newGame: Boolean, val changed: Boolean, val status: String = "")

class GameTracker(
    private val defaultTurn: Boolean = WHITE,
    private val resyncMs: Long = 2000,
    private val clock: () -> Long = { System.currentTimeMillis() },
) {
    var board: Board? = null
        private set
    var synced = false
        private set
    private var pending: String? = null
    private var pendingSince = 0L

    fun reset() { board = null; synced = false; pending = null }

    fun flipTurn(): Board? {
        val b = board ?: return null
        board = guessBoard(b.boardFen(), !b.turn); synced = false
        return board!!.copy()
    }

    /** Une la app a una partida en curso con el turno dado. */
    fun join(placement: String, turn: Boolean): Board {
        board = guessBoard(placement, turn); synced = false; pending = null
        return board!!.copy()
    }

    private fun search(placement: String): List<Move>? {
        val b = board!!
        val target = cells(placement)
        val near = ArrayList<List<Move>>()
        val first = b.legalMoves()
        for (m in first) {
            b.push(m); val fen = b.boardFen(); b.pop()
            if (fen == placement) return listOf(m)
            if (dist(cells(fen), target) == 1) near.add(listOf(m))
        }
        if (near.size == 1) return near[0]
        val near2 = ArrayList<List<Move>>()
        for (m1 in first) {
            b.push(m1)
            for (m2 in b.legalMoves()) {
                b.push(m2); val fen = b.boardFen(); b.pop()
                if (fen == placement) { b.pop(); return listOf(m1, m2) }
                if (near.isEmpty() && dist(cells(fen), target) == 1) near2.add(listOf(m1, m2))
            }
            b.pop()
        }
        return if (near2.size == 1) near2[0] else null
    }

    fun update(placement: String, lastMover: Boolean? = null): TrackUpdate {
        val cur = board
        if (cur != null && cur.boardFen() == placement) {
            pending = null
            if (!synced && lastMover != null && lastMover == cur.turn) {
                board = guessBoard(placement, !lastMover)
                return TrackUpdate(board!!.copy(), null, true, true, "Turno corregido por el resaltado")
            }
            return TrackUpdate(cur.copy(), null, false, false)
        }
        if (cur != null && placement != STARTING_BOARD_FEN && dist(cells(cur.boardFen()), cells(placement)) <= 1) {
            pending = null
            return TrackUpdate(cur.copy(), null, false, false)
        }
        if (placement == STARTING_BOARD_FEN) {
            board = Board.start(); synced = true; pending = null
            return TrackUpdate(board!!.copy(), null, true, true)
        }
        if (cur != null) {
            val moves = search(placement)
            if (moves != null) {
                moves.forEach { cur.push(it) }
                pending = null
                return TrackUpdate(cur.copy(), if (moves.size == 1) moves[0] else null, false, true)
            }
            val now = clock()
            if (placement != pending) { pending = placement; pendingSince = now }
            if (now - pendingSince < resyncMs) return TrackUpdate(cur.copy(), null, false, false, "Lectura dudosa, esperando…")
        }
        val turn = when {
            lastMover != null -> !lastMover
            cur != null -> !cur.turn
            else -> defaultTurn
        }
        var guess = guessBoard(placement, turn)
        if (!guess.isValid() && guessBoard(placement, !turn).isValid()) guess = guessBoard(placement, !turn)
        if (!guess.isValid() && cur != null) return TrackUpdate(cur.copy(), null, false, false, "Lectura dudosa, esperando…")
        board = guess; synced = false; pending = null
        val how = if (lastMover != null) "por el resaltado" else "supuesto (usa Cambiar turno si está mal)"
        return TrackUpdate(guess.copy(), null, true, true,
            "Posición nueva; turno de ${if (guess.turn) "blancas" else "negras"} $how")
    }
}
