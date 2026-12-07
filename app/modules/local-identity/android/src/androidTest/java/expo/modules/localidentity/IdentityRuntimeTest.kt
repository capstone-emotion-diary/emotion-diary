package expo.modules.localidentity

import android.content.Context
import android.os.Build
import android.os.Bundle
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

    @Test fun packagedDetectorFindsNamesAndOrganizationsFromRawKoreanText() {
        NerRuntime(NerAssets.directory(context)).use { detector ->
            // These IDs, offsets and spans were measured with the pinned HF tokenizer and PC FP32 ONNX.
            val mixed = "A\t金민수, [MASK] 🧑🏽‍💻 e\u0301 AB"
            val tokens = detector.tokenizer.encode(mixed)
            assertEquals(listOf(37, 3869, 26386, 16, 4, 1, 1, 26699), tokens.map { it.id })
            assertEquals(listOf(0, 2, 3, 5, 7, 14, 19, 22), tokens.map { it.start })
            assertEquals(listOf(1, 3, 5, 6, 13, 18, 21, 24), tokens.map { it.end })
            val text = "😀 오늘 삼성전자에서 김민수를 만났다."
            val spans = detector.detect(text)
            assertEquals(listOf("삼성전자", "김민수"), spans.map { it["surface"] })
            assertEquals(listOf("ORGANIZATION", "PERSON"), spans.map { it["type"] })
            assertEquals(listOf(5, 12), spans.map { it["start"] })
            assertEquals(listOf(9, 15), spans.map { it["end"] })
            assertEquals(listOf("김민아"), detector.detect("내 이름은 김민아.").map { it["surface"] })
            assertTrue(detector.detect("오늘은 하늘이 맑았다.").isEmpty())
            val longText = "오늘 ".repeat(530) + "삼성전자에서 김민수를 만났다."
            assertTrue(detector.detect(longText).any { it["surface"] == "김민수" && (it["start"] as Int) > 1500 })
        }
    }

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
                val placement = qwen.load(model)
                val info = JSONObject()
                    .put("backend", placement.backend).put("device", placement.device)
                    .put("gpuModelBytes", placement.gpuModelBytes)
                    .put("fallbackReason", placement.fallbackReason ?: JSONObject.NULL)
                // Retained in am instrument -w stdout, including when a strict run later fails.
                InstrumentationRegistry.getInstrumentation().sendStatus(0, Bundle().apply {
                    putString("stream", "\nIDENTITY_QWEN_PLACEMENT=$info\n")
                })
                assertTrue(placement.device.isNotBlank())
                val requireVulkan = InstrumentationRegistry.getArguments().getString("requireVulkan", "false")
                require(requireVulkan == "true" || requireVulkan == "false") { "invalid requireVulkan" }
                if (requireVulkan == "true") assertEquals("physical Vulkan GPU required: $info", "vulkan", placement.backend)
                when (placement.backend) {
                    "vulkan" -> {
                        assertNull(placement.fallbackReason)
                        assertTrue("weights must occupy a Vulkan device buffer: $info", placement.gpuModelBytes > 0L)
                    }
                    "cpu" -> {
                        assertEquals(0L, placement.gpuModelBytes)
                        assertTrue(placement.fallbackReason in setOf(
                            "vulkan_build_disabled", "vulkan_loader_below_1_2", "no_supported_physical_vulkan_gpu",
                        ))
                    }
                    else -> fail("unknown Qwen backend: $info")
                }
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
                val reloaded = qwen.load(model)
                assertEquals(placement.backend, reloaded.backend)
                assertEquals(placement.device, reloaded.device)
                assertEquals(reloaded.backend == "vulkan", reloaded.gpuModelBytes > 0L)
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
