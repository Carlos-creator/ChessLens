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

class FrameResult(
    val board: Board,
    val analysis: Analysis?,
    val review: MoveReview?,
    val newGame: Boolean,
    val status: String = "",
    val flipped: Boolean,
    val visionMs: Long = 0,
    val engineMs: Long = 0,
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
    fun analyse(obs: Observation, ms: Int): FrameResult {
        if (obs.hidden) return FrameResult(obs.board, null, null, false, obs.status, obs.flipped, obs.visionMs)
        val board = obs.board
        val t0 = System.currentTimeMillis()
        val analysis = if (board.isGameOver(claimDraw = true)) Classifier.terminalAnalysis(board)
        else engine.analyse(board, ms, 2)
        val t1 = System.currentTimeMillis()
        val review = synchronized(reviewLock) { reviewer.onPosition(board, analysis, obs.move) }
        if (board.isGameOver(claimDraw = true) && board.moveStack.isNotEmpty()) onGameSaved(board, reviewsSnapshot())
        return FrameResult(board, analysis, review, obs.newGame, obs.status, obs.flipped, obs.visionMs, t1 - t0)
    }

    /** Versión de una sola llamada (visión + motor), usada en las pruebas. */
    fun step(img: Rgb): FrameResult? {
        val obs = observe(img) ?: return null
        if (!obs.analyse) return FrameResult(obs.board, null, null, obs.newGame, obs.status, obs.flipped, obs.visionMs)
        return analyse(obs, movetimeMs)
    }
}
