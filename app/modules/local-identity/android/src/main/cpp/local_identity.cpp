#include <jni.h>
#include <llama.h>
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
const char * grammar = R"GBNF(
root ::= "{\"decisions\":[" (decision ("," decision)*)? "]}"
decision ::= "{\"mention_id\":" string ",\"action\":" action ",\"target\":" string ",\"evidence\":" string "}"
action ::= "\"link_existing\"" | "\"link_mention\"" | "\"create_new\"" | "\"unresolved\""
string ::= "\"" ([^"\\\x00-\x1f] | "\\" (["\\/bfnrt] | "u" [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F]))* "\""
)GBNF";

std::string generate(const std::string & system, const std::string & bundle) {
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
    auto * constraints = llama_sampler_init_grammar(vocab, grammar, "root");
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

extern "C" JNIEXPORT void JNICALL
Java_expo_modules_localidentity_LocalIdentityModule_nativeLoad(JNIEnv * env, jobject, jstring path) {
    std::unique_lock<std::mutex> lock(gate, std::try_to_lock);
    if (!lock.owns_lock()) { fail(env, "identity_runtime_busy"); return; }
    try {
        cancelled.store(false);
        deadline.store(now_ms() + 120000);
        std::call_once(initialized, [] {
            llama_log_set([](ggml_log_level, const char *, void *) {}, nullptr);
            llama_backend_init();
        });
        clear_model();
        auto params = llama_model_default_params();
        params.n_gpu_layers = 0;
        params.progress_callback = [](float, void *) { return !aborted(nullptr); };
        const char * location = env->GetStringUTFChars(path, nullptr);
        if (!location) throw std::runtime_error("identity_model_path_failed");
        model = llama_model_load_from_file(location, params);
        env->ReleaseStringUTFChars(path, location);
        if (!model) throw std::runtime_error("identity_model_load_failed");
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
        context = llama_init_from_model(model, cp);
        if (!context) throw std::runtime_error("identity_context_load_failed");
        check_abort();
    } catch (const std::exception & e) {
        clear_model();
        fail(env, e.what());
    }
    deadline.store(0);
}

extern "C" JNIEXPORT jbyteArray JNICALL
Java_expo_modules_localidentity_LocalIdentityModule_nativeJudge(JNIEnv * env, jobject, jbyteArray system, jbyteArray bundle) {
    std::unique_lock<std::mutex> lock(gate, std::try_to_lock);
    if (!lock.owns_lock()) { fail(env, "identity_runtime_busy"); return nullptr; }
    try {
        cancelled.store(false);
        deadline.store(now_ms() + 120000);
        const auto output = generate(bytes(env, system), bytes(env, bundle));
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
Java_expo_modules_localidentity_LocalIdentityModule_nativeCancel(JNIEnv *, jobject) {
    cancelled.store(true);
}
extern "C" JNIEXPORT void JNICALL
Java_expo_modules_localidentity_LocalIdentityModule_nativeUnload(JNIEnv *, jobject) {
    std::lock_guard<std::mutex> lock(gate);
    clear_model();
}
