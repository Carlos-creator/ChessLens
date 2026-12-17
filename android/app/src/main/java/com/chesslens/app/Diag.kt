package com.chesslens.app

import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.os.Build
import androidx.core.content.FileProvider
import com.chesslens.vision.BoardGeometry
import com.chesslens.vision.Rgb
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/**
 * Diagnóstico: guarda las últimas líneas del registro y, cada vez que se pierde el tablero,
 * una captura de la pantalla. Desde la app se comparte todo en un .zip.
 */
object Diag {
    private val lines = ArrayDeque<String>()
    private val fmt = SimpleDateFormat("HH:mm:ss.SSS", Locale.US)
    @Volatile private var lastSave = 0L

    fun log(msg: String) {
        android.util.Log.i("ChessLens", msg)
        synchronized(lines) {
            lines.addLast("${fmt.format(Date())} $msg")
            while (lines.size > 400) lines.removeFirst()
        }
    }

    private fun dir(ctx: Context) = File(ctx.filesDir, "diagnostico").apply { mkdirs() }

    /** Guarda una captura y el registro reciente (como mucho una cada 10 s, y las últimas 12). */
    fun save(ctx: Context, reason: String, img: Rgb, geo: BoardGeometry?) {
        val now = System.currentTimeMillis()
        if (now - lastSave < 10_000) { log("diagnóstico: $reason"); return }
        lastSave = now
        log("diagnóstico: $reason (tablero $geo, imagen ${img.width}x${img.height})")
        val stamp = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(Date(now))
        val d = dir(ctx)
        Thread {
            runCatching {
                val scale = if (img.width > 800) 2 else 1
                val full = Bitmap.createBitmap(img.pixels, img.width, img.height, Bitmap.Config.ARGB_8888)
                val bmp = if (scale > 1) Bitmap.createScaledBitmap(full, img.width / scale, img.height / scale, true) else full
                File(d, "$stamp.jpg").outputStream().use { bmp.compress(Bitmap.CompressFormat.JPEG, 85, it) }
                File(d, "$stamp.txt").writeText("$reason\ntablero: $geo\nimagen: ${img.width}x${img.height} (guardada a 1/$scale)\n")
                writeLog(ctx)
                d.listFiles { f -> f.name.endsWith(".jpg") }?.sortedBy { it.name }?.dropLast(12)?.forEach { old ->
                    old.delete(); File(d, old.name.replace(".jpg", ".txt")).delete()
                }
            }
        }.start()
    }

    private fun writeLog(ctx: Context) {
        val snapshot = synchronized(lines) { lines.toList() }
        File(dir(ctx), "registro.txt").writeText(snapshot.joinToString("\n"))
    }

    fun count(ctx: Context) = dir(ctx).listFiles { f -> f.name.endsWith(".jpg") }?.size ?: 0

    /** Arma el .zip y abre el menú de compartir de Android. */
    fun share(ctx: Context) {
        writeLog(ctx)
        val zip = File(ctx.cacheDir, "chesslens-diagnostico.zip")
        ZipOutputStream(zip.outputStream().buffered()).use { z ->
            val info = buildString {
                val pi = ctx.packageManager.getPackageInfo(ctx.packageName, 0)
                val dm = ctx.resources.displayMetrics
                appendLine("ChessLens ${pi.versionName}")
                appendLine("Teléfono: ${Build.MANUFACTURER} ${Build.MODEL} · Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})")
                appendLine("Pantalla: ${dm.widthPixels}x${dm.heightPixels} · densidad ${dm.densityDpi}")
            }
            z.putNextEntry(ZipEntry("info.txt")); z.write(info.toByteArray()); z.closeEntry()
            dir(ctx).listFiles()?.sortedBy { it.name }?.forEach { f ->
                z.putNextEntry(ZipEntry(f.name)); f.inputStream().use { it.copyTo(z) }; z.closeEntry()
            }
        }
        val uri = FileProvider.getUriForFile(ctx, "${ctx.packageName}.files", zip)
        val send = Intent(Intent.ACTION_SEND).apply {
            type = "application/zip"
            putExtra(Intent.EXTRA_STREAM, uri)
            putExtra(Intent.EXTRA_SUBJECT, "Diagnóstico de ChessLens")
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        ctx.startActivity(Intent.createChooser(send, "Compartir diagnóstico").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    fun clear(ctx: Context) { dir(ctx).listFiles()?.forEach { it.delete() } }
}
