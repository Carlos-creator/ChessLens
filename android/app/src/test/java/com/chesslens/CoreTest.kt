package com.chesslens

import com.chesslens.core.Board
import com.chesslens.core.GameTracker
import com.chesslens.core.Move
import com.chesslens.core.STARTING_BOARD_FEN
import com.chesslens.review.Analysis
import com.chesslens.review.Classifier
import com.chesslens.review.Line
import com.chesslens.review.MoveClass
import com.chesslens.review.Score
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CoreTest {
    private fun perft(b: Board, d: Int): Long {
        if (d == 0) return 1
        var n = 0L
        for (m in b.legalMoves()) { b.push(m); n += perft(b, d - 1); b.pop() }
        return n
    }

    @Test fun perftStart() {
        val b = Board.start()
        assertEquals(20L, perft(b, 1)); assertEquals(400L, perft(b, 2)); assertEquals(8902L, perft(b, 3))
        assertEquals(197281L, perft(b, 4))
    }

    @Test fun perftKiwipete() { // enroques, al paso, promociones y clavadas
        val b = Board.fromFen("r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1")
        assertEquals(48L, perft(b, 1)); assertEquals(2039L, perft(b, 2)); assertEquals(97862L, perft(b, 3))
    }

    @Test fun perftPosition3() {
        val b = Board.fromFen("8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1")
        assertEquals(14L, perft(b, 1)); assertEquals(191L, perft(b, 2)); assertEquals(2812L, perft(b, 3)); assertEquals(43238L, perft(b, 4))
    }

    @Test fun operaGameSanAndMate() {
        val sans = "e4 e5 Nf3 d6 d4 Bg4 dxe5 Bxf3 Qxf3 dxe5 Bc4 Nf6 Qb3 Qe7 Nc3 c6 Bg5 b5 Nxb5 cxb5 Bxb5+ Nbd7 O-O-O Rd8 Rxd7 Rxd7 Rd1 Qe6 Bxd7+ Nxd7 Qb8+ Nxb8 Rd8#"
        val b = Board.start()
        for (s in sans.split(" ")) { val m = b.parseSan(s); assertEquals(s, b.san(m)); b.push(m) }
        assertTrue(b.isCheckmate()); assertEquals("1-0", b.result())
        assertTrue(b.pgn().contains("17. Rd8#"))
    }

    @Test fun trackerFollowsMovesAndIgnoresNoise() {
        var t = 0L
        val tr = GameTracker(clock = { t })
        assertTrue(tr.update(STARTING_BOARD_FEN).newGame)
        val b = Board.start(); b.push(Move.fromUci("e2e4"))
        val u = tr.update(b.boardFen())
        assertEquals(Move.fromUci("e2e4"), u.move); assertFalse(tr.board!!.turn)
        // una casilla mal leída: no cambia nada
        val noisy = b.boardFen().replaceFirst("p", "n")
        assertFalse(tr.update(noisy).changed)
        // lectura imposible pasajera: se ignora
        assertFalse(tr.update("8/8/8/8/8/8/8/8").changed)
        t += 5000
        assertFalse(tr.update("8/8/8/8/8/8/8/8").newGame) // sin reyes: nunca se acepta
    }

    @Test fun blunderAndTrickyClassification() {
        // Blancas regalan la dama: Error grave.
        val b = Board.fromFen("rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2")
        val good = Move.fromUci("g1f3"); val bad = Move.fromUci("d1h5")
        val before = Analysis(listOf(Line(good, Score(30, null, true)), Line(bad, Score(-20, null, true))))
        val afterBad = Analysis(listOf(Line(Move.fromUci("g7g6"), Score(-900, null, true))))
        val r = Classifier.classify(b, bad, before, afterBad, null)
        assertEquals(MoveClass.BLUNDER, r.cls)
        val afterGood = Analysis(listOf(Line(Move.fromUci("b8c6"), Score(30, null, true))))
        assertEquals(MoveClass.BOOK, Classifier.classify(b, good, before, afterGood, null).cls)
    }

    @Test fun mateScores() {
        val s = Score(0, 3, true)
        assertTrue(s.expectedPoints(true) > 0.95); assertTrue(s.expectedPoints(false) < 0.05)
        val mated = Classifier.terminalAnalysis(Board.fromFen("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3"))
        assertEquals(0.0, mated.best.score.expectedPoints(true), 1e-9)
        assertEquals(1.0, mated.best.score.expectedPoints(false), 1e-9)
    }
}

class BrilliantTest {
    private fun line(b: com.chesslens.core.Board, uci: String, cp: Int) =
        com.chesslens.review.Line(com.chesslens.core.Move.fromUci(uci), com.chesslens.review.Score(cp, null, b.turn))

    @org.junit.Test fun findsSoundSacrificeOnly() {
        val b = com.chesslens.core.Board.start()
        val sac: (com.chesslens.core.Board, com.chesslens.core.Move) -> Set<String> = { _, m -> if (m.uci() == "g1f3") setOf("sacrificio") else emptySet() }
        val ok = com.chesslens.review.Analysis(listOf(line(b, "e2e4", 60), line(b, "g1f3", 50)), 10, "t")
        org.junit.Assert.assertEquals("g1f3", com.chesslens.review.Classifier.findBrilliant(b, ok, sac)?.move?.uci())
        val bad = com.chesslens.review.Analysis(listOf(line(b, "e2e4", 60), line(b, "g1f3", -150)), 10, "t")
        org.junit.Assert.assertNull(com.chesslens.review.Classifier.findBrilliant(b, bad, sac))
        val won = com.chesslens.review.Analysis(listOf(line(b, "e2e4", 900), line(b, "g1f3", 890)), 10, "t")
        org.junit.Assert.assertNull(com.chesslens.review.Classifier.findBrilliant(b, won, sac))
    }
}
