package expo.modules.localidentity

import android.content.Context
import android.system.ErrnoException
import android.system.OsConstants
import org.json.JSONObject
import java.io.File
import java.io.EOFException
import java.io.FilterInputStream
import java.io.IOException
import java.io.InputStream
import java.io.RandomAccessFile
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.util.concurrent.ConcurrentHashMap
import java.util.zip.GZIPInputStream
import java.util.zip.ZipException

internal object ModelDownloads {
    private const val CHUNK_BYTES = 64L * 1024 * 1024
    private const val BUFFER_SIZE = 256 * 1024
    private val groupNames = listOf("identity", "generalization")
    private class Transfer {
        @Volatile var bytes = 0L
        @Volatile var error: String? = null
        @Volatile var active = true
    }
    private val transfers = ConcurrentHashMap<String, Transfer>()

    fun groups(context: Context): JSONObject {
        val catalog = context.assets.open("model-downloads.json").bufferedReader().use { JSONObject(it.readText()) }
        check(catalog.getInt("version") == 1 && catalog.getLong("chunkSize") == CHUNK_BYTES)
        return catalog.getJSONObject("groups")
    }

    private fun directory(context: Context, group: String) = File(context.noBackupFilesDir, "offline-models/$group")

    private fun available(context: Context, file: File, record: JSONObject, checkActive: () -> Unit) =
        file.length() == record.getLong("size") &&
            OfflineModelAssets.matches(context, file, record.getString("sha256"), checkActive)

    private fun legacyReady(context: Context, group: String, files: JSONObject, checkActive: () -> Unit): Boolean {
        val dir = File(context.filesDir, if (group == "identity") "identity-models" else "generalization-models")
        if (!dir.isDirectory) return false
        return files.keys().asSequence().all { name -> available(context, File(dir, name), files.getJSONObject(name), checkActive) }
    }

    private fun preparedBytes(context: Context, group: String, files: JSONObject, checkActive: () -> Unit): Long {
        val dir = directory(context, group)
        return files.keys().asSequence().sumOf { name ->
            val record = files.getJSONObject(name)
            if (available(context, File(dir, name), record, checkActive)) record.getLong("size")
            else 0L
        }
    }

    private fun resumableBytes(context: Context, group: String, files: JSONObject): Long {
        val dir = directory(context, group)
        return files.keys().asSequence().sumOf { name ->
            val size = files.getJSONObject(name).getLong("size")
            val partial = File(dir, ".$name.download").length().coerceAtMost(size)
            if (partial == size) size else partial / CHUNK_BYTES * CHUNK_BYTES
        }
    }

    fun status(context: Context, checkActive: () -> Unit): Map<String, Map<String, Any>> {
        val all = groups(context)
        val bundled = OfflineModelAssets.bundledIndex(context)
        return groupNames.associateWith { group ->
            val files = all.getJSONObject(group)
            val total = files.keys().asSequence().sumOf { files.getJSONObject(it).getLong("size") }
            val job = transfers[group]
            val active = job?.active == true
            val custom = if (group == "identity" && !active) OfflineModelAssets.customIdentityReady(context, files, checkActive) else null
            val installed = when {
                active -> job!!.bytes
                custom != null -> if (custom) total else 0L
                bundled?.has(group) == true || legacyReady(context, group, files, checkActive) -> total
                else -> preparedBytes(context, group, files, checkActive)
            }
            val state = when {
                active -> "downloading"
                installed == total -> "ready"
                job?.error != null -> "error"
                else -> "missing"
            }
            val completed = if (active || state == "ready") installed
                else minOf(total, installed + resumableBytes(context, group, files))
            val result = mutableMapOf<String, Any>("status" to state, "completedBytes" to completed, "totalBytes" to total)
            if (state == "error") result["error"] = requireNotNull(job?.error)
            result
        }
    }

    fun download(context: Context, group: String, baseUrl: String, checkActive: () -> Unit) {
        require(group in groupNames) { "invalid_model_group" }
        val job = Transfer()
        synchronized(transfers) {
            check(transfers[group]?.active != true) { "model_download_in_progress" }
            transfers[group] = job
        }
        try {
            val files = groups(context).getJSONObject(group)
            if (group == "identity" && OfflineModelAssets.customIdentityReady(context, files, checkActive) == true) return
            if (OfflineModelAssets.bundledIndex(context)?.has(group) == true || legacyReady(context, group, files, checkActive)) {
                if (group == "identity") OfflineModelAssets.selectCatalogIdentity(context)
                return
            }
            val origin = source(baseUrl)
            val dir = directory(context, group)
            Files.createDirectories(dir.toPath())
            RandomAccessFile(File(dir, ".download.lock"), "rw").use { lock ->
                lock.channel.lock().use {
                    var installed = 0L
                    for (name in files.keys().asSequence().sorted()) {
                        checkActive()
                        val record = files.getJSONObject(name)
                        val target = File(dir, name)
                        if (!available(context, target, record, checkActive)) {
                            installFile(target, record, CHUNK_BYTES, checkActive, { n -> job.bytes = installed + n }) { part ->
                                val suffix = part.toString().padStart(3, '0')
                                openChunk(URL("$origin/$group/$name.part$suffix.gz"))
                            }
                            OfflineModelAssets.remember(context, target, record.getString("sha256"))
                        }
                        installed += record.getLong("size")
                        job.bytes = installed
                    }
                }
            }
            if (group == "identity") OfflineModelAssets.selectCatalogIdentity(context)
        } catch (e: Exception) {
            job.error = when {
                generateSequence<Throwable>(e) { it.cause }.any {
                    it is ErrnoException && it.errno == OsConstants.ENOSPC ||
                        it.message?.contains("No space left on device", ignoreCase = true) == true
                } -> "storage"
                e is DownloadFailure -> e.reason
                e is EOFException -> "network"
                e is ZipException -> "integrity"
                else -> "storage_error"
            }
            throw IOException("model_download_${job.error}", e)
        } finally {
            job.active = false
        }
    }

    private class DownloadFailure(val reason: String, cause: Exception? = null) : IOException(reason, cause)

    private fun source(base: String): String {
        val uri = try { URI(base.trimEnd('/')) } catch (e: Exception) { throw DownloadFailure("source", e) }
        if (uri.rawQuery != null || uri.rawFragment != null || !permitted(uri)) throw DownloadFailure("source")
        return uri.toString()
    }

    private fun permitted(uri: URI): Boolean {
        if (uri.userInfo != null || uri.host.isNullOrEmpty()) return false
        return uri.scheme == "https" || (uri.scheme == "http" && uri.host.lowercase() in
            setOf("127.0.0.1", "localhost", "[::1]", "::1"))
    }

    private fun openChunk(initial: URL): InputStream {
        var url = initial
        repeat(6) {
            val connection = url.openConnection() as HttpURLConnection
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 15_000
            connection.readTimeout = 30_000
            connection.setRequestProperty("Accept-Encoding", "identity")
            try {
                when (connection.responseCode) {
                    200 -> return object : FilterInputStream(connection.inputStream) {
                        override fun read(b: ByteArray, off: Int, len: Int): Int =
                            try { super.read(b, off, len) } catch (e: IOException) { throw DownloadFailure("network", e) }
                        override fun read(): Int = try { super.read() } catch (e: IOException) { throw DownloadFailure("network", e) }
                        override fun close() { try { super.close() } finally { connection.disconnect() } }
                    }
                    in setOf(301, 302, 303, 307, 308) -> {
                        val location = connection.getHeaderField("Location") ?: throw DownloadFailure("network")
                        val next = URL(url, location)
                        if (!permitted(next.toURI()) || (url.protocol == "https" && next.protocol != "https"))
                            throw DownloadFailure("source")
                        url = next
                        connection.disconnect()
                    }
                    else -> throw DownloadFailure("network")
                }
            } catch (e: Exception) {
                connection.disconnect()
                throw if (e is DownloadFailure) e else DownloadFailure("network", e)
            }
        }
        throw DownloadFailure("network")
    }

    private fun hex(digest: MessageDigest) = digest.digest().joinToString("") { "%02x".format(it) }

    /** The partial contains raw data, so completed chunks need no second copy while resuming. */
    internal fun installFile(
        target: File, record: JSONObject, chunkSize: Long, checkActive: () -> Unit,
        progress: (Long) -> Unit, open: (Int) -> InputStream
    ) {
        val rawSize = record.getLong("size")
        val chunks = record.getJSONArray("chunks")
        require(rawSize > 0 && chunks.length().toLong() == (rawSize - 1) / chunkSize + 1)
        val partial = File(target.parentFile, ".${target.name}.download")
        val buffer = ByteArray(BUFFER_SIZE)
        RandomAccessFile(partial, "rw").use { file ->
            val fullDigest = MessageDigest.getInstance("SHA-256")
            var offset = 0L
            for (part in 0 until chunks.length()) {
                checkActive()
                val size = minOf(chunkSize, rawSize - offset)
                val expected = chunks.getString(part)
                val digest = MessageDigest.getInstance("SHA-256")
                file.seek(offset)
                if (file.length() >= offset + size) {
                    // An interrupted writer might have written one complete but unverified chunk.
                    updateFromFile(file, size, buffer, digest, checkActive)
                    if (hex(digest) == expected) {
                        file.seek(offset)
                        updateFromFile(file, size, buffer, fullDigest, checkActive)
                        offset += size
                        progress(offset)
                        continue
                    }
                }
                file.setLength(offset)
                file.seek(offset)
                if (partial.parentFile!!.usableSpace < rawSize - offset) throw DownloadFailure("storage")
                var written = 0L
                try {
                    open(part).use { raw ->
                        GZIPInputStream(raw, BUFFER_SIZE).use { input ->
                            while (true) {
                                checkActive()
                                val count = input.read(buffer)
                                if (count < 0) break
                                written += count
                                if (written > size) throw DownloadFailure("integrity")
                                file.write(buffer, 0, count)
                                digest.update(buffer, 0, count)
                                fullDigest.update(buffer, 0, count)
                                progress(offset + written)
                            }
                        }
                    }
                    if (written != size || hex(digest) != expected) throw DownloadFailure("integrity")
                } catch (e: Exception) {
                    file.setLength(offset)
                    progress(offset)
                    throw e
                }
                offset += size
            }
            if (hex(fullDigest) != record.getString("sha256")) {
                file.setLength(0)
                throw DownloadFailure("integrity")
            }
            file.setLength(rawSize)
            file.fd.sync()
        }
        checkActive()
        Files.move(partial.toPath(), target.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
    }

    private fun updateFromFile(
        file: RandomAccessFile, size: Long, buffer: ByteArray, digest: MessageDigest, checkActive: () -> Unit
    ) {
        var remaining = size
        while (remaining > 0) {
            checkActive()
            val n = minOf(remaining, buffer.size.toLong()).toInt()
            file.readFully(buffer, 0, n)
            digest.update(buffer, 0, n)
            remaining -= n
        }
    }
}
