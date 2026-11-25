#include <jni.h>
#include <llama.h>
#include <ggml-backend.h>
#ifdef LOCAL_IDENTITY_VULKAN
#include <llama-ext.h>
#include <vulkan/vulkan.h>
#endif
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstring>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
std::mutex gate;
std::atomic<bool> cancelled{false};
std::atomic<int64_t> deadline{0};
std::once_flag initialized;
llama_model * model = nullptr;
llama_context * context = nullptr;
ggml_backend_dev_t model_devices[2] = {}; // null-terminated, stable for the model lifetime.

#ifdef LOCAL_IDENTITY_VULKAN
// The pinned Vulkan backend labels every non-integrated adapter "GPU", even a
// software ICD. Its description is VkPhysicalDeviceProperties::deviceName.
std::vector<VkPhysicalDeviceProperties> vulkan_properties() {
    VkInstanceCreateInfo info{};
    info.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO;
    VkInstance instance = VK_NULL_HANDLE;
    const auto status = vkCreateInstance(&info, nullptr, &instance);
    if (status == VK_ERROR_INCOMPATIBLE_DRIVER) return {};
    if (status != VK_SUCCESS) throw std::runtime_error("identity_vulkan_enumeration_failed");
    struct InstanceGuard {
        VkInstance instance;
        ~InstanceGuard() { vkDestroyInstance(instance, nullptr); }
    } guard{instance};
    uint32_t count = 0;
    if (vkEnumeratePhysicalDevices(instance, &count, nullptr) != VK_SUCCESS)
        throw std::runtime_error("identity_vulkan_enumeration_failed");
    if (count == 0) return {};
    std::vector<VkPhysicalDevice> devices(count);
    if (vkEnumeratePhysicalDevices(instance, &count, devices.data()) != VK_SUCCESS)
        throw std::runtime_error("identity_vulkan_enumeration_failed");
    std::vector<VkPhysicalDeviceProperties> result(count);
    for (uint32_t i = 0; i < count; ++i) vkGetPhysicalDeviceProperties(devices[i], &result[i]);
    return result;
}

ggml_backend_dev_t physical_vulkan_device() {
    const auto reg = ggml_backend_reg_by_name("Vulkan");
    if (!reg) return nullptr;
    std::vector<ggml_backend_dev_t> other;
    for (size_t i = 0; i < ggml_backend_reg_dev_count(reg); ++i) {
        const auto dev = ggml_backend_reg_dev_get(reg, i);
        const auto type = ggml_backend_dev_type(dev);
        // b11879 assigns IGPU only for VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU.
        if (type == GGML_BACKEND_DEVICE_TYPE_IGPU) return dev;
        if (type == GGML_BACKEND_DEVICE_TYPE_GPU) other.push_back(dev);
    }
    if (other.empty()) return nullptr;
    const auto properties = vulkan_properties();
    for (const auto dev : other) {
        const auto matches = [dev](const VkPhysicalDeviceProperties & p) {
            return std::strcmp(p.deviceName, ggml_backend_dev_description(dev)) == 0;
        };
        if (std::count_if(properties.begin(), properties.end(), matches) != 1) continue;
        if (std::find_if(properties.begin(), properties.end(), matches)->deviceType ==
                VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU) return dev;
    }
    return nullptr;
}
#endif

jobject placement(JNIEnv * env, const char * device, size_t gpu_bytes, const char * fallback) {
    const auto type = env->FindClass("expo/modules/localidentity/QwenPlacement");
    if (!type) return nullptr;
    const auto constructor = env->GetMethodID(type, "<init>", "([BJLjava/lang/String;)V");
    if (!constructor) return nullptr;
    // Vulkan deviceName is standard UTF-8, while NewStringUTF expects JNI modified UTF-8.
    const auto len = static_cast<jsize>(std::strlen(device));
    const auto name = env->NewByteArray(len);
    if (!name) return nullptr;
    env->SetByteArrayRegion(name, 0, len, reinterpret_cast<const jbyte *>(device));
    if (env->ExceptionCheck()) return nullptr;
    const auto reason = fallback ? env->NewStringUTF(fallback) : nullptr;
    if (env->ExceptionCheck()) return nullptr;
    return env->NewObject(type, constructor, name, static_cast<jlong>(gpu_bytes), reason);
}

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
    if (bundle.find("<|") != std::string::npos || system.find("<|") != std::string::npos) {
        throw std::runtime_error("identity_reserved_control_token");
    }
    // Qwen3 전용 ChatML. 빈 thinking 블록으로 non-thinking 출력을 시작한다.
    const std::string prompt =
        "<|im_start|>system\n" + system + "<|im_end|>\n"
        "<|im_start|>user\n" + bundle + "<|im_end|>\n"
        "<|im_start|>assistant\n<think>\n\n</think>\n\n";
    const auto * vocab = llama_model_get_vocab(model);
    int n = llama_tokenize(vocab, prompt.data(), prompt.size(), nullptr, 0, true, true);
    if (n >= 0) throw std::runtime_error("identity_tokenization_failed");
    std::vector<llama_token> tokens(-n);
    n = llama_tokenize(vocab, prompt.data(), prompt.size(), tokens.data(), tokens.size(), true, true);
    if (n <= 0) throw std::runtime_error("identity_tokenization_failed");
    constexpr int max_output = 768;
    if (n + max_output + 1 > static_cast<int>(llama_n_ctx(context))) {
        throw std::runtime_error("identity_context_budget_exceeded");
    }
    llama_memory_clear(llama_get_memory(context), true);
    auto chain = std::unique_ptr<llama_sampler, decltype(&llama_sampler_free)>(
        llama_sampler_chain_init(llama_sampler_chain_default_params()), llama_sampler_free);
    auto * constraints = llama_sampler_init_grammar(vocab, request_grammar.c_str(), "root");
    if (!constraints) throw std::runtime_error("identity_grammar_failed");
    llama_sampler_chain_add(chain.get(), constraints);
    llama_sampler_chain_add(chain.get(), llama_sampler_init_greedy());
    for (int i = 0; i < n; i += 256) {
        check_abort();
        auto batch = llama_batch_get_one(tokens.data() + i, std::min(256, n - i));
        if (llama_decode(context, batch) != 0) throw std::runtime_error("identity_prefill_failed");
    }
    std::string output;
    for (int i = 0; i < max_output; ++i) {
        check_abort();
        llama_token token = llama_sampler_sample(chain.get(), context, -1);
        if (llama_vocab_is_eog(vocab, token)) return output;
        std::vector<char> piece(256);
        int count = llama_token_to_piece(vocab, token, piece.data(), piece.size(), 0, false);
        if (count < 0) {
            piece.resize(-count);
            count = llama_token_to_piece(vocab, token, piece.data(), piece.size(), 0, false);
        }
        if (count < 0) throw std::runtime_error("identity_decode_failed");
        output.append(piece.data(), count);
        if (output.size() > 64000) throw std::runtime_error("identity_output_budget_exceeded");
        auto batch = llama_batch_get_one(&token, 1);
        if (llama_decode(context, batch) != 0) throw std::runtime_error("identity_decode_failed");
    }
    throw std::runtime_error("identity_output_truncated");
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
        std::call_once(initialized, [] {
            llama_log_set([](ggml_log_level, const char *, void *) {}, nullptr);
            llama_backend_init();
        });
        clear_model();
        auto params = llama_model_default_params();
#ifdef LOCAL_IDENTITY_VULKAN
        const auto gpu = physical_vulkan_device();
        const char * fallback = gpu ? nullptr : "no_supported_physical_vulkan_gpu";
#else
        const ggml_backend_dev_t gpu = nullptr;
        const char * fallback = "vulkan_build_disabled";
#endif
        model_devices[0] = gpu;
        params.devices = model_devices;
        params.split_mode = LLAMA_SPLIT_MODE_NONE;
        params.main_gpu = 0;
        params.n_gpu_layers = gpu ? -1 : 0;
        params.progress_callback = [](float, void *) { return !aborted(nullptr); };
        const char * location = env->GetStringUTFChars(path, nullptr);
        if (!location) throw std::runtime_error("identity_model_path_failed");
        model = llama_model_load_from_file(location, params);
        env->ReleaseStringUTFChars(path, location);
        check_abort();
        if (!model) throw std::runtime_error(gpu ? "identity_vulkan_model_load_failed" : "identity_model_load_failed");
        char architecture[64] = {};
        llama_model_meta_val_str(model, "general.architecture", architecture, sizeof(architecture));
        if (std::strcmp(architecture, "qwen3") != 0) {
            throw std::runtime_error("identity_requires_qwen3");
        }
        auto cp = llama_context_default_params();
        cp.n_ctx = 4096;
        cp.n_batch = 256;
        cp.n_ubatch = 256;
        cp.n_threads = 2;
        cp.n_threads_batch = 2;
        cp.abort_callback = aborted;
        cp.offload_kqv = gpu != nullptr;
        cp.op_offload = gpu != nullptr;
        context = llama_init_from_model(model, cp);
        check_abort();
        if (!context) throw std::runtime_error(gpu ? "identity_vulkan_context_load_failed" : "identity_context_load_failed");
        size_t gpu_bytes = 0;
#ifdef LOCAL_IDENTITY_VULKAN
        if (gpu) {
            const auto buffers = llama_get_memory_breakdown(context);
            // Only the selected device's native weight buffer counts. Host-mapped
            // staging buffers, KV cache and compute scratch are separate.
            const auto weights = buffers.find(ggml_backend_dev_buffer_type(gpu));
            if (weights == buffers.end() || weights->second.model == 0)
                throw std::runtime_error("identity_vulkan_weights_not_offloaded");
            gpu_bytes = weights->second.model;
        }
#endif
        const auto dev = gpu ? gpu : ggml_backend_dev_by_type(GGML_BACKEND_DEVICE_TYPE_CPU);
        const char * description = dev ? ggml_backend_dev_description(dev) : nullptr;
        if (!description || !*description) description = dev ? ggml_backend_dev_name(dev) : "CPU";
        result = placement(env, description, gpu_bytes, fallback);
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
