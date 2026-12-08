package expo.modules.localidentity

import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import expo.modules.kotlin.activityresult.AppContextActivityResultLauncher
import expo.modules.kotlin.functions.Coroutine
import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.atomic.AtomicBoolean
import java.util.UUID

class LocalIdentityModule : Module() {
    private val closed = AtomicBoolean(false)
    private val embedding = E5Runtime()
    private val qwen = QwenRuntime()
    private val generalizationGate = Any()
    private val cleaner = CleanerRuntime()
    private var classifier: GeneralizationClassifier? = null
    private var generalizationDirectory: File? = null
    private var cleanerPlacement: QwenPlacement? = null

    private fun generalizationFiles(): File {
        check(!closed.get()) { "identity_module_closed" }
        return generalizationDirectory ?: GeneralizationAssets.directory(requireNotNull(appContext.reactContext)).also {
            generalizationDirectory = it
        }
    }
    private val nerGate = Any()

    // Both callers hold generalizationGate. A failed load remains retryable.
    private fun ensureCleanerLoaded(directory: File) {
        if (cleanerPlacement == null) {
            cleanerPlacement = cleaner.load(File(directory, "cleaner.gguf").absolutePath, File(directory, "cleaner-adapter.gguf").absolutePath)
        }
        check(!closed.get()) { "identity_module_closed" }
    }
    private var ner: NerRuntime? = null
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

    override fun definition() = ModuleDefinition {
        Name("LocalIdentity")
        lateinit var recoveryDocument: AppContextActivityResultLauncher<String, Uri?>
        RegisterActivityContracts {
            recoveryDocument = registerForActivityResult(RecoveryDocument())
        }
        AsyncFunction("exportIdentityBackup") Coroutine { owner: String, password: String, json: String ->
            val resolver = requireNotNull(appContext.reactContext).contentResolver
            val encrypted = withContext(Dispatchers.Default) { RecoveryCipher.encrypt(json.toByteArray(Charsets.UTF_8), owner, password) }
            val uri = recoveryDocument.launch("export")
            if (uri == null) false else withContext(Dispatchers.IO) {
                requireNotNull(resolver.openOutputStream(uri, "wt")).use { it.write(encrypted) }
                true
            }
        }
        AsyncFunction("importIdentityBackup") Coroutine { owner: String, password: String ->
            val resolver = requireNotNull(appContext.reactContext).contentResolver
            val uri = recoveryDocument.launch("import")
            if (uri == null) null else withContext(Dispatchers.IO) {
                val encrypted = requireNotNull(resolver.openInputStream(uri)).use { RecoveryDocument.readBounded(it) }
                RecoveryCipher.decrypt(encrypted, owner, password).toString(Charsets.UTF_8)
            }
        }
        AsyncFunction("eraseIdentityMemory") { scope: String, emptyState: String ->
            withMemory { it.erase(scope, emptyState) }
        }

        AsyncFunction("readConversationConfig") {
            val context = requireNotNull(appContext.reactContext)
            val config = File(context.noBackupFilesDir, "conversation.json")
            if (config.isFile && config.length() <= 16 * 1024) config.readText() else null
        }

        AsyncFunction("classifyGeneralization") { text: String ->
            synchronized(generalizationGate) {
                val directory = generalizationFiles()
                val current = classifier ?: GeneralizationClassifier(directory).also { classifier = it }
                val result = current.classify(text)
                check(!closed.get()) { "identity_module_closed" }
                result
            }
        }
        AsyncFunction("generalizationTokenIds") { text: String ->
            synchronized(generalizationGate) {
                val directory = generalizationFiles()
                val current = classifier ?: GeneralizationClassifier(directory).also { classifier = it }
                current.tokenIds(text)
            }
        }
        AsyncFunction("preloadGeneralization") Coroutine { ->
            withContext(Dispatchers.IO) {
                synchronized(generalizationGate) { ensureCleanerLoaded(generalizationFiles()) }
            }
        }
        AsyncFunction("cleanGeneralization") { text: String ->
            synchronized(generalizationGate) {
                val directory = generalizationFiles()
                ensureCleanerLoaded(directory)
                val instruction = File(directory, "cleaner-instruction.txt").readText().trim() +
                    " 한국어 문법에 맞게 조사와 서술어의 연결을 유지하라. " +
                    "일반화할 때는 바뀌는 명사와 그 조사까지 한 덩어리로 바꾼다. " +
                    "원문의 주어는 주격으로, 목적어는 목적격으로, 그 밖의 성분도 같은 역할을 유지한다. " +
                    "바뀐 표현의 받침에 맞춰 이/가, 은/는, 을/를, 과/와, 으로/로를 선택하라. " +
                    "피동 표현에서는 알려지거나 보이는 대상을 주어로 유지한다. 일반화된 본문만 출력하라."
                val output = cleaner.clean(instruction, text).trim().removePrefix("**Sanitized Text:**").trim()
                check(!closed.get()) { "identity_module_closed" }
                output
            }
        }
        AsyncFunction("getCleanerPlacement") {
            synchronized(generalizationGate) {
                cleanerPlacement?.let { placement ->
                    mapOf("backend" to placement.backend, "device" to placement.device,
                        "gpuModelBytes" to placement.gpuModelBytes, "fallbackReason" to placement.fallbackReason)
                }
            }
        }
        Function("cancelGeneralization") { cleaner.cancel() }
        AsyncFunction("unloadGeneralization") {
            cleaner.cancel()
            synchronized(generalizationGate) {
                cleaner.unload(); cleanerPlacement = null
                classifier?.close(); classifier = null
                generalizationDirectory = null
            }
        }

        AsyncFunction("detectEntities") { text: String ->
            synchronized(nerGate) {
                check(!closed.get()) { "identity_module_closed" }
                val detector = ner ?: NerRuntime(NerAssets.directory(requireNotNull(appContext.reactContext))).also { ner = it }
                val spans = detector.detect(text)
                check(!closed.get()) { "identity_module_closed" }
                spans
            }
        }
        AsyncFunction("unloadEntityDetector") {
            synchronized(nerGate) { ner?.close(); ner = null }
        }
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

        AsyncFunction("loadModel") Coroutine { filename: String, expectedSha256: String ->
            withContext(Dispatchers.IO) {
                val started = android.os.SystemClock.elapsedRealtime()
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
                val placement = qwen.load(file.absolutePath)
                android.util.Log.i("DiaryIdentity", "model ready backend=${placement.backend} elapsedMs=${android.os.SystemClock.elapsedRealtime() - started}")
                if (closed.get()) {
                    qwen.cancel()
                    qwen.unload()
                    error("identity_module_closed")
                }
                mapOf(
                    "sha256" to actual, "runtime" to "llama.cpp-b11879", "abi" to "arm64-v8a",
                    "backend" to placement.backend, "device" to placement.device,
                    "gpuModelBytes" to placement.gpuModelBytes, "fallbackReason" to placement.fallbackReason
                )
            }
        }

        AsyncFunction("judge") { system: String, bundle: String, grammar: String ->
            check(!closed.get()) { "identity_module_closed" }
            qwen.judge(system, bundle, grammar)
        }

        Function("cancel") { qwen.cancel() }
        AsyncFunction("unload") {
            qwen.cancel()
            qwen.unload()
        }
        OnDestroy {
            closed.set(true)
            qwen.cancel()
            cleaner.cancel()
            Thread {
                synchronized(generalizationGate) {
                    cleaner.unload(); cleanerPlacement = null
                    classifier?.close(); classifier = null
                    generalizationDirectory = null
                }
                qwen.unload()
                embedding.close()
                synchronized(nerGate) { ner?.close(); ner = null }
                synchronized(memoryGate) { memory?.close(); memory = null }
            }.start()
        }
    }
}
