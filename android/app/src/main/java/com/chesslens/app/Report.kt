package com.chesslens.app

import com.chesslens.core.Board
import com.chesslens.review.MoveClass
import com.chesslens.review.MoveReview

/** Análisis post-partida tipo profesor, en HTML (se ve dentro de la app). */
object Report {
    private fun hex(c: Int) = String.format("#%06X", c and 0xFFFFFF)
    private val FIG = mapOf('K' to "♔", 'Q' to "♕", 'R' to "♖", 'B' to "♗", 'N' to "♘")

    private fun figurine(san: String) = if (san.isNotEmpty() && san[0] in FIG) FIG[san[0]] + san.substring(1) else san

    fun accuracy(reviews: List<MoveReview>, color: Boolean): Double? {
        val r = reviews.filter { it.color == color }
        return if (r.isEmpty()) null else r.map { it.accuracy }.average()
    }

    private fun coach(reviews: List<MoveReview>, color: Boolean): String {
        val r = reviews.filter { it.color == color }
        if (r.isEmpty()) return "Sin jugadas analizadas."
        val acc = accuracy(reviews, color)!!
        val bad = r.filter { it.cls == MoveClass.BLUNDER || it.cls == MoveClass.MISTAKE }
        val good = r.count { it.cls in setOf(MoveClass.BRILLIANT, MoveClass.GREAT, MoveClass.BEST) }
        val tricky = r.count { it.cls == MoveClass.TRICKY }
        val sb = StringBuilder()
        sb.append(when {
            acc >= 90 -> "Partida muy sólida (precisión ${"%.1f".format(acc)}%). "
            acc >= 75 -> "Buena partida (precisión ${"%.1f".format(acc)}%), con algunos detalles por pulir. "
            else -> "Partida irregular (precisión ${"%.1f".format(acc)}%): revisa los momentos clave. "
        })
        if (good > 0) sb.append(if (good == 1) "Encontraste 1 jugada de máxima calidad. " else "Encontraste $good jugadas de máxima calidad. ")
        if (tricky > 0) sb.append(if (tricky == 1) "Hiciste 1 jugada engañosa que puso a prueba al rival. " else "Hiciste $tricky jugadas engañosas que pusieron a prueba al rival. ")
        if (bad.isNotEmpty()) {
            val w = bad.maxBy { it.epLoss }
            sb.append("El momento clave fue ${w.moveNumber}${if (w.color) "." else "..."} ${w.san}")
            if (w.bestSan != null) sb.append(": era mejor ${w.bestSan}")
            sb.append(". ")
        } else sb.append("No cometiste errores graves. ")
        return sb.toString()
    }

    fun html(id: String, board: Board, reviews: List<MoveReview>, headers: Map<String, String> = emptyMap()): String {
        val sb = StringBuilder()
        sb.append("""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Análisis $id</title><style>
body{font-family:sans-serif;background:#1f1e1c;color:#eee;margin:12px}h1{font-size:20px}h2{font-size:16px;margin-top:20px;color:#bbb}
.acc{display:flex;gap:12px}.acc div{flex:1;background:#2b2a27;border-radius:8px;padding:10px;text-align:center}.acc b{font-size:24px;display:block}
table{border-collapse:collapse;width:100%}td{padding:4px 6px;border-bottom:1px solid #333}.num{color:#888;width:28px}
.badge{display:inline-block;min-width:22px;padding:0 4px;border-radius:10px;color:#fff;font-weight:bold;text-align:center;font-size:12px;margin-right:4px}
.chips{display:flex;flex-wrap:wrap;gap:6px}.chip{background:#2b2a27;border-radius:12px;padding:4px 8px}
p{line-height:1.4}</style></head><body>""")
        val players = if ((headers["White"] ?: "Blancas") != "Blancas") "${headers["White"]} vs ${headers["Black"]}" else null
        sb.append("<h1>Análisis de la partida</h1>")
        if (players != null) sb.append("<p><b>$players</b>${headers["Annotator"]?.let { " · $it" } ?: ""}<br>${headers["Event"] ?: ""} ${headers["Date"]?.take(4) ?: ""}</p>")
        sb.append("<p>${id.replace('_', ' ')} · Resultado: ${board.result()}</p>")
        headers["Pistas"]?.let { sb.append("<p>🔍 Modo asistente: usaste $it pistas.</p>") }
        sb.append("<h2>Precisión</h2><div class=\"acc\">")
        for ((name, c) in listOf("Blancas" to true, "Negras" to false)) {
            val a = accuracy(reviews, c)
            sb.append("<div>$name<b>${a?.let { "%.1f".format(it) } ?: "–"}</b></div>")
        }
        sb.append("</div><h2>El profesor dice</h2>")
        sb.append("<p><b>Blancas:</b> ${coach(reviews, true)}</p><p><b>Negras:</b> ${coach(reviews, false)}</p>")
        sb.append("<h2 id=\"lista-jugadas\">Partida</h2><table>")
        val byPly = reviews.associateBy { it.ply }
        val start = board.root?.copy() ?: Board.start()
        val sans = ArrayList<Triple<Int, Boolean, String>>()
        val b = start.copy()
        for (m in board.moveStack) { sans.add(Triple(b.ply() + 1, b.turn, b.san(m))); b.push(m) }
        fun cell(t: Triple<Int, Boolean, String>?): String {
            if (t == null) return "<td></td>"
            val r = byPly[t.first]
            val badge = r?.let { "<span class=\"badge\" style=\"background:${hex(it.cls.color)}\" title=\"${it.cls.label}\">${it.cls.symbol}</span>" } ?: ""
            return "<td>$badge${figurine(t.third)}</td>"
        }
        var i = 0
        while (i < sans.size) {
            val t = sans[i]
            val n = (t.first + 1) / 2
            if (t.second) {
                val nx = sans.getOrNull(i + 1)?.takeIf { !it.second }
                sb.append("<tr><td class=\"num\">$n.</td>${cell(t)}${cell(nx)}</tr>")
                i += if (nx != null) 2 else 1
            } else {
                sb.append("<tr><td class=\"num\">$n.</td>${cell(null)}${cell(t)}</tr>")
                i++
            }
        }
        sb.append("</table><h2>Resumen</h2>")
        for ((name, c) in listOf("Blancas" to true, "Negras" to false)) {
            sb.append("<p>$name</p><div class=\"chips\">")
            for (cls in MoveClass.DISPLAY_ORDER) {
                val k = reviews.count { it.color == c && it.cls == cls }
                if (k > 0) sb.append("<span class=\"chip\"><span class=\"badge\" style=\"background:${hex(cls.color)}\">${cls.symbol}</span>$k ${cls.label}</span>")
            }
            sb.append("</div>")
        }
        sb.append("<h2>Jugada a jugada</h2><table>")
        for (r in reviews) {
            sb.append("<tr><td class=\"num\">${r.moveNumber}${if (r.color) "." else "..."}</td><td>${figurine(r.san)}</td>")
            sb.append("<td><span class=\"badge\" style=\"background:${hex(r.cls.color)}\">${r.cls.symbol}</span>${r.cls.label}</td>")
            sb.append("<td>${if (r.bestSan != null && r.bestSan != r.san) "Mejor: ${figurine(r.bestSan)}" else ""}</td></tr>")
        }
        sb.append("</table><h2>PGN</h2><pre style=\"white-space:pre-wrap\">${board.pgn()}</pre></body></html>")
        return sb.toString()
    }
}
