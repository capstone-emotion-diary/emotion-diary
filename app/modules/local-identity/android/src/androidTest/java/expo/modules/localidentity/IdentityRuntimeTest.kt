package expo.modules.localidentity

import android.content.Context
import android.os.Build
import android.os.SystemClock
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.math.abs
import kotlin.math.sqrt

/** Must run on Android. Compilation or a host Node test is not a device pass. */
@RunWith(AndroidJUnit4::class)
class IdentityRuntimeTest {
    private val context: Context get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val directory: File get() = File(context.filesDir, "identity-models")

    private fun fixture(): JSONObject {
        val file = File(directory, "device-parity.json")
        check(file.isFile) { "Provision identity-models/device-parity.json before running device tests" }
        val result = JSONObject(file.readText())
        assertEquals(1, result.getInt("version"))
        val hashes = result.getJSONObject("files")
        for (name in listOf("e5.onnx", "e5-normalizer.model", "e5-tokenizer.model", "qwen.gguf")) {
            val digest = MessageDigest.getInstance("SHA-256")
            File(directory, name).inputStream().buffered().use { stream ->
                val buffer = ByteArray(1024 * 1024)
                while (true) {
                    val count = stream.read(buffer)
                    if (count < 0) break
                    digest.update(buffer, 0, count)
                }
            }
            val actual = digest.digest().joinToString("") { "%02x".format(it.toInt() and 255) }
            assertEquals("model hash: $name", hashes.getString(name), actual)
        }
        return result
    }

    private fun loadEmbedding(runtime: E5Runtime) = runtime.load(
        File(directory, "e5.onnx").absolutePath,
        File(directory, "e5-normalizer.model").absolutePath,
        File(directory, "e5-tokenizer.model").absolutePath
    )

    @Test fun nativeTokenizerAndVectorsMatchPcReference() {
        val data = fixture()
        System.loadLibrary("local_identity")
        E5Runtime().use { runtime ->
            loadEmbedding(runtime)
            val cases = data.getJSONArray("cases")
            assertEquals(16, cases.length())
            for (i in 0 until cases.length()) {
                val item = cases.getJSONObject(i)
                val expectedIds = item.getJSONArray("ids")
                assertEquals("token IDs case $i", (0 until expectedIds.length()).map { expectedIds.getInt(it) }, runtime.tokenIds(item.getString("text")))
                val actual = runtime.embed(item.getString("input"), item.getBoolean("query"))
                val expected = item.getJSONArray("vector")
                assertEquals(384, actual.size)
                assertEquals(actual.size, expected.length())
                var dot = 0.0
                var expectedNorm = 0.0
                var actualNorm = 0.0
                var maximumError = 0.0
                for (j in actual.indices) {
                    val value = expected.getDouble(j)
                    assertTrue(actual[j].isFinite())
                    dot += value * actual[j]
                    expectedNorm += value * value
                    actualNorm += actual[j] * actual[j]
                    maximumError = maxOf(maximumError, abs(value - actual[j]))
                }
                assertEquals(1.0, sqrt(actualNorm), 0.00001)
                assertTrue("cosine case $i", dot / sqrt(expectedNorm * actualNorm) >= data.getDouble("minimum_cosine"))
                assertTrue("max error case $i: $maximumError", maximumError <= data.getDouble("maximum_absolute_error"))
            }
            assertThrows(IllegalArgumentException::class.java) { runtime.embed("<mask>", true) }
            assertThrows(RuntimeException::class.java) { runtime.embed("hello ".repeat(600), true) }
            runtime.unload()
            assertThrows(IllegalStateException::class.java) { runtime.tokenIds("test") }
            loadEmbedding(runtime)
            assertEquals(384, runtime.embed("다시 로드", true).size)
        }
    }

    @Test fun sqlitePersistsAcrossReopenAndRejectsStaleCas() {
        val scope = "device-test-${UUID.randomUUID()}"
        val other = "$scope-other"
        val key = "a".repeat(64)
        IdentityMemory(context).use { memory ->
            assertNull(memory.read(scope)["state"])
            assertTrue(memory.compareAndSwap(scope, 0, "{\"text\":\"😀김민수\"}"))
            assertFalse(memory.compareAndSwap(scope, 0, "stale"))
            assertNull(memory.read(other)["state"])
            memory.cache(scope, key, "[1,0]")
            assertNull(memory.vector(other, key))
            assertThrows(IllegalArgumentException::class.java) { memory.compareAndSwap(scope, 1, "x".repeat(16 * 1024 * 1024 + 1)) }
        }
        IdentityMemory(context).use { memory ->
            assertEquals(1L, memory.read(scope)["revision"])
            assertEquals("{\"text\":\"😀김민수\"}", memory.read(scope)["state"])
            assertEquals("[1,0]", memory.vector(scope, key))
            assertTrue(memory.compareAndSwap(scope, 1, "committed"))
        }
    }

    @Test fun sqlitePersistsAcrossInstrumentationProcesses() {
        val args = InstrumentationRegistry.getArguments()
        val scope = requireNotNull(args.getString("persistenceScope")) { "persistenceScope is required" }
        val phase = requireNotNull(args.getString("persistencePhase")) { "persistencePhase is required" }
        IdentityMemory(context).use { memory ->
            when (phase) {
                "write" -> {
                    assertNull(memory.read(scope)["state"])
                    assertTrue(memory.compareAndSwap(scope, 0, "process-persistence-😀"))
                }
                "read" -> {
                    assertEquals("process-persistence-😀", memory.read(scope)["state"])
                    assertEquals(1L, memory.read(scope)["revision"])
                }
                else -> error("invalid persistencePhase")
            }
        }
    }

    @Test fun realQwenCanCancelUnloadAndReloadWithEmbeddingResident() {
        fixture()
        val qwen = QwenRuntime()
        val executor = Executors.newSingleThreadExecutor()
        E5Runtime().use { embedding ->
            loadEmbedding(embedding)
            try {
                val model = File(directory, "qwen.gguf").absolutePath
                qwen.load(model)
                // Forced grammar checks JNI execution, not identity decision accuracy.
                val grammar = "root ::= \"{\\\"ok\\\":true}\""
                val startedAt = SystemClock.elapsedRealtime()
                assertTrue(JSONObject(qwen.judge("Return the requested JSON. /no_think", "{}", grammar)).getBoolean("ok"))
                assertEquals(384, embedding.embed("동시 상주 검사", true).size)
                val entered = CountDownLatch(1)
                val inference = executor.submit<String> {
                    entered.countDown()
                    qwen.judge("Copy the output required by the grammar. /no_think", "{}", "root ::= \"${"abcdefghij".repeat(500)}\"")
                }
                assertTrue(entered.await(5, TimeUnit.SECONDS))
                // Repeat cancellation so an early cancel cannot be lost by nativeJudge's reset.
                val cancelDeadline = SystemClock.elapsedRealtime() + 10000
                while (!inference.isDone && SystemClock.elapsedRealtime() < cancelDeadline) {
                    qwen.cancel()
                    SystemClock.sleep(25)
                }
                val failure = assertThrows(java.util.concurrent.ExecutionException::class.java) { inference.get(130, TimeUnit.SECONDS) }
                assertTrue("inference must abort: ${failure.cause}", failure.cause?.message?.let { it.contains("cancelled") || it.contains("prefill_failed") || it.contains("decode_failed") } == true)
                assertTrue(JSONObject(qwen.judge("JSON /no_think", "{}", grammar)).getBoolean("ok"))
                qwen.unload()
                assertThrows(IllegalStateException::class.java) { qwen.judge("JSON", "{}", grammar) }
                qwen.load(model)
                assertTrue(JSONObject(qwen.judge("JSON /no_think", "{}", grammar)).getBoolean("ok"))
                android.util.Log.i("IdentityDeviceTest", "abi=${Build.SUPPORTED_ABIS.joinToString()} sdk=${Build.VERSION.SDK_INT} qwen_lifecycle_ms=${SystemClock.elapsedRealtime() - startedAt}")
            } finally {
                qwen.cancel()
                qwen.unload()
                executor.shutdownNow()
            }
        }
    }
}
