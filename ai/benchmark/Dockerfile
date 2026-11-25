ARG ENGINE_STAGE=engine-prebuilt
FROM scratch AS engine-prebuilt
COPY --chmod=755 vendor/llama-benchmark/bin/ /engine/

FROM debian:trixie-slim AS engine-source
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates cmake g++ make curl && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL --retry 3 https://codeload.github.com/ggml-org/llama.cpp/tar.gz/c49edf0963a76d5e78b2a7278c9bd5b71d26c84f -o /tmp/llama.tgz && \
    echo "6adfe8a9335d289b633ed50a836e5394ea6fbe5808f432e5ad82553cfa81e6a4  /tmp/llama.tgz" | sha256sum -c - && \
    mkdir /src && tar -xf /tmp/llama.tgz --strip-components=1 -C /src && \
    cmake -S /src -B /build -DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=ON -DGGML_OPENMP=OFF -DLLAMA_OPENSSL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF && \
    cmake --build /build --target llama-server --parallel 1 && cp -a /build/bin /engine

FROM ${ENGINE_STAGE} AS selected-engine
FROM python:3.12-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LD_LIBRARY_PATH=/opt/llama/bin
WORKDIR /app
COPY requirements-privacy.txt ./requirements-models.txt
RUN --mount=type=secret,id=build_ca \
    if [ -f /run/secrets/build_ca ]; then export PIP_CERT=/run/secrets/build_ca; fi; \
    python -m pip install --no-cache-dir -r requirements-models.txt
COPY --from=selected-engine /engine/ /opt/llama/bin/
COPY --chmod=755 privmask/ ./privmask/
COPY --chmod=755 privacy_memory/ ./privacy_memory/
COPY --chmod=755 scripts/ ./scripts/
USER 10001:10001
ENTRYPOINT ["python", "-m", "scripts.benchmark_local_models"]
