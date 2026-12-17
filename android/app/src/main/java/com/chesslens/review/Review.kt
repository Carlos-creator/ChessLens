package com.chesslens.review

import com.chesslens.core.BISHOP
import com.chesslens.core.Board
import com.chesslens.core.KING
import com.chesslens.core.KNIGHT
import com.chesslens.core.Move
import com.chesslens.core.PAWN
import com.chesslens.core.QUEEN
import com.chesslens.core.ROOK
import com.chesslens.core.rank
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.min

/** Evaluación desde el punto de vista de `pov` (true = blancas). `mate` > 0: ese bando da mate. */
data class Score(val cp: Int, val mate: Int? = null, val pov: Boolean) {
    fun relativeTo(color: Boolean): Score = if (color == pov) this else Score(-cp, mate?.let { -it }, color)

    /** Puntos esperados (0..1) para `color`, modelo de Lichess (como python-chess). */
    fun expectedPoints(color: Boolean): Double {
        if (mate == 0) return if (color == pov) 0.0 else 1.0 // pov está mateado
        val s = relativeTo(color)
        val m = s.mate
        val cp = when {
            m == null -> s.cp.toDouble()
            m > 0 -> (21 - min(10, m)) * 100.0
            else -> -(21 - min(10, -m)) * 100.0
        }
        return 1.0 / (1.0 + exp(-0.00368208 * cp))
    }

    fun whiteCp(): Int {
        if (mate == 0) return if (pov) -10000 else 10000
        val s = relativeTo(true); return s.mate?.let { if (it > 0) 10000 - it else -10000 - it } ?: s.cp
    }

    fun label(): String {
        if (mate == 0) return if (pov) "0-1" else "1-0"
        val s = relativeTo(true)
        return s.mate?.let { "M${abs(it)}".let { t -> if (it < 0) "-$t" else t } } ?: String.format("%+.1f", s.cp / 100.0)
    }

}

data class Line(val move: Move, val score: Score, val pv: List<Move> = emptyList()) {
    fun expectedPoints(color: Boolean) = score.expectedPoints(color)
}

data class Analysis(val lines: List<Line>, val depth: Int? = null, val engine: String = "") {
    val best: Line get() = lines[0]
}

enum class MoveClass(val label: String, val symbol: String, val color: Int) {
    BRILLIANT("Brillante", "!!", 0xFF1BACA6.toInt()),
    GREAT("Genial", "!", 0xFF5B8BB0.toInt()),
    BEST("Mejor", "★", 0xFF22A247.toInt()),
    EXCELLENT("Excelente", "👍", 0xFF5CB338.toInt()),
    GOOD("Buena", "✓", 0xFF77915F.toInt()),
    BOOK("Libro", "📖", 0xFFA88865.toInt()),
    FORCED("Forzada", "→", 0xFF6E8E78.toInt()),
    TRICKY("Engañosa", "!?", 0xFF8E44AD.toInt()),
    INACCURACY("Imprecisión", "?!", 0xFFF7C631.toInt()),
    MISTAKE("Error", "?", 0xFFFF8F1C.toInt()),
    MISS("Omisión", "✕", 0xFFFF6B8A.toInt()),
    BLUNDER("Error grave", "??", 0xFFE3342F.toInt());

    companion object {
        val DISPLAY_ORDER = listOf(BRILLIANT, GREAT, BEST, EXCELLENT, GOOD, TRICKY, BOOK, FORCED, INACCURACY, MISTAKE, MISS, BLUNDER)
        val THRESHOLDS = listOf(0.02 to EXCELLENT, 0.05 to GOOD, 0.10 to INACCURACY, 0.20 to MISTAKE, 1.01 to BLUNDER)
    }
}

data class MoveReview(
    val ply: Int, val color: Boolean, val move: Move, val san: String, var cls: MoveClass,
    val epBefore: Double, val epAfter: Double, val bestMove: Move?, val bestSan: String?,
    val scoreAfter: Score?, var motifs: Set<String> = emptySet(),
) {
    val epLoss: Double get() = maxOf(0.0, epBefore - epAfter)
    val moveNumber: Int get() = (ply + 1) / 2
    val accuracy: Double get() = (103.1668 * exp(-0.04354 * epLoss * 100) - 3.1669).coerceIn(0.0, 100.0)
}

object Motifs {
    val VALUE = intArrayOf(0, 1, 3, 3, 5, 9, 100)

    private fun type(p: Int) = abs(p)

    /** Static Exchange Evaluation en `square` para el bando que mueve. */
    fun see(board: Board, square: Int): Int {
        val target = board.pieceAt(square)
        if (target == 0) return 0
        val b = board.copy()
        val sq = b.squares
        val gains = ArrayList<Int>()
        var side = b.turn
        var onSquare = VALUE[type(target)]
        while (true) {
            val attackers = b.attackers(side, square).filter { sq[it] != 0 }
            if (attackers.isEmpty()) break
            val frm = attackers.minBy { VALUE[type(sq[it])] }
            gains.add(onSquare)
            val mover = sq[frm]; sq[frm] = 0; sq[square] = mover
            onSquare = VALUE[type(mover)]
            if (type(mover) == KING && b.attackers(!side, square).isNotEmpty()) { gains.removeAt(gains.size - 1); break }
            side = !side
        }
        var total = 0
        for (g in gains.reversed()) total = maxOf(0, g - total)
        return total
    }

    private fun passed(board: Board): Board {
        val f = board.fen().split(" ").toMutableList()
        f[1] = if (board.turn) "b" else "w"; f[3] = "-"
        return Board.fromFen(f.joinToString(" "))
    }

    fun hangingPieces(after: Board, color: Boolean): List<Pair<Int, Int>> {
        val out = ArrayList<Pair<Int, Int>>()
        for (sq in 0..63) {
            val p = after.pieceAt(sq)
            if (p == 0 || (p > 0) != color || type(p) == KING) continue
            val g = see(after, sq)
            if (g >= 1) out.add(sq to g)
        }
        return out.sortedBy { -it.second }
    }

    fun isSacrifice(board: Board, move: Move, minLoss: Int = 2): Boolean {
        val piece = board.pieceAt(move.from)
        if (piece == 0 || type(piece) == PAWN || type(piece) == KING) return false
        val captured = board.pieceAt(move.to)
        var gainNow = if (captured != 0) VALUE[type(captured)] else 0
        if (board.isEnPassant(move)) gainNow = 1
        val after = board.copy(); after.push(move)
        if (after.isCheckmate()) return false
        val lost = see(after, move.to)
        val color = piece > 0
        val beforeHanging = if (!board.isCheck()) hangingPieces(passed(board), color).map { it.first }.toSet() else emptySet()
        val newly = hangingPieces(after, color).filter { it.first != move.to && it.first !in beforeHanging }.map { it.second }
        return (listOf(lost) + newly).max() - gainNow >= minLoss
    }

    fun forkTargets(board: Board, move: Move): List<Int> {
        val after = board.copy(); after.push(move)
        val mover = after.pieceAt(move.to)
        if (mover == 0) return emptyList()
        val color = mover > 0
        val targets = after.attacks(move.to).filter { sq ->
            val p = after.pieceAt(sq)
            p != 0 && (p > 0) != color && type(p) != PAWN &&
                (type(p) == KING || VALUE[type(p)] > VALUE[type(mover)] || after.attackers(p > 0, sq).isEmpty())
        }
        return if (targets.size >= 2) targets else emptyList()
    }

    fun threatensMate(board: Board, move: Move): Boolean {
        val after = board.copy(); after.push(move)
        if (after.isCheck() || after.isGameOver()) return false
        val p = passed(after)
        for (m in p.legalMoves()) { p.push(m); val mate = p.isCheckmate(); p.pop(); if (mate) return true }
        return false
    }

    fun isRetreat(board: Board, move: Move): Boolean {
        if (board.isCapture(move) || board.givesCheck(move)) return false
        val d = rank(move.to) - rank(move.from)
        return if (board.turn) d < 0 else d > 0
    }

    fun isSimpleRecapture(board: Board, move: Move): Boolean {
        val last = board.peek() ?: return false
        return board.isCapture(move) && last.to == move.to
    }

    fun tacticalKind(board: Board, move: Move): Set<String> {
        val k = HashSet<String>()
        if (isSacrifice(board, move)) k.add("sacrificio")
        if (forkTargets(board, move).isNotEmpty()) k.add("horquilla")
        if (threatensMate(board, move)) k.add("amenaza_mate")
        if (board.givesCheck(move)) k.add("jaque")
        return k
    }

    @Suppress("unused") private val keep = listOf(KNIGHT, BISHOP, ROOK, QUEEN)
}

/** Repertorio mínimo de aperturas (el mismo de la versión de PC). */
object OpeningBook {
    private val LINES = """
e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O
e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d4 exd4 cxd4 Bb4+
e4 e5 Nf3 Nc6 Bc4 Nf6 d3 Be7 O-O O-O
e4 e5 Nf3 Nc6 d4 exd4 Nxd4 Nf6 Nxc6 bxc6
e4 e5 Nf3 Nf6 Nxe5 d6 Nf3 Nxe4 d4 d5
e4 e5 Nf3 d6 d4 Nf6 Nc3 Nbd7
e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be3 e5
e4 c5 Nf3 Nc6 d4 cxd4 Nxd4 Nf6 Nc3 e5 Ndb5 d6
e4 c5 Nf3 e6 d4 cxd4 Nxd4 Nc6 Nc3 Qc7
e4 c5 Nc3 Nc6 g3 g6 Bg2 Bg7
e4 e6 d4 d5 Nc3 Nf6 Bg5 Be7 e5 Nfd7
e4 e6 d4 d5 e5 c5 c3 Nc6 Nf3 Qb6
e4 c6 d4 d5 Nc3 dxe4 Nxe4 Bf5 Ng3 Bg6
e4 c6 d4 d5 e5 Bf5 Nf3 e6
e4 d5 exd5 Qxd5 Nc3 Qa5 d4 Nf6
e4 d6 d4 Nf6 Nc3 g6 f4 Bg7
e4 Nf6 e5 Nd5 d4 d6 Nf3 g6
d4 d5 c4 e6 Nc3 Nf6 Bg5 Be7 e3 O-O Nf3 Nbd7
d4 d5 c4 c6 Nf3 Nf6 Nc3 dxc4 a4 Bf5
d4 d5 c4 dxc4 Nf3 Nf6 e3 e6 Bxc4 c5
d4 d5 Bf4 Nf6 e3 e6 Nf3 c5 c3 Nc6
d4 d5 Nf3 Nf6 e3 e6 Bd3 c5 c3 Nc6
d4 Nf6 c4 e6 Nc3 Bb4 e3 O-O Bd3 d5
d4 Nf6 c4 e6 Nf3 b6 g3 Ba6
d4 Nf6 c4 g6 Nc3 Bg7 e4 d6 Nf3 O-O Be2 e5
d4 Nf6 c4 g6 Nc3 d5 cxd5 Nxd5 e4 Nxc3 bxc3 Bg7
d4 Nf6 c4 c5 d5 e6 Nc3 exd5 cxd5 d6
d4 Nf6 Bf4 g6 e3 Bg7 Nf3 O-O
d4 f5 g3 Nf6 Bg2 g6 Nf3 Bg7
c4 e5 Nc3 Nf6 Nf3 Nc6 g3 d5
c4 Nf6 Nc3 e5 Nf3 Nc6 g3 Bb4
Nf3 d5 g3 Nf6 Bg2 c6 O-O Bg4
Nf3 Nf6 c4 g6 Nc3 Bg7 e4 d6
"""
    private val known: Set<String> by lazy {
        val s = HashSet<String>()
        for (line in LINES.trim().lines()) {
            val b = Board.start()
            for (san in line.trim().split(" ")) {
                val m = b.parseSan(san)
                s.add(key(b) + " " + m.uci())
                b.push(m)
            }
        }
        s
    }

    private fun key(b: Board) = b.fen().split(" ").take(4).joinToString(" ")

    fun isBook(board: Board, move: Move): Boolean = board.ply() < 24 && (key(board) + " " + move.uci()) in known
}

object Classifier {
    private const val EPS = 0.001

    fun terminalAnalysis(board: Board): Analysis {
        val score = if (board.isCheckmate()) Score(0, 0, board.turn) else Score(0, null, true)
        return Analysis(listOf(Line(Move(0, 0), score)), 0, "terminal")
    }

    /** ✨ Entre las líneas del motor, una jugada que sería Brillante con los mismos criterios del
     *  análisis: sacrificio que no pierde frente a la mejor (≤ 2 %), deja bien al que mueve (≥ 50 %)
     *  y no es una posición ya ganada de cualquier forma. */
    fun findBrilliant(board: Board, analysis: Analysis, tactical: (Board, Move) -> Set<String> = Motifs::tacticalKind): Line? {
        if (analysis.lines.isEmpty()) return null
        val mover = board.turn
        val epBest = analysis.best.expectedPoints(mover)
        val legal = board.legalMoves()
        for (line in analysis.lines) {
            if (line.move !in legal) continue
            val ep = line.expectedPoints(mover)
            if (epBest - ep > 0.02 || ep < 0.5) continue
            val others = analysis.lines.filter { it.move != line.move }.map { it.expectedPoints(mover) }
            if (others.isNotEmpty() && others.max() >= 0.90) continue
            if ("sacrificio" in tactical(board, line.move)) return line
        }
        return null
    }

    fun classify(board: Board, move: Move, before: Analysis, after: Analysis, prev: MoveReview?): MoveReview {
        val mover = board.turn
        val san = board.san(move)
        val best = before.best
        val epBest = best.expectedPoints(mover)
        var epPlayed = after.best.score.expectedPoints(mover)
        if (move == best.move) epPlayed = epBest
        val loss = maxOf(0.0, epBest - epPlayed)
        val alt = before.lines.firstOrNull { it.move != move }
        val epAlt = alt?.expectedPoints(mover)
        val legal = board.legalMoves()
        val review = MoveReview(
            board.ply() + 1, mover, move, san, MoveClass.GOOD, epBest, epPlayed, best.move,
            if (best.move in legal) board.san(best.move) else null, after.best.score,
        )
        if (legal.size == 1) { review.cls = MoveClass.FORCED; return review }
        if (OpeningBook.isBook(board, move)) { review.cls = MoveClass.BOOK; return review }
        if (board.givesCheck(move)) {
            val b = board.copy(); b.push(move)
            if (b.isCheckmate()) { review.cls = MoveClass.BEST; return review }
        }
        val base = if (move == best.move || loss <= EPS) MoveClass.BEST
        else MoveClass.THRESHOLDS.first { loss <= it.first }.second
        review.cls = base
        val kinds = Motifs.tacticalKind(board, move)
        review.motifs = kinds
        if (loss <= 0.02 && "sacrificio" in kinds && epPlayed >= 0.5 && (epAlt == null || epAlt < 0.90)) {
            review.cls = MoveClass.BRILLIANT; return review
        }
        if (loss <= 0.02 && epAlt != null) {
            val onlyMove = epPlayed - epAlt >= 0.15
            val punished = prev != null && prev.cls in setOf(MoveClass.MISTAKE, MoveClass.BLUNDER) &&
                epPlayed >= 0.75 && epPlayed - epAlt >= 0.10
            if (onlyMove || punished) { review.cls = MoveClass.GREAT; return review }
        }
        if (base in setOf(MoveClass.INACCURACY, MoveClass.MISTAKE, MoveClass.BLUNDER) && prev != null &&
            prev.cls in setOf(MoveClass.MISTAKE, MoveClass.BLUNDER, MoveClass.MISS) && epBest >= 0.75 && epPlayed < 0.65) {
            review.cls = MoveClass.MISS; return review
        }
        if (base == MoveClass.GOOD || base == MoveClass.INACCURACY) {
            val threat = kinds.intersect(setOf("sacrificio", "horquilla", "amenaza_mate"))
            if (threat.isNotEmpty() && !Motifs.isRetreat(board, move) && !Motifs.isSimpleRecapture(board, move)) {
                val bestKinds = if (best.move in legal) Motifs.tacticalKind(board, best.move) else emptySet()
                if (threat.intersect(bestKinds).isEmpty() && replyIsNarrow(after, !mover)) {
                    review.cls = MoveClass.TRICKY; return review
                }
            }
        }
        return review
    }

    private fun replyIsNarrow(after: Analysis, replier: Boolean, gap: Double = 0.10): Boolean {
        if (after.lines.size < 2) return after.lines.size == 1
        return after.lines[0].expectedPoints(replier) - after.lines[1].expectedPoints(replier) >= gap
    }
}

/** Revisión en vivo: clasifica cada jugada con el análisis anterior y el nuevo. */
class LiveReviewer {
    private var prevBoard: Board? = null
    private var prevAnalysis: Analysis? = null
    private var lastReview: MoveReview? = null
    val reviews = ArrayList<MoveReview>()

    fun reset() { prevBoard = null; prevAnalysis = null; lastReview = null; reviews.clear() }

    fun onPosition(board: Board, analysis: Analysis, move: Move?): MoveReview? {
        var out: MoveReview? = null
        val pb = prevBoard; val pa = prevAnalysis
        val follows = move != null && pb != null && move in pb.legalMoves() &&
            pb.copy().also { it.push(move) }.boardFen() == board.boardFen()
        if (follows && pa != null && pa.lines.isNotEmpty()) {
            out = Classifier.classify(pb!!, move!!, pa, analysis, lastReview)
            lastReview = out
            reviews.add(out)
        }
        prevBoard = board.copy(); prevAnalysis = analysis
        return out
    }
}
