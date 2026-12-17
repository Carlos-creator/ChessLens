package com.chesslens.app

import android.app.Activity
import android.os.Bundle
import android.webkit.WebView
import java.io.File

/** Muestra el análisis post-partida (HTML) dentro de la app. */
class ReportActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val web = WebView(this)
        val f = intent.getStringExtra("file")?.let { File(it) }
        val html = if (f != null && f.exists()) f.readText() else "<p>No encontré el análisis.</p>"
        web.loadDataWithBaseURL(null, html, "text/html", "utf-8", null)
        setContentView(web)
    }
}
