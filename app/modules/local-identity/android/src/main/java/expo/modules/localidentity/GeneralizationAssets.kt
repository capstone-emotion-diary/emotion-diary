package expo.modules.localidentity

import android.content.Context
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest

/** Models are provisioned separately; no network access from inference. */
internal object GeneralizationAssets {
    fun directory(context: Context): File {
        val directory = File(context.filesDir, "generalization-models").canonicalFile
        val manifest = JSONObject(context.assets.open("generalization-assets.json").bufferedReader().use { it.readText() })
        val files = manifest.getJSONObject("files")
        require(files.keys().asSequence().toSet() == setOf(
            "classifier.onnx", "classifier-tokenizer.json", "cleaner.gguf", "cleaner-adapter.gguf", "cleaner-instruction.txt"
        )) { "invalid_generalization_manifest" }
        for (name in files.keys()) {
            val file = File(directory, name).canonicalFile
            require(file.parentFile == directory && file.isFile) { "generalization_model_missing" }
            val expected = files.getString(name)
            require(Regex("[a-f0-9]{64}").matches(expected)) { "invalid_generalization_manifest" }
            val digest = MessageDigest.getInstance("SHA-256")
            file.inputStream().buffered().use { input ->
                val buffer = ByteArray(1024 * 1024)
                while (true) {
                    val n = input.read(buffer)
                    if (n < 0) break
                    digest.update(buffer, 0, n)
                }
            }
            val actual = digest.digest().joinToString("") { "%02x".format(it.toInt() and 255) }
            require(actual == expected) { "generalization_checksum_mismatch" }
        }
        return directory
    }
}
