#!/usr/bin/env python3
"""Fail-closed validation for the public GitHub Pages preview artifact."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_ROOT = ROOT / "docs"
REQUIRED = (
    PUBLIC_ROOT / "index.html",
    PUBLIC_ROOT / "analytics-config.js",
    PUBLIC_ROOT / "analytics.js",
    PUBLIC_ROOT / "analytics.css",
)
FORBIDDEN_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".sqlite", ".db", ".dump"}
SECRET_ASSIGNMENT = re.compile(
    r"""(?i)(?:API[_-]?KEY|CLIENT[_-]?SECRET|ACCESS[_-]?TOKEN|REFRESH[_-]?TOKEN|"""
    r"""PRIVATE[_-]?KEY|PASSWORD|DATABASE[_-]?URL|OTP[_-]?HMAC[_-]?SECRET|"""
    r"""OUTBOX[_-]?FERNET[_-]?KEY|WEBHOOK[_-]?TOKEN)"""
    r"""\s*[:=]\s*["']?([A-Za-z0-9_./+=:-]{24,})"""
)
URL_CREDENTIALS = re.compile(r"(?i)(?:postgres(?:ql)?|redis|mysql)://[^\s\"'<>]+")
PRIVATE_KEY_HEADER = re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")
PLACEHOLDER_VALUES = ("your_", "example_", "changeme", "replace_me", "not_a_secret", "placeholder")


class AssetParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.assets: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        candidate = values.get("src") if tag in {"script", "img", "source"} else (
            values.get("href") if tag == "link" else None
        )
        if candidate:
            self.assets.append(candidate)


def _public_files() -> list[Path]:
    return [
        path for path in PUBLIC_ROOT.rglob("*")
        if path.is_file() and path.suffix.lower() in {".html", ".js", ".css", ".json", ".svg"}
    ]


def _validate_assets() -> list[str]:
    errors: list[str] = []
    for required in REQUIRED:
        if not required.is_file() or required.is_symlink():
            errors.append(f"required public asset is missing or unsafe: {required.relative_to(ROOT)}")
    index = PUBLIC_ROOT / "index.html"
    if not index.is_file():
        return errors
    parser = AssetParser()
    parser.feed(index.read_text(encoding="utf-8"))
    for asset in parser.assets:
        parsed = urlsplit(asset)
        if parsed.scheme or parsed.netloc or asset.startswith(("data:", "blob:", "#")):
            continue
        relative = parsed.path
        if not relative:
            continue
        target = (PUBLIC_ROOT / relative.lstrip("/")).resolve()
        try:
            target.relative_to(PUBLIC_ROOT.resolve())
        except ValueError:
            errors.append(f"public asset escapes docs directory: {asset}")
            continue
        if not target.is_file():
            errors.append(f"broken public asset reference: {asset}")
    return errors


def _validate_no_secrets() -> list[str]:
    errors: list[str] = []
    for path in _public_files():
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            errors.append(f"public asset is unreadable text: {path.relative_to(ROOT)}")
            continue
        relative = path.relative_to(PUBLIC_ROOT)
        if path.name.lower().startswith(".env") or path.suffix.lower() in FORBIDDEN_SUFFIXES:
            errors.append(f"private file type in public Pages artifact: {relative}")
            continue
        if PRIVATE_KEY_HEADER.search(content):
            errors.append(f"private-key material found in public asset: {relative}")
        if URL_CREDENTIALS.search(content):
            errors.append(f"database/service URL with credentials found in public asset: {relative}")
        for match in SECRET_ASSIGNMENT.finditer(content):
            value = match.group(1).lower()
            if not any(marker in value for marker in PLACEHOLDER_VALUES):
                errors.append(f"possible live secret assignment found in public asset: {relative}")
                break
    config = PUBLIC_ROOT / "analytics-config.js"
    if config.is_file():
        config_text = config.read_text(encoding="utf-8")
        if not re.search(r"""\bapiBase\s*:\s*["']\s*["']""", config_text):
            errors.append("public Analytics SDK must remain disabled (apiBase must be empty) until an approved public endpoint is configured")
    return errors


def _validate_javascript() -> list[str]:
    node = shutil.which("node")
    if not node:
        return ["Node.js is required for public JavaScript validation"]
    errors: list[str] = []
    for path in (PUBLIC_ROOT / "analytics-config.js", PUBLIC_ROOT / "analytics.js"):
        result = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
        if result.returncode:
            errors.append(f"JavaScript syntax failed for {path.relative_to(ROOT)}: {result.stderr.strip()}")
    tests = ROOT / "tests" / "pages" / "analytics.test.cjs"
    if not tests.is_file():
        errors.append("Pages analytics regression test is missing")
    else:
        result = subprocess.run([node, "--test", str(tests)], cwd=ROOT, capture_output=True, text=True)
        if result.returncode:
            errors.append("Pages analytics regression tests failed: " + (result.stderr or result.stdout).strip())
    return errors


def main() -> int:
    errors = _validate_assets() + _validate_no_secrets() + _validate_javascript()
    if errors:
        print("GitHub Pages preview validation failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    print("GitHub Pages preview validated: assets resolve, no live secrets detected, Analytics remains disabled, JavaScript checks pass.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
