#!/usr/bin/env python3
"""Render the plain-text resumes (EN and RU) to PDF with headless Chrome.

Needs Google Chrome or Chromium; everything else is the standard library.
The PDFs are committed (src/static/), so the site build itself does not need Chrome.
Run it after changing content/profile.json, content/ui.json or src/templates/resume.html:

    python tools/make_pdf.py
    python tools/make_pdf.py --chrome "C:\\path\\to\\chrome.exe"
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build  # noqa: E402


def find_chrome(explicit: str) -> str:
    candidates = [explicit, os.environ.get("CHROME_PATH", "")]
    for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")):
        if base:
            candidates.append(str(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"))
    candidates += [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        shutil.which("google-chrome") or "",
        shutil.which("google-chrome-stable") or "",
        shutil.which("chromium") or "",
        shutil.which("chromium-browser") or "",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    raise SystemExit("Chrome not found: pass --chrome PATH or set CHROME_PATH")


def make_pdf(chrome: str, html_path: Path, pdf_path: Path) -> None:
    with tempfile.TemporaryDirectory() as profile_dir:
        command = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            f"--user-data-dir={profile_dir}",
            "--no-pdf-header-footer",
            "--generate-pdf-document-outline",
            "--export-tagged-pdf",
            f"--print-to-pdf={pdf_path}",
            html_path.as_uri(),
        ]
        result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if not pdf_path.exists() or pdf_path.stat().st_size == 0:
        raise SystemExit(f"Chrome did not produce {pdf_path.name}:\n{result.stderr}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--chrome", default="", help="Path to the Chrome or Chromium executable")
    args = parser.parse_args()
    chrome = find_chrome(args.chrome)

    profile = build.load_json(build.CONTENT / "profile.json")
    ui = build.load_json(build.CONTENT / "ui.json")
    site_url = profile["site_url"].rstrip("/")

    with tempfile.TemporaryDirectory() as work:
        for lang in build.LANGS:
            html_path = Path(work) / f"resume-{lang}.html"
            html_path.write_text(build.render_resume(profile, ui, site_url, lang), encoding="utf-8", newline="\n")
            pdf_path = build.SRC / "static" / build.CV_FILES[lang]
            if pdf_path.exists():
                pdf_path.unlink()
            make_pdf(chrome, html_path, pdf_path)
            print(f"{pdf_path.relative_to(ROOT)}: {pdf_path.stat().st_size / 1024:.0f} KB")

    build.CV_HASH_FILE.write_text(build.cv_fingerprint() + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
