FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app

ARG INSTALL_PRIVACY_MODELS=false
ARG INSTALL_MEMORY_CUDA=false
COPY requirements.txt requirements-privacy.txt requirements-memory-cuda.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && if [ "$INSTALL_MEMORY_CUDA" = "true" ]; then \
         apt-get update && apt-get install -y --no-install-recommends libgomp1 \
         && rm -rf /var/lib/apt/lists/* \
         && python -m pip install --no-cache-dir -r requirements-memory-cuda.txt; \
       elif [ "$INSTALL_PRIVACY_MODELS" = "true" ]; then \
         python -m pip install --no-cache-dir -r requirements-privacy.txt; \
       fi \
    && python -m pip check

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
COPY --chown=app:app main.py ./
COPY --chown=app:app privmask ./privmask
COPY --chown=app:app privacy_memory ./privacy_memory
COPY --chown=app:app conversation ./conversation
RUN mkdir -p /app/data/privacy && chown -R app:app /app/data
USER app

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=6 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).close()"]

CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
