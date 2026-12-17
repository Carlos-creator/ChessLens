package com.chesslens.app

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import android.os.Bundle
import android.view.View
import com.chesslens.core.Board
import com.chesslens.core.Move

/**
 * Solo en la versión de pruebas: un tablero simple para probar la app en el emulador.
 * `adb shell am start -n com.chesslens.app/.DemoBoardActivity --es move e2e4` juega una jugada.
 */
class DemoBoardActivity : Activity() {
    private val board = Board.start()
    private lateinit var view: BoardView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        view = BoardView(this)
        setContentView(view)
        handle(intent)
    }

    override fun onNewIntent(intent: Intent) { super.onNewIntent(intent); handle(intent) }

    private fun handle(i: Intent?) {
        i?.getStringExtra("move")?.let { u ->
            val m = board.legalMoves().firstOrNull { it.uci() == u } ?: Move.fromUci(u)
            if (m in board.legalMoves()) { view.last = m; board.push(m) }
        }
        // --ef scale 0.8 --ef top 0.35: mueve y achica el tablero (para probar la reubicación)
        i?.let { if (it.hasExtra("scale")) view.scale = it.getFloatExtra("scale", 0.94f); if (it.hasExtra("top")) view.top0 = it.getFloatExtra("top", 0.22f) }
        if (i?.getBooleanExtra("reset", false) == true) { while (board.moveStack.isNotEmpty()) board.pop(); view.last = null }
        view.invalidate()
    }

    inner class BoardView(ctx: Context) : View(ctx) {
        var last: Move? = null
        var scale = 0.94f
        var top0 = 0.22f
        private val p = Paint(Paint.ANTI_ALIAS_FLAG)
        private val glyph = Paint(Paint.ANTI_ALIAS_FLAG).apply { textAlign = Paint.Align.CENTER; typeface = Typeface.DEFAULT }

        override fun onDraw(c: Canvas) {
            c.drawColor(Color.rgb(48, 46, 43))
            val size = width * scale
            val x0 = (width - size) / 2; val y0 = height * top0
            val s = size / 8
            glyph.textSize = s * 0.86f
            for (sq in 0..63) {
                val f = sq and 7; val r = sq shr 3
                val x = x0 + f * s; val y = y0 + (7 - r) * s
                val light = (f + r) % 2 == 1
                val hl = last?.let { sq == it.from || sq == it.to } == true
                p.color = when {
                    hl -> if (light) Color.rgb(205, 210, 106) else Color.rgb(170, 162, 58)
                    light -> Color.rgb(240, 217, 181)
                    else -> Color.rgb(181, 136, 99)
                }
                c.drawRect(x, y, x + s, y + s, p)
                val pc = board.pieceAt(sq)
                if (pc != 0) {
                    val filled = "♟♞♝♜♛♚"[kotlin.math.abs(pc) - 1].toString()
                    val ty = y + s * 0.82f
                    if (pc > 0) {
                        glyph.style = Paint.Style.FILL; glyph.color = Color.WHITE; c.drawText(filled, x + s / 2, ty, glyph)
                        glyph.style = Paint.Style.STROKE; glyph.strokeWidth = s * 0.03f; glyph.color = Color.rgb(30, 30, 30)
                        c.drawText(filled, x + s / 2, ty, glyph)
                    } else {
                        glyph.style = Paint.Style.FILL; glyph.color = Color.rgb(25, 25, 25); c.drawText(filled, x + s / 2, ty, glyph)
                    }
                }
            }
        }
    }
}
