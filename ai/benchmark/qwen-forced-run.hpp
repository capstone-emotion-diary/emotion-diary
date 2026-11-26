#pragma once

#include "qwen-identity.hpp"
#include <array>

namespace qwen_identity {

// This experimental path is enabled by the PC harness only. All model-dependent
// state here is immutable. Grammar cursors, draft bytes and KV stay request-local.
class ForcedRunVocabulary {
public:
    explicit ForcedRunVocabulary(const llama_vocab * vocab) : vocab_(vocab) {
        std::array<llama_token, 256> bytes;
        bytes.fill(LLAMA_TOKEN_NULL);
        llama_token eog = LLAMA_TOKEN_NULL;
        for (llama_token id = 0; id < llama_vocab_n_tokens(vocab); ++id) {
            if (llama_vocab_is_eog(vocab, id)) {
                eog = id;
                continue;
            }
            if (llama_vocab_is_control(vocab, id)) continue;
            char value;
            if (llama_token_to_piece(vocab, id, &value, 1, 0, false) == 1)
                bytes[static_cast<unsigned char>(value)] = id;
        }
        // GBNF rejects pieces beginning in NUL. Each other byte and EOG must
        // have a representative. Refuse to advertise the arm for another vocab.
        if (eog == LLAMA_TOKEN_NULL ||
                std::find(bytes.begin() + 1, bytes.end(), LLAMA_TOKEN_NULL) != bytes.end())
            throw std::runtime_error("identity_forced_run_unsupported_vocab");
        candidates_[0] = {eog, 0.0f, 0.0f};
        for (size_t i = 1; i < bytes.size(); ++i)
            candidates_[i] = {bytes[i], 0.0f, 0.0f};
    }

    std::vector<llama_token> draft(const GrammarSampler & sampler, int limit,
                                   void (*check_abort)()) const {
        constexpr int max_block = 8;
        constexpr int max_bytes = 48;
        if (limit <= 0) return {};
        auto cursor = sampler.clone_grammar();
        std::string bytes;
        for (int step = 0; step < max_bytes; ++step) {
            check_abort();
            auto options = candidates_;
            llama_token_data_array view{options.data(), options.size(), -1, false};
            llama_sampler_apply(cursor.get(), &view);
            const auto allowed = [](const llama_token_data & data) { return std::isfinite(data.logit); };
            auto one = std::find_if(options.begin(), options.end(), allowed);
            if (one == options.end() || one == options.begin() ||
                    std::find_if(one + 1, options.end(), allowed) != options.end()) break;
            const size_t byte = static_cast<size_t>(one - options.begin());
            // Only tokenize complete ASCII fragments. The regular sampler handles
            // evidence and ambiguous/partial UTF-8 until the next eligible run.
            if (byte >= 128) break;
            bytes.push_back(static_cast<char>(byte));
            llama_sampler_accept(cursor.get(), one->id);
        }
        if (bytes.empty()) return {};
        // A forced byte sequence can admit multiple tokenizations; these tokens
        // are proposals. A token that straddles the run boundary can also win.
        std::vector<llama_token> ids(bytes.size());
        int count = llama_tokenize(vocab_, bytes.data(), static_cast<int>(bytes.size()),
                                   ids.data(), static_cast<int>(ids.size()), false, false);
        if (count <= 0) throw std::runtime_error("identity_forced_run_tokenization_failed");
        ids.resize(std::min({count, limit, max_block}));
        return ids;
    }

private:
    const llama_vocab * vocab_;
    std::array<llama_token_data, 256> candidates_;
};

struct ForcedRunStats {
    int decode_calls = 0;
    int forced_batches = 0;
    int drafted_tokens = 0;
    int verified_draft_tokens = 0;
    int rejected_batches = 0;
};

// The caller owns a ClearRequestKv guard for success, cancellation and errors.
// Only the single-sequence, causal Qwen3 decoder with removable KV is supported.
template<class Observer>
std::string decode_forced_runs(llama_context * ctx, const llama_vocab * vocab, GrammarSampler & sampler,
                               const ForcedRunVocabulary & planner, bool fast, int max_output,
                               void (*check_abort)(), Observer & observer, ForcedRunStats & stats) {
    auto memory = llama_get_memory(ctx);
    std::string output;
    std::vector<char> piece(256);
    int sampled = 0;
    auto select = [&](int row) {
        check_abort();
        if (sampled >= max_output) throw std::runtime_error("identity_output_truncated");
        observer.before_sample();
        bool greedy_proposal;
        auto token = sampler.next(ctx, fast, greedy_proposal, row);
        observer.sampled(token, greedy_proposal);
        ++sampled;
        if (!llama_vocab_is_eog(vocab, token)) append_token(output, piece, vocab, token);
        return token;
    };

    llama_token next = select(-1);
    while (!llama_vocab_is_eog(vocab, next)) {
        auto draft = planner.draft(sampler, max_output - sampled, check_abort);
        const llama_pos first = llama_memory_seq_pos_max(memory, 0) + 1;
        // The first token has already won greedy selection. Each row of this
        // causal batch provides the logits to verify the following proposal.
        std::vector<llama_token> tokens{next};
        tokens.insert(tokens.end(), draft.begin(), draft.end());
        std::vector<int8_t> logits(tokens.size(), 1);
        auto batch = llama_batch_get_one(tokens.data(), static_cast<int32_t>(tokens.size()));
        batch.logits = logits.data();
        check_abort();
        if (llama_decode(ctx, batch) != 0) throw std::runtime_error("identity_decode_failed");
        ++stats.decode_calls;
        stats.forced_batches += !draft.empty();
        stats.drafted_tokens += static_cast<int>(draft.size());

        size_t j = 0;
        for (; j < draft.size(); ++j) {
            next = select(static_cast<int>(j));
            if (next != draft[j]) {
                // Reject this token and every later position in the draft.
                // The real grammar accepted only the sampled prefix and winner.
                if (!llama_memory_seq_rm(memory, 0, first + static_cast<llama_pos>(j) + 1, -1))
                    throw std::runtime_error("identity_forced_run_rollback_failed");
                ++stats.rejected_batches;
                break;
            }
            ++stats.verified_draft_tokens;
        }
        if (j == draft.size()) next = select(-1);
    }
    return output;
}

} // namespace qwen_identity
