package expo.modules.localidentity

import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.atomic.AtomicBoolean
import java.util.UUID

class LocalIdentityModule : Module() {
    private val closed = AtomicBoolean(false)
    private val embedding = E5Runtime()
    private val memoryGate = Any()
    private var memory: IdentityMemory? = null

    private fun <T> withMemory(action: (IdentityMemory) -> T): T = synchronized(memoryGate) {
        check(!closed.get()) { "identity_module_closed" }
        val current = memory ?: IdentityMemory(requireNotNull(appContext.reactContext)).also { memory = it }
        action(current)
    }

    private fun verifiedFile(filename: String, expected: String): File {
        require(Regex("[a-fA-F0-9]{64}").matches(expected)) { "invalid_model_sha256" }
        val context = requireNotNull(appContext.reactContext) { "identity_context_missing" }
        val directory = File(context.filesDir, "identity-models").canonicalFile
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
        require(actual.equals(expected, ignoreCase = true)) { "embedding_checksum_mismatch" }
        return file
    }

    companion object {
        init { System.loadLibrary("local_identity") }
    }

    private external fun nativeLoad(path: String)
    private external fun nativeJudge(system: ByteArray, bundle: ByteArray, grammar: ByteArray): ByteArray
    private external fun nativeCancel()
    private external fun nativeUnload()

    override fun definition() = ModuleDefinition {
        Name("LocalIdentity")

        AsyncFunction("loadEmbedding") { hashes: Map<String, String> ->
            check(!closed.get()) { "identity_module_closed" }
            require(hashes.keys == setOf("e5.onnx", "e5-normalizer.model", "e5-tokenizer.model")) { "invalid_embedding_manifest" }
            val files = hashes.mapValues { (name, digest) -> verifiedFile(name, digest) }
            embedding.load(files.getValue("e5.onnx").absolutePath, files.getValue("e5-normalizer.model").absolutePath, files.getValue("e5-tokenizer.model").absolutePath)
            if (closed.get()) { embedding.close(); error("identity_module_closed") }
        }
        AsyncFunction("embed") { text: String, query: Boolean -> embedding.embed(text, query) }
        AsyncFunction("embeddingTokenIds") { text: String -> embedding.tokenIds(text) }
        AsyncFunction("unloadEmbedding") { embedding.unload() }
        AsyncFunction("hash") { value: String ->
            MessageDigest.getInstance("SHA-256").digest(value.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it.toInt() and 255) }
        }
        Function("uuid") { UUID.randomUUID().toString() }
        AsyncFunction("readMemory") { scope: String -> withMemory { it.read(scope) } }
        AsyncFunction("compareAndSwapMemory") { scope: String, revision: Long, state: String -> withMemory { it.compareAndSwap(scope, revision, state) } }
        AsyncFunction("readVector") { scope: String, key: String -> withMemory { it.vector(scope, key) } }
        AsyncFunction("cacheVector") { scope: String, key: String, vector: String -> withMemory { it.cache(scope, key, vector) } }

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

        AsyncFunction("judge") { system: String, bundle: String, grammar: String ->
            check(!closed.get()) { "identity_module_closed" }
            require(system.length <= 6000 && bundle.length <= 20000 && grammar.length <= 64000) { "identity_input_budget_exceeded" }
            nativeJudge(system.toByteArray(Charsets.UTF_8), bundle.toByteArray(Charsets.UTF_8), grammar.toByteArray(Charsets.UTF_8)).toString(Charsets.UTF_8)
        }

        Function("cancel") { nativeCancel() }
        AsyncFunction("unload") {
            nativeCancel()
            nativeUnload()
        }
        OnDestroy {
            closed.set(true)
            nativeCancel()
            Thread {
                nativeUnload()
                embedding.close()
                synchronized(memoryGate) { memory?.close(); memory = null }
            }.start()
        }
    }
}
