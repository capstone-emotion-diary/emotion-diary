package expo.modules.localidentity

import android.content.Context
import android.content.res.AssetManager
import android.system.ErrnoException
import android.system.Os
import android.system.OsConstants
import android.system.StructTimespec
import org.json.JSONObject
import java.io.File
import java.io.FileNotFoundException
import java.io.IOException
import java.io.RandomAccessFile
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap
import java.util.zip.GZIPInputStream

/** The APK's signed index is small enough to read during login. Open model chunks only on demand. */
internal object OfflineModelAssets {
    private const val ROOT = "offline-models"
    private const val BUFFER_SIZE = 256 * 1024
    private val digestFormat = Regex("[a-fA-F0-9]{64}")
    private val identityFiles = setOf("qwen.gguf", "e5.onnx", "e5-normalizer.model", "e5-tokenizer.model")
    private data class Stamp(val inode: Long, val size: Long, val changed: StructTimespec, val digest: String)
    private val verifiedFiles = ConcurrentHashMap<File, Stamp>()

    private fun stamp(file: File, digest: String): Stamp =
        Os.stat(file.absolutePath).let { Stamp(it.st_ino, it.st_size, it.st_ctim, digest) }

    fun bundledIndex(context: Context): JSONObject? {
        val stream = try {
            context.assets.open("$ROOT/manifest.json")
        } catch (_: FileNotFoundException) {
            return null // Also allow a developer build provisioned with external models.
        }
        val json = JSONObject(stream.bufferedReader().use { it.readText() })
        require(json.getInt("version") == 1 && json.getString("compression") == "gzip") {
            "invalid_bundled_model_manifest"
        }
        return json.getJSONObject("groups")
    }

    private fun catalogModels(context: Context): JSONObject {
        val records = (bundledIndex(context) ?: ModelDownloads.groups(context)).getJSONObject("identity")
        require(records.keys().asSequence().toSet() == identityFiles) { "invalid_bundled_model_manifest" }
        val hashes = JSONObject()
        for (name in identityFiles - "qwen.gguf") hashes.put(name, records.getJSONObject(name).getString("sha256"))
        return JSONObject().put("qwenFilename", "qwen.gguf")
            .put("qwenSha256", records.getJSONObject("qwen.gguf").getString("sha256"))
            .put("embeddingHashes", hashes)
    }

    fun defaultConversationConfig(context: Context): String =
        JSONObject().put("models", catalogModels(context))
            .put("server", "http://127.0.0.1:8000")
            .put("service_server", "http://127.0.0.1:8080").toString()

    private fun provisioned(context: Context): String? {
        val config = File(context.noBackupFilesDir, "conversation.json")
        return if (config.isFile && config.length() <= 16 * 1024) config.readText() else null
    }

    private fun signature(models: JSONObject) = MessageDigest.getInstance("SHA-256")
        .digest(models.toString().toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }

    private fun selectedCatalog(context: Context, models: JSONObject): Boolean =
        context.getSharedPreferences("model-selection", Context.MODE_PRIVATE)
            .getString("replace-provisioned", null) == signature(models)

    fun selectCatalogIdentity(context: Context) {
        val original = provisioned(context) ?: return
        val models = runCatching { JSONObject(original).getJSONObject("models") }.getOrNull() ?: return
        context.getSharedPreferences("model-selection", Context.MODE_PRIVATE)
            .edit().putString("replace-provisioned", signature(models)).apply()
    }

    fun conversationConfig(context: Context): String? {
        val config = File(context.noBackupFilesDir, "conversation.json")
        if (!config.exists()) return defaultConversationConfig(context)
        val raw = provisioned(context) ?: return null
        val json = runCatching { JSONObject(raw) }.getOrNull() ?: return raw
        val models = json.optJSONObject("models") ?: return raw
        if (!selectedCatalog(context, models)) return raw
        val selected = catalogModels(context)
        for (key in selected.keys()) models.put(key, selected.get(key))
        return json.toString()
    }

    /** A manually provisioned, non-catalog Qwen/E5 can still enable the conversation buttons. */
    fun customIdentityReady(context: Context, files: JSONObject, checkActive: () -> Unit): Boolean? {
        val raw = provisioned(context) ?: return null
        val models = runCatching { JSONObject(raw).optJSONObject("models") }.getOrNull() ?: return null
        if (selectedCatalog(context, models)) return null
        val name = models.optString("qwenFilename")
        if (!Regex("[A-Za-z0-9_.-]+\\.gguf").matches(name)) return false
        val hashes = models.optJSONObject("embeddingHashes") ?: return false
        if (hashes.keys().asSequence().toSet() != identityFiles - "qwen.gguf") return false
        val expected = hashes.keys().asSequence().associateWith { hashes.optString(it).lowercase(Locale.ROOT) } +
            (name to models.optString("qwenSha256").lowercase(Locale.ROOT))
        if (expected.all { (file, hash) -> files.optJSONObject(file)?.optString("sha256") == hash }) return null
        return expected.all { (file, hash) -> digestFormat.matches(hash) && (
            matches(context, File(context.filesDir, "identity-models/$file"), hash, checkActive) ||
            matches(context, File(context.noBackupFilesDir, "$ROOT/identity/$file"), hash, checkActive)
        ) }
    }

    private fun digestString(digest: MessageDigest): String =
        digest.digest().joinToString("") { "%02x".format(it) }

    private fun Stamp.receipt() = "$inode:$size:${changed.tv_sec}:${changed.tv_nsec}:$digest"

    fun remember(context: Context, file: File, expected: String) {
        val current = stamp(file, expected)
        verifiedFiles[file] = current
        context.getSharedPreferences("verified-model-files", Context.MODE_PRIVATE)
            .edit().putString(file.absolutePath, current.receipt()).apply()
    }

    fun matches(context: Context, file: File, expected: String, checkActive: () -> Unit): Boolean {
        if (!file.isFile) return false
        val before = stamp(file, expected)
        if (verifiedFiles[file] == before) return true
        val receipts = context.getSharedPreferences("verified-model-files", Context.MODE_PRIVATE)
        if (receipts.getString(file.absolutePath, null) == before.receipt()) {
            verifiedFiles[file] = before
            return true
        }
        val digest = MessageDigest.getInstance("SHA-256")
        val buffer = ByteArray(BUFFER_SIZE)
        file.inputStream().use { input ->
            while (true) {
                checkActive()
                val count = input.read(buffer)
                if (count == -1) break
                digest.update(buffer, 0, count)
            }
        }
        if (digestString(digest) != expected || stamp(file, expected) != before) return false
        verifiedFiles[file] = before
        receipts.edit().putString(file.absolutePath, before.receipt()).apply()
        return true
    }

    @Synchronized
    fun identityFile(context: Context, name: String, requested: String, checkActive: () -> Unit): File {
        require(digestFormat.matches(requested)) { "invalid_model_sha256" }
        val expected = requested.lowercase(Locale.ROOT)
        val directory = File(context.filesDir, "identity-models").canonicalFile
        val legacy = File(directory, name).canonicalFile
        require(legacy.parentFile == directory) { "invalid_model_filename" }
        if (matches(context, legacy, expected, checkActive)) return legacy
        val installed = File(context.noBackupFilesDir, "$ROOT/identity/$name")
        if (matches(context, installed, expected, checkActive)) return installed
        val record = bundledIndex(context)?.getJSONObject("identity")?.optJSONObject(name)
        if (record == null || record.getString("sha256") != expected) {
            require(legacy.isFile) { "identity_model_missing" }
            error(if (name.endsWith(".gguf")) "identity_model_checksum_mismatch" else "embedding_checksum_mismatch")
        }
        return materialize(context, "identity", name, record, checkActive)
    }

    @Synchronized
    fun generalizationDirectory(context: Context, expected: JSONObject, checkActive: () -> Unit): File {
        val names = expected.keys().asSequence().toList()
        val legacy = File(context.filesDir, "generalization-models")
        if (names.all { matches(context, File(legacy, it), expected.getString(it), checkActive) }) return legacy
        val installed = File(context.noBackupFilesDir, "$ROOT/generalization")
        if (names.all { matches(context, File(installed, it), expected.getString(it), checkActive) }) return installed
        val records = bundledIndex(context)?.getJSONObject("generalization")
        if (records == null) {
            require(names.all { File(legacy, it).isFile }) { "generalization_model_missing" }
            error("generalization_checksum_mismatch")
        }
        require(records.keys().asSequence().toSet() == names.toSet()) { "invalid_bundled_model_manifest" }
        for (name in names) {
            val record = records.getJSONObject(name)
            require(record.getString("sha256") == expected.getString(name)) { "generalization_checksum_mismatch" }
            materialize(context, "generalization", name, record, checkActive)
        }
        return File(context.noBackupFilesDir, "$ROOT/generalization")
    }

    private fun materialize(context: Context, group: String, name: String, record: JSONObject, checkActive: () -> Unit): File {
        val size = record.getLong("size")
        val parts = record.getInt("parts")
        val expected = record.getString("sha256")
        require(size > 0 && parts in 1..1000 && digestFormat.matches(expected)) { "invalid_bundled_model_manifest" }
        val directory = File(context.noBackupFilesDir, "$ROOT/$group")
        try {
            Files.createDirectories(directory.toPath())
            val target = File(directory, name)
            RandomAccessFile(File(directory, ".install.lock"), "rw").use { lock ->
                lock.channel.lock().use {
                    checkActive()
                    if (target.length() == size && matches(context, target, expected, checkActive)) return target
                    val partial = File(directory, ".$name.partial")
                    try {
                        // Truncating an interrupted transfer first frees its reserved space.
                        partial.outputStream().use { output ->
                            if (directory.usableSpace < size) throw IOException("bundled_model_storage_full")
                            val buffer = ByteArray(BUFFER_SIZE)
                            val digest = MessageDigest.getInstance("SHA-256")
                            var written = 0L
                            for (part in 0 until parts) {
                                val suffix = part.toString().padStart(3, '0')
                                val path = "$ROOT/$group/$name.part$suffix.gz"
                                context.assets.open(path, AssetManager.ACCESS_STREAMING).use { chunk ->
                                    GZIPInputStream(chunk, BUFFER_SIZE).use { input ->
                                        while (true) {
                                            checkActive()
                                            val count = input.read(buffer)
                                            if (count == -1) break
                                            written += count
                                            check(written <= size) { "bundled_model_size_mismatch" }
                                            output.write(buffer, 0, count)
                                            digest.update(buffer, 0, count)
                                        }
                                    }
                                }
                            }
                            check(written == size && digestString(digest) == expected) { "bundled_model_checksum_mismatch" }
                            output.fd.sync()
                        }
                        checkActive()
                        Files.move(partial.toPath(), target.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
                        remember(context, target, expected)
                    } finally {
                        partial.delete()
                    }
                    return target
                }
            }
        } catch (failure: IOException) {
            if (generateSequence<Throwable>(failure) { it.cause }.any {
                    (it is ErrnoException && it.errno == OsConstants.ENOSPC) ||
                        it.message?.contains("No space left on device", ignoreCase = true) == true
                }) throw IOException("bundled_model_storage_full", failure)
            throw failure
        }
    }
}
