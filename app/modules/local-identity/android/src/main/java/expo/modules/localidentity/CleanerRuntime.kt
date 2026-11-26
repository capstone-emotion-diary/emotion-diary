package expo.modules.localidentity

/** Separate from Qwen's identity context; no HTTP server or Python runtime. */
class CleanerRuntime {
    companion object { init { System.loadLibrary("local_identity") } }
    external fun load(model: String, adapter: String): QwenPlacement
    private external fun generate(instruction: ByteArray, text: ByteArray): ByteArray
    external fun cancel()
    external fun unload()
    fun clean(instruction: String, text: String): String =
        generate(instruction.toByteArray(Charsets.UTF_8), text.toByteArray(Charsets.UTF_8)).toString(Charsets.UTF_8)
}
