package expo.modules.localidentity

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import android.icu.text.BreakIterator
import java.nio.LongBuffer
import java.util.Locale
import kotlin.math.sqrt

class E5Runtime : AutoCloseable {
    private val environment = OrtEnvironment.getEnvironment()
    private var session: OrtSession? = null
    private val gate = Any()
    private var closed = false

    private external fun nativeLoadTokenizer(normalizer: String, tokenizer: String)
    private external fun nativeTokenize(segments: Array<ByteArray>): IntArray
    private external fun nativeUnloadTokenizer()

    fun load(onnx: String, normalizer: String, tokenizer: String) = synchronized(gate) {
        check(!closed) { "identity_module_closed" }
        OrtSession.SessionOptions().use { options ->
            options.setIntraOpNumThreads(2)
            options.setInterOpNumThreads(1)
            val next = environment.createSession(onnx, options)
            try {
                require(next.inputNames.containsAll(setOf("input_ids", "attention_mask"))) { "invalid_e5_model_inputs" }
                nativeLoadTokenizer(normalizer, tokenizer)
            } catch (error: Throwable) { next.close(); throw error }
            session?.close()
            session = next
        }
    }

    private fun tokenize(text: String): IntArray {
        require(text.toByteArray(Charsets.UTF_8).size <= 64000) { "embedding_input_too_long" }
        require(!Regex("<s>|</s>|<pad>|<unk>|<mask>").containsMatchIn(text)) { "embedding_reserved_token" }
        // HF normalizes graphemes <6 UTF-8 bytes; larger graphemes scalar by scalar.
        val iterator = BreakIterator.getCharacterInstance(Locale.ROOT)
        iterator.setText(text)
        val parts = mutableListOf<ByteArray>()
        var start = iterator.first()
        var end = iterator.next()
        while (end != BreakIterator.DONE) {
            val grapheme = text.substring(start, end)
            val bytes = grapheme.toByteArray(Charsets.UTF_8)
            if (bytes.size < 6) parts.add(bytes)
            else {
                var at = 0
                while (at < grapheme.length) {
                    val code = grapheme.codePointAt(at)
                    parts.add(String(Character.toChars(code)).toByteArray(Charsets.UTF_8))
                    at += Character.charCount(code)
                }
            }
            start = end
            end = iterator.next()
        }
        return nativeTokenize(parts.toTypedArray())
    }

    fun tokenIds(text: String): List<Int> = synchronized(gate) {
        check(!closed && session != null) { "embedding_model_not_loaded" }
        tokenize(text).toList()
    }

    fun embed(text: String, query: Boolean): List<Double> = synchronized(gate) {
        check(!closed) { "identity_module_closed" }
        val current = requireNotNull(session) { "embedding_model_not_loaded" }
        val ids = tokenize((if (query) "query: " else "passage: ") + text)
        require(ids.size < 512) { "embedding_input_too_long" }
        val shape = longArrayOf(1, ids.size.toLong())
        val inputs = mutableMapOf<String, OnnxTensor>()
        try {
            inputs["input_ids"] = OnnxTensor.createTensor(environment, LongBuffer.wrap(ids.map { it.toLong() }.toLongArray()), shape)
            inputs["attention_mask"] = OnnxTensor.createTensor(environment, LongBuffer.wrap(LongArray(ids.size) { 1L }), shape)
            if ("token_type_ids" in current.inputNames) inputs["token_type_ids"] = OnnxTensor.createTensor(environment, LongBuffer.wrap(LongArray(ids.size)), shape)
            current.run(inputs).use { output ->
                val hidden = output[0] as OnnxTensor
                val dimensions = hidden.info.shape
                require(dimensions.size == 3 && dimensions[0] == 1L && dimensions[1] == ids.size.toLong() && dimensions[2] == 384L) { "invalid_e5_output" }
                val floats = hidden.floatBuffer
                val pooled = DoubleArray(384)
                for (i in ids.indices) for (j in pooled.indices) pooled[j] += floats.get(i * 384 + j).toDouble() / ids.size
                val norm = sqrt(pooled.sumOf { it * it })
                require(norm.isFinite() && norm > 0) { "invalid_link_embedding" }
                pooled.map { it / norm }
            }
        } finally { inputs.values.forEach { it.close() } }
    }

    fun unload() = synchronized(gate) {
        session?.close()
        session = null
        nativeUnloadTokenizer()
    }

    override fun close() = synchronized(gate) { closed = true; unload() }
}
