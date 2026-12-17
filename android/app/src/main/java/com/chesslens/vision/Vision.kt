package com.chesslens.vision

import com.chesslens.core.Board
import com.chesslens.core.STARTING_BOARD_FEN
import com.chesslens.core.pieceFromSymbol
import com.chesslens.core.pieceSymbol
import com.chesslens.core.square
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/**
 * Visión del tablero, la misma idea que en la versión de PC (plantillas por casilla) pero
 * sin OpenCV: todo con arreglos de píxeles, así corre igual en Android y en las pruebas JVM.
 */
class Rgb(val width: Int, val height: Int, val pixels: IntArray) {
    fun r(i: Int) = (pixels[i] shr 16) and 255
    fun g(i: Int) = (pixels[i] shr 8) and 255
    fun b(i: Int) = pixels[i] and 255

    fun crop(x: Int, y: Int, w: Int, h: Int): Rgb {
        val out = IntArray(w * h)
        for (yy in 0 until h) {
            val sy = (y + yy).coerceIn(0, height - 1)
            for (xx in 0 until w) out[yy * w + xx] = pixels[sy * width + (x + xx).coerceIn(0, width - 1)]
        }
        return Rgb(w, h, out)
    }
}

/** Dónde está el tablero en la pantalla. `flipped` = negras abajo. */
data class BoardGeometry(val x: Int, val y: Int, val size: Int, val flipped: Boolean) {
    fun squareAtCell(col: Int, row: Int): Int = if (flipped) square(7 - col, row) else square(col, 7 - row)
    fun cellOf(sq: Int): Pair<Int, Int> { // (col, row) en pantalla
        val f = sq and 7; val r = sq shr 3
        return if (flipped) (7 - f) to r else f to (7 - r)
    }
    fun withFlipped(f: Boolean) = copy(flipped = f)
}

const val PATCH = 40
const val EMPTY = '.'

private fun cropCells(img: Rgb): List<Rgb> {
    val s = min(img.width, img.height)
    val m = s / 8 / 16 // margen interno pequeño para evitar bordes vecinos
    val out = ArrayList<Rgb>(64)
    for (r in 0 until 8) for (c in 0 until 8) {
        val x0 = c * s / 8 + m; val x1 = (c + 1) * s / 8 - m
        val y0 = r * s / 8 + m; val y1 = (r + 1) * s / 8 - m
        out.add(img.crop(x0, y0, x1 - x0, y1 - y0))
    }
    return out
}

/** Redimensiona por promedio de área a n x n. Devuelve 3 canales float (r,g,b) intercalados. */
private fun resizeArea(img: Rgb, n: Int): FloatArray {
    val out = FloatArray(n * n * 3)
    for (y in 0 until n) {
        val y0 = y * img.height / n; val y1 = max(y0 + 1, (y + 1) * img.height / n)
        for (x in 0 until n) {
            val x0 = x * img.width / n; val x1 = max(x0 + 1, (x + 1) * img.width / n)
            var r = 0f; var g = 0f; var b = 0f; var cnt = 0
            for (yy in y0 until y1) for (xx in x0 until x1) {
                val i = yy * img.width + xx
                r += img.r(i); g += img.g(i); b += img.b(i); cnt++
            }
            val o = (y * n + x) * 3
            out[o] = r / cnt; out[o + 1] = g / cnt; out[o + 2] = b / cnt
        }
    }
    return out
}

private fun median(v: FloatArray): Float { val s = v.sortedArray(); return s[s.size / 2] }

private fun ringMedian(px: FloatArray, n: Int, k: Int): FloatArray {
    val idx = ArrayList<Int>()
    for (y in 0 until n) for (x in 0 until n) if (y < k || y >= n - k || x < k || x >= n - k) idx.add(y * n + x)
    return FloatArray(3) { ch -> median(FloatArray(idx.size) { px[idx[it] * 3 + ch] }) }
}

/** Color de fondo de una casilla (mediana del anillo exterior). */
fun cellBackground(cell: Rgb): FloatArray {
    val n = min(cell.width, cell.height)
    val k = max(2, n / 12)
    val px = FloatArray(cell.width * cell.height * 3)
    for (i in 0 until cell.width * cell.height) { px[i * 3] = cell.r(i).toFloat(); px[i * 3 + 1] = cell.g(i).toFloat(); px[i * 3 + 2] = cell.b(i).toFloat() }
    // anillo sobre la imagen original (no cuadrada exacta)
    val vals = Array(3) { ArrayList<Float>() }
    for (y in 0 until cell.height) for (x in 0 until cell.width) {
        if (y < k || y >= cell.height - k || x < k || x >= cell.width - k) {
            val i = (y * cell.width + x) * 3
            for (ch in 0..2) vals[ch].add(px[i + ch])
        }
    }
    return FloatArray(3) { ch -> median(vals[ch].toFloatArray()) }
}

private fun dist3(a: FloatArray, b: FloatArray): Float {
    val d0 = a[0] - b[0]; val d1 = a[1] - b[1]; val d2 = a[2] - b[2]
    return sqrt(d0 * d0 + d1 * d1 + d2 * d2)
}

/** -> (vector PATCH*PATCH de grises con 128 fuera de la pieza, fracción de pieza). */
fun normalizeCell(cell: Rgb): Pair<FloatArray, Float> {
    val n = PATCH
    val px = resizeArea(cell, n)
    val bg = ringMedian(px, n, 3)
    var fg = BooleanArray(n * n)
    for (i in 0 until n * n) {
        val d0 = px[i * 3] - bg[0]; val d1 = px[i * 3 + 1] - bg[1]; val d2 = px[i * 3 + 2] - bg[2]
        fg[i] = sqrt(d0 * d0 + d1 * d1 + d2 * d2) > 38f
    }
    for (y in 0 until n) for (x in 0 until n) if (y < 4 || y >= n - 4 || x < 4 || x >= n - 4) fg[y * n + x] = false
    // apertura 2x2 (quita píxeles sueltos)
    val er = BooleanArray(n * n)
    for (y in 1 until n) for (x in 1 until n) er[y * n + x] = fg[y * n + x] && fg[y * n + x - 1] && fg[(y - 1) * n + x] && fg[(y - 1) * n + x - 1]
    val op = BooleanArray(n * n)
    for (y in 0 until n - 1) for (x in 0 until n - 1) op[y * n + x] = er[y * n + x] || er[y * n + x + 1] || er[(y + 1) * n + x] || er[(y + 1) * n + x + 1]
    fg = op
    val out = FloatArray(n * n)
    var cnt = 0
    for (i in 0 until n * n) {
        if (fg[i]) { out[i] = 0.299f * px[i * 3] + 0.587f * px[i * 3 + 1] + 0.114f * px[i * 3 + 2]; cnt++ } else out[i] = 128f
    }
    return out to cnt.toFloat() / (n * n)
}

/** Puntito o círculo de "jugada posible": una mancha redonda, pequeña y de un solo tono. */
fun isMarker(vec: FloatArray): Boolean {
    val n = PATCH
    val fg = BooleanArray(n * n) { vec[it] != 128f }
    val area = fg.count { it }
    if (area == 0 || area.toFloat() / (n * n) > 0.2f) return false
    // componentes conexas (4-vecinos)
    val lab = IntArray(n * n)
    var comps = 0
    for (s in 0 until n * n) {
        if (!fg[s] || lab[s] != 0) continue
        comps++
        val st = ArrayDeque<Int>(); st.add(s); lab[s] = comps
        while (st.isNotEmpty()) {
            val p = st.removeLast(); val x = p % n; val y = p / n
            for ((dx, dy) in listOf(1 to 0, -1 to 0, 0 to 1, 0 to -1)) {
                val nx = x + dx; val ny = y + dy
                if (nx in 0 until n && ny in 0 until n) { val q = ny * n + nx; if (fg[q] && lab[q] == 0) { lab[q] = comps; st.add(q) } }
            }
        }
    }
    if (comps != 1) return false
    var cx = 0.0; var cy = 0.0
    for (i in 0 until n * n) if (fg[i]) { cx += i % n; cy += i / n }
    cx /= area; cy /= area
    var r = 0.0
    for (i in 0 until n * n) if (fg[i]) r = max(r, sqrt((i % n - cx) * (i % n - cx) + (i / n - cy) * (i / n - cy)))
    r += 0.5
    val roundness = area / (PI * r * r)
    val vals = vec.filter { it != 128f }
    val mean = vals.average()
    val std = sqrt(vals.sumOf { (it - mean) * (it - mean) } / vals.size)
    return roundness > 0.8 && std < 30
}

private fun isLight(sq: Int) = ((sq and 7) + (sq shr 3)) % 2 == 1

class ClassifiedBoard(val labels: CharArray, val confidence: FloatArray, val highlighted: List<Int>) {
    fun placementFen(): String {
        val sq = IntArray(64) { if (labels[it] == EMPTY) 0 else pieceFromSymbol(labels[it]) }
        return Board.squaresToPlacement(sq)
    }

    val minConfidence: Float get() = confidence.min()

    /** Color de quien hizo la última jugada según el resaltado (o null). */
    fun lastMover(): Boolean? {
        if (highlighted.size !in 1..3) return null
        val colors = highlighted.filter { labels[it] != EMPTY }.map { labels[it].isUpperCase() }.toSet()
        return if (colors.size == 1) colors.first() else null
    }
}

class TemplateClassifier(
    templatesIn: List<FloatArray>, labelsIn: List<Char>, emptyFgIn: Float,
    val bgLight: FloatArray?, val bgDark: FloatArray?,
) {
    val templates: List<FloatArray>
    val labels: List<Char>
    val emptyFg: Float
    val dropped: Int
    val minPieceFg: Float

    /** ¿Tiene plantilla de los 12 tipos de pieza? (no si se calibró a mitad de partida) */
    val complete: Boolean get() = "PNBRQKpnbrqk".all { it in labels }

    fun sameTheme(o: TemplateClassifier, tol: Float = 30f): Boolean {
        val a = bgLight ?: return false; val b = bgDark ?: return false
        val c = o.bgLight ?: return false; val d = o.bgDark ?: return false
        fun dist(x: FloatArray, y: FloatArray) = kotlin.math.sqrt((0..2).sumOf { ((x[it] - y[it]) * (x[it] - y[it])).toDouble() })
        return dist(a, c) < tol && dist(b, d) < tol
    }

    init {
        // Descarta plantillas incoherentes (se calibró con una pieza ya movida).
        val fgs = templatesIn.map { t -> t.count { it != 128f }.toFloat() / t.size }
        val keep = labelsIn.indices.filter { i ->
            (labelsIn[i] == EMPTY && fgs[i] <= 0.12f) || (labelsIn[i] != EMPTY && fgs[i] >= 0.08f)
        }
        dropped = labelsIn.size - keep.size
        templates = keep.map { templatesIn[it] }
        labels = keep.map { labelsIn[it] }
        val empties = keep.filter { labelsIn[it] == EMPTY }.map { fgs[it] }.sorted()
        emptyFg = if (dropped > 0) (if (empties.isEmpty()) 0.02f else empties[((empties.size - 1) * 0.95).toInt()]) else emptyFgIn
        val piece = keep.filter { labelsIn[it] != EMPTY }.map { fgs[it] }
        minPieceFg = piece.minOrNull() ?: 0.2f
    }

    fun classify(img: Rgb, flipped: Boolean): ClassifiedBoard {
        val geo = BoardGeometry(0, 0, min(img.width, img.height), flipped)
        val labelsOut = CharArray(64) { EMPTY }
        val conf = FloatArray(64) { 1f }
        val highlighted = ArrayList<Int>()
        val emptyLimit = max(max(emptyFg * 1.5f, 0.45f * minPieceFg), 0.06f)
        for ((idx, cell) in cropCells(img).withIndex()) {
            val sq = geo.squareAtCell(idx % 8, idx / 8)
            val (vec, fg) = normalizeCell(cell)
            if (bgLight != null && bgDark != null) {
                val expected = if (isLight(sq)) bgLight else bgDark
                if (dist3(cellBackground(cell), expected) > 28f) highlighted.add(sq)
            }
            if (fg <= emptyLimit || isMarker(vec)) continue
            var b1 = Float.MAX_VALUE; var l1 = EMPTY
            val bestPer = HashMap<Char, Float>()
            for ((t, lab) in templates.zip(labels)) {
                var d = 0f
                for (i in vec.indices) d += abs(vec[i] - t[i])
                d /= vec.size
                if (d < (bestPer[lab] ?: Float.MAX_VALUE)) bestPer[lab] = d
                if (d < b1) { b1 = d; l1 = lab }
            }
            labelsOut[sq] = l1
            val d2 = bestPer.filterKeys { it != l1 }.values.minOrNull()
            if (d2 != null) conf[sq] = ((d2 - b1) / (d2 + 1e-6f)).coerceIn(0f, 1f)
        }
        return ClassifiedBoard(labelsOut, conf, highlighted)
    }

    companion object {
        /** Plantillas a partir de una captura de la posición inicial. */
        fun calibrate(img: Rgb, flipped: Boolean): TemplateClassifier {
            val ref = Board.placementToSquares(STARTING_BOARD_FEN)
            val geo = BoardGeometry(0, 0, min(img.width, img.height), flipped)
            val vecs = ArrayList<FloatArray>(); val labs = ArrayList<Char>(); val emptyFgs = ArrayList<Float>()
            val light = ArrayList<FloatArray>(); val dark = ArrayList<FloatArray>()
            for ((idx, cell) in cropCells(img).withIndex()) {
                val sq = geo.squareAtCell(idx % 8, idx / 8)
                val (vec, fg) = normalizeCell(cell)
                vecs.add(vec); labs.add(pieceSymbol(ref[sq]))
                (if (isLight(sq)) light else dark).add(cellBackground(cell))
                if (ref[sq] == 0) emptyFgs.add(fg)
            }
            val ef = emptyFgs.sorted().let { if (it.isEmpty()) 0.02f else it[((it.size - 1) * 0.95).toInt()] }
            fun med(l: List<FloatArray>) = FloatArray(3) { ch -> median(FloatArray(l.size) { l[it][ch] }) }
            return TemplateClassifier(vecs, labs, ef, med(light), med(dark))
        }

        /** ¿Piezas justo en las 4 filas de la posición inicial y nada en el medio? Calibrar con otra
         *  posición enseñaría mal las piezas (p. ej. un caballo leído como torre). */
        fun looksLikeStart(img: Rgb, tolerance: Int = 1): Boolean {
            val cells = cropCells(img)
            var wrong = 0
            for (i in 0 until 64) {
                val occ = normalizeCell(cells[i]).second > 0.06f
                if (occ != (i / 8 in setOf(0, 1, 6, 7))) wrong++
            }
            return wrong <= tolerance
        }

        /** En la posición inicial, ¿están las negras abajo? (piezas de abajo más oscuras). */
        fun detectFlipped(img: Rgb): Boolean {
            val cells = cropCells(img)
            fun brightness(rows: IntRange): Double {
                val v = ArrayList<Double>()
                for (r in rows) for (c in 0..7) {
                    val (vec, _) = normalizeCell(cells[r * 8 + c])
                    val px = vec.filter { it != 128f }
                    if (px.isNotEmpty()) v.add(px.average())
                }
                return if (v.isEmpty()) 0.0 else v.average()
            }
            return brightness(0..1) > brightness(6..7)
        }
    }
}

/**
 * Busca el tablero dentro de la región que eligió el usuario: prueba tamaños y posiciones
 * y se queda con la cuadrícula cuyas 9 líneas caen sobre los saltos de color, validada con
 * el patrón claro/oscuro de las casillas.
 */
object BoardLocator {
    fun checkerScore(img: Rgb): Double {
        if (img.width < 80) return -1.0
        val cells = cropCells(img)
        val bg = cells.map { cellBackground(it) }
        val a = ArrayList<FloatArray>(); val b = ArrayList<FloatArray>()
        for (i in 0 until 64) if ((i % 8 + i / 8) % 2 == 0) a.add(bg[i]) else b.add(bg[i])
        fun med(l: List<FloatArray>) = FloatArray(3) { ch -> median(FloatArray(l.size) { l[it][ch] }) }
        val ca = med(a); val cb = med(b)
        val contrast = dist3(ca, cb)
        if (contrast < 15) return -1.0
        val ok = a.count { dist3(it, ca) < dist3(it, cb) } + b.count { dist3(it, cb) < dist3(it, ca) }
        val consistency = ok / 64.0
        if (consistency < 0.85) return -1.0
        return consistency * min(contrast, 120f) / 120
    }

    fun locate(img: Rgb): Triple<Int, Int, Int>? {
        val w = img.width; val h = img.height
        val gray = FloatArray(w * h) { 0.299f * img.r(it) + 0.587f * img.g(it) + 0.114f * img.b(it) }
        val col = FloatArray(w); val row = FloatArray(h)
        for (y in 0 until h) for (x in 1 until w) {
            val d = abs(gray[y * w + x] - gray[y * w + x - 1]); col[x] += d
        }
        for (y in 1 until h) for (x in 0 until w) {
            val d = abs(gray[y * w + x] - gray[(y - 1) * w + x]); row[y] += d
        }
        fun energy(p: FloatArray, start: Int, s: Int): Float {
            var e = 0f
            for (k in 0..8) {
                val i = start + Math.round(k * s / 8f)
                if (i < 0 || i >= p.size) return -1f
                var m = p[i]
                if (i > 0) m = max(m, p[i - 1]); if (i + 1 < p.size) m = max(m, p[i + 1])
                e += if (k == 0 || k == 8) m * 0.5f else m
            }
            return e
        }
        fun bestAt(s: Int): Pair<Triple<Int, Int, Int>, Float> {
            var bx = 0; var ex = -1f
            for (x in 0..(w - s)) { val e = energy(col, x, s); if (e > ex) { ex = e; bx = x } }
            var by = 0; var ey = -1f
            for (y in 0..(h - s)) { val e = energy(row, y, s); if (e > ey) { ey = e; by = y } }
            return Triple(bx, by, s) to (ex + ey) / 8.5f
        }
        val maxS = min(w, h)
        val step = max(1, maxS / 100)
        var best: Triple<Int, Int, Int>? = null; var bestE = -1f
        var s = maxS
        while (s >= maxS * 6 / 10 && s >= 64) {
            val (c, e) = bestAt(s)
            if (e > bestE) { bestE = e; best = c }
            s -= step
        }
        val coarse = best ?: return null
        for (t in (coarse.third - step)..(coarse.third + step)) {
            if (t < 64 || t > maxS || t == coarse.third) continue
            val (c, e) = bestAt(t)
            if (e > bestE) { bestE = e; best = c }
        }
        val cand = best ?: return null
        return if (checkerScore(img.crop(cand.first, cand.second, cand.third, cand.third)) > 0) cand else null
    }

    /**
     * Busca el tablero en TODA la pantalla (puede ocupar solo una parte) usando los colores de
     * sus casillas, ya aprendidos al calibrar. Se usa para volver a encontrarlo en plena partida
     * si la ventana se movió o cambió de tamaño. Devuelve (x, y, lado) o null.
     */
    fun locateByColors(img: Rgb, light: FloatArray, dark: FloatArray, tol: Float = 30f): Triple<Int, Int, Int>? {
        val k = 4
        val w = img.width / k; val h = img.height / k
        val col = IntArray(w); val row = IntArray(h)
        val mask = BooleanArray(w * h)
        for (y in 0 until h) for (x in 0 until w) {
            val i = (y * k) * img.width + x * k
            val c = floatArrayOf(img.r(i).toFloat(), img.g(i).toFloat(), img.b(i).toFloat())
            if (dist3(c, light) < tol || dist3(c, dark) < tol) { mask[y * w + x] = true; col[x]++; row[y]++ }
        }
        fun run(p: IntArray): IntRange? {
            val mx = p.maxOrNull() ?: return null
            if (mx < 8) return null
            var best: IntRange? = null; var start = -1
            for (i in 0..p.size) {
                val on = i < p.size && p[i] >= mx * 0.3
                if (on && start < 0) start = i
                if (!on && start >= 0) { if (best == null || i - start > best.count()) best = start until i; start = -1 }
            }
            return best
        }
        val xr = run(col) ?: return null; val yr = run(row) ?: return null
        val side = max(xr.count(), yr.count())
        if (side < 24 || abs(xr.count() - yr.count()) > side / 5) return null
        // afinar con la cuadrícula en la imagen completa
        val m = k * 6
        val x0 = max(0, xr.first * k - m); val y0 = max(0, yr.first * k - m)
        val sideFull = min(min(img.width - x0, img.height - y0), side * k + 2 * m)
        val fine = locate(img.crop(x0, y0, sideFull, sideFull))
        return if (fine != null) Triple(x0 + fine.first, y0 + fine.second, fine.third)
        else Triple(xr.first * k, yr.first * k, side * k).takeIf { checkerScore(img.crop(it.first, it.second, it.third, it.third)) > 0 }
    }
}

/** Señales de tablero leído al revés: peones en la 1.ª/8.ª fila o peones blancos "delante" de los negros. */
fun backRankPawns(placement: String): Int {
    val sq = Board.placementToSquares(placement)
    var bad = 0
    for (f in 0..7) { if (abs(sq[f]) == 1) bad++; if (abs(sq[56 + f]) == 1) bad++ }
    val wp = sq.indices.filter { sq[it] == 1 }.map { it shr 3 }
    val bp = sq.indices.filter { sq[it] == -1 }.map { it shr 3 }
    if (wp.size >= 3 && bp.size >= 3 && wp.average() > bp.average() + 1) bad++
    return bad
}
