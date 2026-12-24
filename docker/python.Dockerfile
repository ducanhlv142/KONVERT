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

# LibreDWG reads DWG files. Built from its pinned source release.
FROM python:3.12-slim AS libredwg
RUN apt-get update && apt-get install -y --no-install-recommends gcc make libc6-dev pkg-config curl ca-certificates xz-utils
COPY docker/install-libredwg.sh /tmp/
RUN sh /tmp/install-libredwg.sh /opt/libredwg

FROM base AS worker
USER root
COPY --from=libredwg /opt/libredwg/bin/dwg2dxf /usr/local/bin/dwg2dxf
# LibreOffice (headless Writer/Calc/Impress only). Fonts: Liberation (Arial/Times/Courier metrics),
# Carlito (Calibri metrics), DejaVu (wide Unicode coverage). Caladea (Cambria metrics) is deliberately
# NOT installed: it lacks many Vietnamese glyphs; the LibreOffice profile maps Cambria to Liberation Serif.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui \
        fonts-liberation2 fonts-crosextra-carlito fonts-dejavu-core \
        tesseract-ocr tesseract-ocr-vie \
        ffmpeg \
        calibre curl ca-certificates libgomp1 \
        ghostscript default-jre-headless unzip libarchive-tools \
    && rm -rf /var/lib/apt/lists/* && fc-cache -f
# Pandoc from the official package (same version as tested): Debian's keeps its data files outside
# the program, and `--sandbox` cannot read them.
ARG PANDOC_VERSION=3.15
RUN arch="$(dpkg --print-architecture)" \
    && case "$arch" in \
        amd64) sum=8cb01c687bb34322bbd52e8f159ef91132cba729030f047ffcb4a9cc8b2f35e4 ;; \
        arm64) sum=78dd618967876d37e7afea776b0bf074a866751b28be55c44216c3fbae6f1794 ;; \
        *) echo "no Pandoc package for $arch" >&2; exit 1 ;; \
       esac \
    && curl -fsSL -o /tmp/pandoc.deb "https://github.com/jgm/pandoc/releases/download/${PANDOC_VERSION}/pandoc-${PANDOC_VERSION}-1-${arch}.deb" \
    && echo "${sum}  /tmp/pandoc.deb" | sha256sum -c - \
    && apt-get update && apt-get install -y --no-install-recommends /tmp/pandoc.deb \
    && rm -rf /var/lib/apt/lists/* /tmp/pandoc.deb
# veraPDF (PDF/A validator, needs Java) from the official installer, checksum-pinned.
COPY docker/install-verapdf.sh /tmp/install-verapdf.sh
RUN sh /tmp/install-verapdf.sh /opt/verapdf && rm /tmp/install-verapdf.sh
# Every program must run here, so a missing one fails the build instead of the first job.
RUN ebook-convert --version && pandoc --version && gs --version && verapdf --version && dwg2dxf --version \
    && bsdtar --version && python -c "import onnxruntime, brotli"
# AI model files live in a volume; konvert must own the empty mount point so the volume is writable.
RUN mkdir /models && chown konvert /models
USER konvert
ENV HOME=/tmp
CMD ["celery", "-A", "worker.celery_app", "worker", "-l", "info", "--concurrency", "2"]
