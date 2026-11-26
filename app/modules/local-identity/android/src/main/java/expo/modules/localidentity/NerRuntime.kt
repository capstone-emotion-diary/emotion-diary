package expo.modules.localidentity

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import org.json.JSONObject
import java.io.File
import java.nio.LongBuffer

internal data class NameSpan(val type: String, val start: Int, val end: Int)

/** Local CPU inference, independent of identity lookup and Qwen. */
internal class NerRuntime(directory: File) : AutoCloseable {
    private val environment = OrtEnvironment.getEnvironment()
    val tokenizer = JSONObject(File(directory, "ner-tokenizer.json").readText()).getJSONObject("model").getJSONObject("vocab").let { dictionary ->
        NerTokenizer(dictionary.keys().asSequence().associateWith(dictionary::getInt))
    }
    private val labels = JSONObject(File(directory, "ner-config.json").readText()).getJSONObject("id2label").let { obj ->
        Array(obj.length()) { i -> obj.getString(i.toString()) }
    }
    private val session = OrtSession.SessionOptions().use { options ->
        options.setIntraOpNumThreads(2)
        options.setInterOpNumThreads(1)
        environment.createSession(File(directory, "ner.onnx").absolutePath, options)
    }
    private val sentences = Regex("(?<=[.!?。！？])[\\p{Z}\\t\\n\\r\\u000B\\u000C\\u0085]+|\\n+")

    private fun predict(tokens: List<NerTokenizer.Token>): IntArray {
        val ids = longArrayOf(tokenizer.cls.toLong()) + tokens.map { it.id.toLong() }.toLongArray() + tokenizer.sep.toLong()
        val shape = longArrayOf(1, ids.size.toLong())
        val inputs = mutableMapOf<String, OnnxTensor>()
        fun input(name: String, values: LongArray) {
            inputs[name] = OnnxTensor.createTensor(environment, LongBuffer.wrap(values), shape)
        }
        try {
            input("input_ids", ids)
            input("attention_mask", LongArray(ids.size) { 1L })
            if ("token_type_ids" in session.inputNames) input("token_type_ids", LongArray(ids.size))
            session.run(inputs).use { output ->
                val logits = output[0] as OnnxTensor
                require(logits.info.shape.contentEquals(longArrayOf(1, ids.size.toLong(), labels.size.toLong()))) { "invalid_ner_output" }
                val floats = logits.floatBuffer
                return IntArray(tokens.size) { i ->
                    var maximum = Float.NEGATIVE_INFINITY
                    var best = 0
                    for (j in labels.indices) {
                        val value = floats.get((i + 1) * labels.size + j)
                        require(value.isFinite()) { "invalid_ner_output" }
                        if (value > maximum) {
                            best = j
                            maximum = value
                        }
                    }
                    best
                }
            }
        } finally {
            inputs.values.forEach { it.close() }
        }
    }

    fun detect(text: String): List<Map<String, Any>> {
        val count = text.codePointCount(0, text.length)
        require(count <= 20000) { "ner_input_too_long" }
        val offsets = IntArray(count + 1)
        for (i in 0 until count) offsets[i + 1] = offsets[i] + Character.charCount(text.codePointAt(offsets[i]))
        val spans = mutableListOf<NameSpan>()
        var startChar = 0
        var startPoint = 0
        fun sentence(endChar: Int) {
            val tokens = tokenizer.encode(text.substring(startChar, endChar), startPoint)
            var window = 0
            while (window < tokens.size) {
                val end = minOf(tokens.size, window + 510)
                val part = tokens.subList(window, end)
                val predictions = predict(part)
                var current: NameSpan? = null
                for ((i, token) in part.withIndex()) {
                    val label = labels[predictions[i]]
                    val kind = when (label) {
                        "B-NAME", "I-NAME" -> "PERSON"
                        "B-ORGANIZATION", "I-ORGANIZATION" -> "ORGANIZATION"
                        else -> null
                    }
                    if (kind != null && label.startsWith("I-") && current?.type == kind &&
                        text.substring(offsets[current.end], offsets[token.start]).isBlank()) {
                        current = current.copy(end = token.end)
                    } else {
                        current?.let(spans::add)
                        current = kind?.let { NameSpan(it, token.start, token.end) }
                    }
                }
                current?.let(spans::add)
                if (end == tokens.size) break
                window = end - 127
            }
        }
        for (separator in sentences.findAll(text)) {
            sentence(separator.range.first)
            val next = separator.range.last + 1
            startPoint += text.codePointCount(startChar, next)
            startChar = next
        }
        sentence(text.length)
        val merged = mutableListOf<NameSpan>()
        for (span in spans.sortedWith(compareBy<NameSpan> { it.start }.thenBy { it.end })) {
            val last = merged.lastOrNull()
            if (last == null || span.start >= last.end) merged.add(span)
            else {
                check(span.type == last.type) { "ner_overlap_requires_review" }
                merged[merged.lastIndex] = last.copy(end = maxOf(last.end, span.end))
            }
        }
        return merged.map { span ->
            mapOf("start" to span.start, "end" to span.end, "type" to span.type,
                "surface" to text.substring(offsets[span.start], offsets[span.end]))
        }
    }

    override fun close() = session.close()
}
