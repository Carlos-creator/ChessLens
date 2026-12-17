package com.chesslens.app

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.RadioButton
import android.widget.RadioGroup
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast

/** Pantalla principal: elegir motor y fuerza, dar permisos e iniciar el overlay. */
class MainActivity : Activity() {
    private val reqCapture = 7
    private lateinit var store: Store
    private lateinit var history: LinearLayout

    private fun prefs() = getSharedPreferences(CaptureService.PREFS, Context.MODE_PRIVATE)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = Store(filesDir)
        val pad = (16 * resources.displayMetrics.density).toInt()
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(pad, pad, pad, pad) }
        fun label(t: String, size: Float = 15f, bold: Boolean = false) = TextView(this).apply {
            text = t; textSize = size; setTextColor(Color.WHITE); if (bold) typeface = Typeface.DEFAULT_BOLD
            setPadding(0, pad / 2, 0, pad / 4)
        }.also { root.addView(it) }

        label("♞ ChessLens", 26f, true)
        label("Mira el tablero de cualquier app de ajedrez, te sugiere la mejor jugada y clasifica cada movimiento (incluida la Engañosa).", 14f)

        label("Motor", 17f, true)
        val engines = RadioGroup(this)
        val sf = RadioButton(this).apply { text = "Stockfish"; id = 1; setTextColor(Color.WHITE) }
        val rl = RadioButton(this).apply { text = "Agente RL (propio)"; id = 2; setTextColor(Color.WHITE) }
        engines.addView(sf); engines.addView(rl)
        engines.check(if (prefs().getString("engine", "stockfish") == "rl") 2 else 1)
        engines.setOnCheckedChangeListener { _, id -> prefs().edit().putString("engine", if (id == 2) "rl" else "stockfish").apply() }
        root.addView(engines)

        label("Fuerza", 17f, true)
        val strength = RadioGroup(this).apply { orientation = RadioGroup.HORIZONTAL }
        val opts = listOf("Rápido" to 300, "Normal" to 1000, "Máximo" to 3000)
        for ((i, o) in opts.withIndex()) strength.addView(RadioButton(this).apply { text = o.first; id = 10 + i; setTextColor(Color.WHITE) })
        val cur = prefs().getInt("movetime", 1000)
        strength.check(10 + opts.indexOfFirst { it.second == cur }.coerceAtLeast(0))
        strength.setOnCheckedChangeListener { _, id -> prefs().edit().putInt("movetime", opts[id - 10].second).apply() }
        root.addView(strength)

        label("Modo", 17f, true)
        val mode = RadioGroup(this).apply { orientation = RadioGroup.HORIZONTAL }
        mode.addView(RadioButton(this).apply { text = "Directo (flecha)"; id = 30; setTextColor(Color.WHITE) })
        mode.addView(RadioButton(this).apply { text = "Asistente (pistas)"; id = 31; setTextColor(Color.WHITE) })
        val hintStyle = RadioGroup(this).apply { orientation = RadioGroup.HORIZONTAL }
        hintStyle.addView(RadioButton(this).apply { text = "Pista: iluminar pieza"; id = 40; setTextColor(Color.WHITE) })
        hintStyle.addView(RadioButton(this).apply { text = "Encuadrar pieza"; id = 41; setTextColor(Color.WHITE) })
        mode.check(if (prefs().getString("mode", "direct") == "assist") 31 else 30)
        hintStyle.check(if (prefs().getString("hint_style", "glow") == "frame") 41 else 40)
        hintStyle.visibility = if (mode.checkedRadioButtonId == 31) android.view.View.VISIBLE else android.view.View.GONE
        mode.setOnCheckedChangeListener { _, id ->
            prefs().edit().putString("mode", if (id == 31) "assist" else "direct").apply()
            hintStyle.visibility = if (id == 31) android.view.View.VISIBLE else android.view.View.GONE
            Toast.makeText(this, if (id == 31) "Asistente: pulsa 🔍 Pista en el panel. 1.ª vez marca la pieza, 2.ª muestra la jugada." else "Directo: la flecha muestra la mejor jugada.", Toast.LENGTH_LONG).show()
        }
        hintStyle.setOnCheckedChangeListener { _, id -> prefs().edit().putString("hint_style", if (id == 41) "frame" else "glow").apply() }
        root.addView(mode); root.addView(hintStyle)

        root.addView(android.widget.CheckBox(this).apply {
            text = "Mostrar también la mejor jugada del rival (flecha naranja)"
            setTextColor(Color.WHITE)
            isChecked = prefs().getBoolean("opp_arrow", false)
            setOnCheckedChangeListener { _, v -> prefs().edit().putBoolean("opp_arrow", v).apply() }
        })
        root.addView(android.widget.CheckBox(this).apply {
            text = "✨ Buscar brillantes (sacrificios que mantienen la ventaja, flecha turquesa)"
            setTextColor(Color.WHITE)
            isChecked = prefs().getBoolean("seek_brilliant", false)
            setOnCheckedChangeListener { _, v -> prefs().edit().putBoolean("seek_brilliant", v).apply() }
        })

        val start = Button(this).apply { text = "▶ Iniciar overlay"; textSize = 18f }
        start.setOnClickListener { launch() }
        root.addView(start)
        val stop = Button(this).apply { text = "■ Detener" }
        stop.setOnClickListener { stopService(Intent(this, CaptureService::class.java)) }
        root.addView(stop)

        label("Cómo se usa", 17f, true)
        label("1. Pulsa Iniciar, elige «Pantalla completa» y acepta.\n2. Abre tu app de ajedrez en la posición inicial.\n3. En el panel flotante pulsa Tablero: ajusta el recuadro (arrástralo o pellízcalo) y confirma con ✓.\n4. Pulsa Iniciar y juega. Unirme sigue una partida ya empezada, Turno corrige a quién le toca y Análisis abre el reporte. Con — minimizas el panel.", 14f)

        label("Partidas pasadas", 17f, true)
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val lp = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        row.addView(Button(this).apply { text = "📥 Importar"; setOnClickListener { importDialog() } }, lp)
        row.addView(Button(this).apply { text = "⭐ Célebres"; setOnClickListener { famousDialog() } }, lp)
        root.addView(row)
        root.addView(Button(this).apply {
            text = "📤 Compartir diagnóstico"
            setOnClickListener {
                if (Diag.count(this@MainActivity) == 0) Toast.makeText(this@MainActivity, "Aún no hay diagnósticos: se guardan solos cuando se pierde el tablero.", Toast.LENGTH_LONG).show()
                runCatching { Diag.share(this@MainActivity) }.onFailure { Toast.makeText(this@MainActivity, "No se pudo compartir: ${it.message}", Toast.LENGTH_LONG).show() }
            }
        })
        history = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        root.addView(history)

        setContentView(ScrollView(this).apply { setBackgroundColor(Color.rgb(31, 30, 28)); addView(root) })
        if (Build.VERSION.SDK_INT >= 33) requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 3)
    }

    override fun onResume() {
        super.onResume()
        history.removeAllViews()
        val games = store.games()
        if (games.isEmpty()) history.addView(TextView(this).apply { text = "Aún no hay partidas."; setTextColor(Color.GRAY) })
        for (f in games.take(30)) history.addView(Button(this).apply {
            text = "📊 " + store.title(f)
            gravity = Gravity.START or Gravity.CENTER_VERTICAL
            setOnClickListener { startActivity(Intent(this@MainActivity, ReportActivity::class.java).putExtra("file", f.absolutePath)) }
        })
    }

    // --- importar partidas (igual que en PC) -------------------------------------------

    private fun importDialog() {
        val input = android.widget.EditText(this).apply {
            hint = "PGN, FEN o enlace de Lichess"; minLines = 4; gravity = Gravity.TOP
        }
        android.app.AlertDialog.Builder(this).setTitle("Importar partida")
            .setMessage("Pega un PGN (una o varias partidas), un FEN o un enlace de Lichess. Desde Chess.com: Compartir → PGN y pega el texto.")
            .setView(input)
            .setPositiveButton("Analizar") { _, _ -> analyseImported(input.text.toString(), null) }
            .setNegativeButton("Cancelar", null).show()
    }

    private fun famousDialog() {
        val names = FAMOUS.map { "${it.title} — ${it.white} vs ${it.black} (${it.date.take(4)})" }.toTypedArray()
        android.app.AlertDialog.Builder(this).setTitle("Partidas célebres")
            .setItems(names) { _, i -> analyseImported(FAMOUS[i].moves, FAMOUS[i].headers()) }.show()
    }

    private fun analyseImported(text: String, extra: Map<String, String>?) {
        val prog = android.app.ProgressDialog(this).apply { setMessage("Preparando…"); setCancelable(false); show() }
        Thread {
            try {
                val games = Importer.parse(text)
                val engine = Engines.forApp(this)
                var last: java.io.File? = null
                try {
                    for (g in games) {
                        val revs = Importer.review(engine, g.board, 600) { i, n -> runOnUiThread { prog.setMessage("Analizando jugada $i de $n…") } }
                        val id = store.newGameId()
                        store.saveGame(id, g.board, revs, extra ?: g.headers)
                        last = java.io.File(store.gamesDir, "$id.html")
                    }
                } finally { engine.close() }
                runOnUiThread {
                    prog.dismiss(); onResume()
                    last?.let { startActivity(Intent(this, ReportActivity::class.java).putExtra("file", it.absolutePath)) }
                }
            } catch (e: Exception) {
                runOnUiThread { prog.dismiss(); Toast.makeText(this, e.message ?: "No se pudo importar.", Toast.LENGTH_LONG).show() }
            }
        }.start()
    }

    private fun launch() {
        if (!Settings.canDrawOverlays(this)) { explainOverlayPermission(); return }
        if (CaptureService.running) { Toast.makeText(this, "El overlay ya está activo.", Toast.LENGTH_SHORT).show(); return }
        val mpm = getSystemService(MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        @Suppress("DEPRECATION") startActivityForResult(mpm.createScreenCaptureIntent(), reqCapture)
    }

    /**
     * Android 13+ bloquea "Mostrar sobre otras apps" para apps instaladas desde un APK
     * ("configuración restringida"). Se explica cómo desbloquearlo, con botones directos.
     */
    private fun explainOverlayPermission() {
        val restricted = Build.VERSION.SDK_INT >= 33
        val steps = if (restricted) """
            ChessLens necesita «Mostrar sobre otras apps» para dibujar la flecha encima del tablero.

            Como la instalaste desde un APK, Android puede bloquear ese permiso. Para desbloquearlo:

            1. Pulsa «Ajustes de la app».
            2. Toca el menú ⋮ (arriba a la derecha) y elige «Permitir configuración restringida». Confirma con tu huella o PIN.
            3. Vuelve aquí y pulsa «Dar permiso». Activa ChessLens en la lista.

            Si no ves la opción del paso 2, intenta primero «Dar permiso» una vez y luego repite el paso 1.
        """.trimIndent() else """
            ChessLens necesita «Mostrar sobre otras apps» para dibujar la flecha encima del tablero.

            Pulsa «Dar permiso», activa ChessLens y vuelve.
        """.trimIndent()
        val b = android.app.AlertDialog.Builder(this)
            .setTitle("Falta un permiso")
            .setMessage(steps)
            .setPositiveButton("Dar permiso") { _, _ ->
                startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
            }
            .setNegativeButton("Cancelar", null)
        if (restricted) b.setNeutralButton("Ajustes de la app") { _, _ ->
            startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))
        }
        b.show()
    }

    @Deprecated("API clásica, suficiente aquí")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION") super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != reqCapture) return
        if (resultCode != RESULT_OK || data == null) { Toast.makeText(this, "Sin permiso de captura no puedo ver el tablero.", Toast.LENGTH_LONG).show(); return }
        val i = Intent(this, CaptureService::class.java).putExtra(CaptureService.EXTRA_CODE, resultCode).putExtra(CaptureService.EXTRA_DATA, data)
        startForegroundService(i)
        moveTaskToBack(true)
    }
}
