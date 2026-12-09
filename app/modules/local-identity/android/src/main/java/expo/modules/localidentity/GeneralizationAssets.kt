package expo.modules.localidentity

import android.content.Context
import org.json.JSONObject
import java.io.File

/** Validate the expected model set before opening the classifier or cleaner. */
internal object GeneralizationAssets {
    fun directory(context: Context, checkActive: () -> Unit = {}): File {
        val manifest = JSONObject(context.assets.open("generalization-assets.json").bufferedReader().use { it.readText() })
        val files = manifest.getJSONObject("files")
        require(files.keys().asSequence().toSet() == setOf(
            "classifier.onnx", "classifier-tokenizer.json", "cleaner.gguf", "cleaner-adapter.gguf", "cleaner-instruction.txt"
        )) { "invalid_generalization_manifest" }
        return OfflineModelAssets.generalizationDirectory(context, files, checkActive)
    }
}
