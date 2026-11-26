package expo.modules.localidentity

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

/** Requires separately provisioned research models; building this APK is not a device pass. */
@RunWith(AndroidJUnit4::class)
class GeneralizationRuntimeTest {
    @Test fun fp32ClassifierMatchesExportedTokenizerAndScores() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val directory = GeneralizationAssets.directory(context)
        val cases = JSONObject(File(directory, "device-parity.json").readText()).getJSONArray("cases")
        GeneralizationClassifier(directory).use { classifier ->
            for (i in 0 until cases.length()) {
                val row = cases.getJSONObject(i)
                val ids = row.getJSONArray("ids")
                assertEquals(List(ids.length()) { ids.getInt(it) }, classifier.tokenIds(row.getString("text")))
                val result = classifier.classify(row.getString("text"))
                assertEquals(false, result["truncated"])
                assertEquals(row.getDouble("score"), result["score"] as Double, 0.0001)
            }
            assertEquals(true, classifier.classify("오늘 ".repeat(150))["truncated"])
        }
    }
    @Test fun cleanerLoadsAdapterAndReturnsTextWithExistingToken() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val directory = GeneralizationAssets.directory(context)
        val cleaner = CleanerRuntime()
        try {
            val placement = cleaner.load(File(directory, "cleaner.gguf").absolutePath, File(directory, "cleaner-adapter.gguf").absolutePath)
            assertTrue(placement.device.isNotBlank())
            val requireGpu = InstrumentationRegistry.getArguments().getString("requireVulkan", "false").toBooleanStrict()
            if (requireGpu) assertEquals("physical GPU required for the cleaner", "vulkan", placement.backend)
            if (placement.backend == "vulkan") {
                assertTrue(placement.gpuModelBytes > 0L)
                assertNull(placement.fallbackReason)
            } else {
                assertEquals("cpu", placement.backend)
                assertEquals(0L, placement.gpuModelBytes)
                assertNotNull(placement.fallbackReason)
            }
            val text = "[PERSON_001]과 산책했다."
            val output = cleaner.clean(File(directory, "cleaner-instruction.txt").readText().trim(), text)
            assertTrue(output.isNotBlank())
            assertEquals(listOf("[PERSON_001]"), Regex("\\[[A-Za-z][A-Za-z0-9_]*\\d+\\]").findAll(output).map { it.value }.toList())
        } finally { cleaner.unload() }
    }
}
