#pragma once

#include <llama.h>

inline void wipe_request_kv(llama_context * ctx) {
    llama_synchronize(ctx);
    llama_memory_clear(llama_get_memory(ctx), true);
}

// seq_rm releases slots without erasing their values. Both platforms clear the
// actual buffers at the end of each request, including aborted decodes.
class ClearRequestKv {
public:
    explicit ClearRequestKv(llama_context * ctx) : ctx_(ctx) {}
    ~ClearRequestKv() { wipe_request_kv(ctx_); }
    ClearRequestKv(const ClearRequestKv &) = delete;
    ClearRequestKv & operator=(const ClearRequestKv &) = delete;
private:
    llama_context * ctx_;
};
