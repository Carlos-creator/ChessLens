package com.chesslens.app

import com.chesslens.core.Board
import com.chesslens.core.GameTracker
import com.chesslens.core.Move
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

/**
 * Captura del tablero -> colocación -> partida -> análisis -> clasificación en vivo.
 * Es el mismo flujo que `chess_overlay/pipeline.py`, sin nada de Android para poder probarlo en la JVM.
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
    private var force = false
    private var joinTurn: Boolean? = null
    private var joinRequested = false

    /** Une la app a una partida en curso. `turn` null = deducir por el resaltado. */
    fun joinNow(turn: Boolean?) { joinRequested = true; joinTurn = turn; force = true }

    fun flipTurn() { tracker.flipTurn(); reviewer.reset(); force = true }

    fun currentGame(): Board? = tracker.board?.takeIf { it.moveStack.isNotEmpty() }

    fun step(img: Rgb): FrameResult? {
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
        val t1 = System.currentTimeMillis()
        if (placement.count { it == 'K' } != 1 || placement.count { it == 'k' } != 1) {
            candidate = null; candidateCount = 0
            if (hiddenShown) return null
            hiddenShown = true
            val last = tracker.board?.copy() ?: Board.start()
            return FrameResult(last, null, null, false, "No veo el tablero: ¿lo tapa algo o se movió?", geometry.flipped, t1 - t0)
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
            com.chesslens.core.TrackUpdate(b, null, true, true, "Unido a la partida en curso (turno de ${if (turn) "blancas" else "negras"})")
        } else tracker.update(placement, cls.lastMover())
        if (upd.newGame) {
            if (before != null) onGameSaved(before, reviewer.reviews.toList())
            reviewer.reset()
        }
        if (!upd.changed && !force) return null
        force = false
        val board = upd.board
        if (!board.isValid()) return FrameResult(board, null, null, upd.newGame, "Posición inválida (¿pieza mal reconocida?)", geometry.flipped, t1 - t0)
        val analysis = if (board.isGameOver(claimDraw = true)) Classifier.terminalAnalysis(board)
        else engine.analyse(board, movetimeMs, 2)
        val t2 = System.currentTimeMillis()
        val review = reviewer.onPosition(board, analysis, upd.move)
        if (board.isGameOver(claimDraw = true) && board.moveStack.isNotEmpty()) onGameSaved(board, reviewer.reviews.toList())
        val status = listOf(note, upd.status).filter { it.isNotEmpty() }.joinToString(" ")
        return FrameResult(board, analysis, review, upd.newGame, status, geometry.flipped, t1 - t0, t2 - t1)
    }

    @Suppress("unused") private fun unused(m: Move) = m
}
