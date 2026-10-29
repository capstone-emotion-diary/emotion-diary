#include <jni.h>
#include <sentencepiece_processor.h>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
std::mutex tokenizer_gate;
std::unique_ptr<sentencepiece::SentencePieceProcessor> normalizer, tokenizer;
void fail(JNIEnv * env) {
    env->ThrowNew(env->FindClass("java/lang/IllegalStateException"), "invalid_embedding_tokenizer");
}
std::string path(JNIEnv * env, jstring value) {
    const char * raw = env->GetStringUTFChars(value, nullptr);
    if (!raw) throw std::runtime_error("missing_tokenizer_path");
    std::string result(raw);
    env->ReleaseStringUTFChars(value, raw);
    return result;
}
}

extern "C" JNIEXPORT void JNICALL
Java_expo_modules_localidentity_E5Runtime_nativeLoadTokenizer(JNIEnv * env, jobject, jstring n, jstring t) {
    std::lock_guard<std::mutex> lock(tokenizer_gate);
    try {
        auto next_n = std::make_unique<sentencepiece::SentencePieceProcessor>();
        auto next_t = std::make_unique<sentencepiece::SentencePieceProcessor>();
        if (!next_n->Load(path(env, n)).ok() || !next_t->Load(path(env, t)).ok() || next_t->GetPieceSize() != 250002 || next_t->unk_id() != 3 || next_t->bos_id() != 0 || next_t->eos_id() != 2) throw std::runtime_error("invalid_tokenizer");
        normalizer = std::move(next_n);
        tokenizer = std::move(next_t);
    } catch (...) { fail(env); }
}

extern "C" JNIEXPORT jintArray JNICALL
Java_expo_modules_localidentity_E5Runtime_nativeTokenize(JNIEnv * env, jobject, jobjectArray segments) {
    std::lock_guard<std::mutex> lock(tokenizer_gate);
    try {
        if (!normalizer || !tokenizer) throw std::runtime_error("tokenizer_not_loaded");
        std::string normalized;
        const auto count = env->GetArrayLength(segments);
        if (count > 64000) throw std::runtime_error("tokenizer_input_too_long");
        for (int i = 0; i < count; ++i) {
            auto value = static_cast<jbyteArray>(env->GetObjectArrayElement(segments, i));
            const auto size = env->GetArrayLength(value);
            if (size > 5) throw std::runtime_error("invalid_normalizer_segment");
            std::string raw(size, '\0');
            env->GetByteArrayRegion(value, 0, size, reinterpret_cast<jbyte *>(raw.data()));
            env->DeleteLocalRef(value);
            std::string part;
            if (!normalizer->Normalize(raw, &part).ok()) throw std::runtime_error("normalization_failed");
            normalized += part;
        }
        const std::string separator = "\xe2\x96\x81";
        std::string meta;
        bool space = false;
        for (char c : normalized) {
            if (c == ' ') { if (!space) meta += separator; space = true; }
            else { meta += c; space = false; }
        }
        if (!meta.empty() && meta.compare(0, separator.size(), separator) != 0) meta = separator + meta;
        std::vector<jint> ids{0};
        size_t start = 0;
        while (start < meta.size()) {
            const auto next = meta.find(separator, start + separator.size());
            std::vector<int> piece;
            if (!tokenizer->Encode(meta.substr(start, next == std::string::npos ? next : next - start), &piece).ok()) throw std::runtime_error("tokenization_failed");
            ids.insert(ids.end(), piece.begin(), piece.end());
            if (ids.size() >= 512) throw std::runtime_error("tokenizer_input_too_long");
            if (next == std::string::npos) break;
            start = next;
        }
        ids.push_back(2);
        auto result = env->NewIntArray(ids.size());
        env->SetIntArrayRegion(result, 0, ids.size(), ids.data());
        return result;
    } catch (...) { fail(env); return nullptr; }
}

extern "C" JNIEXPORT void JNICALL
Java_expo_modules_localidentity_E5Runtime_nativeUnloadTokenizer(JNIEnv *, jobject) {
    std::lock_guard<std::mutex> lock(tokenizer_gate);
    tokenizer.reset(); normalizer.reset();
}
