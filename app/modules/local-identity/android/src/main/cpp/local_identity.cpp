#include <jni.h>
#include "qwen-identity.hpp"
#include "qwen-memory.hpp"
#include "android-llama-placement.hpp"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstring>
#include <mutex>
#include <stdexcept>
#include <string>
#include <vector>
#ifdef LOCAL_IDENTITY_PUBLIC_PREFIX_CACHE
#include "public-prefix-cache.hpp"
#endif

namespace {
std::mutex gate;
std::atomic<bool> cancelled{false};
std::atomic<int64_t> deadline{0};
llama_model * model = nullptr;
llama_context * context = nullptr;
#ifdef LOCAL_IDENTITY_PUBLIC_PREFIX_CACHE
PublicPrefixCache public_prefix;
#endif
android_llama::ModelDevice device;

int64_t now_ms() {
    return std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::steady_clock::now().time_since_epoch()).count();
}
bool aborted(void *) {
    return cancelled.load() || (deadline.load() > 0 && now_ms() > deadline.load());
}
void check_abort() {
    if (aborted(nullptr)) throw std::runtime_error("identity_cancelled_or_timeout");
}
void clear_model() {
#ifdef LOCAL_IDENTITY_PUBLIC_PREFIX_CACHE
    public_prefix.reset();
#endif
    if (context) llama_free(context);
    if (model) llama_model_free(model);
    context = nullptr;
    model = nullptr;
}
void fail(JNIEnv * env, const char * message) {
    env->ThrowNew(env->FindClass("java/lang/IllegalStateException"), message);
}
std::string bytes(JNIEnv * env, jbyteArray value) {
    if (!value) throw std::runtime_error("identity_input_missing");
    const auto n = env->GetArrayLength(value);
    if (n > 64000) throw std::runtime_error("identity_input_budget_exceeded");
    std::string result(n, '\0');
    env->GetByteArrayRegion(value, 0, n, reinterpret_cast<jbyte *>(result.data()));
    return result;
}
std::string generate(const std::string & system, const std::string & bundle, const std::string & request_grammar) {
    if (!context || !model) throw std::runtime_error("identity_model_not_loaded");
    const auto * vocab = llama_model_get_vocab(model);
    auto tokens = qwen_identity::tokenize(vocab, qwen_identity::input_prompt(system, bundle));
    qwen_identity::validate_budget(context, tokens.size(), qwen_identity::max_output_tokens);
    ClearRequestKv clear_on_exit(context);
    qwen_identity::GrammarSampler sampler(vocab, request_grammar);
    int input_start = 0;
#ifdef LOCAL_IDENTITY_PUBLIC_PREFIX_CACHE
    input_start = public_prefix.prefill_public(context, vocab, system, tokens, check_abort);
#endif
    qwen_identity::prefill(context, tokens, input_start, tokens.size(), check_abort);
    qwen_identity::NoTokenTrace trace;
    return qwen_identity::decode(context, vocab, sampler, true, qwen_identity::max_output_tokens, check_abort, trace);
}
}

extern "C" JNIEXPORT jobject JNICALL
Java_expo_modules_localidentity_QwenRuntime_load(JNIEnv * env, jobject, jstring path) {
    std::unique_lock<std::mutex> lock(gate, std::try_to_lock);
    if (!lock.owns_lock()) { fail(env, "identity_runtime_busy"); return nullptr; }
    jobject result = nullptr;
    try {
        cancelled.store(false);
        deadline.store(now_ms() + 120000);
        android_llama::initialize();
        clear_model();
        auto params = llama_model_default_params();
        device.select(params);
        params.progress_callback = [](float, void *) { return !aborted(nullptr); };
        const char * location = env->GetStringUTFChars(path, nullptr);
        if (!location) throw std::runtime_error("identity_model_path_failed");
        model = llama_model_load_from_file(location, params);
        env->ReleaseStringUTFChars(path, location);
        check_abort();
        if (!model) throw std::runtime_error(device.devices[0] ? "identity_vulkan_model_load_failed" : "identity_model_load_failed");
        char architecture[64] = {};
        llama_model_meta_val_str(model, "general.architecture", architecture, sizeof(architecture));
        if (std::strcmp(architecture, "qwen3") != 0) {
            throw std::runtime_error("identity_requires_qwen3");
        }
        auto cp = llama_context_default_params();
        cp.n_ctx = qwen_identity::context_tokens;
        cp.n_batch = qwen_identity::batch_size;
        cp.n_ubatch = qwen_identity::batch_size;
        cp.n_threads = qwen_identity::cpu_threads;
        cp.n_threads_batch = qwen_identity::cpu_threads;
        cp.abort_callback = aborted;
        device.configure(cp);
        context = llama_init_from_model(model, cp);
        check_abort();
        if (!context) throw std::runtime_error(device.devices[0] ? "identity_vulkan_context_load_failed" : "identity_context_load_failed");
        result = device.report(env, context, "identity_vulkan_weights_not_offloaded");
        if (!result) clear_model(); // preserve a pending JNI exception.
    } catch (const std::exception & e) {
        clear_model();
        fail(env, e.what());
    }
    deadline.store(0);
    return result;
}

extern "C" JNIEXPORT jbyteArray JNICALL
Java_expo_modules_localidentity_QwenRuntime_nativeJudge(JNIEnv * env, jobject, jbyteArray system, jbyteArray bundle, jbyteArray request_grammar) {
    std::unique_lock<std::mutex> lock(gate, std::try_to_lock);
    if (!lock.owns_lock()) { fail(env, "identity_runtime_busy"); return nullptr; }
    try {
        cancelled.store(false);
        deadline.store(now_ms() + 120000);
        const auto output = generate(bytes(env, system), bytes(env, bundle), bytes(env, request_grammar));
        deadline.store(0);
        auto result = env->NewByteArray(output.size());
        if (result) env->SetByteArrayRegion(result, 0, output.size(), reinterpret_cast<const jbyte *>(output.data()));
        return result;
    } catch (const std::exception & e) {
        deadline.store(0);
#ifdef LOCAL_IDENTITY_PUBLIC_PREFIX_CACHE
        public_prefix.reset();
#endif
        if (context) llama_memory_clear(llama_get_memory(context), true);
        fail(env, e.what());
        return nullptr;
    }
}

extern "C" JNIEXPORT void JNICALL
Java_expo_modules_localidentity_QwenRuntime_cancel(JNIEnv *, jobject) {
    cancelled.store(true);
}
extern "C" JNIEXPORT void JNICALL
Java_expo_modules_localidentity_QwenRuntime_unload(JNIEnv *, jobject) {
    std::lock_guard<std::mutex> lock(gate);
    clear_model();
}
