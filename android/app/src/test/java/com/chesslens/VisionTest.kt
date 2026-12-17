package com.chesslens

import com.chesslens.core.Board
import com.chesslens.core.Move
import com.chesslens.core.STARTING_BOARD_FEN
import com.chesslens.core.square
import com.chesslens.vision.BoardLocator
import com.chesslens.vision.Rgb
import com.chesslens.vision.TemplateClassifier
import com.chesslens.vision.backRankPawns
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.abs
import kotlin.math.hypot

/** Tablero sintético (estilo Lichess) dibujado a mano en píxeles: cada pieza tiene una silueta distinta. */
object Render {
    private fun inside(t: Int, u: Double, v: Double): Boolean { // u,v en [-1,1] dentro de la casilla
        return when (t) {
            1 -> hypot(u, v + 0.15) < 0.32 || (v > 0.25 && v < 0.6 && abs(u) < 0.45)            // peón
            2 -> v > -0.6 && v < 0.6 && u > -0.5 && u < 0.5 && (u + 0.5) * 1.2 > -v + 0.1        // caballo
            3 -> abs(u) + abs(v + 0.05) < 0.62 || (v > 0.45 && v < 0.65 && abs(u) < 0.5)         // alfil
            4 -> (abs(u) < 0.45 && v > -0.45 && v < 0.65) && !(v < -0.25 && abs(u) < 0.12)       // torre
            5 -> hypot(u, v) < 0.62 && !(hypot(u, v - 0.1) < 0.22)                                 // dama (anillo)
            else -> (abs(u) < 0.14 && abs(v) < 0.7) || (abs(v + 0.2) < 0.14 && abs(u) < 0.55) ||
                (v > 0.35 && v < 0.7 && abs(u) < 0.5)                                              // rey (cruz)
        }
    }

    fun board(b: Board, size: Int = 480, flipped: Boolean = false, dots: List<Int> = emptyList(),
              highlight: List<Int> = emptyList(), margin: Int = 0): Rgb {
        val total = size + 2 * margin
        val px = IntArray(total * total) { 0xFF282828.toInt() }
        val c = size / 8
        fun rgb(r: Int, g: Int, bl: Int) = (0xFF shl 24) or (r shl 16) or (g shl 8) or bl
        for (sq in 0..63) {
            val f = sq and 7; val r = sq shr 3
            val col = if (flipped) 7 - f else f; val row = if (flipped) r else 7 - r
            val x0 = margin + col * c; val y0 = margin + row * c
            val light = (f + r) % 2 == 1
            val bg = when {
                sq in highlight -> if (light) rgb(205, 210, 106) else rgb(170, 162, 58)
                light -> rgb(240, 217, 181)
                else -> rgb(181, 136, 99)
            }
            val p = b.pieceAt(sq)
            for (y in 0 until c) for (x in 0 until c) {
                val u = (x + 0.5) / c * 2 - 1; val v = (y + 0.5) / c * 2 - 1
                var color = bg
                if (p != 0) {
                    val t = abs(p)
                    if (inside(t, u, v)) {
                        // borde oscuro: si algún vecino cercano queda fuera de la silueta
                        val e = 0.07
                        val edge = !inside(t, u + e, v) || !inside(t, u - e, v) || !inside(t, u, v + e) || !inside(t, u, v - e)
                        color = if (p > 0) (if (edge) rgb(30, 30, 30) else rgb(250, 250, 250)) else (if (edge) rgb(5, 5, 5) else rgb(45, 45, 45))
                    }
                }
                if (sq in dots && hypot(u, v) < 0.25) color = rgb(110, 120, 85)
                px[(y0 + y) * total + x0 + x] = color
            }
        }
        return Rgb(total, total, px)
    }
}

class VisionTest {
    private val start = Board.start()

    @Test fun calibrateAndReadPositions() {
        val img = Render.board(start)
        assertFalse(TemplateClassifier.detectFlipped(img))
        val clf = TemplateClassifier.calibrate(img, false)
        assertEquals(0, clf.dropped)
        assertEquals(STARTING_BOARD_FEN, clf.classify(img, false).placementFen())
        val b = Board.start()
        for (u in listOf("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6")) b.push(Move.fromUci(u))
        assertEquals(b.boardFen(), clf.classify(Render.board(b), false).placementFen())
    }

    @Test fun midGamePositionIsNotUsedToLearnPieces() {
        // Calibrar con esta posición (sin caballos en b1/g1) haría leer los caballos como torres.
        val mid = Board.fromFen("4r3/1ppk2pp/2n2p2/p7/8/2N2N2/P2B1PPP/R5K1 w - - 0 1")
        assertTrue(TemplateClassifier.looksLikeStart(Render.board(start)))
        assertFalse(TemplateClassifier.looksLikeStart(Render.board(mid, flipped = true)))
        val learned = TemplateClassifier.calibrate(Render.board(start), false)
        assertTrue(learned.complete)
        val probe = TemplateClassifier.calibrate(Render.board(mid, flipped = true), false)
        assertTrue(probe.sameTheme(learned))
        assertEquals(mid.boardFen(), learned.classify(Render.board(mid, flipped = true), true).placementFen())
        // Guardadas y recuperadas para unirse a la partida sin pasar por la posición inicial.
        val dir = kotlin.io.path.createTempDirectory("store").toFile()
        val store = com.chesslens.app.Store(dir)
        assertEquals(null, store.knownPieces(probe, Render.board(mid, flipped = true)) { null })
        store.rememberPieces(learned)
        val known = store.knownPieces(probe, Render.board(mid, flipped = true)) { null }
        assertNotNull(known)
        assertEquals(mid.boardFen(), known!!.classify(Render.board(mid, flipped = true), true).placementFen())
        assertTrue(TemplateClassifier.looksLikeStart(Render.board(Board.start().also { it.push(Move.fromUci("e2e4")) }), 6))
    }

    @Test fun moveDotsAreNotPieces() {
        val clf = TemplateClassifier.calibrate(Render.board(start), false)
        val b = Board.start(); b.push(Move.fromUci("e2e4"))
        val img = Render.board(b, dots = listOf(square(3, 2), square(3, 3), square(5, 2)))
        assertEquals(b.boardFen(), clf.classify(img, false).placementFen())
    }

    @Test fun lastMoveHighlightGivesTurn() {
        val clf = TemplateClassifier.calibrate(Render.board(start), false)
        val b = Board.start(); b.push(Move.fromUci("e2e4"))
        val res = clf.classify(Render.board(b, highlight = listOf(square(4, 1), square(4, 3))), false)
        assertEquals(true, res.lastMover())
    }

    @Test fun flippedBoardIsDetected() {
        val img = Render.board(start, flipped = true)
        assertTrue(TemplateClassifier.detectFlipped(img))
        val clf = TemplateClassifier.calibrate(img, true)
        // Leer una partida con blancas abajo usando la calibración de negras: delatado por los peones.
        val other = clf.classify(Render.board(start), true).placementFen()
        assertTrue(backRankPawns(other) > 0)
        assertEquals(STARTING_BOARD_FEN, clf.classify(Render.board(start), false).placementFen())
    }

    @Test fun locatorFindsBoardInsideRegion() {
        val img = Render.board(start, size = 400, margin = 37)
        val found = assertNotNullAndGet(BoardLocator.locate(img))
        assertTrue("x=${found.first}", kotlin.math.abs(found.first - 37) <= 3)
        assertTrue("size=${found.third}", kotlin.math.abs(found.third - 400) <= 6)
    }

    private fun <T> assertNotNullAndGet(v: T?): T { assertNotNull(v); return v!! }
}

class EmulatorCaptureTest {
    private fun load(name: String): Rgb {
        val bytes = javaClass.classLoader!!.getResourceAsStream(name)!!.readBytes()
        val bb = java.nio.ByteBuffer.wrap(bytes)
        val w = bb.int; val h = bb.int
        val px = IntArray(w * h) { i ->
            val o = 8 + i * 3
            (0xFF shl 24) or ((bytes[o].toInt() and 255) shl 16) or ((bytes[o + 1].toInt() and 255) shl 8) or (bytes[o + 2].toInt() and 255)
        }
        return Rgb(w, h, px)
    }

    /** Pantalla completa del emulador con el tablero movido y achicado en plena partida. */
    @Test fun findsBoardAnywhereOnScreen() {
        // colores de las casillas del tablero de prueba (los que aprende la calibración)
        val start = load("emu_start.raw")
        val (sx, sy, ss) = BoardLocator.locate(start)!!
        val clf = TemplateClassifier.calibrate(start.crop(sx, sy, ss, ss), false)
        val img = load("emu_moved.raw")
        val t0 = System.currentTimeMillis()
        val (x, y, s) = BoardLocator.locateByColors(img, clf.bgLight!!, clf.bgDark!!)!!
        println("locateByColors ${System.currentTimeMillis() - t0} ms -> $x,$y,$s")
        val fen = clf.classify(img.crop(x, y, s, s), false).placementFen()
        assertEquals("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R", fen)
        assertTrue("x=$x", abs(x - 162) <= 6); assertTrue("y=$y", abs(y - 392) <= 6); assertTrue("s=$s", abs(s - 755) <= 8)
    }

    /** Captura real del emulador: el tablero está en x=20, y=33, lado 1016 dentro de la región. */
    @Test fun locatesAndCalibratesRealCapture() {
        val img = load("emu_start.raw")
        val (x, y, s) = BoardLocator.locate(img)!!
        assertTrue("x=$x", abs(x - 20) <= 3); assertTrue("y=$y", abs(y - 33) <= 3); assertTrue("s=$s", abs(s - 1016) <= 4)
        val board = img.crop(x, y, s, s)
        val clf = TemplateClassifier.calibrate(board, false)
        assertEquals(0, clf.dropped)
        assertEquals(STARTING_BOARD_FEN, clf.classify(board, false).placementFen())
    }
}
