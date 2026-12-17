package com.chesslens.app

import android.content.Context
import com.chesslens.engine.Engine
import com.chesslens.engine.RlEngine
import com.chesslens.engine.StockfishEngine
import java.io.File

/** Crea el motor elegido en la app (Stockfish o el Agente RL), con el RL como respaldo. */
object Engines {
    fun rl(ctx: Context): Engine = RlEngine(OrtEvaluator(ctx.assets.open("chesslens.onnx").use { it.readBytes() }))

    fun forApp(ctx: Context, warn: (String) -> Unit = {}): Engine {
        val prefs = ctx.getSharedPreferences(CaptureService.PREFS, Context.MODE_PRIVATE)
        if (prefs.getString("engine", "stockfish") == "rl") return rl(ctx)
        val bin = File(ctx.applicationInfo.nativeLibraryDir, "libstockfish.so")
        return try {
            if (!bin.exists()) error("no hay Stockfish para este procesador")
            StockfishEngine(bin)
        } catch (e: Exception) {
            warn("Stockfish no pudo arrancar (${e.message}); uso el Agente RL.")
            rl(ctx)
        }
    }
}
