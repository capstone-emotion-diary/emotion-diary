package expo.modules.localidentity

/** JNI boundary shared by the Expo module and device instrumentation. */
class QwenRuntime {
    companion object {
        init { System.loadLibrary("local_identity") }
    }

    external fun load(path: String)
    private external fun nativeJudge(system: ByteArray, bundle: ByteArray, grammar: ByteArray): ByteArray
    external fun cancel()
    external fun unload()

    fun judge(system: String, bundle: String, grammar: String): String {
        require(system.length <= 6000 && bundle.length <= 20000 && grammar.length <= 64000) { "identity_input_budget_exceeded" }
        return nativeJudge(system.toByteArray(Charsets.UTF_8), bundle.toByteArray(Charsets.UTF_8), grammar.toByteArray(Charsets.UTF_8)).toString(Charsets.UTF_8)
    }
}
