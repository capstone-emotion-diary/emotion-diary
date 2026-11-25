#pragma once

#include <llama.h>
#include <algorithm>
#include <stdexcept>
#include <string>
#include <vector>

namespace qwen_identity {
inline constexpr int context_tokens = 4096;
inline constexpr int batch_size = 256;
inline constexpr int max_output_tokens = 768;
inline constexpr int cpu_threads = 2;

inline std::string public_prompt(const std::string & system) {
    return "<|im_start|>system\n" + system + "<|im_end|>\n<|im_start|>user\n";
}

inline std::string input_prompt(const std::string & system, const std::string & bundle) {
    if (bundle.find("<|") != std::string::npos || system.find("<|") != std::string::npos)
        throw std::runtime_error("identity_reserved_control_token");
    return public_prompt(system) + bundle + "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n";
}

inline std::vector<llama_token> tokenize(const llama_vocab * vocab, const std::string & text) {
    const int count = -llama_tokenize(vocab, text.data(), text.size(), nullptr, 0, true, true);
    if (count <= 0) throw std::runtime_error("identity_tokenization_failed");
    std::vector<llama_token> tokens(count);
    if (llama_tokenize(vocab, text.data(), text.size(), tokens.data(), count, true, true) != count)
        throw std::runtime_error("identity_tokenization_failed");
    return tokens;
}

inline void validate_budget(llama_context * ctx, size_t input_tokens, int max_output) {
    if (max_output <= 0 || max_output > max_output_tokens)
        throw std::runtime_error("identity_output_budget_exceeded");
    if (input_tokens + max_output + 1 > llama_n_ctx(ctx))
        throw std::runtime_error("identity_context_budget_exceeded");
}

inline void prefill(llama_context * ctx, std::vector<llama_token> & input, int start, int end,
                    void (*check_abort)()) {
    for (int i = start; i < end; i += batch_size) {
        check_abort();
        auto batch = llama_batch_get_one(input.data() + i, std::min(batch_size, end - i));
        if (llama_decode(ctx, batch) != 0) throw std::runtime_error("identity_prefill_failed");
    }
}
} // namespace qwen_identity
