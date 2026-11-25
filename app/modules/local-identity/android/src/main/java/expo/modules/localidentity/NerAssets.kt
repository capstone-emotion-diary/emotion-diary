package expo.modules.localidentity

import android.content.Context
import org.json.JSONObject
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.DigestInputStream
import java.security.MessageDigest

internal object NerAssets {
    private fun digest(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it.toInt() and 255) }

    /** The checksum-pinned assets are part of the APK. Use complete files on private storage
     * so ONNX can memory-map the graph; concurrent processes may publish the same valid copy. */
    fun directory(context: Context): File {
        val manifest = JSONObject(context.assets.open("ner-assets.json").bufferedReader().use { it.readText() })
        val directory = File(context.noBackupFilesDir, "identity-ner/${manifest.getString("revision")}")
        check(directory.isDirectory || directory.mkdirs() || directory.isDirectory) { "ner_model_directory_unavailable" }
        val records = manifest.getJSONObject("files")
        for (name in listOf("ner.onnx", "ner-tokenizer.json", "ner-config.json")) {
            val file = File(directory, name)
            val expected = records.getJSONObject(name).getString("sha256")
            if (file.isFile) {
                val sha = MessageDigest.getInstance("SHA-256")
                file.inputStream().buffered().use { stream ->
                    val buffer = ByteArray(256 * 1024)
                    while (true) {
                        val n = stream.read(buffer)
                        if (n < 0) break
                        sha.update(buffer, 0, n)
                    }
                }
                if (digest(sha.digest()) == expected) continue
            }
            val tmp = File.createTempFile("ner-", ".tmp", directory)
            try {
                val sha = MessageDigest.getInstance("SHA-256")
                DigestInputStream(context.assets.open("identity-ner/$name"), sha).use { source ->
                    tmp.outputStream().use { source.copyTo(it, 256 * 1024) }
                }
                check(digest(sha.digest()) == expected) { "ner_checksum_mismatch" }
                Files.move(tmp.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
            } finally {
                tmp.delete()
            }
        }
        return directory
    }
}
