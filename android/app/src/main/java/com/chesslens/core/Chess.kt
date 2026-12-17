package com.chesslens.core

/**
 * Núcleo de ajedrez mínimo y sin dependencias (reglas completas: enroque, al paso,
 * promoción, jaque, mate, ahogado, 50 jugadas, repetición y material insuficiente).
 *
 * Casillas 0..63 con a1 = 0, h8 = 63 (la misma numeración que python-chess en la versión
 * de PC, así los índices de la red del agente RL coinciden).
 * Piezas: 0 = vacía, +1..+6 blancas (P N B R Q K), -1..-6 negras.
 */
const val PAWN = 1
const val KNIGHT = 2
const val BISHOP = 3
const val ROOK = 4
const val QUEEN = 5
const val KING = 6

const val WHITE = true
const val BLACK = false

fun file(sq: Int) = sq and 7
fun rank(sq: Int) = sq shr 3
fun square(file: Int, rank: Int) = rank * 8 + file
fun squareName(sq: Int) = "${'a' + file(sq)}${rank(sq) + 1}"
fun parseSquare(s: String): Int = square(s[0] - 'a', s[1] - '1')
fun mirror(sq: Int) = sq xor 56

private const val SYMBOLS = ".PNBRQK"

fun pieceSymbol(p: Int): Char {
    if (p == 0) return '.'
    val c = SYMBOLS[kotlin.math.abs(p)]
    return if (p > 0) c else c.lowercaseChar()
}

fun pieceFromSymbol(c: Char): Int {
    val t = SYMBOLS.indexOf(c.uppercaseChar())
    require(t > 0) { "pieza desconocida: $c" }
    return if (c.isUpperCase()) t else -t
}

data class Move(val from: Int, val to: Int, val promotion: Int = 0) {
    fun uci(): String = squareName(from) + squareName(to) +
        (if (promotion != 0) "nbrq"[promotion - 2].toString() else "")

    companion object {
        fun fromUci(s: String): Move {
            val promo = if (s.length > 4) "nbrq".indexOf(s[4]) + 2 else 0
            return Move(parseSquare(s.substring(0, 2)), parseSquare(s.substring(2, 4)), promo)
        }
    }
}

const val STARTING_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
const val STARTING_BOARD_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR"

private val KNIGHT_D = intArrayOf(-2, -1, -2, 1, -1, -2, -1, 2, 1, -2, 1, 2, 2, -1, 2, 1)
private val KING_D = intArrayOf(-1, -1, -1, 0, -1, 1, 0, -1, 0, 1, 1, -1, 1, 0, 1, 1)
private val ROOK_D = intArrayOf(1, 0, -1, 0, 0, 1, 0, -1)
private val BISHOP_D = intArrayOf(1, 1, 1, -1, -1, 1, -1, -1)

class Board private constructor(
    val squares: IntArray,
    var turn: Boolean,
    var castling: Int,          // bits: 1 K, 2 Q, 4 k, 8 q
    var epSquare: Int,          // -1 si no hay
    var halfmove: Int,
    var fullmove: Int,
) {
    private class Undo(val move: Move, val squares: IntArray, val castling: Int, val ep: Int,
                       val halfmove: Int, val fullmove: Int)

    private val undo = ArrayList<Undo>()
    val moveStack: List<Move> get() = undo.map { it.move }
    private val keys = ArrayList<String>()   // claves de posición para la repetición
    var root: Board? = null                   // posición inicial de la partida (para el PGN)
        private set

    companion object {
        fun start() = fromFen(STARTING_FEN)

        fun fromFen(fen: String): Board {
            val parts = fen.trim().split(Regex("\\s+"))
            val sq = placementToSquares(parts[0])
            val turn = parts.getOrElse(1) { "w" } == "w"
            var c = 0
            val cs = parts.getOrElse(2) { "-" }
            if ('K' in cs) c = c or 1
            if ('Q' in cs) c = c or 2
            if ('k' in cs) c = c or 4
            if ('q' in cs) c = c or 8
            val ep = parts.getOrElse(3) { "-" }.let { if (it == "-") -1 else parseSquare(it) }
            val b = Board(sq, turn, c, ep, parts.getOrElse(4) { "0" }.toInt(), parts.getOrElse(5) { "1" }.toInt())
            b.root = b.copyState()
            b.keys.add(b.positionKey())
            return b
        }

        fun placementToSquares(placement: String): IntArray {
            val sq = IntArray(64)
            val rows = placement.split("/")
            require(rows.size == 8) { "la colocación debe tener 8 filas" }
            for ((i, row) in rows.withIndex()) {
                val r = 7 - i
                var f = 0
                for (ch in row) {
                    if (ch.isDigit()) f += ch - '0' else {
                        require(f < 8) { "fila demasiado larga" }
                        sq[square(f, r)] = pieceFromSymbol(ch); f++
                    }
                }
                require(f == 8) { "fila de largo incorrecto" }
            }
            return sq
        }

        fun squaresToPlacement(sq: IntArray): String {
            val sb = StringBuilder()
            for (r in 7 downTo 0) {
                var empty = 0
                for (f in 0..7) {
                    val p = sq[square(f, r)]
                    if (p == 0) empty++ else {
                        if (empty > 0) { sb.append(empty); empty = 0 }
                        sb.append(pieceSymbol(p))
                    }
                }
                if (empty > 0) sb.append(empty)
                if (r > 0) sb.append('/')
            }
            return sb.toString()
        }
    }

    private fun copyState() = Board(squares.copyOf(), turn, castling, epSquare, halfmove, fullmove)

    /** Copia completa, con historia (para poder deshacer y detectar repeticiones). */
    fun copy(): Board {
        val b = copyState()
        b.undo.addAll(undo)
        b.keys.addAll(keys)
        b.root = root
        return b
    }

    fun pieceAt(sq: Int) = squares[sq]
    fun boardFen(): String = squaresToPlacement(squares)

    fun castlingFen(): String {
        val s = buildString {
            if (castling and 1 != 0) append('K'); if (castling and 2 != 0) append('Q')
            if (castling and 4 != 0) append('k'); if (castling and 8 != 0) append('q')
        }
        return s.ifEmpty { "-" }
    }

    fun fen(): String {
        val ep = if (epSquare >= 0 && hasLegalEnPassant()) squareName(epSquare) else "-"
        return "${boardFen()} ${if (turn) "w" else "b"} ${castlingFen()} $ep $halfmove $fullmove"
    }

    private fun positionKey(): String =
        "${boardFen()} ${if (turn) "w" else "b"} ${castlingFen()} ${if (epSquare >= 0 && hasLegalEnPassant()) epSquare else -1}"

    fun ply(): Int = (fullmove - 1) * 2 + (if (turn) 0 else 1)

    private fun isOwn(p: Int, white: Boolean) = if (white) p > 0 else p < 0

    fun kingSquare(white: Boolean): Int = squares.indexOfFirst { it == (if (white) KING else -KING) }

    /** ¿`sq` está atacada por piezas de `byWhite`? */
    fun isAttacked(sq: Int, byWhite: Boolean): Boolean = attackers(byWhite, sq).isNotEmpty()

    fun attackers(byWhite: Boolean, sq: Int): List<Int> {
        val out = ArrayList<Int>()
        val f = file(sq); val r = rank(sq)
        val sign = if (byWhite) 1 else -1
        // peones
        val pr = r - sign
        if (pr in 0..7) for (df in intArrayOf(-1, 1)) {
            val pf = f + df
            if (pf in 0..7 && squares[square(pf, pr)] == sign * PAWN) out.add(square(pf, pr))
        }
        for (i in 0 until 16 step 2) {
            val nf = f + KNIGHT_D[i]; val nr = r + KNIGHT_D[i + 1]
            if (nf in 0..7 && nr in 0..7 && squares[square(nf, nr)] == sign * KNIGHT) out.add(square(nf, nr))
            val kf = f + KING_D[i]; val kr = r + KING_D[i + 1]
            if (kf in 0..7 && kr in 0..7 && squares[square(kf, kr)] == sign * KING) out.add(square(kf, kr))
        }
        fun slide(dirs: IntArray, a: Int, b: Int) {
            for (i in dirs.indices step 2) {
                var nf = f + dirs[i]; var nr = r + dirs[i + 1]
                while (nf in 0..7 && nr in 0..7) {
                    val p = squares[square(nf, nr)]
                    if (p != 0) {
                        if (p == sign * a || p == sign * b) out.add(square(nf, nr))
                        break
                    }
                    nf += dirs[i]; nr += dirs[i + 1]
                }
            }
        }
        slide(ROOK_D, ROOK, QUEEN)
        slide(BISHOP_D, BISHOP, QUEEN)
        return out
    }

    /** Casillas que ataca la pieza de `sq` (para horquillas). */
    fun attacks(sq: Int): List<Int> {
        val p = squares[sq]
        if (p == 0) return emptyList()
        val t = kotlin.math.abs(p); val f = file(sq); val r = rank(sq)
        val out = ArrayList<Int>()
        when (t) {
            PAWN -> { val nr = r + (if (p > 0) 1 else -1)
                if (nr in 0..7) for (df in intArrayOf(-1, 1)) if (f + df in 0..7) out.add(square(f + df, nr)) }
            KNIGHT, KING -> { val d = if (t == KNIGHT) KNIGHT_D else KING_D
                for (i in 0 until 16 step 2) { val nf = f + d[i]; val nr = r + d[i + 1]
                    if (nf in 0..7 && nr in 0..7) out.add(square(nf, nr)) } }
            else -> {
                val dirs = when (t) { ROOK -> ROOK_D; BISHOP -> BISHOP_D; else -> ROOK_D + BISHOP_D }
                for (i in dirs.indices step 2) {
                    var nf = f + dirs[i]; var nr = r + dirs[i + 1]
                    while (nf in 0..7 && nr in 0..7) {
                        out.add(square(nf, nr))
                        if (squares[square(nf, nr)] != 0) break
                        nf += dirs[i]; nr += dirs[i + 1]
                    }
                }
            }
        }
        return out
    }

    fun isCheck(): Boolean { val k = kingSquare(turn); return k >= 0 && isAttacked(k, !turn) }

    private fun pseudoMoves(): List<Move> {
        val out = ArrayList<Move>(64)
        val us = turn
        for (sq in 0..63) {
            val p = squares[sq]
            if (p == 0 || !isOwn(p, us)) continue
            val t = kotlin.math.abs(p); val f = file(sq); val r = rank(sq)
            when (t) {
                PAWN -> {
                    val dir = if (us) 1 else -1
                    val startR = if (us) 1 else 6
                    val lastR = if (us) 7 else 0
                    fun add(to: Int) {
                        if (rank(to) == lastR) for (pr in intArrayOf(QUEEN, ROOK, BISHOP, KNIGHT)) out.add(Move(sq, to, pr))
                        else out.add(Move(sq, to))
                    }
                    val one = square(f, r + dir)
                    if (r + dir in 0..7 && squares[one] == 0) {
                        add(one)
                        val two = square(f, r + 2 * dir)
                        if (r == startR && squares[two] == 0) out.add(Move(sq, two))
                    }
                    for (df in intArrayOf(-1, 1)) {
                        val nf = f + df
                        if (nf !in 0..7 || r + dir !in 0..7) continue
                        val to = square(nf, r + dir)
                        val q = squares[to]
                        if ((q != 0 && !isOwn(q, us)) || to == epSquare) add(to)
                    }
                }
                KNIGHT, KING -> {
                    val d = if (t == KNIGHT) KNIGHT_D else KING_D
                    for (i in 0 until 16 step 2) {
                        val nf = f + d[i]; val nr = r + d[i + 1]
                        if (nf in 0..7 && nr in 0..7) {
                            val q = squares[square(nf, nr)]
                            if (q == 0 || !isOwn(q, us)) out.add(Move(sq, square(nf, nr)))
                        }
                    }
                    if (t == KING) castleMoves(sq, out)
                }
                else -> {
                    val dirs = when (t) { ROOK -> ROOK_D; BISHOP -> BISHOP_D; else -> ROOK_D + BISHOP_D }
                    for (i in dirs.indices step 2) {
                        var nf = f + dirs[i]; var nr = r + dirs[i + 1]
                        while (nf in 0..7 && nr in 0..7) {
                            val q = squares[square(nf, nr)]
                            if (q == 0) out.add(Move(sq, square(nf, nr))) else {
                                if (!isOwn(q, us)) out.add(Move(sq, square(nf, nr)))
                                break
                            }
                            nf += dirs[i]; nr += dirs[i + 1]
                        }
                    }
                }
            }
        }
        return out
    }

    private fun castleMoves(k: Int, out: MutableList<Move>) {
        val us = turn
        val home = if (us) 4 else 60
        if (k != home || isAttacked(home, !us)) return
        val (kBit, qBit) = if (us) 1 to 2 else 4 to 8
        val rookP = if (us) ROOK else -ROOK
        if (castling and kBit != 0 && squares[home + 3] == rookP && squares[home + 1] == 0 && squares[home + 2] == 0 &&
            !isAttacked(home + 1, !us) && !isAttacked(home + 2, !us)) out.add(Move(home, home + 2))
        if (castling and qBit != 0 && squares[home - 4] == rookP && squares[home - 1] == 0 && squares[home - 2] == 0 &&
            squares[home - 3] == 0 && !isAttacked(home - 1, !us) && !isAttacked(home - 2, !us)) out.add(Move(home, home - 2))
    }

    fun legalMoves(): List<Move> {
        val out = ArrayList<Move>()
        val us = turn
        for (m in pseudoMoves()) {
            pushUnchecked(m)
            val k = kingSquare(us)
            if (k >= 0 && !isAttacked(k, !us)) out.add(m)
            pop()
        }
        return out
    }

    fun isLegal(m: Move) = legalMoves().contains(m)

    fun isCapture(m: Move): Boolean = squares[m.to] != 0 || isEnPassant(m)
    fun isEnPassant(m: Move): Boolean =
        kotlin.math.abs(squares[m.from]) == PAWN && m.to == epSquare && file(m.from) != file(m.to) && squares[m.to] == 0
    fun isCastling(m: Move): Boolean = kotlin.math.abs(squares[m.from]) == KING && kotlin.math.abs(m.to - m.from) == 2

    fun hasLegalEnPassant(): Boolean {
        if (epSquare < 0) return false
        return pseudoMovesEpOnly().any { m ->
            pushUnchecked(m); val ok = kingSquare(!turn).let { it >= 0 && !isAttacked(it, turn) }; pop(); ok
        }
    }

    private fun pseudoMovesEpOnly(): List<Move> {
        val out = ArrayList<Move>()
        val dir = if (turn) 1 else -1
        val pawn = if (turn) PAWN else -PAWN
        for (df in intArrayOf(-1, 1)) {
            val f = file(epSquare) + df; val r = rank(epSquare) - dir
            if (f in 0..7 && r in 0..7 && squares[square(f, r)] == pawn) out.add(Move(square(f, r), epSquare))
        }
        return out
    }

    fun givesCheck(m: Move): Boolean { pushUnchecked(m); val c = isCheck(); pop(); return c }

    /** Juega una jugada (se asume legal). */
    fun push(m: Move) { pushUnchecked(m); keys.add(positionKey()) }

    private fun pushUnchecked(m: Move) {
        undo.add(Undo(m, squares.copyOf(), castling, epSquare, halfmove, fullmove))
        val p = squares[m.from]
        val t = kotlin.math.abs(p)
        val capture = squares[m.to] != 0
        if (t == PAWN && m.to == epSquare && file(m.from) != file(m.to) && !capture) {
            squares[m.to + (if (p > 0) -8 else 8)] = 0
        }
        squares[m.to] = if (m.promotion != 0) (if (p > 0) m.promotion else -m.promotion) else p
        squares[m.from] = 0
        if (t == KING && kotlin.math.abs(m.to - m.from) == 2) {
            if (m.to > m.from) { squares[m.from + 1] = squares[m.from + 3]; squares[m.from + 3] = 0 }
            else { squares[m.from - 1] = squares[m.from - 4]; squares[m.from - 4] = 0 }
        }
        // derechos de enroque
        fun clear(sq: Int) {
            when (sq) { 4 -> castling = castling and 3.inv(); 60 -> castling = castling and 12.inv()
                7 -> castling = castling and 1.inv(); 0 -> castling = castling and 2.inv()
                63 -> castling = castling and 4.inv(); 56 -> castling = castling and 8.inv() }
        }
        clear(m.from); clear(m.to)
        epSquare = if (t == PAWN && kotlin.math.abs(m.to - m.from) == 16) (m.from + m.to) / 2 else -1
        halfmove = if (t == PAWN || capture) 0 else halfmove + 1
        if (!turn) fullmove++
        turn = !turn
    }

    fun pop(): Move {
        val u = undo.removeAt(undo.size - 1)
        u.squares.copyInto(squares)
        castling = u.castling; epSquare = u.ep; halfmove = u.halfmove; fullmove = u.fullmove
        turn = !turn
        if (keys.size > undo.size + 1) keys.removeAt(keys.size - 1)
        return u.move
    }

    fun peek(): Move? = undo.lastOrNull()?.move

    fun isCheckmate() = isCheck() && legalMoves().isEmpty()
    fun isStalemate() = !isCheck() && legalMoves().isEmpty()

    fun isInsufficientMaterial(): Boolean {
        val pieces = squares.filter { it != 0 && kotlin.math.abs(it) != KING }
        if (pieces.isEmpty()) return true
        if (pieces.size == 1 && kotlin.math.abs(pieces[0]) in intArrayOf(KNIGHT, BISHOP)) return true
        return false
    }

    /** ¿La posición actual ya ocurrió `count` veces (contando esta)? */
    fun isRepetition(count: Int): Boolean { val k = keys.lastOrNull() ?: return false; return keys.count { it == k } >= count }

    fun isGameOver(claimDraw: Boolean = false): Boolean =
        legalMoves().isEmpty() || isInsufficientMaterial() || halfmove >= 150 || isRepetition(5) ||
            (claimDraw && (halfmove >= 100 || isRepetition(3)))

    /** "1-0", "0-1", "1/2-1/2" o "*". */
    fun result(claimDraw: Boolean = true): String = when {
        isCheckmate() -> if (turn) "0-1" else "1-0"
        isGameOver(claimDraw) -> "1/2-1/2"
        else -> "*"
    }

    /** Validez básica de la posición (como python-chess `is_valid`, lo esencial). */
    fun isValid(): Boolean {
        if (squares.count { it == KING } != 1 || squares.count { it == -KING } != 1) return false
        for (f in 0..7) if (kotlin.math.abs(squares[f]) == PAWN || kotlin.math.abs(squares[56 + f]) == PAWN) return false
        if (squares.count { it == PAWN } > 8 || squares.count { it == -PAWN } > 8) return false
        // El que NO mueve no puede estar en jaque.
        val k = kingSquare(!turn)
        return !isAttacked(k, turn)
    }

    fun san(m: Move): String {
        val p = squares[m.from]; val t = kotlin.math.abs(p)
        val sb = StringBuilder()
        if (isCastling(m)) sb.append(if (m.to > m.from) "O-O" else "O-O-O") else {
            if (t != PAWN) {
                sb.append(SYMBOLS[t])
                val others = legalMoves().filter { it.to == m.to && it.from != m.from && squares[it.from] == p }
                if (others.isNotEmpty()) {
                    val sameFile = others.any { file(it.from) == file(m.from) }
                    val sameRank = others.any { rank(it.from) == rank(m.from) }
                    when {
                        !sameFile -> sb.append('a' + file(m.from))
                        !sameRank -> sb.append('1' + rank(m.from))
                        else -> sb.append(squareName(m.from))
                    }
                }
            }
            if (isCapture(m)) { if (t == PAWN) sb.append('a' + file(m.from)); sb.append('x') }
            sb.append(squareName(m.to))
            if (m.promotion != 0) sb.append('=').append(SYMBOLS[m.promotion])
        }
        push(m)
        if (isCheckmate()) sb.append('#') else if (isCheck()) sb.append('+')
        pop()
        return sb.toString()
    }

    fun parseSan(san: String): Move {
        val clean = san.trim().trimEnd('+', '#', '!', '?')
        return legalMoves().firstOrNull { san(it).trimEnd('+', '#') == clean }
            ?: throw IllegalArgumentException("jugada ilegal: $san")
    }

    /** Partida en PGN mínimo (encabezados + jugadas). */
    fun pgn(headers: Map<String, String> = emptyMap()): String {
        val start = root?.copy() ?: start()
        val sb = StringBuilder()
        val h = LinkedHashMap(headers)
        h.putIfAbsent("Result", result())
        if (start.fen() != STARTING_FEN) { h["SetUp"] = "1"; h["FEN"] = start.fen() }
        for ((k, v) in h) sb.append("[$k \"$v\"]\n")
        sb.append('\n')
        val b = start
        for (m in moveStack) {
            if (b.turn) sb.append("${b.fullmove}. ") else if (b.moveStack.isEmpty()) sb.append("${b.fullmove}... ")
            sb.append(b.san(m)).append(' ')
            b.push(m)
        }
        sb.append(h["Result"])
        return sb.toString()
    }
}
