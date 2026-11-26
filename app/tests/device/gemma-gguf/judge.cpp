#include <jni.h>
#include <llama-ext.h>

#include <chrono>
#include <cstdio>
#include <cstring>
#include <string>

#include "qwen-identity.hpp"

namespace {
llama_model *model = nullptr;
llama_context *context = nullptr;
llama_adapter_lora *adapter = nullptr;
ggml_backend_dev_t devices[] = {nullptr, nullptr};
std::chrono::steady_clock::time_point deadline;
void check_time() {
  if (std::chrono::steady_clock::now() >= deadline)
    throw std::runtime_error("generation timeout");
}
std::string bytes(JNIEnv *env, jbyteArray b) {
  const auto len = env->GetArrayLength(b);
  if (len > 64000) throw std::runtime_error("fixture too large");
  std::string s(len, '\0');
  env->GetByteArrayRegion(b, 0, len, reinterpret_cast<jbyte *>(s.data()));
  return s;
}
void fail(JNIEnv *env, const std::exception &e) {
  env->ThrowNew(env->FindClass("java/lang/IllegalStateException"), e.what());
}
}  // namespace

extern "C" JNIEXPORT jlong JNICALL
Java_org_emotiondiary_maskbench_KoreanJudge_load(JNIEnv *env, jclass,
                                                 jbyteArray base) {
  try {
    llama_backend_init();
    auto reg = ggml_backend_reg_by_name("Vulkan");
    if (!reg || !ggml_backend_reg_dev_count(reg))
      throw std::runtime_error("Vulkan device missing");
    devices[0] = ggml_backend_reg_dev_get(reg, 0);
    auto desc = ggml_backend_dev_description(devices[0]);
    if (!desc || !std::strstr(desc, "Xclipse"))
      throw std::runtime_error("expected physical S26 Xclipse");
    auto mp = llama_model_default_params();
    mp.devices = devices;
    mp.n_gpu_layers = -1;
    mp.split_mode = LLAMA_SPLIT_MODE_NONE;
    model = llama_model_load_from_file(bytes(env, base).c_str(), mp);
    if (!model) throw std::runtime_error("Gemma4 GGUF model load failed");
    char arch[64] = {};
    llama_model_meta_val_str(model, "general.architecture", arch, sizeof(arch));
    if (std::strcmp(arch, "gemma4"))
      throw std::runtime_error("expected Gemma4");
    auto cp = llama_context_default_params();
    cp.n_ctx = 4096;
    cp.n_batch = 256;
    cp.n_ubatch = 256;
    cp.n_threads = 2;
    cp.n_threads_batch = 2;
    context = llama_init_from_model(model, cp);
    if (!context) throw std::runtime_error("Gemma context creation failed");
    const auto weights = llama_get_memory_breakdown(context);
    const auto place = weights.find(ggml_backend_dev_buffer_type(devices[0]));
    if (place == weights.end() || place->second.model == 0)
      throw std::runtime_error("no model weights on GPU");
    return place->second.model;
  } catch (const std::exception &e) {
    fail(env, e);
    return 0;
  }
}

extern "C" JNIEXPORT void JNICALL
Java_org_emotiondiary_maskbench_KoreanJudge_adapter(JNIEnv *env, jclass,
                                                    jbyteArray path,
                                                    jboolean enable) {
  try {
    if (!context) throw std::runtime_error("not initialized");
    if (enable && !adapter) {
      adapter = llama_adapter_lora_init(model, bytes(env, path).c_str());
      if (!adapter) throw std::runtime_error("LoRA load failed");
    }
    float scale = 1;
    llama_memory_clear(llama_get_memory(context), true);
    if (llama_set_adapters_lora(context, enable ? &adapter : nullptr,
                                enable ? 1 : 0, &scale))
      throw std::runtime_error("LoRA attachment failed");
  } catch (const std::exception &e) {
    fail(env, e);
  }
}

extern "C" JNIEXPORT jbyteArray JNICALL
Java_org_emotiondiary_maskbench_KoreanJudge_judge(JNIEnv *env, jclass,
                                                  jbyteArray prompt,
                                                  jbyteArray grammar,
                                                  jintArray expected) {
  try {
    deadline = std::chrono::steady_clock::now() + std::chrono::seconds(90);
    if (!context) throw std::runtime_error("not initialized");
    llama_memory_clear(llama_get_memory(context), true);
    auto vocab = llama_model_get_vocab(model);
    const auto s = bytes(env, prompt);
    const int n =
        -llama_tokenize(vocab, s.data(), s.size(), nullptr, 0, false, true);
    if (n <= 0 || n != env->GetArrayLength(expected) || n + 768 > 4096)
      throw std::runtime_error(
          "canonical token count mismatch or budget exceeded");
    std::vector<llama_token> tokens(n);
    if (llama_tokenize(vocab, s.data(), s.size(), tokens.data(), n, false,
                       true) != n)
      throw std::runtime_error("tokenization changed");
    std::vector<jint> official(n);
    env->GetIntArrayRegion(expected, 0, n, official.data());
    if (!std::equal(tokens.begin(), tokens.end(), official.begin()))
      throw std::runtime_error("token IDs differ from publisher");
    qwen_identity::GrammarSampler sampler(vocab, bytes(env, grammar));
    qwen_identity::prefill(context, tokens, 0, n, check_time);
    // A small reproducible feature of the full prefill logits distinguishes a
    // loaded but inert adapter.
    uint64_t hash = 14695981039346656037ULL;
    auto v = llama_get_logits_ith(context, -1);
    if (!v) throw std::runtime_error("missing first logits");
    const auto data = reinterpret_cast<const unsigned char *>(v);
    for (size_t i = 0; i < sizeof(float) * llama_vocab_n_tokens(vocab); ++i) {
      hash ^= data[i];
      hash *= 1099511628211ULL;
    }
    qwen_identity::NoTokenTrace trace;
    auto output = qwen_identity::decode(context, vocab, sampler, true, 768,
                                        check_time, trace);
    char header[32];
    std::snprintf(header, sizeof(header), "%016llx\n",
                  static_cast<unsigned long long>(hash));
    output.insert(0, header);
    auto result = env->NewByteArray(output.size());
    env->SetByteArrayRegion(result, 0, output.size(),
                            reinterpret_cast<const jbyte *>(output.data()));
    return result;
  } catch (const std::exception &e) {
    fail(env, e);
    return nullptr;
  }
}
