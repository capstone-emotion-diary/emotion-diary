#pragma once

#include "public-prefix-contract.hpp"
#include "qwen-memory.hpp"
#include "qwen-prompt.hpp"
#include <iterator>
#include <new>
#include <stdexcept>
#include <string>
#include <vector>

class PublicPrefixCache {
public:
    void reset() { *this = PublicPrefixCache{}; }
    size_t snapshot_size() const { return state_.size(); }

    // Caller owns a clean, single-sequence context under the runtime lock. Only this
    // method captures state, before the caller has evaluated any private tokens.
    int prefill_public(llama_context * ctx, const llama_vocab * vocab, const std::string & system,
                       const std::vector<llama_token> & full_input, void (*check_abort)()) {
        const auto policy = std::find(std::begin(public_identity_systems), std::end(public_identity_systems), system);
        if (policy == std::end(public_identity_systems)) return 0;
        constexpr int batch = qwen_identity::batch_size;
        if (llama_n_batch(ctx) != batch) return 0;
        if (system_ != *policy) {
            reset();
            // Tokenize immutable application data independently of this request.
            try {
                tokens_ = qwen_identity::tokenize(vocab, qwen_identity::public_prompt(*policy));
            } catch (const std::runtime_error &) {
                return 0; // The complete request was independently tokenized by the caller.
            } catch (const std::bad_alloc &) {
                return 0;
            }
            if (tokens_.size() < batch) return 0;
            tokens_.resize(tokens_.size() / batch * batch);
            system_ = *policy;
        }
        const int boundary = static_cast<int>(tokens_.size());
        if (full_input.size() <= tokens_.size() || !std::equal(tokens_.begin(), tokens_.end(), full_input.begin())) {
            return 0;
        }
        const auto memory = llama_get_memory(ctx);
        if (llama_memory_seq_pos_max(memory, 0) >= 0) throw std::logic_error("identity_cache_context_not_empty");
        if (!state_.empty()) {
            check_abort();
            if (llama_state_seq_set_data(ctx, state_.data(), state_.size(), 0) == state_.size() &&
                llama_memory_seq_pos_min(memory, 0) == 0 && llama_memory_seq_pos_max(memory, 0) == boundary - 1) {
                return boundary;
            }
            // A partial restore must never become part of the next prefill.
            wipe_request_kv(ctx);
            reset();
            return 0;
        }
        qwen_identity::prefill(ctx, tokens_, 0, boundary, check_abort);
        llama_synchronize(ctx);
        check_abort();
        if (llama_memory_seq_pos_min(memory, 0) != 0 || llama_memory_seq_pos_max(memory, 0) != boundary - 1)
            throw std::runtime_error("identity_public_prefill_failed");
        // Keep at most one bounded RAM snapshot per loaded model. Under memory
        // pressure the ordinary, already-computed prefill is still usable.
        const size_t bytes = llama_state_seq_get_size(ctx, 0);
        constexpr size_t max_snapshot_bytes = 160u * 1024 * 1024;
        if (bytes > 0 && bytes <= max_snapshot_bytes) {
            try {
                state_.resize(bytes);
                if (llama_state_seq_get_data(ctx, state_.data(), bytes, 0) != bytes) reset();
            } catch (const std::bad_alloc &) {
                reset();
            }
        }
        return boundary;
    }

private:
    const char * system_ = nullptr; // A pointer into the compiled allowlist only.
    std::vector<llama_token> tokens_;
    std::vector<uint8_t> state_;
};
