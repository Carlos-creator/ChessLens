package com.chesslens.app

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import com.chesslens.core.Board
import com.chesslens.core.Move
import com.chesslens.engine.Encoding
import com.chesslens.engine.Evaluator
import java.nio.FloatBuffer

/** Red del agente RL (chesslens_best.onnx de la release v2.0.0) con ONNX Runtime Mobile. */
class OrtEvaluator(model: ByteArray, threads: Int = 4) : Evaluator {
    private val env = OrtEnvironment.getEnvironment()
    private val session: OrtSession = env.createSession(model, OrtSession.SessionOptions().apply {
        setIntraOpNumThreads(threads)
    })

    override fun evaluate(boards: List<Board>): List<Triple<List<Move>, FloatArray, Float>> {
        val n = boards.size
        val per = Encoding.PLANES * 64
        val buf = FloatArray(n * per)
        boards.forEachIndexed { i, b -> Encoding.encode(b, buf, i * per) }
        OnnxTensor.createTensor(env, FloatBuffer.wrap(buf), longArrayOf(n.toLong(), 18, 8, 8)).use { t ->
            session.run(mapOf("planes" to t)).use { r ->
                @Suppress("UNCHECKED_CAST")
                val logits = r[0].value as Array<FloatArray>
                val vRaw = r[1].value
                return boards.mapIndexed { i, b ->
                    val v = when (vRaw) {
                        is FloatArray -> vRaw[i]
                        is Array<*> -> (vRaw[i] as FloatArray)[0]
                        else -> 0f
                    }
                    val (moves, p) = Encoding.maskedPolicy(logits[i], 0, b)
                    Triple(moves, p, v)
                }
            }
        }
    }
}
