// Link against llama.cpp c49edf0963a76d5e78b2a7278c9bd5b71d26c84f.
// Usage: identity-prefix-grammar <backend-dir> <model.gguf> <requests.json> <report.jsonl> <repetitions>
#include "llama.h"
#include "llama-ext.h"
#include "ggml-backend.h"
#include "nlohmann/json.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <fstream>
#include <iostream>
#include <map>
#include <memory>
#include <numeric>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

using json = nlohmann::json;
using Clock = std::chrono::steady_clock;
using Tokens = std::vector<llama_token>;
using Sampler = std::unique_ptr<llama_sampler, decltype(&llama_sampler_free)>;
constexpr int batch_size = 256;

static double elapsed(Clock::time_point start) {
    return std::chrono::duration<double, std::milli>(Clock::now() - start).count();
}
static void require(bool ok, const char * detail) {
    if (!ok) throw std::runtime_error(detail);
}
static Tokens tokenize(const llama_vocab * vocab, const std::string & text) {
    const int size = -llama_tokenize(vocab, text.data(), text.size(), nullptr, 0, true, true);
    require(size > 0, "token count failed");
    Tokens result(size);
    require(llama_tokenize(vocab, text.data(), text.size(), result.data(), size, true, true) == size,
            "tokenization failed");
    return result;
}
static std::string public_text(const json & request) {
    return "<|im_start|>system\n" + request.at("system").get<std::string>() +
           "<|im_end|>\n<|im_start|>user\n";
}
static std::string input_text(const json & request) {
    return public_text(request) + request.at("prompt").get<std::string>() +
           "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n";
}
static void prefill(llama_context * ctx, Tokens & tokens, size_t start, size_t end) {
    for (size_t i = start; i < end; i += batch_size) {
        auto batch = llama_batch_get_one(tokens.data() + i, std::min<size_t>(batch_size, end - i));
        require(llama_decode(ctx, batch) == 0, "prefill failed");
    }
    llama_synchronize(ctx);
}
struct PublicSnapshot {
    Tokens tokens;
    std::vector<uint8_t> state;
    double build_ms = 0;
};
static PublicSnapshot snapshot(llama_context * ctx, const llama_vocab * vocab, const json & request) {
    const auto start = Clock::now();
    PublicSnapshot cache;
    cache.tokens = tokenize(vocab, public_text(request));
    // Preserve the exact unoptimized decoder's prefill kernel shapes and positions.
    cache.tokens.resize(cache.tokens.size() / batch_size * batch_size);
    require(!cache.tokens.empty(), "no complete public batch");
    llama_memory_clear(llama_get_memory(ctx), true);
    prefill(ctx, cache.tokens, 0, cache.tokens.size());
    cache.state.resize(llama_state_seq_get_size(ctx, 0));
    require(!cache.state.empty() && llama_state_seq_get_data(ctx, cache.state.data(), cache.state.size(), 0)
            == cache.state.size(), "snapshot failed");
    cache.build_ms = elapsed(start);
    return cache;
}
static std::string detokenize(const llama_vocab * vocab, const Tokens & tokens) {
    std::string output;
    std::vector<char> buf(256);
    for (const auto token : tokens) {
        if (llama_vocab_is_eog(vocab, token)) break;
        int n = llama_token_to_piece(vocab, token, buf.data(), buf.size(), 0, false);
        if (n < 0) {
            buf.resize(-n);
            n = llama_token_to_piece(vocab, token, buf.data(), buf.size(), 0, false);
        }
        require(n >= 0, "cannot decode output token");
        output.append(buf.data(), n);
    }
    return output;
}
static bool correct_target(const json & request, const std::string & text) {
    auto parsed = json::parse(text, nullptr, false);
    if (!parsed.is_object() || !parsed.contains("decisions")) return false;
    auto & rows = parsed.at("decisions");
    if (!rows.is_array() || rows.size() != request.at("mentionIds").size()) return false;
    for (size_t i = 0; i < rows.size(); ++i) {
        if (!rows[i].is_object() || rows[i].value("mention_id","") != request.at("mentionIds")[i] ||
            rows[i].value("action","") != request.at("expectedActions")[i] ||
            rows[i].value("target","") != request.at("expectedTargets")[i]) return false;
    }
    return true;
}

static json run(llama_context * ctx, const llama_vocab * vocab, const json & request,
                const PublicSnapshot & cache, bool cache_on, bool greedy_first) {
    const auto start = Clock::now();
    Tokens input = tokenize(vocab, input_text(request));
    const int max_output = request.value("max_tokens", 768);
    require(max_output > 0 && max_output <= 768, "unsupported output budget");
    require(input.size() + max_output + 1 <= llama_n_ctx(ctx), "context limit");
    require(input.size() > cache.tokens.size() &&
            std::equal(cache.tokens.begin(), cache.tokens.end(), input.begin()), "prefix mismatch");
    llama_memory_clear(llama_get_memory(ctx), true);
    llama_synchronize(ctx);
    require(llama_memory_seq_pos_max(llama_get_memory(ctx), 0) < 0, "private suffix was retained");
    auto restore_start = Clock::now();
    if (cache_on) {
        require(llama_state_seq_set_data(ctx, cache.state.data(), cache.state.size(), 0) == cache.state.size(),
                "restore failed");
        llama_synchronize(ctx);
        require(llama_memory_seq_pos_max(llama_get_memory(ctx), 0) == int(cache.tokens.size()) - 1,
                "incorrect restored prefix length");
    }
    const double restore_ms = elapsed(restore_start);
    auto grammar_start = Clock::now();
    Sampler grammar(llama_sampler_init_grammar(vocab, request.at("grammar").get_ref<const std::string &>().c_str(),
                                              "root"), llama_sampler_free);
    Sampler greedy(llama_sampler_init_greedy(), llama_sampler_free);
    require(grammar && greedy, "sampler initialization failed");
    const double grammar_init_ms = elapsed(grammar_start);
    auto prefill_start = Clock::now();
    prefill(ctx, input, cache_on ? cache.tokens.size() : 0, input.size());
    const double prefill_ms = elapsed(prefill_start);
    std::vector<llama_token_data> candidates(llama_vocab_n_tokens(vocab));
    Tokens output;
    double sample_ms = 0, first_token_ms = 0;
    int valid_proposals = 0;
    const auto decode_start = Clock::now();
    for (int i = 0; i < max_output; ++i) {
        llama_synchronize(ctx); // charge GPU work to prefill/decode, not CPU sampling.
        const auto sampling_start = Clock::now();
        const float * logits = llama_get_logits_ith(ctx, -1);
        require(logits != nullptr, "missing logits");
        for (size_t j = 0; j < candidates.size(); ++j) {
            candidates[j] = {static_cast<llama_token>(j), logits[j], 0};
        }
        llama_token_data_array all{candidates.data(), candidates.size(), -1, false};
        bool accepted = false;
        if (greedy_first) {
            llama_sampler_apply(greedy.get(), &all);
            llama_token_data single{all.data[all.selected].id, 1.0f, 0.0f};
            llama_token_data_array proposal{&single, 1, -1, false};
            llama_sampler_apply(grammar.get(), &proposal);
            accepted = std::isfinite(single.logit);
            valid_proposals += accepted;
        }
        if (!accepted) {
            llama_sampler_apply(grammar.get(), &all);
            llama_sampler_apply(greedy.get(), &all);
        }
        llama_token token = all.data[all.selected].id;
        llama_sampler_accept(grammar.get(), token);
        llama_sampler_accept(greedy.get(), token);
        sample_ms += elapsed(sampling_start);
        output.push_back(token);
        if (i == 0) first_token_ms = elapsed(start);
        if (llama_vocab_is_eog(vocab, token)) break;
        require(llama_decode(ctx, llama_batch_get_one(&token, 1)) == 0, "decode failed");
    }
    require(llama_vocab_is_eog(vocab, output.back()), "output truncated");
    const double decode_ms = elapsed(decode_start);
    const auto text = detokenize(vocab, output);
    const double total_ms = elapsed(start);
    json result = {{"case", request.at("case")},{"format",request.at("format")},{"cache",cache_on},
            {"greedy_first",greedy_first},{"input_tokens",input.size()},{"cached_tokens",cache_on?cache.tokens.size():0},
            {"output_tokens_with_eog",output},{"response",text},
            {"restore_ms",restore_ms},{"grammar_init_ms",grammar_init_ms},{"prefill_ms",prefill_ms},
            {"first_token_ms",first_token_ms},{"decode_ms",decode_ms},{"sample_ms",sample_ms},
            {"total_ms",total_ms},{"valid_greedy_proposals",valid_proposals}};
    if (request.contains("expectedTargets")) result["correct"] = correct_target(request, text);
    return result;
}

// The independent confirmation set includes wrong answers and valid abstentions.
// Parity compares the two samplers' actual outputs, without presuming gold correctness.
static void parity_run(llama_context * ctx, const llama_vocab * vocab,
                       const std::vector<json> & requests, std::ostream & out) {
    const PublicSnapshot empty;
    require(!requests.empty(), "confirmation fixture has no real judge calls");
    size_t i = 0;
    for (const auto & request : requests) {
        json pair[2];
        for (int order = 0; order < 2; ++order) {
            const int fast = (i + order) % 2;
            try {
                pair[fast] = run(ctx, vocab, request, empty, false, fast != 0);
                pair[fast]["parsed"] = json::parse(pair[fast].at("response").get<std::string>());
            } catch (const std::exception & error) {
                pair[fast] = {{"error", error.what()}};
            }
        }
        const bool both_emitted = pair[0].contains("parsed") && pair[1].contains("parsed");
        const json row = {
            {"event","confirmation_pair"},{"case",request.at("case")},{"format",request.at("format")},
            {"fast_first",i % 2 == 1},{"both_emitted",both_emitted},
            {"same_tokens",both_emitted && pair[0]["output_tokens_with_eog"] == pair[1]["output_tokens_with_eog"]},
            {"same_json",both_emitted && pair[0]["parsed"] == pair[1]["parsed"]},
            {"standard",pair[0]},{"fast",pair[1]},
        };
        out << row.dump() << std::endl;
        ++i;
    }
}

int main(int argc, char ** argv) try {
    require(argc==6,"expected backend-dir, GGUF, requests, JSONL output, repetitions");
    const bool confirmation = std::string(argv[5]) == "confirmation-pairs";
    const int reps = confirmation ? 1 : std::stoi(argv[5]);
    require(reps>=1 && reps<=100,"invalid repetitions");
    std::ifstream input(argv[3]);
    json all = json::parse(input);
    std::vector<json> requests;
    for (auto & row : all) if(confirmation || row.at("format")=="legacy" || row.at("format")=="input") requests.push_back(row);
    if (!confirmation) require(requests.size()==4,"expected 2 cases x legacy/input");
    std::ofstream out(argv[4]); require(out.good(),"cannot create raw output");
    ggml_backend_load_all_from_path(argv[1]);
    llama_backend_init();
    auto reg=ggml_backend_reg_by_name("CUDA");
    require(reg && ggml_backend_reg_dev_count(reg)>=1,"CUDA device unavailable");
    auto gpu=ggml_backend_reg_dev_get(reg,0);
    ggml_backend_dev_t devices[]={gpu,nullptr};
    auto mp=llama_model_default_params();
    mp.devices=devices; mp.n_gpu_layers=-1; mp.split_mode=LLAMA_SPLIT_MODE_NONE;
    std::unique_ptr<llama_model, decltype(&llama_model_free)> model(llama_model_load_from_file(argv[2],mp),llama_model_free);
    require(bool(model),"model load failed");
    char architecture[64] = {};
    llama_model_meta_val_str(model.get(), "general.architecture", architecture, sizeof(architecture));
    require(std::string(architecture) == "qwen3", "fixture ChatML is for Qwen3 only");
    auto cp=llama_context_default_params();
    cp.n_ctx=4096; cp.n_batch=batch_size; cp.n_ubatch=batch_size; cp.n_threads=2; cp.n_threads_batch=2;
    std::unique_ptr<llama_context,decltype(&llama_free)> context(llama_init_from_model(model.get(),cp),llama_free);
    require(bool(context),"context load failed");
    auto * ctx=context.get();
    const auto * vocab=llama_model_get_vocab(model.get());
    auto info=llama_get_memory_breakdown(ctx);
    auto bytes=info.at(ggml_backend_dev_buffer_type(gpu)).model;
    require(bytes>0,"no GPU weights");
    out << json{{"event","environment"},{"device",ggml_backend_dev_description(gpu)},{"gpu_model_bytes",bytes},
                {"n_ctx",4096},{"n_batch",batch_size},{"n_ubatch",batch_size},{"threads",2},
                {"repetitions",reps},{"seed",27481},{"revision","c49edf0963a76d5e78b2a7278c9bd5b71d26c84f"}}.dump() << std::endl;
    if (confirmation) {
        parity_run(ctx, vocab, requests, out);
        return 0;
    }
    std::map<std::string,PublicSnapshot> caches;
    for (const auto & req:requests) {
        std::string format=req.at("format");
        if(caches.count(format)) continue;
        auto cache=snapshot(ctx,vocab,req);
        out << json{{"event","public_snapshot"},{"format",format},{"tokens",cache.tokens.size()},
                    {"bytes",cache.state.size()},{"build_ms",cache.build_ms}}.dump()<<std::endl;
        caches.emplace(format,std::move(cache));
    }
    std::mt19937 rng(27481);
    std::vector<int> ids(requests.size()); std::iota(ids.begin(),ids.end(),0);
    std::vector<int> factors{0,1,2,3};
    for(int rep=0;rep<=reps;++rep) {
        std::shuffle(ids.begin(),ids.end(),rng);
        for(auto id:ids) {
            std::shuffle(factors.begin(),factors.end(),rng);
            for(auto variant:factors) {
                const auto & req=requests[id];
                auto result=run(ctx,vocab,req,caches.at(req.at("format")),variant&1,variant&2);
                result["rep"]=rep; result["event"]=rep?"measured":"warmup";
                out<<result.dump()<<std::endl;
            }
        }
    }
    return 0;
} catch(const std::exception & e) {
    std::cerr<<"identity benchmark: "<<e.what()<<std::endl;
    return 1;
}
