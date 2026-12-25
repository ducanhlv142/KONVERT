"""KONVERT on one computer, without Docker and Redis: `python -m apps.local`, or KONVERT.bat.

Starts the API and the web page, both reachable from this computer only, and opens the browser.
What it prints is for the person who double-clicked, therefore in Vietnamese."""

from __future__ import annotations

import contextlib
import ctypes
import io
import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "apps" / "web"
API_PORT, WEB_PORT = 8000, 3000  # the page is built for this port of the API (next.config.ts)
ADDRESS = f"http://localhost:{WEB_PORT}"
HERE = ROOT / "engines"  # programs and data that need no installer can simply be put here
BUILT = WEB / ".next" / "konvert-local"  # written when the page is complete
# Next.js would write its own name into the title of the window.
_NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # exists on Windows only

# Program, what it is needed for, and where installers put it when it is not on the PATH.
ENGINES: list[tuple[str, tuple[str, ...], str, tuple[str, ...]]] = [
    ("LibreOffice", ("soffice",), "Word, Excel, PowerPoint, bản vẽ",
     ("{programs}/LibreOffice/program/soffice.exe",)),
    ("FFmpeg", ("ffmpeg",), "video, âm thanh",
     ("{local}/Microsoft/WinGet/Packages/Gyan.FFmpeg*/*/bin/ffmpeg.exe", "{programs}/ffmpeg/bin/ffmpeg.exe")),
    ("Tesseract", ("tesseract",), "nhận dạng chữ (OCR)", ("{programs}/Tesseract-OCR/tesseract.exe",)),
    ("Calibre", ("ebook-convert",), "sách điện tử", ("{programs}/Calibre2/ebook-convert.exe",)),
    ("Pandoc", ("pandoc",), "Markdown, LaTeX, EPUB",
     ("{local}/Pandoc/pandoc.exe", "{programs}/Pandoc/pandoc.exe")),
    ("Ghostscript", ("gs", "gswin64c", "gswin32c"), "PDF/A", ("{programs}/gs/gs*/bin/gswin64c.exe",)),
    ("Java", ("java",), "kiểm tra PDF/A", ("{programs}/Eclipse Adoptium/*/bin/java.exe",)),
    ("veraPDF", ("verapdf",), "kiểm tra PDF/A",
     ("{here}/verapdf/verapdf.bat", "{local}/verapdf/verapdf.bat")),
    ("LibreDWG hoặc ODA File Converter", ("ODAFileConverter", "dwg2dxf"), "đọc bản vẽ DWG của AutoCAD",
     ("{programs}/ODA/ODAFileConverter*/ODAFileConverter.exe", "{here}/libredwg*/dwg2dxf.exe")),
]  # fmt: skip


def find_engines() -> list[tuple[str, str]]:
    """Puts installed programs on this program's PATH. Returns the missing ones and their use."""
    missing = []
    for name, commands, use, places in ENGINES:
        if any(map(shutil.which, commands)):
            continue
        if (found := _installed(places)) is None:
            missing.append((name, use))
        else:  # at the end: LibreOffice brings a Python of its own, which must not come first
            os.environ["PATH"] += os.pathsep + str(found.parent)
    return missing + _missing_data()


def _missing_data() -> list[tuple[str, str]]:
    """Files that a program needs besides itself."""
    missing = []
    tesseract = shutil.which("tesseract")
    languages = os.environ.get("KONVERT_TESSDATA_DIR") or (
        str(Path(tesseract).parent / "tessdata") if tesseract else ""
    )
    if tesseract and not (Path(languages) / "vie.traineddata").is_file():
        missing.append(("Dữ liệu tiếng Việt của Tesseract", "nhận dạng chữ tiếng Việt"))
    models = os.environ.get("KONVERT_MODELS_DIR")
    if not models or not any(Path(models).glob("*.onnx")):
        missing.append(("Mô hình AI", "xoá nền ảnh"))
    return missing


def _installed(places: tuple[str, ...]) -> Path | None:
    roots: dict[str, list[str | None]] = {
        "programs": [os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)")],
        "local": [os.environ.get("LOCALAPPDATA")],
        "here": [str(HERE)],
    }
    for place in places:
        root, _, pattern = place.partition("/")
        for folder in roots[root.strip("{}")]:
            if folder and (found := sorted(Path(folder).glob(pattern))):
                return found[-1]  # the newest version
    return None


def configure() -> None:
    """Settings of this way to run. They win over .env, which is written for Docker."""
    data = ROOT / "data"
    data.mkdir(exist_ok=True)
    os.environ |= {
        "KONVERT_LOCAL": "true",
        "KONVERT_DATA_DIR": str(data),
        "KONVERT_DATABASE_URL": f"sqlite:///{(data / 'konvert.db').as_posix()}",
    }
    own = Path(os.environ.get("LOCALAPPDATA", "")) / "konvert"
    for key, name in (("KONVERT_TESSDATA_DIR", "tessdata"), ("KONVERT_MODELS_DIR", "models")):
        found = next((folder for folder in (HERE / name, own / name) if folder.is_dir()), None)
        if found and not os.environ.get(key):
            os.environ[key] = str(found)


def page_is_old() -> bool:
    """True when the page was never built, or its source has changed since."""
    if not BUILT.is_file():
        return True
    sources = [WEB / "next.config.ts", WEB / "package.json", ROOT / "pnpm-lock.yaml"]
    for folder in ("app", "components", "lib", "public"):
        sources += (WEB / folder).rglob("*")
    return max(p.stat().st_mtime for p in sources if p.is_file()) > BUILT.stat().st_mtime


def _next(*arguments: str) -> list[str]:
    program = WEB / "node_modules" / "next" / "dist" / "bin" / "next"
    return [shutil.which("node") or "node", str(program), *arguments]


def build_page() -> bool:
    log, started = ROOT / "data" / "build.log", time.time()
    BUILT.unlink(missing_ok=True)
    env = {**os.environ, "NEXT_TELEMETRY_DISABLED": "1"}
    env.pop("API_INTERNAL_URL", None)
    with log.open("wb") as out:
        done = subprocess.run(  # noqa: S603
            _next("build"),
            cwd=WEB,
            env=env,
            stdout=out,
            stderr=subprocess.STDOUT,
            creationflags=_NO_WINDOW,
            check=False,
        )
    if done.returncode != 0:
        print(f"Không tạo được trang web. Chi tiết nằm trong {log}")
        return False
    BUILT.touch()
    os.utime(BUILT, (started, started))  # a change during the build counts as new
    return True


def _taken(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def _answers() -> bool:
    """The page and, behind it, the API are there."""
    try:
        with urllib.request.urlopen(  # noqa: S310
            f"http://127.0.0.1:{WEB_PORT}/api/health", timeout=3
        ) as answer:
            return b'"api":"ok"' in answer.read(500).replace(b" ", b"")
    except (OSError, ValueError):
        return False


def end_together() -> None:
    """Whatever is started from here ends with this program, also when its window is closed."""
    if sys.platform != "win32":
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = kernel.GetCurrentProcess.restype = ctypes.c_void_p
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION: only LimitFlags, 16 bytes from the start, is needed.
    limits = ctypes.create_string_buffer(144 if sys.maxsize > 2**32 else 112)
    kill_on_close, breakaway_ok = 0x2000, 0x800
    ctypes.c_uint32.from_buffer(limits, 16).value = kill_on_close | breakaway_ok
    job = ctypes.c_void_p(kernel.CreateJobObjectW(None, None))  # closed by Windows at our end
    kernel.SetInformationJobObject(job, 9, limits, len(limits))
    kernel.AssignProcessToJobObject(job, ctypes.c_void_p(kernel.GetCurrentProcess()))


def open_browser() -> None:
    if os.environ.get("KONVERT_NO_BROWSER"):
        return
    if sys.platform != "win32":
        import webbrowser

        webbrowser.open(ADDRESS)
        return
    # Not as a part of this program: the browser must stay open when KONVERT is closed.
    with contextlib.suppress(OSError):  # the address is on the screen as well
        subprocess.Popen(  # noqa: S603
            ["cmd", "/c", "start", "", ADDRESS],  # noqa: S607
            creationflags=subprocess.CREATE_BREAKAWAY_FROM_JOB,
        )


def _welcome(web: subprocess.Popen[bytes], started: float) -> None:
    while not _answers():
        if web.poll() is not None or time.monotonic() - started > 120:
            print("Trang web không khởi động được. Hãy đóng cửa sổ này rồi mở lại.")
            return
        time.sleep(0.3)
    print(f"\nKONVERT đã sẵn sàng: {ADDRESS}")
    print("Cứ để cửa sổ này mở khi đang dùng. Đóng cửa sổ là tắt KONVERT.\n")
    open_browser()


def main() -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    os.chdir(ROOT)
    if _taken(WEB_PORT) and _answers():
        print(f"KONVERT đang chạy rồi: {ADDRESS}")
        open_browser()
        return 0
    for port in (WEB_PORT, API_PORT):
        if _taken(port):
            print(f"Cổng {port} đang bị một chương trình khác dùng. Hãy tắt nó rồi mở lại KONVERT.")
            return 1
    if shutil.which("node") is None:
        print("Máy chưa có Node.js (bản 22 trở lên). Tải tại https://nodejs.org")
        return 1
    if not Path(_next()[1]).is_file():
        print("Chưa có thư viện của trang web. Mở PowerShell trong thư mục này rồi chạy:")
        print("  corepack pnpm install")
        return 1

    print("Đang khởi động KONVERT...")
    end_together()
    configure()
    if missing := find_engines():
        print("Máy chưa có các phần sau, nên chưa dùng được công cụ cần đến chúng:")
        for name, use in missing:
            print(f"  - {name}: {use}")
    if page_is_old():
        print("Đang tạo trang web, chỉ lâu ở lần đầu hoặc sau khi cập nhật...")
        if not build_page():
            return 1
    try:
        return _serve()
    except ImportError as exc:  # after an update of KONVERT
        print(
            f"Thiếu thư viện Python ({exc.name}). Mở PowerShell trong thư mục này rồi chạy: uv sync"
        )
        return 1


def _serve() -> int:
    import uvicorn
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    from apps.api.main import app
    from worker import local

    logging.getLogger().setLevel(logging.WARNING)  # one line per job is for servers
    local.give_up_old_jobs()
    local.keep_clean()
    web = subprocess.Popen(  # noqa: S603
        _next("start", "-H", "127.0.0.1", "-p", str(WEB_PORT)),
        cwd=WEB,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=_NO_WINDOW,
    )
    threading.Thread(target=_welcome, args=(web, time.monotonic()), daemon=True).start()
    try:
        uvicorn.run(app, host="127.0.0.1", port=API_PORT, log_level="error")
    finally:
        web.terminate()
        print("Đã tắt KONVERT.")
    sys.stdout.flush()
    os._exit(0)  # without waiting for jobs; Windows ends their processes together with this one


if __name__ == "__main__":
    sys.exit(main())
