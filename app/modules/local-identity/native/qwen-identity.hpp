#pragma once

#include "qwen-prompt.hpp"
#include <cmath>
#include <memory>

namespace qwen_identity {
class GrammarSampler {
public:
    GrammarSampler(const llama_vocab * vocab, const std::string & rules)
        : chain_(llama_sampler_chain_init(llama_sampler_chain_default_params()), llama_sampler_free),
          vocab_size_(llama_vocab_n_tokens(vocab)) {
        if (!chain_) throw std::runtime_error("identity_grammar_failed");
        grammar_ = llama_sampler_init_grammar(vocab, rules.c_str(), "root");
        if (!grammar_) throw std::runtime_error("identity_grammar_failed");
        llama_sampler_chain_add(chain_.get(), grammar_);
        auto * greedy = llama_sampler_init_greedy();
        if (!greedy) throw std::runtime_error("identity_grammar_failed");
        llama_sampler_chain_add(chain_.get(), greedy);
    }

    std::unique_ptr<llama_sampler, decltype(&llama_sampler_free)> clone_grammar() const {
        auto * copy = llama_sampler_clone(grammar_);
        if (!copy) throw std::runtime_error("identity_grammar_clone_failed");
        return {copy, llama_sampler_free};
    }

    llama_token next(llama_context * ctx, bool fast, bool & accepted_proposal, int row = -1) {
        accepted_proposal = false;
        if (fast) {
            const float * logits = llama_get_logits_ith(ctx, row);
            if (!logits || vocab_size_ <= 0) throw std::runtime_error("identity_decode_failed");
            // The full candidate array is in ascending ID order. Match greedy's first maximum.
            const float * best = std::max_element(logits, logits + vocab_size_);
            llama_token_data candidate{static_cast<llama_token>(best - logits), *best, 0.0f};
            llama_token_data_array proposal{&candidate, 1, -1, false};
            llama_sampler_apply(grammar_, &proposal);
            if (std::isfinite(candidate.logit)) {
                accepted_proposal = true;
                llama_sampler_accept(chain_.get(), candidate.id);
                return candidate.id;
            }
        }
        // apply() masks logits without accepting. sample() handles the full chain once.
        return llama_sampler_sample(chain_.get(), ctx, row);
    }

private:
    std::unique_ptr<llama_sampler, decltype(&llama_sampler_free)> chain_;
    llama_sampler * grammar_; // Owned by chain_.
    int32_t vocab_size_;
};

struct NoTokenTrace {
    void before_sample() {}
    void sampled(llama_token, bool) {}
};

inline void append_token(std::string & output, std::vector<char> & piece,
                         const llama_vocab * vocab, llama_token token) {
    int count = llama_token_to_piece(vocab, token, piece.data(), piece.size(), 0, false);
    if (count < 0) {
        piece.resize(-count);
        count = llama_token_to_piece(vocab, token, piece.data(), piece.size(), 0, false);
    }
    if (count < 0) throw std::runtime_error("identity_decode_failed");
    output.append(piece.data(), count);
    if (output.size() > 64000) throw std::runtime_error("identity_output_budget_exceeded");
}

// The PC observer records token IDs (including EOS) and GPU timings. Android
// supplies an empty observer, so the on-device loop needs no telemetry allocation.
template<class Observer>
std::string decode(llama_context * ctx, const llama_vocab * vocab, GrammarSampler & sampler,
                   bool fast, int max_output, void (*check_abort)(), Observer & observer) {
    std::string output;
    std::vector<char> piece(256);
    for (int i = 0; i < max_output; ++i) {
        check_abort();
        observer.before_sample();
        bool accepted_proposal;
        llama_token token = sampler.next(ctx, fast, accepted_proposal);
        observer.sampled(token, accepted_proposal);
        if (llama_vocab_is_eog(vocab, token)) return output;
        append_token(output, piece, vocab, token);
        if (llama_decode(ctx, llama_batch_get_one(&token, 1)) != 0)
            throw std::runtime_error("identity_decode_failed");
    }
    throw std::runtime_error("identity_output_truncated");
}
} // namespace qwen_identity
