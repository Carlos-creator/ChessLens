package com.chesslens.app

import android.annotation.SuppressLint
import android.app.Activity
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.RectF
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.os.Looper
import android.util.DisplayMetrics
import android.util.TypedValue
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import com.chesslens.core.Board
import com.chesslens.core.STARTING_BOARD_FEN
import com.chesslens.engine.Engine
import com.chesslens.engine.RlEngine
import com.chesslens.engine.StockfishEngine
import com.chesslens.review.MoveReview
import com.chesslens.vision.BoardGeometry
import com.chesslens.vision.BoardLocator
import com.chesslens.vision.Rgb
import com.chesslens.vision.TemplateClassifier
import java.io.File
import kotlin.math.abs

/**
 * Servicio en primer plano: captura la pantalla con MediaProjection, lee el tablero, consulta
 * el motor y dibuja la flecha encima. Para que la flecha no "ensucie" la lectura, la capa se
 * oculta un instante solo cuando algo cambió en el tablero (se compara una huella por casilla).
 */
class CaptureService : Service() {
    companion object {
        const val EXTRA_CODE = "code"
        const val EXTRA_DATA = "data"
        @Volatile var running = false
        const val PREFS = "chesslens"
    }

    private lateinit var wm: WindowManager
    private val main = Handler(Looper.getMainLooper())
    private lateinit var bgThread: HandlerThread
    private lateinit var bg: Handler
    private var projection: MediaProjection? = null
    private var display: VirtualDisplay? = null
    private var reader: ImageReader? = null
    private var screenW = 0
    private var screenH = 0

    @Volatile private var frame: ScreenFrame? = null
    @Volatile private var frameTime = 0L

    private lateinit var store: Store
    private var overlay: BoardOverlayView? = null
    private var panel: View? = null
    private lateinit var statusView: TextView
    private lateinit var playBtn: Button
    private var selector: View? = null

    private var geometry: BoardGeometry? = null
    private var classifier: TemplateClassifier? = null
    private var pipeline: Pipeline? = null
    private var engine: Engine? = null
    private var gameId: String? = null
    @Volatile private var active = false
    private var worker: Thread? = null
    private var baseline: FloatArray? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        wm = getSystemService(WINDOW_SERVICE) as WindowManager
        store = Store(filesDir)
        bgThread = HandlerThread("captura").apply { start() }
        bg = Handler(bgThread.looper)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForegroundCompat()
        if (projection == null && intent != null) {
            val code = intent.getIntExtra(EXTRA_CODE, Activity.RESULT_CANCELED)
            @Suppress("DEPRECATION") val data: Intent? = intent.getParcelableExtra(EXTRA_DATA)
            if (data == null) { stopSelf(); return START_NOT_STICKY }
            val mpm = getSystemService(MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
            projection = mpm.getMediaProjection(code, data)
            projection!!.registerCallback(object : MediaProjection.Callback() {
                override fun onStop() { main.post { stopSelf() } }
            }, main)
            setupCapture()
            showPanel()
            store.loadCalibration()?.let { (g, c) -> geometry = g; classifier = c; showOverlay(g) }
            setStatus(if (classifier == null) "Pulsa ◎ Calibrar con la partida en la posición inicial." else "Listo. Pulsa ▶ para empezar.")
            running = true
        }
        return START_NOT_STICKY
    }

    private fun startForegroundCompat() {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("captura", "ChessLens", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val n = Notification.Builder(this, "captura").setContentTitle("ChessLens está mirando el tablero")
            .setSmallIcon(R.drawable.ic_notif).setContentIntent(open).build()
        if (Build.VERSION.SDK_INT >= 29) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
        else startForeground(1, n)
    }

    @SuppressLint("WrongConstant")
    private fun setupCapture() {
        val m = DisplayMetrics()
        @Suppress("DEPRECATION") wm.defaultDisplay.getRealMetrics(m)
        screenW = m.widthPixels; screenH = m.heightPixels
        reader = ImageReader.newInstance(screenW, screenH, PixelFormat.RGBA_8888, 2)
        reader!!.setOnImageAvailableListener({ r ->
            val img = r.acquireLatestImage() ?: return@setOnImageAvailableListener
            try {
                val plane = img.planes[0]
                val buf = plane.buffer
                // Copia en bloque (rápida); solo se convierte a píxeles la zona del tablero cuando se necesita.
                if (System.currentTimeMillis() - frameTime < 60) return@setOnImageAvailableListener // a lo más ~15 cuadros/s
                val bytes = ByteArray(buf.remaining())
                buf.get(bytes)
                frame = ScreenFrame(screenW, screenH, bytes, plane.rowStride, plane.pixelStride); frameTime = System.currentTimeMillis()
            } finally { img.close() }
        }, bg)
        display = projection!!.createVirtualDisplay("chesslens", screenW, screenH, m.densityDpi,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, reader!!.surface, null, bg)
    }

    // --- ventanas flotantes -----------------------------------------------------------------

    private fun overlayParams(w: Int, h: Int, touchable: Boolean) = WindowManager.LayoutParams(
        w, h, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
        (if (touchable) 0 else WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE) or
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
            WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
        PixelFormat.TRANSLUCENT,
    ).apply {
        gravity = Gravity.TOP or Gravity.START
        if (Build.VERSION.SDK_INT >= 28) layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
    }

    private fun showOverlay(g: BoardGeometry) {
        overlay?.let { wm.removeView(it) }
        val v = BoardOverlayView(this).apply { geometry = g }
        val p = overlayParams(g.size, g.size, false).apply { x = g.x; y = g.y }
        wm.addView(v, p)
        overlay = v
        // Algunos teléfonos desplazan las ventanas flotantes (barra de estado, recorte de cámara): corregirlo.
        v.post {
            val loc = IntArray(2); v.getLocationOnScreen(loc)
            val dx = loc[0] - g.x; val dy = loc[1] - g.y
            if ((dx != 0 || dy != 0) && overlay === v) { p.x -= dx; p.y -= dy; runCatching { wm.updateViewLayout(v, p) } }
        }
    }

    private fun dp(v: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics).toInt()

    @SuppressLint("ClickableViewAccessibility", "SetTextI18n")
    private fun showPanel() {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.argb(225, 32, 32, 32)); setPadding(dp(6), dp(4), dp(6), dp(6))
        }
        val title = TextView(this).apply { text = "♞ ChessLens  ⠿"; setTextColor(Color.WHITE); textSize = 13f }
        box.addView(title)
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        fun btn(label: String, action: () -> Unit) = Button(this).apply {
            text = label; textSize = 12f; minWidth = 0; minimumWidth = 0; setPadding(dp(8), 0, dp(8), 0)
            setOnClickListener { action() }
        }.also { row.addView(it, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(40))) }
        btn("◎") { startCalibration() }
        playBtn = btn("▶") { toggle() }
        btn("⏯") { join() }
        btn("⇄") { pipeline?.flipTurn(); setStatus("Turno cambiado a mano.") }
        btn("📊") { openReport() }
        btn("✕") { stopSelf() }
        box.addView(row)
        statusView = TextView(this).apply { setTextColor(Color.rgb(220, 220, 220)); textSize = 12f; maxWidth = dp(300) }
        box.addView(statusView)
        val p = overlayParams(WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT, true)
            .apply { x = dp(8); y = screenH - dp(260) }
        var dx = 0f; var dy = 0f
        title.setOnTouchListener { _, e ->
            when (e.action) {
                MotionEvent.ACTION_DOWN -> { dx = p.x - e.rawX; dy = p.y - e.rawY }
                MotionEvent.ACTION_MOVE -> { p.x = (e.rawX + dx).toInt(); p.y = (e.rawY + dy).toInt(); wm.updateViewLayout(box, p) }
            }
            true
        }
        wm.addView(box, p)
        panel = box
    }

    private fun setStatus(s: String) = main.post { if (::statusView.isInitialized) statusView.text = s }

    // --- calibración ------------------------------------------------------------------------

    private fun startCalibration() {
        if (active) toggle()
        lateinit var v: RegionSelectView
        v = RegionSelectView(this) { r ->
            // Pasar del sistema de coordenadas de la vista al de la pantalla capturada.
            val loc = IntArray(2); v.getLocationOnScreen(loc)
            r?.offset(loc[0].toFloat(), loc[1].toFloat())
            main.post { finishRegion(r) }
        }
        selector = v
        panel?.visibility = View.GONE; overlay?.visibility = View.GONE
        wm.addView(v, overlayParams(WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.MATCH_PARENT, true))
    }

    private fun finishRegion(r: RectF?) {
        selector?.let { wm.removeView(it) }; selector = null
        if (r == null) { panel?.visibility = View.VISIBLE; overlay?.visibility = View.VISIBLE; return }
        // Esperar un cuadro limpio (sin el selector) antes de capturar.
        val t = System.currentTimeMillis()
        bg.postDelayed({
            val f = waitFrame(t + 150)
            main.post { panel?.visibility = View.VISIBLE }
            if (f == null) { setStatus("No llegó ninguna captura de pantalla."); return@postDelayed }
            calibrateIn(f, r)
        }, 400)
    }

    private fun waitFrame(after: Long, timeoutMs: Long = 1500): ScreenFrame? {
        val end = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < end) { if (frameTime > after) return frame; Thread.sleep(30) }
        return frame
    }

    private fun calibrateIn(f: ScreenFrame, r: RectF) {
        val x0 = r.left.toInt().coerceIn(0, f.width - 1); val y0 = r.top.toInt().coerceIn(0, f.height - 1)
        val w = r.width().toInt().coerceAtMost(f.width - x0); val h = r.height().toInt().coerceAtMost(f.height - y0)
        val area = f.crop(x0, y0, w, h)
        val loc = BoardLocator.locate(area) ?: Triple(0, 0, minOf(w, h))
        val board = area.crop(loc.first, loc.second, loc.third, loc.third)
        val old = classifier
        // ¿Partida a medias y ya calibrado? Solo reubicar (calibrar de cero aprendería mal las piezas).
        if (old != null) {
            for (fl in listOf(geometry?.flipped ?: false, !(geometry?.flipped ?: false))) {
                val fen = old.classify(board, fl).placementFen()
                if (fen == STARTING_BOARD_FEN) break
                if (fen.count { it == 'K' } == 1 && fen.count { it == 'k' } == 1 && com.chesslens.vision.backRankPawns(fen) == 0) {
                    val g = BoardGeometry(x0 + loc.first, y0 + loc.second, loc.third, fl)
                    applyCalibration(g, old, "Tablero reubicado usando las piezas ya aprendidas. Pulsa ⏯ para unirte a la partida.")
                    return
                }
            }
        }
        val flipped = TemplateClassifier.detectFlipped(board)
        val clf = TemplateClassifier.calibrate(board, flipped)
        val g = BoardGeometry(x0 + loc.first, y0 + loc.second, loc.third, flipped)
        val check = clf.classify(board, flipped).placementFen()
        val msg = buildString {
            append("Calibrado: tablero de ${g.size}px, ${if (flipped) "negras" else "blancas"} abajo.")
            if (clf.dropped > 0) append(" Ojo: ${clf.dropped} casillas no estaban como en la posición inicial; las ignoré.")
            if (check != STARTING_BOARD_FEN) append(" La lectura no calza con la posición inicial: vuelve a calibrar antes de la primera jugada.")
            else append(" Pulsa ▶.")
        }
        applyCalibration(g, clf, msg)
    }

    private fun applyCalibration(g: BoardGeometry, clf: TemplateClassifier, msg: String) {
        geometry = g; classifier = clf; pipeline = null
        store.saveCalibration(g, clf)
        main.post { showOverlay(g) }
        setStatus(msg)
    }

    // --- bucle en vivo ---------------------------------------------------------------------------

    private fun prefs() = getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    private fun rlEngine(): Engine {
        val model = assets.open("chesslens.onnx").use { it.readBytes() }
        return RlEngine(OrtEvaluator(model))
    }

    private fun makeEngine(): Engine {
        if (prefs().getString("engine", "stockfish") == "rl") return rlEngine()
        val bin = File(applicationInfo.nativeLibraryDir, "libstockfish.so")
        return try {
            if (!bin.exists()) error("no hay Stockfish para este procesador")
            StockfishEngine(bin)
        } catch (e: Exception) {
            setStatus("Stockfish no pudo arrancar (${e.message}); uso el Agente RL.")
            Thread.sleep(1500)
            rlEngine()
        }
    }

    private fun toggle() {
        if (active) { active = false; main.post { playBtn.text = "▶" }; setStatus("En pausa."); return }
        val g = geometry; val c = classifier
        if (g == null || c == null) { setStatus("Primero calibra (◎)."); return }
        active = true
        playBtn.text = "⏸"
        worker = Thread {
            try {
                if (engine == null) { setStatus("Cargando motor…"); engine = makeEngine() }
                val movetime = prefs().getInt("movetime", 1000)
                if (pipeline == null) pipeline = Pipeline(c, g, engine!!, movetime, stableFrames = 1) { b, r -> saveGame(b, r) }
                pipeline!!.engine = engine!!; pipeline!!.movetimeMs = movetime
                setStatus("Mirando el tablero con ${engine!!.name}…")
                loop()
            } catch (e: Exception) {
                active = false; main.post { playBtn.text = "▶" }
                setStatus("Error: ${e.message}")
            }
        }.apply { start() }
    }

    private fun join() {
        if (!active) toggle()
        pipeline?.joinNow(null) ?: main.postDelayed({ pipeline?.joinNow(null) }, 800)
        setStatus("Uniéndome a la partida en curso…")
    }

    /** Huella por casilla: color medio del centro de cada una (para saber si algo cambió). */
    private fun fingerprint(img: Rgb): FloatArray {
        val out = FloatArray(64 * 3)
        val c = img.width / 8
        for (r in 0..7) for (col in 0..7) {
            var sr = 0f; var sg = 0f; var sb = 0f; var n = 0
            var y = r * c + c / 5
            while (y < (r + 1) * c - c / 5) {
                var x = col * c + c / 5
                while (x < (col + 1) * c - c / 5) { val i = y * img.width + x; sr += img.r(i); sg += img.g(i); sb += img.b(i); n++; x += 3 }
                y += 3
            }
            val k = (r * 8 + col) * 3
            out[k] = sr / n; out[k + 1] = sg / n; out[k + 2] = sb / n
        }
        return out
    }

    private fun changed(a: FloatArray?, b: FloatArray): Boolean =
        a == null || (0 until 64).any { k -> (0..2).sumOf { abs(a[k * 3 + it] - b[k * 3 + it]).toDouble() } > 24 }

    private fun boardCrop(f: ScreenFrame, g: BoardGeometry) = f.crop(g.x, g.y, g.size, g.size)

    /** Captura limpia: oculta la capa, espera un cuadro nuevo y la vuelve a mostrar. */
    private fun cleanCapture(g: BoardGeometry): Pair<Rgb, Rgb>? {
        val t = System.currentTimeMillis()
        main.post { overlay?.visibility = View.INVISIBLE }
        val a = waitFrame(t + 90) ?: return null
        val t2 = System.currentTimeMillis()
        val b = waitFrame(t2 + 110) ?: return null
        main.post { overlay?.visibility = View.VISIBLE }
        return boardCrop(a, g) to boardCrop(b, g)
    }

    private fun loop() {
        while (active) {
            val p = pipeline ?: break
            val g = p.geometry
            val f = frame
            if (f == null) { Thread.sleep(200); continue }
            val fp = fingerprint(boardCrop(f, g))
            if (!changed(baseline, fp)) { Thread.sleep(250); continue }
            val (a, b) = cleanCapture(g) ?: continue
            val clf = classifier!!
            if (clf.classify(a, g.flipped).placementFen() != clf.classify(b, g.flipped).placementFen()) {
                Thread.sleep(120); continue // todavía se está moviendo una pieza
            }
            val res = p.step(b)
            if (res != null) show(res)
            if (p.geometry != g) main.post { overlay?.geometry = p.geometry }
            Thread.sleep(200) // deja que se dibuje la flecha nueva
            frame?.let { baseline = fingerprint(boardCrop(it, p.geometry)) }
        }
    }

    private fun show(res: FrameResult) {
        val an = res.analysis
        val rv = res.review
        main.post {
            val o = overlay ?: return@post
            o.geometry = o.geometry?.withFlipped(res.flipped)
            o.arrow = an?.lines?.firstOrNull()?.move?.takeIf { an.engine != "terminal" }
            o.whiteCp = an?.best?.score?.whiteCp()
            if (rv != null) { o.badgeSquare = rv.move.to; o.badgeClass = rv.cls }
            if (res.newGame || an == null) { o.badgeClass = null }
            if (an == null) { o.arrow = null; o.whiteCp = null }
            o.invalidate()
        }
        val best = an?.lines?.firstOrNull()
        val sb = StringBuilder()
        if (rv != null) sb.append("${rv.san}: ${rv.cls.label}. ")
        if (best != null && an.engine != "terminal") {
            val san = runCatching { res.board.san(best.move) }.getOrDefault(best.move.uci())
            sb.append("Mejor: $san (${best.score.label()})")
        }
        if (res.board.isGameOver(true)) sb.append("Fin de la partida: ${res.board.result()}. Pulsa 📊.")
        if (res.status.isNotEmpty()) sb.append("\n").append(res.status)
        setStatus(sb.toString())
        if (gameId == null && res.board.moveStack.isNotEmpty()) gameId = store.newGameId()
        if (res.newGame) gameId = null
    }

    private fun saveGame(b: Board, r: List<MoveReview>) {
        val id = gameId ?: store.newGameId()
        store.saveGame(id, b, r)
        gameId = null
    }

    private fun openReport() {
        val p = pipeline
        val b = p?.currentGame()
        val file = if (b != null) {
            val id = gameId ?: store.newGameId().also { gameId = it }
            store.saveGame(id, b, p.reviewer.reviews.toList()); gameId = id
            File(store.gamesDir, "$id.html")
        } else store.games().firstOrNull()
        if (file == null) { setStatus("Todavía no hay partidas para analizar."); return }
        startActivity(Intent(this, ReportActivity::class.java).putExtra("file", file.absolutePath)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    override fun onDestroy() {
        active = false
        running = false
        pipeline?.currentGame()?.let { saveGame(it, pipeline!!.reviewer.reviews.toList()) }
        listOfNotNull(overlay, panel, selector).forEach { runCatching { wm.removeView(it) } }
        display?.release(); reader?.close(); projection?.stop()
        engine?.close()
        bgThread.quitSafely()
        super.onDestroy()
    }
}

/** Captura de pantalla cruda (RGBA del ImageReader). */
class ScreenFrame(val width: Int, val height: Int, val bytes: ByteArray, private val rowStride: Int, private val pixelStride: Int) {
    fun crop(x: Int, y: Int, w: Int, h: Int): Rgb {
        val out = IntArray(w * h)
        for (yy in 0 until h) {
            val sy = (y + yy).coerceIn(0, height - 1)
            val row = sy * rowStride
            for (xx in 0 until w) {
                val o = row + (x + xx).coerceIn(0, width - 1) * pixelStride
                out[yy * w + xx] = (0xFF shl 24) or ((bytes[o].toInt() and 255) shl 16) or
                    ((bytes[o + 1].toInt() and 255) shl 8) or (bytes[o + 2].toInt() and 255)
            }
        }
        return Rgb(w, h, out)
    }
}
