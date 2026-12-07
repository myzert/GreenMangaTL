FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    git curl libgl1 libglib2.0-0 libsm6 libxext6 libxrender1 \
    && rm -rf /var/lib/apt/lists/*

COPY . /app

RUN if [ ! -d "/app/manga-image-translator/manga_translator" ]; then \
      git clone --depth 1 https://github.com/zyddnys/manga-image-translator.git /app/manga-image-translator; \
    fi && \
    pip install --no-cache-dir --upgrade pip wheel && \
    pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu && \
    (pip install --no-cache-dir -r manga-image-translator/requirements.txt || true) && \
    pip install --no-cache-dir -r web_api/requirements.txt && \
    chmod +x /app/start.sh /app/setup.sh

ENV GM_HOST=0.0.0.0 \
    GM_PORT=8080 \
    MIT_ROOT=/app/manga-image-translator

EXPOSE 8080

CMD ["bash", "/app/start.sh"]
