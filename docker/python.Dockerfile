# Shared image for the API and the worker. Heavy engines (LibreOffice now; Tesseract, FFmpeg...)
# are added to the `worker` target in later phases, so the API image stays small.
FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app \
    UV_COMPILE_BYTECODE=0 UV_LINK_MODE=copy PATH=/app/.venv/bin:$PATH
# DejaVu: Unicode font used for watermarks and page numbers (Vietnamese needs a real font).
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv==0.11.32
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY alembic.ini ./
COPY core core
COPY plugins plugins
COPY worker worker
COPY apps/__init__.py apps/__init__.py
COPY apps/api apps/api
RUN useradd --uid 1000 --create-home konvert && mkdir /data && chown konvert /data
USER konvert
VOLUME /data

FROM base AS api
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn apps.api.main:app --host 0.0.0.0 --port 8000 --proxy-headers"]

FROM base AS worker
USER root
# LibreOffice (headless Writer/Calc/Impress only). Fonts: Liberation (Arial/Times/Courier metrics),
# Carlito (Calibri metrics), DejaVu (wide Unicode coverage). Caladea (Cambria metrics) is deliberately
# NOT installed: it lacks many Vietnamese glyphs; the LibreOffice profile maps Cambria to Liberation Serif.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui \
        fonts-liberation2 fonts-crosextra-carlito fonts-dejavu-core \
        tesseract-ocr tesseract-ocr-vie \
        ffmpeg \
        calibre-bin pandoc \
    && rm -rf /var/lib/apt/lists/* && fc-cache -f \
    && ebook-convert --version && pandoc --version
USER konvert
ENV HOME=/tmp
CMD ["celery", "-A", "worker.celery_app", "worker", "-l", "info", "--concurrency", "2"]
