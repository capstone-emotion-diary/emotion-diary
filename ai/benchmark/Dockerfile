FROM python:3.12-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LD_LIBRARY_PATH=/opt/llama/bin
WORKDIR /app
COPY requirements-privacy.txt ./requirements-models.txt
RUN --mount=type=secret,id=build_ca \
    if [ -f /run/secrets/build_ca ]; then export PIP_CERT=/run/secrets/build_ca; fi; \
    python -m pip install --no-cache-dir -r requirements-models.txt
COPY --chmod=755 vendor/llama-benchmark/bin/ /opt/llama/bin/
COPY --chmod=755 privmask/ ./privmask/
COPY --chmod=755 privacy_memory/ ./privacy_memory/
COPY --chmod=755 scripts/ ./scripts/
USER 10001:10001
ENTRYPOINT ["python", "-m", "scripts.benchmark_local_models"]
