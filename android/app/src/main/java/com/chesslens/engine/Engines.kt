package com.chesslens.engine

import com.chesslens.core.BISHOP
import com.chesslens.core.Board
import com.chesslens.core.KING
import com.chesslens.core.KNIGHT
import com.chesslens.core.Move
import com.chesslens.core.PAWN
import com.chesslens.core.QUEEN
import com.chesslens.core.ROOK
import com.chesslens.core.mirror
import com.chesslens.review.Analysis
import com.chesslens.review.Line
import com.chesslens.review.Score
import java.io.BufferedReader
import java.io.File
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import kotlin.math.ln
import kotlin.math.max
import kotlin.math.sqrt

/** Contrato común: Stockfish y el agente RL propio son intercambiables. */
interface Engine {
    val name: String
    fun analyse(board: Board, movetimeMs: Int, multipv: Int = 2): Analysis
    /** Corta la búsqueda en curso (devuelve lo encontrado hasta ese momento). */
    fun stop() {}
    fun close() {}
}

/** Stockfish nativo (binario arm64/x86_64 empaquetado como lib), por protocolo UCI. */
class StockfishEngine(binary: File, threads: Int = 2) : Engine {
    override val name = "Stockfish"
    private val proc: Process = ProcessBuilder(binary.absolutePath).redirectErrorStream(true).start()
    private val out = OutputStreamWriter(proc.outputStream)
    private val inp = BufferedReader(InputStreamReader(proc.inputStream))
    private var multipvSet = -1

    init {
        send("uci"); waitFor("uciok")
        send("setoption name Threads value $threads")
        send("setoption name Hash value 64")
        send("isready"); waitFor("readyok")
    }

    @Volatile private var searching = false

    private fun send(cmd: String) = synchronized(out) { out.write(cmd + "\n"); out.flush() }

    override fun stop() { if (searching) runCatching { send("stop") } }
    private fun waitFor(token: String): String {
        while (true) { val l = inp.readLine() ?: error("Stockfish se cerró"); if (l.startsWith(token)) return l }
    }

    @Synchronized
    override fun analyse(board: Board, movetimeMs: Int, multipv: Int): Analysis {
        if (multipv != multipvSet) { send("setoption name MultiPV value $multipv"); multipvSet = multipv }
        send("position fen ${board.fen()}")
        send("go movetime $movetimeMs")
        searching = true
        val lines = HashMap<Int, Line>()
        var depth = 0
        while (true) {
            val l = inp.readLine() ?: error("Stockfish se cerró")
            if (l.startsWith("bestmove")) { searching = false; break }
            if (!l.startsWith("info") || " pv " !in l || " score " !in l) continue
            val t = l.split(" ")
            val k = t.indexOf("multipv").let { if (it >= 0) t[it + 1].toInt() else 1 }
            depth = t.indexOf("depth").let { if (it >= 0) t[it + 1].toInt() else depth }
            val si = t.indexOf("score")
            val score = if (t[si + 1] == "cp") Score(t[si + 2].toInt(), null, board.turn)
            else Score(0, t[si + 2].toInt(), board.turn)
            val pv = t.subList(t.indexOf("pv") + 1, t.size).map { Move.fromUci(it) }
            if (pv.isNotEmpty()) lines[k] = Line(pv[0], score, pv)
        }
        val sorted = lines.toSortedMap().values.toList()
        if (sorted.isEmpty()) {
            val m = board.legalMoves().first()
            return Analysis(listOf(Line(m, Score(0, null, board.turn), listOf(m))), 0, name)
        }
        return Analysis(sorted, depth, name)
    }

    override fun close() { runCatching { send("quit") }; proc.destroy() }
}

/** Codificación de la red (igual que `chess_overlay/rl/encoding.py`). */
object Encoding {
    const val PLANES = 18
    const val MOVES = 4096
    private val TYPES = intArrayOf(PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING)

    fun encode(board: Board, out: FloatArray, offset: Int) {
        val white = board.turn
        java.util.Arrays.fill(out, offset, offset + PLANES * 64, 0f)
        for (sq in 0..63) {
            val p = board.pieceAt(sq)
            if (p == 0) continue
            val ours = (p > 0) == white
            val s = if (white) sq else mirror(sq)
            val plane = TYPES.indexOf(kotlin.math.abs(p)) + (if (ours) 0 else 6)
            out[offset + plane * 64 + s] = 1f
        }
        val c = board.castling
        val (ok, oq, tk, tq) = if (white) listOf(c and 1, c and 2, c and 4, c and 8) else listOf(c and 4, c and 8, c and 1, c and 2)
        for ((i, v) in listOf(ok, oq, tk, tq).withIndex()) if (v != 0) java.util.Arrays.fill(out, offset + (12 + i) * 64, offset + (13 + i) * 64, 1f)
        if (board.epSquare >= 0 && board.hasLegalEnPassant()) {
            val s = if (white) board.epSquare else mirror(board.epSquare)
            out[offset + 16 * 64 + s] = 1f
        }
        java.util.Arrays.fill(out, offset + 17 * 64, offset + 18 * 64, minOf(board.halfmove, 100) / 100f)
    }

    fun moveIndex(m: Move, white: Boolean): Int {
        if (m.promotion != 0 && m.promotion != QUEEN) return -1
        val f = if (white) m.from else mirror(m.from); val t = if (white) m.to else mirror(m.to)
        return f * 64 + t
    }

    fun maskedPolicy(logits: FloatArray, offset: Int, board: Board): Pair<List<Move>, FloatArray> {
        val moves = board.legalMoves()
        val idx = moves.map { moveIndex(it, board.turn) }
        var mx = -1e9f
        for (i in idx) if (i >= 0) mx = max(mx, logits[offset + i])
        val p = FloatArray(moves.size) { k -> if (idx[k] >= 0) kotlin.math.exp(logits[offset + idx[k]] - mx) else 1e-6f }
        val s = p.sum()
        for (k in p.indices) p[k] /= s
        return moves to p
    }

    fun valueToCp(v: Float): Int {
        val p = ((v + 1) / 2).coerceIn(1e-4f, 1 - 1e-4f)
        return Math.round(ln(p / (1 - p)) / 0.00368208f)
    }
}

/** Evalúa lotes de tableros: (jugadas, priors) y valor desde el que mueve. */
fun interface Evaluator {
    fun evaluate(boards: List<Board>): List<Triple<List<Move>, FloatArray, Float>>
}

/** MCTS con PUCT (port de `chess_overlay/rl/mcts.py`). */
class Mcts(private val evaluator: Evaluator, private val cPuct: Float = 1.8f, private val fpu: Float = 0.3f) {
    class Node {
        var moves: List<Move>? = null
        lateinit var P: FloatArray; lateinit var N: FloatArray; lateinit var W: FloatArray; lateinit var VL: FloatArray
        val children = HashMap<Int, Node>()
        var terminal: Float? = null
        var value = 0f
        val expanded get() = moves != null

        fun expand(m: List<Move>, pr: FloatArray, v: Float) {
            moves = m; P = pr; N = FloatArray(m.size); W = FloatArray(m.size); VL = FloatArray(m.size); value = v
        }

        fun select(c: Float, fpu: Float): Int {
            val nSum = N.sum(); val total = nSum + VL.sum()
            val parentQ = if (nSum > 0) W.sum() / nSum else value
            var best = 0; var bestS = -Float.MAX_VALUE
            for (i in P.indices) {
                val n = N[i] + VL[i]
                val q = if (n > 0) (W[i] - VL[i]) / max(n, 1f) else parentQ - fpu
                val s = q + c * P[i] * sqrt(total + 1) / (1 + n)
                if (s > bestS) { bestS = s; best = i }
            }
            return best
        }
    }

    private fun terminalValue(b: Board): Float? {
        if (b.legalMoves().isEmpty()) return if (b.isCheck()) -1f else 0f
        if (b.isInsufficientMaterial() || b.halfmove >= 100 || b.isRepetition(2)) return 0f
        return null
    }

    fun search(board: Board, deadlineMs: Long, maxSims: Int = 4000, leaves: Int = 8, stop: () -> Boolean = { false }): Node {
        val root = Node()
        if (board.legalMoves().isEmpty()) return root
        val (m0, p0, v0) = evaluator.evaluate(listOf(board))[0]
        root.expand(m0, p0, v0)
        var done = 0
        while (done < maxSims && System.currentTimeMillis() < deadlineMs && !stop()) {
            val boards = ArrayList<Board>(); val paths = ArrayList<Pair<List<Pair<Node, Int>>, Node>>()
            repeat(leaves) {
                var node = root; val b = board.copy(); val path = ArrayList<Pair<Node, Int>>()
                while (node.terminal == null && node.expanded) {
                    val i = node.select(cPuct, fpu)
                    node.VL[i] += 1f
                    path.add(node to i)
                    b.push(node.moves!![i])
                    node = node.children.getOrPut(i) { Node().also { it.terminal = terminalValue(b) } }
                }
                val t = node.terminal
                if (t != null) backup(path, t) else { boards.add(b); paths.add(path to node) }
            }
            if (boards.isNotEmpty()) {
                val res = evaluator.evaluate(boards)
                for ((k, r) in res.withIndex()) {
                    val (path, node) = paths[k]
                    if (!node.expanded) node.expand(r.first, r.second, r.third)
                    backup(path, r.third)
                }
            }
            done += leaves
        }
        return root
    }

    private fun backup(path: List<Pair<Node, Int>>, leaf: Float) {
        var v = leaf
        for ((node, i) in path.asReversed()) {
            v = -v
            node.VL[i] = max(0f, node.VL[i] - 1); node.N[i] = node.N[i] + 1f; node.W[i] = node.W[i] + v
        }
    }

    fun bestLines(root: Node, k: Int): List<Triple<Move, Float, List<Move>>> {
        if (!root.expanded) return emptyList()
        val order = root.N.indices.sortedByDescending { root.N[it] }.take(k)
        return order.map { i ->
            val q = if (root.N[i] > 0) root.W[i] / root.N[i] else -1f
            val pv = arrayListOf(root.moves!![i])
            var node = root.children[i]
            while (node != null && node.expanded && node.N.sum() > 0 && pv.size < 8) {
                val j = node.N.indices.maxBy { node!!.N[it] }
                pv.add(node.moves!![j]); node = node.children[j]
            }
            Triple(root.moves!![i], q, pv)
        }
    }
}

/** El agente RL propio: red ONNX + MCTS. */
class RlEngine(private val evaluator: Evaluator) : Engine {
    override val name = "Agente RL (propio)"
    var lastSims = 0

    @Volatile private var token = 0
    override fun stop() { token++ }

    override fun analyse(board: Board, movetimeMs: Int, multipv: Int): Analysis {
        val mcts = Mcts(evaluator)
        val mine = token
        val root = mcts.search(board, System.currentTimeMillis() + movetimeMs, stop = { token != mine })
        lastSims = if (root.expanded) root.N.sum().toInt() else 0
        val lines = mcts.bestLines(root, max(1, multipv)).map { (m, q, pv) ->
            Line(m, Score(Encoding.valueToCp(q), null, board.turn), pv)
        }
        if (lines.isEmpty()) {
            val (moves, p, v) = evaluator.evaluate(listOf(board))[0]
            val i = p.indices.maxBy { p[it] }
            return Analysis(listOf(Line(moves[i], Score(Encoding.valueToCp(v), null, board.turn), listOf(moves[i]))), null, name)
        }
        return Analysis(lines, null, "$name ($lastSims sims)")
    }
}
