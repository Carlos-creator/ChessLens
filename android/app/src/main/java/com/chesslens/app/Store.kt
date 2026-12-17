package com.chesslens.app

import com.chesslens.core.Board
import com.chesslens.review.MoveReview
import com.chesslens.vision.BoardGeometry
import com.chesslens.vision.TemplateClassifier
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Guarda calibración e historial de partidas en la carpeta privada de la app. */
class Store(private val dir: File) {
    private val calibFile = File(dir, "calibracion.bin")
    val gamesDir = File(dir, "partidas").apply { mkdirs() }

    private val piecesDir = File(dir, "piezas")

    fun saveCalibration(geo: BoardGeometry, clf: TemplateClassifier) {
        DataOutputStream(calibFile.outputStream().buffered()).use { o ->
            o.writeInt(2); o.writeInt(geo.x); o.writeInt(geo.y); o.writeInt(geo.size); o.writeBoolean(geo.flipped)
            writeClf(o, clf)
        }
    }

    fun loadCalibration(): Pair<BoardGeometry, TemplateClassifier>? {
        if (!calibFile.exists()) return null
        return runCatching {
            DataInputStream(calibFile.inputStream().buffered()).use { i ->
                check(i.readInt() == 2)
                val geo = BoardGeometry(i.readInt(), i.readInt(), i.readInt(), i.readBoolean())
                geo to readClf(i)
            }
        }.getOrNull()
    }

    /** Guarda un juego completo de piezas (aprendido en la posición inicial) por tema de tablero,
     *  para poder unirse más tarde a partidas en curso en ese mismo tablero. */
    fun rememberPieces(clf: TemplateClassifier) {
        val l = clf.bgLight ?: return; val d = clf.bgDark ?: return
        if (!clf.complete) return
        piecesDir.mkdirs()
        val key = (l.toList() + d.toList()).joinToString("-") { it.toInt().toString() }
        DataOutputStream(File(piecesDir, "$key.bin").outputStream().buffered()).use { writeClf(it, clf) }
    }

    /** Piezas para una partida ya empezada: las aprendidas en un tablero con los mismos colores,
     *  luego las de cualquier otro tablero y al final el juego base incluido en la app (se compara la
     *  forma de las piezas, no el color de las casillas). Devuelve el primero que lea una posición
     *  creíble en `board`, con los colores de este tablero. */
    fun knownPieces(probe: TemplateClassifier, board: com.chesslens.vision.Rgb, base: () -> ByteArray?): TemplateClassifier? {
        val sets = ArrayList<TemplateClassifier>()
        (piecesDir.listFiles() ?: emptyArray()).sortedByDescending { it.lastModified() }.forEach { f ->
            runCatching { DataInputStream(f.inputStream().buffered()).use { readClf(it) } }.getOrNull()?.let { sets.add(it) }
        }
        sets.sortBy { !probe.sameTheme(it) }
        base()?.let { b -> runCatching { DataInputStream(b.inputStream()).use { readClf(it) } }.getOrNull()?.let { sets.add(it) } }
        for (c in sets) {
            val clf = TemplateClassifier(c.templates, c.labels, c.emptyFg, probe.bgLight, probe.bgDark)
            if (listOf(false, true).any { credible(clf.classify(board, it).placementFen()) }) return clf
        }
        return null
    }

    private fun credible(fen: String) = fen.count { it == 'K' } == 1 && fen.count { it == 'k' } == 1 &&
        com.chesslens.vision.backRankPawns(fen) == 0

    private fun writeClf(o: DataOutputStream, clf: TemplateClassifier) {
        o.writeFloat(clf.emptyFg)
        for (bg in listOf(clf.bgLight, clf.bgDark)) for (i in 0..2) o.writeFloat(bg?.get(i) ?: -1f)
        o.writeInt(clf.templates.size)
        for ((t, l) in clf.templates.zip(clf.labels)) {
            o.writeChar(l.code); o.writeInt(t.size); for (v in t) o.writeFloat(v)
        }
    }

    private fun readClf(i: DataInputStream): TemplateClassifier {
        val ef = i.readFloat()
        val bgs = List(2) { FloatArray(3) { i.readFloat() } }
        val n = i.readInt()
        val ts = ArrayList<FloatArray>(); val ls = ArrayList<Char>()
        repeat(n) { ls.add(i.readChar()); val sz = i.readInt(); ts.add(FloatArray(sz) { i.readFloat() }) }
        return TemplateClassifier(ts, ls, ef, bgs[0].takeIf { it[0] >= 0 }, bgs[1].takeIf { it[0] >= 0 })
    }

    fun newGameId(): String {
        val base = SimpleDateFormat("yyyy-MM-dd_HH-mm-ss", Locale.US).format(Date())
        var id = base; var k = 2
        while (File(gamesDir, "$id.pgn").exists()) id = "$base-${k++}"
        return id
    }

    fun saveGame(id: String, board: Board, reviews: List<MoveReview>, headers: Map<String, String> = emptyMap()) {
        val h = linkedMapOf("Event" to "ChessLens", "Date" to id.take(10).replace('-', '.'), "White" to "Blancas", "Black" to "Negras")
        h.putAll(headers.filterKeys { it != "FEN" && it != "SetUp" && it != "Result" })
        File(gamesDir, "$id.pgn").writeText(board.pgn(h))
        File(gamesDir, "$id.html").writeText(Report.html(id, board, reviews, h))
    }

    /** Título legible para el historial: jugadores si los hay, si no la fecha y hora. */
    fun title(f: File): String {
        val pgn = File(gamesDir, f.nameWithoutExtension + ".pgn").takeIf { it.exists() }?.readText() ?: ""
        fun tag(k: String) = Regex("""\[$k "(.*)"\]""").find(pgn)?.groupValues?.get(1)
        val w = tag("White"); val b = tag("Black")
        val when_ = f.nameWithoutExtension.replace('_', ' ')
        return if (w != null && b != null && w != "Blancas") "$w vs $b · ${tag("Date")?.take(4) ?: when_}" else when_
    }

    fun games(): List<File> = gamesDir.listFiles { f -> f.name.endsWith(".html") }?.sortedByDescending { it.name } ?: emptyList()
}
