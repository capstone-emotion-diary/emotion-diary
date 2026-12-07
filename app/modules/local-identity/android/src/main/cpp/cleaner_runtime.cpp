#include "android-llama-placement.hpp"
#include <android/log.h>
#include <llama.h>
#include <atomic>
#include <chrono>
#include <cstring>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <vector>
#include <algorithm>

namespace {
constexpr char log_tag[] = "DiaryCleaner";
std::mutex cleaner_gate;
std::atomic<bool> cleaner_cancelled{false};
std::atomic<int64_t> cleaner_deadline{0};
android_llama::ModelDevice cleaner_device;
llama_model * cleaner_model = nullptr;
llama_context * cleaner_context = nullptr;
llama_adapter_lora * cleaner_adapter = nullptr;
int64_t millis() {
    return std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::steady_clock::now().time_since_epoch()).count();
}
bool abort_cleaner(void *) {
    return cleaner_cancelled.load() || (cleaner_deadline.load() > 0 && millis() > cleaner_deadline.load());
}
void check() {
    if (cleaner_cancelled.load()) throw std::runtime_error("generalization_cancelled");
    if (abort_cleaner(nullptr)) throw std::runtime_error("generalization_timeout");
}
void clear() {
    if (cleaner_context) llama_free(cleaner_context);
    if (cleaner_adapter) llama_adapter_lora_free(cleaner_adapter);
    if (cleaner_model) llama_model_free(cleaner_model);
    cleaner_context = nullptr; cleaner_adapter = nullptr; cleaner_model = nullptr;
}
void fail(JNIEnv * env, const char * message) {
    env->ThrowNew(env->FindClass("java/lang/IllegalStateException"), message);
}
std::string bytes(JNIEnv * env, jbyteArray value) {
    if (!value || env->GetArrayLength(value) > 64000) throw std::runtime_error("generalization_input_too_long");
    std::string result(env->GetArrayLength(value), '\0');
    env->GetByteArrayRegion(value, 0, result.size(), reinterpret_cast<jbyte *>(result.data()));
    return result;
}
std::string generate(const std::string & instruction, const std::string & text) {
    if (!cleaner_context) throw std::runtime_error("generalization_model_not_loaded");
    if (instruction.find("<|") != std::string::npos || text.find("<|") != std::string::npos)
        throw std::runtime_error("generalization_reserved_control_token");
    // Match the Qwen3 user-only chat template used by the exported adapter.
    const std::string prompt = "<|im_start|>user\n**Sanitization Instruction:**\n" + instruction +
        "\nDo not output any explanation or other comment than the sanitized text.\n\n**Text to sanitize:**\n" + text +
        "\n\n**Sanitized Text:**<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n";
    const auto * vocab = llama_model_get_vocab(cleaner_model);
    int count = llama_tokenize(vocab, prompt.data(), prompt.size(), nullptr, 0, true, true);
    if (count >= 0) throw std::runtime_error("generalization_tokenization_failed");
    std::vector<llama_token> tokens(-count);
    count = llama_tokenize(vocab, prompt.data(), prompt.size(), tokens.data(), tokens.size(), true, true);
    constexpr int limit = 512;
    if (count <= 0 || count + limit + 1 > static_cast<int>(llama_n_ctx(cleaner_context)))
        throw std::runtime_error("generalization_context_budget_exceeded");
    llama_memory_clear(llama_get_memory(cleaner_context), true);
    for (int i = 0; i < count; i += 256) {
        check();
        auto batch = llama_batch_get_one(tokens.data() + i, std::min(256, count - i));
        const int status = llama_decode(cleaner_context, batch);
        if (status != 0) {
            __android_log_print(ANDROID_LOG_WARN, log_tag, "prefill status=%d tokens=%d/%d", status, i, count);
            check();
            throw std::runtime_error("generalization_prefill_failed");
        }
    }
    auto sampler = std::unique_ptr<llama_sampler, decltype(&llama_sampler_free)>(llama_sampler_init_greedy(), llama_sampler_free);
    std::string output;
    for (int i = 0; i < limit; ++i) {
        check();
        auto token = llama_sampler_sample(sampler.get(), cleaner_context, -1);
        if (llama_vocab_is_eog(vocab, token)) return output;
        std::vector<char> piece(256);
        int n = llama_token_to_piece(vocab, token, piece.data(), piece.size(), 0, false);
        if (n < 0) { piece.resize(-n); n = llama_token_to_piece(vocab, token, piece.data(), piece.size(), 0, false); }
        if (n < 0) throw std::runtime_error("generalization_decode_failed");
        output.append(piece.data(), n);
        if (output.size() > 64000) throw std::runtime_error("generalization_output_too_long");
        auto batch = llama_batch_get_one(&token, 1);
        const int status = llama_decode(cleaner_context, batch);
        if (status != 0) {
            __android_log_print(ANDROID_LOG_WARN, log_tag, "decode status=%d tokens=%d", status, i);
            check();
            throw std::runtime_error("generalization_decode_failed");
        }
    }
    throw std::runtime_error("generalization_output_truncated");
}
}

extern "C" JNIEXPORT jobject JNICALL
Java_expo_modules_localidentity_CleanerRuntime_load(JNIEnv * env, jobject, jstring model_path, jstring adapter_path) {
    std::unique_lock<std::mutex> lock(cleaner_gate, std::try_to_lock);
    if (!lock.owns_lock()) { fail(env, "generalization_runtime_busy"); return nullptr; }
    jobject placement = nullptr;
    const auto started = millis();
    try {
        cleaner_cancelled.store(false); cleaner_deadline.store(millis() + 120000);
        android_llama::initialize();
        clear();
        const char * m = env->GetStringUTFChars(model_path, nullptr);
        if (!m) throw std::runtime_error("generalization_model_path_failed");
        const std::string model_file(m); env->ReleaseStringUTFChars(model_path, m);
        const char * a = env->GetStringUTFChars(adapter_path, nullptr);
        if (!a) throw std::runtime_error("generalization_model_path_failed");
        const std::string adapter_file(a); env->ReleaseStringUTFChars(adapter_path, a);
        auto params = llama_model_default_params();
        cleaner_device.select(params);
#if defined(LOCAL_IDENTITY_VULKAN) && defined(__x86_64__)
        // Streaming the weights avoids paging the large mmap through gfxstream
        // on memory-constrained Android emulators.
        char emulator[PROP_VALUE_MAX] = {};
        if (cleaner_device.devices[0] && __system_property_get("ro.kernel.qemu", emulator) > 0 &&
            std::strcmp(emulator, "1") == 0) params.load_mode = LLAMA_LOAD_MODE_NONE;
#endif
        __android_log_print(ANDROID_LOG_INFO, log_tag, "loading backend=%s",
            cleaner_device.fallback ? cleaner_device.fallback : ggml_backend_dev_name(cleaner_device.devices[0]));
        params.progress_callback = [](float, void *) { return !abort_cleaner(nullptr); };
        cleaner_model = llama_model_load_from_file(model_file.c_str(), params);
        check();
        if (!cleaner_model) throw std::runtime_error("generalization_model_load_failed");
        char arch[64] = {};
        llama_model_meta_val_str(cleaner_model, "general.architecture", arch, sizeof(arch));
        if (std::strcmp(arch, "qwen3")) throw std::runtime_error("generalization_requires_qwen3");
        cleaner_adapter = llama_adapter_lora_init(cleaner_model, adapter_file.c_str());
        if (!cleaner_adapter) throw std::runtime_error("generalization_adapter_load_failed");
        auto cp = llama_context_default_params();
        cp.n_ctx = 4096; cp.n_batch = 256; cp.n_ubatch = 256;
        cp.n_threads = 2; cp.n_threads_batch = 2;
        cleaner_device.configure(cp);
        cp.abort_callback = abort_cleaner;
        cleaner_context = llama_init_from_model(cleaner_model, cp);
        if (!cleaner_context) throw std::runtime_error("generalization_context_load_failed");
        float scale = 1.0f;
        if (llama_set_adapters_lora(cleaner_context, &cleaner_adapter, 1, &scale))
            throw std::runtime_error("generalization_adapter_apply_failed");
        check();
        placement = cleaner_device.report(env, cleaner_context, "generalization_vulkan_weights_not_offloaded");
        if (!placement) clear();
        else __android_log_print(ANDROID_LOG_INFO, log_tag, "loaded in %lld ms", static_cast<long long>(millis() - started));
    } catch (const std::exception & e) {
        __android_log_print(ANDROID_LOG_WARN, log_tag, "load failed: %s", e.what());
        clear();
        fail(env, e.what());
    }
    cleaner_deadline.store(0);
    return placement;
}
extern "C" JNIEXPORT jbyteArray JNICALL
Java_expo_modules_localidentity_CleanerRuntime_generate(JNIEnv * env, jobject, jbyteArray instruction, jbyteArray text) {
    std::unique_lock<std::mutex> lock(cleaner_gate, std::try_to_lock);
    if (!lock.owns_lock()) { fail(env, "generalization_runtime_busy"); return nullptr; }
    const auto started = millis();
    try {
        cleaner_cancelled.store(false); cleaner_deadline.store(millis() + 120000);
        const auto output = generate(bytes(env, instruction), bytes(env, text));
        __android_log_print(ANDROID_LOG_INFO, log_tag, "generated in %lld ms", static_cast<long long>(millis() - started));
        cleaner_deadline.store(0);
        auto result = env->NewByteArray(output.size());
        if (result) env->SetByteArrayRegion(result, 0, output.size(), reinterpret_cast<const jbyte *>(output.data()));
        return result;
    } catch (const std::exception & e) {
        __android_log_print(ANDROID_LOG_WARN, log_tag, "generation failed after %lld ms: %s",
            static_cast<long long>(millis() - started), e.what());
        cleaner_deadline.store(0);
        if (cleaner_context) llama_memory_clear(llama_get_memory(cleaner_context), true);
        fail(env, e.what()); return nullptr;
    }
}
extern "C" JNIEXPORT void JNICALL
Java_expo_modules_localidentity_CleanerRuntime_cancel(JNIEnv *, jobject) { cleaner_cancelled.store(true); }
extern "C" JNIEXPORT void JNICALL
Java_expo_modules_localidentity_CleanerRuntime_unload(JNIEnv *, jobject) { std::lock_guard<std::mutex> lock(cleaner_gate); clear(); }
