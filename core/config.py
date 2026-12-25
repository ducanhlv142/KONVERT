"""Runtime configuration, read from environment variables prefixed with KONVERT_."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All tunables live here. Nothing else reads os.environ directly."""

    model_config = SettingsConfigDict(env_prefix="KONVERT_", env_file=".env", extra="ignore")

    data_dir: Path = Path("./data")
    database_url: str = "sqlite:///./data/konvert.db"
    redis_url: str = "redis://localhost:6379/0"

    # One program on one computer (apps/local.py): jobs run in threads of the API and Redis is not
    # used. Not for a server: there is no request limit, and only one API process may run.
    local: bool = False

    ttl_seconds: int = Field(3600, ge=1)
    cleanup_interval_seconds: int = Field(60, ge=1)
    max_upload_bytes: int = Field(1024**3, ge=1)
    chunk_size: int = Field(5 * 1024 * 1024, ge=1024)
    job_time_limit: int = Field(600, ge=1)
    max_files_per_job: int = Field(50, ge=1)
    max_pages: int = Field(2000, ge=1)
    max_output_files: int = Field(500, ge=1)
    max_image_pixels: int = Field(100_000_000, ge=1)
    # Zip-based uploads (Office, ODF, EPUB, zip): declared sizes are checked before anything opens them.
    max_unzipped_bytes: int = Field(2 * 1024**3, ge=1)
    max_zip_entries: int = Field(20_000, ge=1)
    # Every job runs in its own process, locked in with Landlock: "auto" = when the kernel has it,
    # "required" = refuse to run jobs without it, "off" = run inside the worker.
    job_isolation: Literal["auto", "required", "off"] = "auto"
    # Previews run in a child process with these limits (memory limit applies on Linux only).
    preview_timeout: int = Field(30, ge=1)
    preview_memory_mb: int = Field(2048, ge=64)

    # Engines (all replaceable behind adapters in core/adapters/)
    engine_timeout: int = Field(300, ge=1)
    # Unicode TTF used for watermarks and page numbers. Empty = search common locations.
    font_path: str = ""
    # OCR: Tesseract executable (name on PATH or full path) and optional tessdata directory
    # (e.g. a folder with tessdata_best models). Empty = Tesseract's default.
    tesseract_cmd: str = "tesseract"
    tessdata_dir: str = ""
    ocr_workers: int = Field(2, ge=1, le=16)
    # Media: FFmpeg executables (names on PATH or full paths).
    ffmpeg_cmd: str = "ffmpeg"
    ffprobe_cmd: str = "ffprobe"
    # Ebooks: Calibre's ebook-convert and Pandoc (names on PATH or full paths).
    calibre_cmd: str = "ebook-convert"
    pandoc_cmd: str = "pandoc"
    # PDF/A: Ghostscript converts, veraPDF validates (names on PATH or full paths).
    gs_cmd: str = "gs"
    verapdf_cmd: str = "verapdf"
    # DWG: the ODA File Converter is used when it is installed, otherwise LibreDWG's dwg2dxf.
    oda_cmd: str = "ODAFileConverter"
    dwg2dxf_cmd: str = "dwg2dxf"
    # Archives: bsdtar reads 7z, RAR, CAB... (Windows has it as System32\\tar.exe).
    bsdtar_cmd: str = "bsdtar"
    # AI models (ONNX files such as U²-Net) are installed here by an administrator, never fetched silently.
    models_dir: str = ""

    # Sign in with Google (off while the client id or secret is empty). The address people open,
    # without a path; Google must know <public_url>/api/auth/google/callback as redirect URI.
    public_url: str = "http://localhost:3000"
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    # With Google set up: true = nothing works without signing in, false = signing in is optional.
    login_required: bool = True
    # Comma-separated addresses and @domains that may sign in. Empty = every Google account.
    allowed_emails: str = ""
    session_days: int = Field(30, ge=1, le=365)

    rate_limit_per_minute: int = Field(600, ge=1)
    cors_origins: str = ""
    cookie_secure: bool = False
    enable_debug_plugins: bool = False

    @property
    def login_available(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret.get_secret_value())

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
