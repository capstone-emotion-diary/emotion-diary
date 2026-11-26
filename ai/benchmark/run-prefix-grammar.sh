#!/bin/sh
# Run with one NVIDIA GPU, 2 CPU threads, g++, CMake 3.19+, and the official
# b11879 CUDA 12.8 release. Mount the repository root when running in Docker.
set -eu
if [ "$#" -lt 5 ] || [ "$#" -gt 6 ]; then
    echo "Usage: $0 PINNED_LLAMA_SOURCE RELEASE_ROOT QWEN_Q4_GGUF REQUEST_FIXTURE OUTPUT_DIR [timings|confirmation-pairs|confirmation-forced-pairs|s26-pairs|s26-cache-pairs|s26-forced-pairs|build-worker]" >&2
    exit 2
fi
src=$1
release=$2
model=$3
fixture=$4
out=$5
lib="$release/llama-b11879"
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
native="$here/../../app/modules/local-identity/native"
mkdir -p "$out"
mode=${6:-timings}
case "$mode" in
    timings)
        model_sha=54c0f1203a724e9f33e76916beab3bdfaffef56cf7b42a93b1bc21319fc0bf97
        fixture_sha=e736526d9f19c29875cf68baab60412af231aa8d12aaa0306e8d42ff6c37dafd
        ;;
    confirmation-pairs|confirmation-forced-pairs|build-worker)
        model_sha=7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5
        fixture_sha=ddaa39142e7929b786f93f991726a2c909c7393d65e773c04f70aebad793e013
        ;;
    s26-pairs|s26-cache-pairs|s26-forced-pairs)
        model_sha=7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5
        # The two "input" records in native-timing-requests.json are the S26 fixtures.
        fixture_sha=e736526d9f19c29875cf68baab60412af231aa8d12aaa0306e8d42ff6c37dafd
        ;;
    *) echo "Unsupported experiment: $mode" >&2; exit 2 ;;
esac
echo "$model_sha  $model" | sha256sum -c -
if [ "$mode" != build-worker ]; then
    echo "$fixture_sha  $fixture" | sha256sum -c -
fi
export LD_LIBRARY_PATH="$lib:$release/cudart-llama-b11879-bin-ubuntu-cuda-12.8-x64:$release/openmp/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
export OMP_NUM_THREADS=2
(cd "$out" && cmake -P "$native/public-prefix-contract.cmake")
g++ -std=c++17 -O2 -I"$src/include" -I"$src/src" -I"$src/ggml/include" -I"$src/vendor" -I"$native" -I"$out" \
    "$here/identity_prefix_grammar.cpp" -L"$lib" -Wl,--allow-shlib-undefined \
    -l:libllama.so.0.7.0 -l:libggml-base.so.0.27.0 -l:libggml.so.0.27.0 -o "$out/native-identity"
if [ "$mode" = build-worker ]; then exit 0; fi
if [ "$mode" != timings ]; then
    "$out/native-identity" "$lib" "$model" "$fixture" "$out/native.jsonl" "$mode" 2>"$out/engine.log"
    exit 0
fi
"$out/native-identity" "$lib" "$model" "$fixture" "$out/raw.jsonl" 5 2>"$out/engine.log"
python3 "$here/summarize_prefix_grammar.py" "$out/raw.jsonl" >"$out/summary.json"
