package expo.modules.localidentity

import android.content.Context
import android.content.ContextWrapper
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.RandomAccessFile
import java.nio.file.Files
import java.security.MessageDigest
import java.util.zip.GZIPOutputStream

@RunWith(AndroidJUnit4::class)
class OfflineModelAssetsTest {
    /** Use signed resources from the tested app and completely separate private directories. */
    private fun isolated(test: (Context) -> Unit) {
        val target = InstrumentationRegistry.getInstrumentation().targetContext
        val root = Files.createTempDirectory(target.cacheDir.toPath(), "offline-model-test").toFile()
        val context = object : ContextWrapper(target) {
            override fun getFilesDir() = File(root, "files")
            override fun getNoBackupFilesDir() = File(root, "no_backup")
        }
        try { test(context) } finally { root.deleteRecursively() }
    }

    @Test fun bundledTokenizerRecoversAfterCancellationAndSameLengthCorruption() = isolated { context ->
        assumeTrue("Requires the APK with offline model assets", OfflineModelAssets.bundledIndex(context) != null)
        val bundledConfig = OfflineModelAssets.defaultConversationConfig(context)
        val config = JSONObject(requireNotNull(bundledConfig))
        val name = "e5-tokenizer.model"
        val expected = config.getJSONObject("models").getJSONObject("embeddingHashes").getString(name)
        assertFalse(context.noBackupFilesDir.exists())
        val folder = File(context.noBackupFilesDir, "offline-models/identity")
        val target = File(folder, name)
        var checks = 0
        val cancelled = runCatching {
            OfflineModelAssets.identityFile(context, name, expected) {
                if (++checks == 4) throw IllegalStateException("synthetic interruption")
            }
        }.exceptionOrNull()
        assertEquals("synthetic interruption", cancelled?.message)
        assertFalse(target.exists())
        assertFalse(File(folder, ".$name.partial").exists())

        val ready = OfflineModelAssets.identityFile(context, name, expected) {}
        assertEquals(target, ready)
        val lastModified = ready.lastModified()
        val actual = MessageDigest.getInstance("SHA-256").digest(ready.readBytes())
        assertEquals(expected, actual.joinToString("") { "%02x".format(it) })
        assertEquals(lastModified, OfflineModelAssets.identityFile(context, name, expected) {}.lastModified())
        RandomAccessFile(ready, "rw").use { f ->
            val first = f.read(); f.seek(0); f.write(first xor 1)
        }
        ready.setLastModified(lastModified)
        val repaired = OfflineModelAssets.identityFile(context, name, expected) {}
        assertArrayEquals(actual, MessageDigest.getInstance("SHA-256").digest(repaired.readBytes()))
    }

    @Test fun previouslyProvisionedCustomModelIsReused() = isolated { context ->
        val legacy = File(context.filesDir, "identity-models/alternate.gguf")
        assertTrue(legacy.parentFile!!.mkdirs())
        legacy.writeText("existing test fixture")
        val digest = MessageDigest.getInstance("SHA-256").digest(legacy.readBytes()).joinToString("") { "%02x".format(it) }
        assertEquals(legacy.canonicalFile, OfflineModelAssets.identityFile(context, legacy.name, digest) {})
        assertFalse(context.noBackupFilesDir.exists())
    }

    private fun hash(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes)
        .joinToString("") { "%02x".format(it) }

    private fun gzip(bytes: ByteArray) = ByteArrayOutputStream().also { compressed ->
        GZIPOutputStream(compressed).use { it.write(bytes) }
    }.toByteArray().inputStream()

    @Test fun interruptedDownloadResumesAndNeverReplacesAUsableFileWithCorruptData() = isolated { context ->
        val dir = context.filesDir.also { assertTrue(it.mkdirs()) }
        val target = File(dir, "sample")
        target.writeText("old verified model")
        val chunks = listOf("first", "last!").map { it.toByteArray() }
        val record = JSONObject().put("size", 10).put("sha256", hash(chunks[0] + chunks[1]))
            .put("chunks", org.json.JSONArray(chunks.map(::hash)))
        val attempts = mutableListOf<Int>()
        fun install(open: (Int) -> java.io.InputStream) {
            ModelDownloads.installFile(target, record, 5, {}, {}) { i -> attempts.add(i); open(i) }
        }
        val interrupted = runCatching {
            install { i -> if (i == 1) throw IOException("connection interrupted") else gzip(chunks[i]) }
        }
        assertTrue(interrupted.isFailure)
        assertEquals(listOf(0, 1), attempts)
        assertEquals("old verified model", target.readText())
        assertEquals(5L, File(dir, ".sample.download").length())

        attempts.clear()
        assertTrue(runCatching { install { gzip("WRONG".toByteArray()) } }.isFailure)
        assertEquals(listOf(1), attempts)
        assertEquals("old verified model", target.readText())
        attempts.clear()
        install { gzip(chunks[it]) }
        assertEquals(listOf(1), attempts)
        assertEquals("firstlast!", target.readText())
        assertFalse(File(dir, ".sample.download").exists())
    }

    @Test fun downloadSelectionPreservesServerAndRecognizesAnEarlierCustomInstallation() = isolated { context ->
        val dir = File(context.filesDir, "identity-models").also { assertTrue(it.mkdirs()) }
        assertTrue(context.noBackupFilesDir.mkdirs())
        val file = File(context.noBackupFilesDir, "conversation.json")
        val custom = "custom".toByteArray()
        val embedding = JSONObject()
        for (name in listOf("e5.onnx", "e5-normalizer.model", "e5-tokenizer.model")) {
            File(dir, name).writeBytes(custom)
            embedding.put(name, hash(custom))
        }
        File(dir, "old.gguf").writeBytes(custom)
        val original = JSONObject().put("server", "https://my-test-server.example")
            .put("models", JSONObject().put("qwenFilename", "old.gguf").put("qwenSha256", hash(custom))
                .put("embeddingHashes", embedding).put("topK", 2))
        file.writeText(original.toString())
        val catalog = ModelDownloads.groups(context).getJSONObject("identity")
        assertEquals(true, OfflineModelAssets.customIdentityReady(context, catalog) {})
        assertEquals("ready", ModelDownloads.status(context) {}.getValue("identity").getValue("status"))
        File(dir, "old.gguf").delete()
        assertEquals(false, OfflineModelAssets.customIdentityReady(context, catalog) {})
        OfflineModelAssets.selectCatalogIdentity(context)
        val selected = JSONObject(OfflineModelAssets.conversationConfig(context)!!)
        assertEquals("https://my-test-server.example", selected.getString("server"))
        assertEquals("qwen.gguf", selected.getJSONObject("models").getString("qwenFilename"))
        assertEquals(2, selected.getJSONObject("models").getInt("topK"))
        assertEquals(original.toString(), file.readText())
    }
}
