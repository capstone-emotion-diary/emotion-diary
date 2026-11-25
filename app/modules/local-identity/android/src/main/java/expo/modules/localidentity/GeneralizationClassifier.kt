package expo.modules.localidentity

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import org.json.JSONObject
import java.io.File
import java.nio.LongBuffer
import kotlin.math.exp

/** KcELECTRA-small v13 FP32. Keep the same case-sensitive BERT tokenizer as export. */
internal class GeneralizationClassifier(directory: File) : AutoCloseable {
    private val environment = OrtEnvironment.getEnvironment()
    private val tokenizer: NerTokenizer
    private val session: OrtSession
    init {
        val json = JSONObject(File(directory, "classifier-tokenizer.json").readText())
        val normalizer = json.getJSONObject("normalizer")
        require(normalizer.getString("type") == "BertNormalizer" &&
            !normalizer.getBoolean("lowercase") && normalizer.isNull("strip_accents") &&
            normalizer.getBoolean("clean_text") && normalizer.getBoolean("handle_chinese_chars") &&
            json.getJSONObject("model").getString("type") == "WordPiece" &&
            json.getJSONObject("model").getInt("max_input_chars_per_word") == 100
        ) { "unsupported_generalization_tokenizer" }
        val vocab = json.getJSONObject("model").getJSONObject("vocab")
        tokenizer = NerTokenizer(vocab.keys().asSequence().associateWith(vocab::getInt))
        session = OrtSession.SessionOptions().use { options ->
            options.setIntraOpNumThreads(2)
            options.setInterOpNumThreads(1)
            environment.createSession(File(directory, "classifier.onnx").absolutePath, options)
        }
        if (session.inputNames != setOf("input_ids", "attention_mask", "token_type_ids")) {
            session.close()
            error("invalid_generalization_model_inputs")
        }
    }
    fun tokenIds(text: String): List<Int> = listOf(tokenizer.cls) + tokenizer.encode(text).map { it.id } + tokenizer.sep

    fun classify(text: String): Map<String, Any> {
        require(text.isNotBlank() && text.length <= 20000) { "invalid_generalization_input" }
        val ids = tokenIds(text)
        if (ids.size > 128) return mapOf("score" to 0.0, "truncated" to true)
        val shape = longArrayOf(1, ids.size.toLong())
        val tensors = mutableMapOf<String, OnnxTensor>()
        try {
            tensors["input_ids"] = OnnxTensor.createTensor(environment, LongBuffer.wrap(ids.map { it.toLong() }.toLongArray()), shape)
            tensors["attention_mask"] = OnnxTensor.createTensor(environment, LongBuffer.wrap(LongArray(ids.size) { 1 }), shape)
            tensors["token_type_ids"] = OnnxTensor.createTensor(environment, LongBuffer.wrap(LongArray(ids.size)), shape)
            session.run(tensors).use { result ->
                val tensor = result[0] as OnnxTensor
                require(tensor.info.shape.contentEquals(longArrayOf(1, 2))) { "invalid_generalization_model_output" }
                val values = tensor.floatBuffer
                val a = values.get(0).toDouble()
                val b = values.get(1).toDouble()
                require(a.isFinite() && b.isFinite()) { "invalid_generalization_model_output" }
                val max = maxOf(a, b)
                val score = exp(b - max) / (exp(a - max) + exp(b - max))
                return mapOf("score" to score, "truncated" to false)
            }
        } finally { tensors.values.forEach { it.close() } }
    }
    override fun close() = session.close()
}
