package com.chesslens.app

import com.chesslens.core.Board
import com.chesslens.core.GameTracker
import com.chesslens.core.Move
import com.chesslens.core.TrackUpdate
import com.chesslens.engine.Engine
import com.chesslens.review.Analysis
import com.chesslens.review.Classifier
import com.chesslens.review.LiveReviewer
import com.chesslens.review.MoveReview
import com.chesslens.vision.BoardGeometry
import com.chesslens.vision.Rgb
import com.chesslens.vision.TemplateClassifier
import com.chesslens.vision.backRankPawns

/** Casilla a casilla (64 símbolos, '.' vacía) de una colocación FEN. */
internal fun expandPlacement(placement: String): String {
    val sb = StringBuilder(64)
    for (c in placement) when {
        c == '/' -> {}
        c.isDigit() -> repeat(c - '0') { sb.append('.') }
        else -> sb.append(c)
    }
    return sb.toString()
}

/**
 * Lectura con un rey de menos o de más (jaque resaltado en rojo, una pieza arrastrada con el dedo,
 * algo que tapa una casilla): si se parece a la posición actual o a una jugada legal desde ella en
 * a lo más 2 casillas, se toma esa posición. Así no se "pierde" el tablero por un detalle.
 */
internal fun repairPlacement(placement: String, board: Board?): String? {
    if (board == null) return null
    val seen = expandPlacement(placement)
    if (seen.length != 64) return null
    fun diff(fen: String): Int { val e = expandPlacement(fen); var d = 0; for (i in 0 until 64) if (e[i] != seen[i]) d++; return d }
    val current = board.boardFen()
    var best = current; var bestD = diff(current); var tie = false
    for (m in board.legalMoves()) {
        board.push(m); val f = board.boardFen(); board.pop()
        val d = diff(f)
        if (d < bestD) { best = f; bestD = d; tie = false } else if (d == bestD && f != best) tie = true
    }
    return if (bestD <= 2 && !(tie && best != current)) best else null
}

class FrameResult(
    val board: Board,
    val analysis: Analysis?,
    val review: MoveReview?,
    val newGame: Boolean,
    val status: String = "",
    val flipped: Boolean,
    val visionMs: Long = 0,
    val engineMs: Long = 0,
    val brilliant: com.chesslens.review.Line? = null, // ✨ jugada Brillante disponible
)

/** Lo que se vio en el tablero (rápido, sin motor). `analyse` = hay una posición nueva que analizar. */
class Observation(
    val board: Board,
    val move: Move?,
    val newGame: Boolean,
    val status: String,
    val flipped: Boolean,
    val analyse: Boolean,
    val hidden: Boolean = false,
    val visionMs: Long = 0,
)

/**
 * Captura del tablero -> colocación -> partida -> análisis -> clasificación en vivo.
 * La visión (`observe`) y el motor (`analyse`) van separados: la app ve la jugada al instante
 * y el motor piensa aparte, pudiendo cortarse si la posición vuelve a cambiar.
 */
class Pipeline(
    private val classifier: TemplateClassifier,
    geometry: BoardGeometry,
    var engine: Engine,
    var movetimeMs: Int = 1000,
    private val stableFrames: Int = 2,
    private val onGameSaved: (Board, List<MoveReview>) -> Unit = { _, _ -> },
) {
    var geometry = geometry
        private set
    val tracker = GameTracker()
    val reviewer = LiveReviewer()
    private var candidate: String? = null
    private var candidateCount = 0
    private var hiddenShown = false
    @Volatile private var force = false
    @Volatile private var joinTurn: Boolean? = null
    @Volatile private var joinRequested = false
    private val reviewLock = Any()

    /** El tablero se movió: nueva ubicación, misma partida y mismas piezas aprendidas. */
    /** ¿Lo que se ve en esta imagen calza con la partida en curso (o con una jugada desde ella)? */
    fun matchesGame(placement: String): Boolean {
        val b = tracker.board ?: return true
        return repairPlacement(placement, b.copy()) != null || placement == b.boardFen()
    }

    /** Última colocación leída tal cual (para el diagnóstico). */
    @Volatile var lastPlacement = ""

    fun setGeometry(g: BoardGeometry) { geometry = g; candidate = null; candidateCount = 0; hiddenShown = false; force = true }

    /** Une la app a una partida en curso. `turn` null = deducir por el resaltado. */
    fun joinNow(turn: Boolean?) { joinRequested = true; joinTurn = turn; force = true }

    fun flipTurn() { tracker.flipTurn(); synchronized(reviewLock) { reviewer.reset() }; force = true }

    fun currentGame(): Board? = tracker.board?.takeIf { it.moveStack.isNotEmpty() }

    fun reviewsSnapshot(): List<MoveReview> = synchronized(reviewLock) { reviewer.reviews.toList() }

    /** Lee el tablero y actualiza la partida. Devuelve null si no hay nada nuevo. */
    fun observe(img: Rgb): Observation? {
        val t0 = System.currentTimeMillis()
        var cls = classifier.classify(img, geometry.flipped)
        var placement = cls.placementFen()
        lastPlacement = placement
        var note = ""
        if (backRankPawns(placement) > 0) {
            val alt = classifier.classify(img, !geometry.flipped)
            val altFen = alt.placementFen()
            if (backRankPawns(altFen) == 0 && altFen.count { it == 'K' } == 1 && altFen.count { it == 'k' } == 1) {
                geometry = geometry.withFlipped(!geometry.flipped)
                cls = alt; placement = altFen
                tracker.reset(); candidate = null; candidateCount = 0
                note = "Tablero girado detectado: ajusté la orientación."
            }
        }
        val ms = System.currentTimeMillis() - t0
        if (placement.count { it == 'K' } != 1 || placement.count { it == 'k' } != 1) {
            repairPlacement(placement, tracker.board?.copy())?.let { placement = it }
        }
        if (placement.count { it == 'K' } != 1 || placement.count { it == 'k' } != 1) {
            candidate = null; candidateCount = 0
            if (hiddenShown) return null
            hiddenShown = true
            val last = tracker.board?.copy() ?: Board.start()
            return Observation(last, null, false, "No veo el tablero: ¿lo tapa algo o se movió?", geometry.flipped,
                analyse = true, hidden = true, visionMs = ms)
        }
        if (hiddenShown) force = true // al volver a ver el tablero, redibujar la sugerencia
        hiddenShown = false
        if (placement == candidate) candidateCount++ else { candidate = placement; candidateCount = 1 }
        if (candidateCount < stableFrames && !force) return null

        val before = currentGame()
        val upd = if (joinRequested) {
            joinRequested = false
            val turn = joinTurn ?: cls.lastMover()?.let { !it } ?: true
            val b = tracker.join(placement, turn)
            TrackUpdate(b, null, true, true, "Unido a la partida en curso (turno de ${if (turn) "blancas" else "negras"})")
        } else tracker.update(placement, cls.lastMover())
        if (upd.newGame) {
            if (before != null) onGameSaved(before, reviewsSnapshot())
            synchronized(reviewLock) { reviewer.reset() }
        }
        val status = listOf(note, upd.status).filter { it.isNotEmpty() }.joinToString(" ")
        if (!upd.changed && !force) {
            return if (upd.status.isNotEmpty()) Observation(upd.board, null, false, status, geometry.flipped, analyse = false, visionMs = ms) else null
        }
        force = false
        val board = upd.board
        if (!board.isValid()) {
            return Observation(board, null, upd.newGame, "Posición inválida (¿pieza mal reconocida?)", geometry.flipped, analyse = false, visionMs = ms)
        }
        return Observation(board, upd.move, upd.newGame, status, geometry.flipped, analyse = true, visionMs = ms)
    }

    /** Analiza una posición observada y clasifica la jugada que llevó a ella. */
    fun analyse(obs: Observation, ms: Int, seekBrilliant: Boolean = false): FrameResult {
        if (obs.hidden) return FrameResult(obs.board, null, null, false, obs.status, obs.flipped, obs.visionMs)
        val board = obs.board
        val t0 = System.currentTimeMillis()
        val analysis = if (board.isGameOver(claimDraw = true)) Classifier.terminalAnalysis(board)
        else engine.analyse(board, ms, if (seekBrilliant) 4 else 2)
        val t1 = System.currentTimeMillis()
        val brilliant = if (seekBrilliant && !board.isGameOver(claimDraw = true)) Classifier.findBrilliant(board, analysis) else null
        val review = synchronized(reviewLock) { reviewer.onPosition(board, analysis, obs.move) }
        if (board.isGameOver(claimDraw = true) && board.moveStack.isNotEmpty()) onGameSaved(board, reviewsSnapshot())
        return FrameResult(board, analysis, review, obs.newGame, obs.status, obs.flipped, obs.visionMs, t1 - t0, brilliant)
    }

    /** Versión de una sola llamada (visión + motor), usada en las pruebas. */
    fun step(img: Rgb): FrameResult? {
        val obs = observe(img) ?: return null
        if (!obs.analyse) return FrameResult(obs.board, null, null, obs.newGame, obs.status, obs.flipped, obs.visionMs)
        return analyse(obs, movetimeMs)
    }
}
