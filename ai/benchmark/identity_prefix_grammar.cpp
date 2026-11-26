// Link against llama.cpp c49edf0963a76d5e78b2a7278c9bd5b71d26c84f.
// Usage: identity-prefix-grammar <backend-dir> <model.gguf> <requests.json> <report.jsonl> <mode-or-repetitions>
#include "llama.h"
#include "llama-ext.h"
#include "ggml-backend.h"
#include "nlohmann/json.hpp"
#include "qwen-identity.hpp"
#include "qwen-forced-run.hpp"
#include "public-prefix-cache.hpp"
#include <algorithm>
#include <chrono>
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
namespace identity = qwen_identity;

static double elapsed(Clock::time_point start) {
    return std::chrono::duration<double, std::milli>(Clock::now() - start).count();
}
static void require(bool ok, const char * detail) {
    if (!ok) throw std::runtime_error(detail);
}
static void no_abort() {}

struct SamplingTimings {
    llama_context * ctx;
    Clock::time_point request_start;
    Tokens output;
    Clock::time_point sampling_start;
    double sample_ms = 0;
    double first_token_ms = 0;
    int valid_proposals = 0;

    void before_sample() {
        // Attribute outstanding GPU work to decode rather than CPU token selection.
        llama_synchronize(ctx);
        sampling_start = Clock::now();
    }
    void sampled(llama_token token, bool proposal_accepted) {
        sample_ms += elapsed(sampling_start);
        if (output.empty()) first_token_ms = elapsed(request_start);
        output.push_back(token);
        valid_proposals += proposal_accepted;
    }
};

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
                PublicPrefixCache & cache, bool cache_on, bool greedy_first,
                const identity::ForcedRunVocabulary * forced = nullptr) try {
    const auto start = Clock::now();
    const auto & system = request.at("system").get_ref<const std::string &>();
    const auto & rules = request.at("grammar").get_ref<const std::string &>();
    // llama.cpp treats an empty C string as an unconstrained sampler.
    require(!rules.empty() && rules.find('\0') == std::string::npos, "identity_grammar_failed");
    auto input = identity::tokenize(vocab, identity::input_prompt(system, request.at("prompt").get_ref<const std::string &>()));
    const int max_output = request.value("max_tokens", identity::max_output_tokens);
    identity::validate_budget(ctx, input.size(), max_output);
    require(llama_memory_seq_pos_max(llama_get_memory(ctx), 0) < 0, "private suffix was retained");
    SamplingTimings timing{ctx, start};
    identity::ForcedRunStats stats;
    std::string text;
    const size_t snapshot_before = cache.snapshot_size();
    int public_tokens = 0;
    double restore_ms, grammar_init_ms, prefill_ms, decode_ms;
    {
        ClearRequestKv clear_on_exit(ctx);
        const auto grammar_start = Clock::now();
        identity::GrammarSampler grammar(vocab, rules);
        grammar_init_ms = elapsed(grammar_start);
        const auto restore_start = Clock::now();
        if (cache_on) {
            public_tokens = cache.prefill_public(ctx, vocab, system, input, no_abort);
            llama_synchronize(ctx);
        }
        restore_ms = elapsed(restore_start);
        const auto prefill_start = Clock::now();
        identity::prefill(ctx, input, public_tokens, static_cast<int>(input.size()), no_abort);
        llama_synchronize(ctx);
        prefill_ms = elapsed(prefill_start);
        const auto decode_start = Clock::now();
        if (forced) {
            text = identity::decode_forced_runs(ctx, vocab, grammar, *forced, greedy_first,
                                               max_output, no_abort, timing, stats);
        } else {
            text = identity::decode(ctx, vocab, grammar, greedy_first, max_output, no_abort, timing);
            stats.decode_calls = static_cast<int>(timing.output.size()) - 1; // Excludes EOG.
        }
        decode_ms = elapsed(decode_start);
    }
    const double total_ms = elapsed(start);
    json result = {{"case", request.at("case")},{"format",request.at("format")},{"cache",cache_on},
            {"greedy_first",greedy_first},{"forced",forced != nullptr},{"input_tokens",input.size()},
            {"forced_batches",stats.forced_batches},{"drafted_tokens",stats.drafted_tokens},
            {"verified_draft_tokens",stats.verified_draft_tokens},{"rejected_batches",stats.rejected_batches},
            {"decode_calls",stats.decode_calls},
            {"public_tokens",public_tokens},{"cached_tokens",snapshot_before ? public_tokens : 0},
            {"snapshot_bytes_before",snapshot_before},{"snapshot_bytes_after",cache.snapshot_size()},
            {"output_tokens_with_eog",timing.output},{"response",text},
            {"restore_ms",restore_ms},{"grammar_init_ms",grammar_init_ms},{"prefill_ms",prefill_ms},
            {"first_token_ms",timing.first_token_ms},{"decode_ms",decode_ms},{"sample_ms",timing.sample_ms},
            {"total_ms",total_ms},{"valid_greedy_proposals",timing.valid_proposals}};
    if (request.contains("expectedTargets")) result["correct"] = correct_target(request, text);
    return result;
} catch (...) {
    cache.reset();
    wipe_request_kv(ctx);
    throw;
}

// The independent confirmation set includes wrong answers and valid abstentions.
// Parity compares the two samplers' actual outputs, without presuming gold correctness.
static void parity_run(llama_context * ctx, const llama_vocab * vocab,
                       const std::vector<json> & requests, std::ostream & out,
                       PublicPrefixCache & cache, bool compare_cache, int pass = -1,
                       const identity::ForcedRunVocabulary * forced = nullptr) {
    require(!requests.empty(), "confirmation fixture has no real judge calls");
    for (size_t i=0; i<requests.size(); ++i) {
        const bool reverse_order = pass >= 0 && pass % 2 == 1;
        const auto & request = requests[reverse_order ? requests.size() - 1 - i : i];
        json pair[2];
        for (int order = 0; order < 2; ++order) {
            const int arm = (i + order) % 2;
            const bool cache_enabled = forced || (compare_cache && arm == 1);
            const bool fast_sampler = forced || compare_cache || arm == 1;
            try {
                pair[arm] = run(ctx, vocab, request, cache, cache_enabled, fast_sampler, arm ? forced : nullptr);
                pair[arm]["parsed"] = json::parse(pair[arm].at("response").get<std::string>());
            } catch (const std::exception & error) {
                pair[arm] = {{"error", error.what()}};
            }
        }
        const bool both_emitted = pair[0].contains("parsed") && pair[1].contains("parsed");
        json row = {
            {"event",forced ? "forced_pair" : compare_cache ? "cache_pair" : "confirmation_pair"},{"case",request.at("case")},{"format",request.at("format")},
            {forced ? "forced_first" : compare_cache ? "cache_first" : "fast_first",i % 2 == 1},{"both_emitted",both_emitted},
            {"same_tokens",both_emitted && pair[0]["output_tokens_with_eog"] == pair[1]["output_tokens_with_eog"]},
            {"same_json",both_emitted && pair[0]["parsed"] == pair[1]["parsed"]},
            {forced ? "serial" : compare_cache ? "uncached" : "standard",pair[0]},
            {forced ? "forced" : compare_cache ? "cached" : "fast",pair[1]},
        };
        if (pass >= 0) {
            row["pass"] = pass;
            row["warmup"] = pass == 0;
        }
        out << row.dump() << std::endl;
        if (forced && pass < 0)
            require(row.at("same_tokens").get<bool>() && row.at("same_json").get<bool>(), "forced run diverged");
        if (pass >= 0) {
            require(row.at("same_tokens").get<bool>() && row.at("same_json").get<bool>() &&
                    pair[0].value("correct", false), "S26 fixture did not match its expected decision");
            if (compare_cache) {
                const bool cold = pass == 0 && i == 0;
                require(pair[1].at("public_tokens").get<int>() > 0 && cache.snapshot_size() > 0 &&
                        (pair[1].at("cached_tokens").get<int>() == 0) == cold, "expected public cache build or restore");
            }
        }
    }
}

int main(int argc, char ** argv) try {
    require(argc==6,"expected backend-dir, GGUF, requests, JSONL output, repetitions");
    const std::string mode = argv[5];
    const bool cpu_test = mode == "--stdio-cpu";
    const bool server = mode == "--stdio" || cpu_test;
    const bool forced_pairs = mode == "s26-forced-pairs" || mode == "confirmation-forced-pairs";
    const bool confirmation = mode == "confirmation-pairs" || mode == "confirmation-forced-pairs";
    const bool compare_cache = mode == "s26-cache-pairs";
    const bool s26 = mode == "s26-pairs" || mode == "s26-forced-pairs" || compare_cache;
    const int reps = (server || confirmation) ? 1 : (s26 ? 3 : std::stoi(mode));
    require(reps>=1 && reps<=100,"invalid repetitions");
    std::vector<json> requests;
    std::ofstream report;
    if (!server) {
        std::ifstream input(argv[3]);
        json all = json::parse(input);
        for (auto & row : all) {
            const auto & format = row.at("format");
            if (confirmation || format == "input" || (!s26 && format == "legacy")) requests.push_back(row);
        }
        if (s26) require(requests.size()==2 && requests[0].at("case")=="one" && requests[1].at("case")=="three", "expected S26 cases one and three");
        if (!confirmation && !s26) require(requests.size()==4,"expected 2 cases x legacy/input");
        report.open(argv[4]); require(report.good(),"cannot create raw output");
    }
    std::ostream & out = server ? std::cout : report;
    ggml_backend_load_all_from_path(argv[1]);
    llama_backend_init();
    auto reg=ggml_backend_reg_by_name(cpu_test ? "CPU" : "CUDA");
    require(reg && ggml_backend_reg_dev_count(reg)>=1,"requested backend unavailable");
    auto device=ggml_backend_reg_dev_get(reg,0);
    ggml_backend_dev_t devices[]={device,nullptr};
    auto mp=llama_model_default_params();
    mp.devices=devices; mp.n_gpu_layers=cpu_test ? 0 : -1; mp.split_mode=LLAMA_SPLIT_MODE_NONE;
    std::unique_ptr<llama_model, decltype(&llama_model_free)> model(llama_model_load_from_file(argv[2],mp),llama_model_free);
    require(bool(model),"model load failed");
    char architecture[64] = {};
    llama_model_meta_val_str(model.get(), "general.architecture", architecture, sizeof(architecture));
    require(std::string(architecture) == "qwen3", "fixture ChatML is for Qwen3 only");
    auto cp=llama_context_default_params();
    cp.n_ctx=identity::context_tokens; cp.n_batch=identity::batch_size; cp.n_ubatch=identity::batch_size;
    cp.n_threads=identity::cpu_threads; cp.n_threads_batch=identity::cpu_threads;
    std::unique_ptr<llama_context,decltype(&llama_free)> context(llama_init_from_model(model.get(),cp),llama_free);
    require(bool(context),"context load failed");
    auto * ctx=context.get();
    const auto * vocab=llama_model_get_vocab(model.get());
    auto info=llama_get_memory_breakdown(ctx);
    auto bytes=cpu_test ? 0 : info.at(ggml_backend_dev_buffer_type(device)).model;
    require(cpu_test || bytes>0,"no GPU weights");
    std::unique_ptr<identity::ForcedRunVocabulary> planner;
    if (server || forced_pairs) planner = std::make_unique<identity::ForcedRunVocabulary>(vocab);
    out << json{{"event","environment"},{"device",ggml_backend_dev_description(device)},{"gpu_model_bytes",bytes},
                {"n_ctx",cp.n_ctx},{"n_batch",cp.n_batch},{"n_ubatch",cp.n_ubatch},{"threads",cp.n_threads},
                {"repetitions",reps},{"seed",27481},{"revision","c49edf0963a76d5e78b2a7278c9bd5b71d26c84f"}}.dump() << std::endl;
    if (server) {
        PublicPrefixCache cache;
        std::string line;
        while (std::getline(std::cin, line)) {
            try {
                auto request = json::parse(line);
                auto result = run(ctx, vocab, request, cache, request.value("cache", true),
                                  request.value("greedy_first", true), request.value("forced", false) ? planner.get() : nullptr);
                out << result.dump() << std::endl;
            } catch (const std::exception & error) {
                // A failed request cannot poison the next request or its public snapshot.
                cache.reset();
                wipe_request_kv(ctx);
                out << json{{"error",error.what()}}.dump() << std::endl;
            }
        }
        return 0;
    }
    if (s26) {
        PublicPrefixCache cache;
        for (int pass = 0; pass <= reps; ++pass) parity_run(ctx, vocab, requests, out, cache, compare_cache, pass, planner.get());
        return 0;
    }
    if (confirmation) {
        PublicPrefixCache cache;
        parity_run(ctx, vocab, requests, out, cache, false, -1, planner.get());
        return 0;
    }
    // The historical 2x2 timing design prewarms one public snapshot per format.
    std::map<std::string,PublicPrefixCache> caches;
    for (const auto & req : requests) {
        const auto & format = req.at("format").get_ref<const std::string &>();
        auto [it, inserted] = caches.try_emplace(format);
        if (!inserted) continue;
        const auto & system = req.at("system").get_ref<const std::string &>();
        auto input = identity::tokenize(vocab, identity::input_prompt(system, req.at("prompt").get_ref<const std::string &>()));
        const auto start = Clock::now();
        ClearRequestKv clear_on_exit(ctx);
        const int tokens = it->second.prefill_public(ctx, vocab, system, input, no_abort);
        require(tokens > 0 && it->second.snapshot_size() > 0, "public contract snapshot was not built");
        out << json{{"event","public_snapshot"},{"format",format},{"tokens",tokens},
                    {"bytes",it->second.snapshot_size()},{"build_ms",elapsed(start)}}.dump() << std::endl;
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
