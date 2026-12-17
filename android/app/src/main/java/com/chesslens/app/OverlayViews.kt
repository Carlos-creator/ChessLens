package com.chesslens.app

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Typeface
import android.view.MotionEvent
import android.view.View
import com.chesslens.core.Move
import com.chesslens.review.MoveClass
import com.chesslens.vision.BoardGeometry
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.sin

/** Capa transparente encima del tablero: flecha sugerida, clasificación y barra de evaluación. */
class BoardOverlayView(context: Context) : View(context) {
    var geometry: BoardGeometry? = null
    var arrow: Move? = null
    var badgeSquare: Int = -1
    var badgeClass: MoveClass? = null
    var whiteCp: Int? = null
    var showArrow = true

    private val arrowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.argb(170, 46, 160, 67); style = Paint.Style.FILL }
    private val badgePaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE; textAlign = Paint.Align.CENTER; typeface = Typeface.DEFAULT_BOLD }
    private val barW = Paint().apply { color = Color.WHITE }
    private val barB = Paint().apply { color = Color.rgb(40, 40, 40) }

    private fun center(sq: Int): Pair<Float, Float> {
        val g = geometry!!
        val c = width / 8f
        val (col, row) = g.cellOf(sq)
        return (col + 0.5f) * c to (row + 0.5f) * c
    }

    override fun onDraw(canvas: Canvas) {
        val g = geometry ?: return
        val c = width / 8f
        whiteCp?.let { cp ->
            val p = (1.0 / (1.0 + Math.exp(-0.00368208 * cp))).toFloat()
            val bw = c * 0.12f
            val h = height.toFloat()
            // Blancas abajo si el tablero no está girado.
            val whiteH = h * p
            if (!g.flipped) { canvas.drawRect(0f, 0f, bw, h - whiteH, barB); canvas.drawRect(0f, h - whiteH, bw, h, barW) }
            else { canvas.drawRect(0f, 0f, bw, whiteH, barW); canvas.drawRect(0f, whiteH, bw, h, barB) }
        }
        val a = arrow
        if (showArrow && a != null) {
            val (x0, y0) = center(a.from); val (x1, y1) = center(a.to)
            val ang = atan2(y1 - y0, x1 - x0)
            val len = hypot(x1 - x0, y1 - y0)
            val shaft = c * 0.14f; val head = c * 0.38f
            val path = Path()
            fun pt(d: Float, off: Float) = floatArrayOf(x0 + cos(ang) * d - sin(ang) * off, y0 + sin(ang) * d + cos(ang) * off)
            val pts = listOf(pt(c * 0.2f, -shaft / 2), pt(len - head, -shaft / 2), pt(len - head, -head / 2), pt(len, 0f),
                pt(len - head, head / 2), pt(len - head, shaft / 2), pt(c * 0.2f, shaft / 2))
            path.moveTo(pts[0][0], pts[0][1]); for (q in pts.drop(1)) path.lineTo(q[0], q[1]); path.close()
            canvas.drawPath(path, arrowPaint)
        }
        val cls = badgeClass
        if (cls != null && badgeSquare >= 0) {
            val (x, y) = center(badgeSquare)
            val r = c * 0.2f
            val bx = x + c * 0.32f; val by = y - c * 0.32f
            badgePaint.color = cls.color
            canvas.drawCircle(bx, by, r, badgePaint)
            textPaint.textSize = r * 1.1f
            canvas.drawText(cls.symbol.take(2), bx, by + r * 0.4f, textPaint)
        }
    }
}

/** Selector de región: el usuario arrastra un rectángulo alrededor del tablero. */
@SuppressLint("ViewConstructor")
class RegionSelectView(context: Context, private val onDone: (RectF?) -> Unit) : View(context) {
    private var start: Pair<Float, Float>? = null
    private var rect: RectF? = null
    private val dim = Paint().apply { color = Color.argb(110, 0, 0, 0) }
    private val border = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(255, 200, 0); style = Paint.Style.STROKE; strokeWidth = 6f }
    private val text = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE; textSize = 44f; textAlign = Paint.Align.CENTER }
    private val btn = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(46, 160, 67) }
    private val btnRect = RectF()
    private val cancelRect = RectF()

    override fun onDraw(canvas: Canvas) {
        val r = rect
        if (r == null) canvas.drawRect(0f, 0f, width.toFloat(), height.toFloat(), dim) else {
            canvas.drawRect(0f, 0f, width.toFloat(), r.top, dim)
            canvas.drawRect(0f, r.bottom, width.toFloat(), height.toFloat(), dim)
            canvas.drawRect(0f, r.top, r.left, r.bottom, dim)
            canvas.drawRect(r.right, r.top, width.toFloat(), r.bottom, dim)
            canvas.drawRect(r, border)
        }
        canvas.drawText("Arrastra un recuadro alrededor del tablero", width / 2f, height * 0.12f, text)
        val bw = width * 0.36f; val bh = 120f; val y = height * 0.86f
        btnRect.set(width * 0.55f, y, width * 0.55f + bw, y + bh)
        cancelRect.set(width * 0.09f, y, width * 0.09f + bw, y + bh)
        btn.color = Color.rgb(46, 160, 67); canvas.drawRoundRect(btnRect, 24f, 24f, btn)
        btn.color = Color.rgb(120, 120, 120); canvas.drawRoundRect(cancelRect, 24f, 24f, btn)
        canvas.drawText("Listo", btnRect.centerX(), btnRect.centerY() + 15f, text)
        canvas.drawText("Cancelar", cancelRect.centerX(), cancelRect.centerY() + 15f, text)
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(e: MotionEvent): Boolean {
        if (e.action == MotionEvent.ACTION_UP && start == null) return true
        when (e.action) {
            MotionEvent.ACTION_DOWN -> {
                if (btnRect.contains(e.x, e.y)) { onDone(rect?.takeIf { it.width() > 80 && it.height() > 80 }); return true }
                if (cancelRect.contains(e.x, e.y)) { onDone(null); return true }
                start = e.x to e.y; rect = RectF(e.x, e.y, e.x, e.y)
            }
            MotionEvent.ACTION_MOVE -> start?.let { (sx, sy) ->
                rect = RectF(minOf(sx, e.x), minOf(sy, e.y), maxOf(sx, e.x), maxOf(sy, e.y)); invalidate()
            }
            MotionEvent.ACTION_UP -> start = null
        }
        invalidate()
        return true
    }
}
