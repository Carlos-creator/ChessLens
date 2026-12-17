package com.chesslens.app

import com.chesslens.core.Board
import com.chesslens.engine.Engine
import com.chesslens.review.Classifier
import com.chesslens.review.LiveReviewer
import com.chesslens.review.MoveReview
import java.net.HttpURLConnection
import java.net.URL

/** Una partida importada: posición inicial con sus jugadas y sus encabezados PGN. */
class ImportedGame(val board: Board, val headers: Map<String, String>)

class ImportError(msg: String) : Exception(msg)

/**
 * Importar partidas como en la versión de PC: pegar un PGN (una o varias partidas), un FEN,
 * o un enlace / código de partida de Lichess (que tiene una API pública de exportación).
 */
object Importer {
    private val LICHESS = Regex("""(?:lichess\.org/(?:[a-z]+/)?)?\b([A-Za-z0-9]{8})(?:[A-Za-z0-9]{4})?\b""")

    fun fetchLichess(id: String): String {
        val c = URL("https://lichess.org/game/export/$id?clocks=false&evals=false&literate=false").openConnection() as HttpURLConnection
        c.setRequestProperty("Accept", "application/x-chess-pgn"); c.setRequestProperty("User-Agent", "ChessLens")
        c.connectTimeout = 15000; c.readTimeout = 15000
        return try {
            if (c.responseCode != 200) throw ImportError("No pude bajar la partida $id de Lichess (error ${c.responseCode}).")
            c.inputStream.bufferedReader().readText()
        } catch (e: ImportError) { throw e } catch (e: Exception) {
            throw ImportError("No pude bajar la partida $id de Lichess (${e.message}).")
        } finally { c.disconnect() }
    }

    fun parse(text0: String, fetch: (String) -> String = ::fetchLichess): List<ImportedGame> {
        var text = text0.trim()
        if (text.isEmpty()) throw ImportError("Pega un PGN, un FEN o un enlace de Lichess.")
        if ("chess.com" in text && '[' !in text && "1." !in text)
            throw ImportError("Chess.com no deja bajar una partida por su enlace. En la partida usa Compartir → PGN, copia el texto y pégalo aquí.")
        val words = text.split(Regex("\\s+"))
        if (words[0].count { it == '/' } == 7 && '[' !in text && "://" !in text && words.size <= 6) {
            val b = runCatching { Board.fromFen(text) }.getOrNull()?.takeIf { it.isValid() }
                ?: throw ImportError("El FEN no es válido.")
            return listOf(ImportedGame(b, emptyMap()))
        }
        if ('[' !in text && !Regex("""\d+\.""").containsMatchIn(text)) {
            val m = LICHESS.find(text)
            if (m != null && ("lichess" in text || text.length == 8 || text.length == 12)) text = fetch(m.groupValues[1])
            else throw ImportError("No reconocí el formato. Pega un PGN, un FEN o un enlace de Lichess.")
        }
        val games = parsePgn(text)
        if (games.isEmpty()) throw ImportError("No encontré ninguna partida en el texto.")
        return games
    }

    /** Lector de PGN: encabezados, comentarios, variantes, NAG y números de jugada. */
    fun parsePgn(text: String): List<ImportedGame> {
        val out = ArrayList<ImportedGame>()
        var headers = LinkedHashMap<String, String>()
        val body = StringBuilder()
        fun flush() {
            if (headers.isEmpty() && body.isBlank()) return
            out.add(play(headers, body.toString()))
            headers = LinkedHashMap(); body.setLength(0)
        }
        for (line in text.lines()) {
            val t = line.trim()
            if (t.startsWith("[") && t.endsWith("]")) {
                if (body.isNotBlank()) flush()
                Regex("""\[(\w+)\s+"(.*)"\]""").find(t)?.let { headers[it.groupValues[1]] = it.groupValues[2] }
            } else body.append(' ').append(t)
        }
        flush()
        return out
    }

    private fun play(headers: Map<String, String>, movetext: String): ImportedGame {
        var s = movetext.replace(Regex("""\{[^}]*\}"""), " ").replace(Regex(""";[^\n]*"""), " ")
        while (true) { val r = s.replace(Regex("""\([^()]*\)"""), " "); if (r == s) break; s = r }
        val start = headers["FEN"]?.let { runCatching { Board.fromFen(it) }.getOrNull() } ?: Board.start()
        val b = start.copy()
        for (tok0 in s.split(Regex("\\s+"))) {
            var tok = tok0.replace(Regex("""^\d+\.+"""), "").replace(Regex("""[!?]+$"""), "")
            if (tok.isEmpty() || tok.startsWith("$") || tok in setOf("1-0", "0-1", "1/2-1/2", "*")) continue
            tok = tok.replace("0-0-0", "O-O-O").replace("0-0", "O-O")
            val mv = runCatching { b.parseSan(tok) }.getOrNull()
                ?: throw ImportError("El PGN tiene una jugada ilegal o mal escrita: $tok (jugada ${b.fullmove}).")
            b.push(mv)
        }
        return ImportedGame(b, headers)
    }

    /** Análisis del profesor de una partida completa (jugada por jugada con el motor). */
    fun review(engine: Engine, game: Board, ms: Int, progress: (Int, Int) -> Unit = { _, _ -> }): List<MoveReview> {
        val moves = game.moveStack.toList()
        val b = (game.root ?: Board.start()).copy()
        val rv = LiveReviewer()
        fun an(x: Board) = if (x.isGameOver(true)) Classifier.terminalAnalysis(x) else engine.analyse(x, ms, 2)
        rv.onPosition(b.copy(), an(b), null)
        for ((i, m) in moves.withIndex()) {
            progress(i + 1, moves.size)
            b.push(m)
            rv.onPosition(b.copy(), an(b), m)
        }
        return rv.reviews.toList()
    }
}
