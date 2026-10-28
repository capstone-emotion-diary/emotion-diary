package expo.modules.localidentity

import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.atomic.AtomicBoolean

class LocalIdentityModule : Module() {
    private val closed = AtomicBoolean(false)

    companion object {
        init { System.loadLibrary("local_identity") }
    }

    private external fun nativeLoad(path: String)
    private external fun nativeJudge(system: ByteArray, bundle: ByteArray): ByteArray
    private external fun nativeCancel()
    private external fun nativeUnload()

    override fun definition() = ModuleDefinition {
        Name("LocalIdentity")

        AsyncFunction("loadModel") { filename: String, expectedSha256: String ->
            check(!closed.get()) { "identity_module_closed" }
            require(Regex("[A-Za-z0-9_.-]+\\.gguf").matches(filename)) { "invalid_model_filename" }
            require(Regex("[a-fA-F0-9]{64}").matches(expectedSha256)) { "invalid_model_sha256" }
            val context = requireNotNull(appContext.reactContext) { "identity_context_missing" }
            val directory = File(context.filesDir, "identity-models").canonicalFile
            directory.mkdirs()
            val file = File(directory, filename).canonicalFile
            require(file.parentFile == directory && file.isFile) { "identity_model_missing" }
            val digest = MessageDigest.getInstance("SHA-256")
            file.inputStream().buffered().use { stream ->
                val buffer = ByteArray(1024 * 1024)
                while (true) {
                    check(!closed.get()) { "identity_module_closed" }
                    val count = stream.read(buffer)
                    if (count < 0) break
                    digest.update(buffer, 0, count)
                }
            }
            val actual = digest.digest().joinToString("") { "%02x".format(it.toInt() and 255) }
            require(actual.equals(expectedSha256, ignoreCase = true)) { "identity_model_checksum_mismatch" }
            check(!closed.get()) { "identity_module_closed" }
            nativeLoad(file.absolutePath)
            if (closed.get()) {
                nativeCancel()
                nativeUnload()
                error("identity_module_closed")
            }
            mapOf("sha256" to actual, "runtime" to "llama.cpp-b11879", "abi" to "arm64-v8a")
        }

        AsyncFunction("judge") { system: String, bundle: String ->
            check(!closed.get()) { "identity_module_closed" }
            require(system.length <= 6000 && bundle.length <= 20000) { "identity_input_budget_exceeded" }
            nativeJudge(system.toByteArray(Charsets.UTF_8), bundle.toByteArray(Charsets.UTF_8)).toString(Charsets.UTF_8)
        }

        Function("cancel") { nativeCancel() }
        AsyncFunction("unload") {
            nativeCancel()
            nativeUnload()
        }
        OnDestroy {
            closed.set(true)
            nativeCancel()
            Thread { nativeUnload() }.start()
        }
    }
}
