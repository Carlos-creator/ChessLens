package com.chesslens

import com.chesslens.app.FAMOUS
import com.chesslens.app.ImportError
import com.chesslens.app.Importer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class ImportTest {
    @Test fun famousGamesReplayLegally() {
        for (f in FAMOUS) {
            val g = Importer.parse(f.moves).single()
            assertTrue(f.title, g.board.moveStack.size > 10)
            if (f.moves.contains("#")) assertTrue(f.title, g.board.isCheckmate())
        }
        assertEquals(10, FAMOUS.size)
    }

    @Test fun pgnWithHeadersCommentsAndVariations() {
        val pgn = """
            [Event "Test"]
            [White "A"]
            [Black "B"]

            1. e4 {buena} e5 (1... c5 2. Nf3) 2. Nf3 $1 Nc6 3. Bb5 a6!? 4. 0-0 1-0

            [Event "Otra"]

            1. d4 d5 *
        """.trimIndent()
        val games = Importer.parse(pgn)
        assertEquals(2, games.size)
        assertEquals("A", games[0].headers["White"])
        assertEquals(7, games[0].board.moveStack.size)
        assertEquals(2, games[1].board.moveStack.size)
    }

    @Test fun fenAndLichessLink() {
        val fen = Importer.parse("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3").single()
        assertEquals(0, fen.board.moveStack.size)
        var asked = ""
        val g = Importer.parse("https://lichess.org/abcdEFGH") { id -> asked = id; "[Event \"x\"]\n\n1. e4 e5 *" }.single()
        assertEquals("abcdEFGH", asked)
        assertEquals(2, g.board.moveStack.size)
    }

    @Test fun badInputHasMessage() {
        try { Importer.parse("1. e4 e5 2. Ke3 Kq9"); fail() } catch (e: ImportError) { assertTrue(e.message!!.contains("ilegal")) }
        try { Importer.parse("https://www.chess.com/game/live/123"); fail() } catch (e: ImportError) { assertTrue(e.message!!.contains("Compartir")) }
    }
}
