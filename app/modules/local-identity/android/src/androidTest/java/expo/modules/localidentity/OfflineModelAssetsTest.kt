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
import java.io.RandomAccessFile
import java.nio.file.Files
import java.security.MessageDigest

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
        val bundledConfig = OfflineModelAssets.defaultConversationConfig(context)
        assumeTrue("Requires the APK with offline model assets", bundledConfig != null)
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
}
