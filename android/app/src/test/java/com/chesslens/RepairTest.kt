package com.chesslens

import com.chesslens.app.repairPlacement
import com.chesslens.core.Board
import com.chesslens.core.Move
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class RepairTest {
    private fun after(vararg uci: String) = Board.start().apply { for (u in uci) push(Move.fromUci(u)) }

    @Test fun kingInCheckMisreadIsRepaired() {
        // 1.e4 f5 2.Qh5+ : el rey negro en jaque (casilla roja) se lee como vacía.
        val b = after("e2e4", "f7f5", "d1h5")
        val seen = b.boardFen().replace("rnbqkbnr", "rnbq1bnr")
        assertEquals(b.boardFen(), repairPlacement(seen, b.copy()))
    }

    @Test fun draggedKingDuringOwnMove() {
        // El rey se arrastra con el dedo: la casilla de origen queda vacía y aún no llega a destino.
        val b = after("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6")
        val seen = b.boardFen().replace("RNBQK2R", "RNBQ3R")
        assertEquals(b.boardFen(), repairPlacement(seen, b.copy()))
    }

    @Test fun unrelatedBoardIsNotForced() {
        val b = after("e2e4")
        assertNull(repairPlacement("8/8/8/8/8/8/8/8", b.copy()))
    }
}
