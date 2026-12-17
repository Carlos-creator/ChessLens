package com.chesslens.app

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.Typeface
import android.os.Build
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import com.chesslens.core.Move
import com.chesslens.review.MoveClass
import com.chesslens.vision.BoardGeometry
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.sin

/** Capa transparente encima del tablero: flecha sugerida, clasificación y barra de evaluación. */
class BoardOverlayView(context: Context) : View(context) {
    var geometry: BoardGeometry? = null
    var arrow: Move? = null
    /** true = la flecha es la mejor jugada del rival (se dibuja en naranja). */
    var arrowIsOpponent = false
    /** true = la flecha es una jugada Brillante (turquesa). */
    var arrowIsBrilliant = false
    var badgeSquare: Int = -1
    /** Modo asistente: casilla de la pieza que conviene mover (-1 = ninguna) y cómo marcarla. */
    var hintSquare: Int = -1
    var hintFrame = false
    var badgeClass: MoveClass? = null
    var whiteCp: Int? = null
    var showArrow = true

    private val arrowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.argb(170, 46, 160, 67); style = Paint.Style.FILL }
    private val oppColor = Color.argb(170, 235, 110, 30)
    private val myColor = Color.argb(170, 46, 160, 67)
    private val badgePaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE; textAlign = Paint.Align.CENTER; typeface = Typeface.DEFAULT_BOLD }
    private val barW = Paint().apply { color = Color.WHITE }
    private val barB = Paint().apply { color = Color.rgb(40, 40, 40) }

    private val hintGlow = Paint(Paint.ANTI_ALIAS_FLAG)
    private val hintBox = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(255, 202, 40); style = Paint.Style.STROKE }

    private fun center(sq: Int): Pair<Float, Float> {
        val g = geometry!!
        val c = width / 8f
        val (col, row) = g.cellOf(sq)
        return (col + 0.5f) * c to (row + 0.5f) * c
    }

    override fun onDraw(canvas: Canvas) {
        val g = geometry ?: return
        arrowPaint.color = when { arrowIsOpponent -> oppColor; arrowIsBrilliant -> 0xC81BACA6.toInt(); else -> myColor }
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
        if (hintSquare >= 0) {
            val (x, y) = center(hintSquare)
            if (hintFrame) {
                hintBox.strokeWidth = c * 0.08f
                val m = c * 0.06f
                canvas.drawRoundRect(x - c / 2 + m, y - c / 2 + m, x + c / 2 - m, y + c / 2 - m, c * 0.1f, c * 0.1f, hintBox)
            } else {
                hintGlow.shader = android.graphics.RadialGradient(x, y, c * 0.7f,
                    intArrayOf(Color.argb(200, 255, 214, 64), Color.argb(130, 255, 214, 64), Color.argb(0, 255, 214, 64)),
                    floatArrayOf(0f, 0.55f, 1f), android.graphics.Shader.TileMode.CLAMP)
                canvas.drawCircle(x, y, c * 0.7f, hintGlow)
            }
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

/**
 * Selector de región: aparece un recuadro cuadrado al centro que se puede mover arrastrando,
 * agrandar con dos dedos o con los tiradores de las esquinas, y confirmar con ✓.
 * Los controles quedan lejos de los bordes y se excluyen del gesto de "volver" del sistema.
 */
@SuppressLint("ViewConstructor")
class RegionSelectView(context: Context, initial: RectF?, private val onDone: (RectF?) -> Unit) : View(context) {
    private val d = resources.displayMetrics.density
    private var rect: RectF? = initial?.let { RectF(it) }
    private val dim = Paint().apply { color = Color.argb(140, 0, 0, 0) }
    private val border = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(129, 201, 149); style = Paint.Style.STROKE; strokeWidth = 2.5f * d }
    private val grid = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.argb(90, 255, 255, 255); strokeWidth = 1f * d }
    private val handle = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(129, 201, 149) }
    private val handleRing = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE; style = Paint.Style.STROKE; strokeWidth = 2f * d }
    private val text = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE; textSize = 14f * d; textAlign = Paint.Align.CENTER }
    private val pill = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.argb(200, 32, 33, 36) }
    private val okPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(129, 201, 149) }
    private val noPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.argb(230, 60, 64, 67) }
    private val okIcon = context.getDrawable(R.drawable.ic_check)!!.mutate().apply { setTint(Color.rgb(17, 41, 25)) }
    private val noIcon = context.getDrawable(R.drawable.ic_close)!!.mutate()
    private val okBtn = RectF(); private val noBtn = RectF()
    private val handleR = 13f * d
    private val handleInset = 22f * d // los tiradores van hacia adentro del recuadro, lejos del borde de la pantalla

    private enum class Mode { NONE, MOVE, CORNER, PINCH }
    private var mode = Mode.NONE
    private var corner = 0
    private var lastX = 0f; private var lastY = 0f
    private var grabX = 0f; private var grabY = 0f
    private val minSide get() = 120f * d

    private val scaler = ScaleGestureDetector(context, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
        override fun onScaleBegin(detector: ScaleGestureDetector): Boolean { mode = Mode.PINCH; return true }
        override fun onScale(detector: ScaleGestureDetector): Boolean {
            val r = rect ?: return true
            val side = (r.width() * detector.scaleFactor).coerceIn(minSide, minOf(width, height).toFloat())
            val cx = r.centerX(); val cy = r.centerY()
            r.set(cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2); clamp(r); invalidate(); return true
        }
    })

    override fun onSizeChanged(w: Int, h: Int, ow: Int, oh: Int) {
        if (rect == null) {
            val side = w * 0.86f
            rect = RectF((w - side) / 2, (h - side) / 2.4f, (w + side) / 2, (h - side) / 2.4f + side)
        }
        val by = h - 120f * d; val r = 28f * d
        okBtn.set(w / 2f + 16 * d, by - r, w / 2f + 16 * d + 2 * r, by + r)
        noBtn.set(w / 2f - 16 * d - 2 * r, by - r, w / 2f - 16 * d, by + r)
        updateExclusion()
    }

    private fun clamp(r: RectF) {
        if (r.width() > width) r.set(0f, r.top, width.toFloat(), r.top + width)
        if (r.left < 0) r.offset(-r.left, 0f); if (r.right > width) r.offset(width - r.right, 0f)
        if (r.top < 0) r.offset(0f, -r.top); if (r.bottom > height) r.offset(0f, height - r.bottom)
    }

    private fun corners(r: RectF) = listOf(
        r.left + handleInset to r.top + handleInset, r.right - handleInset to r.top + handleInset,
        r.left + handleInset to r.bottom - handleInset, r.right - handleInset to r.bottom - handleInset,
    )

    private fun updateExclusion() {
        if (Build.VERSION.SDK_INT < 29) return
        val r = rect ?: return
        val pad = (handleR * 2.5f).toInt()
        val rects = corners(r).map { (x, y) -> Rect((x - pad).toInt(), (y - pad).toInt(), (x + pad).toInt(), (y + pad).toInt()) }
        val edge = (32 * d).toInt()
        val mid = r.centerY().toInt(); val half = (90 * d).toInt() // el sistema limita la exclusión a ~200dp por borde
        systemGestureExclusionRects = rects + listOf(Rect(0, mid - half, edge, mid + half), Rect(width - edge, mid - half, width, mid + half))
    }

    override fun onDraw(canvas: Canvas) {
        val r = rect ?: return
        val w = width.toFloat(); val h = height.toFloat()
        canvas.drawRect(0f, 0f, w, r.top, dim); canvas.drawRect(0f, r.bottom, w, h, dim)
        canvas.drawRect(0f, r.top, r.left, r.bottom, dim); canvas.drawRect(r.right, r.top, w, r.bottom, dim)
        for (k in 1..7) {
            val x = r.left + r.width() * k / 8; val y = r.top + r.height() * k / 8
            canvas.drawLine(x, r.top, x, r.bottom, grid); canvas.drawLine(r.left, y, r.right, y, grid)
        }
        canvas.drawRect(r, border)
        for ((x, y) in corners(r)) { canvas.drawCircle(x, y, handleR, handle); canvas.drawCircle(x, y, handleR, handleRing) }
        val msg = "Arrastra o pellizca para ajustar"
        val tw = text.measureText(msg) + 32 * d
        val ty = if (r.top > 90 * d) r.top - 36 * d else r.bottom + 36 * d
        canvas.drawRoundRect(RectF(w / 2 - tw / 2, ty - 22 * d, w / 2 + tw / 2, ty + 14 * d), 18 * d, 18 * d, pill)
        canvas.drawText(msg, w / 2, ty, text)
        canvas.drawOval(okBtn, okPaint); canvas.drawOval(noBtn, noPaint)
        fun icon(dr: android.graphics.drawable.Drawable, b: RectF) {
            val i = (b.width() * 0.25f).toInt()
            dr.setBounds(b.left.toInt() + i, b.top.toInt() + i, b.right.toInt() - i, b.bottom.toInt() - i); dr.draw(canvas)
        }
        icon(okIcon, okBtn); icon(noIcon, noBtn)
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(e: MotionEvent): Boolean {
        val r = rect ?: return true
        scaler.onTouchEvent(e)
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                val x = e.x; val y = e.y
                if (okBtn.contains(x, y)) { onDone(RectF(r)); return true }
                if (noBtn.contains(x, y)) { onDone(null); return true }
                val hit = corners(r).indexOfFirst { (cx, cy) -> hypot(cx - x, cy - y) < handleR * 2.6f }
                mode = when {
                    hit >= 0 -> {
                        corner = hit
                        grabX = (if (hit % 2 == 0) r.left else r.right) - x; grabY = (if (hit < 2) r.top else r.bottom) - y
                        Mode.CORNER
                    }
                    r.contains(x, y) -> Mode.MOVE
                    else -> Mode.NONE
                }
                lastX = x; lastY = y
            }
            MotionEvent.ACTION_MOVE -> if (!scaler.isInProgress && e.pointerCount == 1) {
                val dx = e.x - lastX; val dy = e.y - lastY
                lastX = e.x; lastY = e.y
                when (mode) {
                    Mode.MOVE -> { r.offset(dx, dy); clamp(r) }
                    Mode.CORNER -> {
                        // Mantener el recuadro cuadrado: la esquina opuesta queda fija.
                        val ax = if (corner % 2 == 0) r.right else r.left
                        val ay = if (corner < 2) r.bottom else r.top
                        val side = maxOf(abs(e.x + grabX - ax), abs(e.y + grabY - ay)).coerceIn(minSide, minOf(width, height).toFloat())
                        val left = if (corner % 2 == 0) ax - side else ax
                        val top = if (corner < 2) ay - side else ay
                        r.set(left, top, left + side, top + side); clamp(r)
                    }
                    else -> {}
                }
                invalidate()
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> { mode = Mode.NONE; updateExclusion() }
        }
        return true
    }
}
