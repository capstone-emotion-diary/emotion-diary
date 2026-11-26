#!/usr/bin/env bash
# Linux host. Inputs are already-verified project Qwen APK, converted LoRA, and gold-free fixtures.
set -euo pipefail
if [[ "$#" -ne 4 ]]; then
  echo 'usage: build.sh tested-qwen.apk korean-lora-f16.gguf fixtures.json output.apk' >&2
  exit 2
fi
qwen=$(realpath "$1")
adapter=$(realpath "$2")
fixtures=$(realpath "$3")
out=$(realpath -m "$4")
here=$(cd "$(dirname "$0")" && pwd)
module=$(cd "$here/../../../modules/local-identity" && pwd)
temp=$(mktemp -d)
trap 'rm -rf -- "$temp"' EXIT
cd "$temp"
mkdir -p lib/arm64-v8a assets classes dex
unzip -qo "$qwen" 'lib/arm64-v8a/liblocal_identity.so' 'lib/arm64-v8a/libc++_shared.so'
cp "$adapter" assets/ko-lora.gguf
cp "$fixtures" assets/fixtures.json
printf '%s  %s\n' 2c1d63a1496669c9c903752c49381312185c9741defbf531c6d6ab53a8cd3dac assets/ko-lora.gguf | sha256sum -c
cc="${ANDROID_NDK_ROOT:?}/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android28-clang++"
"$cc" -std=c++17 -O1 -fPIC -shared -Wl,-z,max-page-size=16384 -Wl,-soname,libkorean_judge.so \
  -I"${LLAMA_SRC:?}/include" -I"$LLAMA_SRC/ggml/include" -I"$LLAMA_SRC/src" -I"$module/native" \
  "$here/judge.cpp" -Llib/arm64-v8a -llocal_identity -lc++_shared -o lib/arm64-v8a/libkorean_judge.so
bt="${ANDROID_BUILD_TOOLS:?}"
platform="${ANDROID_JAR:?}"
javac --release 8 -encoding UTF-8 -classpath "$platform" -d classes "$here"/*.java
jar cf bench.jar -C classes .
java -Xmx256m -cp "$bt/lib/d8.jar" com.android.tools.r8.D8 --min-api 28 --lib "$platform" --output dex bench.jar
"$bt/aapt2" link -o base.apk --manifest "$here/AndroidManifest.xml" --min-sdk-version 28 \
  --target-sdk-version 35 --version-code 1 --version-name 1 -I "$platform" -A assets
cp dex/classes.dex .
zip -q -0 base.apk classes.dex lib/arm64-v8a/*.so
"$bt/zipalign" -P 16 -f 4 base.apk aligned.apk
"$bt/apksigner" sign --ks "${DEBUG_KEYSTORE:?}" --ks-key-alias androiddebugkey --ks-pass pass:android \
  --key-pass pass:android --out "$out" aligned.apk
"$bt/apksigner" verify "$out"
