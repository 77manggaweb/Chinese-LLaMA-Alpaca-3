#!/usr/bin/env python3
"""Scan repository text and office packages for internal and external links."""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Iterable


URL_RE = re.compile(r"https?://[^\s<>\]\[\"')]+", re.I)
MARKDOWN_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+[^)]*)?\)")
HTML_LINK_RE = re.compile(
    r"(?:href|src)\s*=\s*[\"']([^\"']+)[\"']", re.I
)
TEXT_SUFFIXES = {
    ".css", ".csv", ".html", ".htm", ".ini", ".java", ".js", ".json",
    ".jsx", ".md", ".mdx", ".rst", ".py", ".rb", ".rss", ".sh", ".sql",
    ".toml", ".ts", ".tsx", ".txt", ".xml", ".yaml", ".yml", ".pdf",
}
OFFICE_SUFFIXES = {".docx", ".pptx", ".xlsx"}
SKIPPED_DIRS = {".git", ".github", "node_modules", "venv", ".venv"}


def iter_repository_files(root: Path) -> Iterable[Path]:
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIPPED_DIRS for part in path.relative_to(root).parts):
            continue
        yield path


def read_file_text(path: Path) -> str:
    if path.suffix.lower() in OFFICE_SUFFIXES:
        chunks = []
        try:
            with zipfile.ZipFile(path) as archive:
                for name in archive.namelist():
                    if name.endswith((".xml", ".rels")):
                        chunks.append(archive.read(name).decode("utf-8", "replace"))
        except (zipfile.BadZipFile, OSError):
            return ""
        return "\n".join(chunks)

    try:
        data = path.read_bytes()
        if path.suffix.lower() == ".pdf":
            return data.decode("latin-1", "replace")
        return data.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def extract_links(text: str) -> list[str]:
    links = URL_RE.findall(text)
    links.extend(match for match in MARKDOWN_LINK_RE.findall(text))
    links.extend(match for match in HTML_LINK_RE.findall(text))

    unique = []
    seen = set()
    for link in links:
        link = html.unescape(link.strip().rstrip(".,;"))
        if link and link not in seen:
            seen.add(link)
            unique.append(link)
    return unique


def is_internal_link(link: str) -> bool:
    return not bool(re.match(r"^[a-z][a-z0-9+.-]*:", re.I)) and not link.startswith("//")


def resolve_internal_link(root: Path, source: Path, link: str) -> tuple[bool, str]:
    if link.startswith("#"):
        return True, "anchor"

    link_path = link.split("#", 1)[0].split("?", 1)[0]
    if not link_path:
        return True, "anchor"

    candidate = (source.parent / link_path).resolve()
    root_resolved = root.resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError:
        return False, str(candidate)

    if candidate.exists():
        return True, str(candidate.relative_to(root_resolved))
    return False, str(candidate.relative_to(root_resolved))


def check_external_link(url: str, timeout: float) -> tuple[bool, str]:
    for method in ("HEAD", "GET"):
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "advanced-repository-scanner/1.0"},
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                status = getattr(response, "status", response.getcode())
                if status == 405 and method == "HEAD":
                    continue
                if status >= 400:
                    return False, f"HTTP {status}"
                return True, f"HTTP {status}"
        except urllib.error.HTTPError as error:
            if error.code == 405 and method == "HEAD":
                error.close()
                continue
            if error.code in {403, 429}:
                return True, f"HTTP {error.code} (not treated as broken)"
            return False, f"HTTP {error.code}"
        except urllib.error.URLError as error:
            return False, f"network error: {error.reason}"
        except TimeoutError:
            return False, "timeout"


def scan(root: Path, timeout: float, external: bool) -> dict:
    findings = []
    external_cache = {}

    for path in iter_repository_files(root):
        if path.suffix.lower() not in TEXT_SUFFIXES and path.suffix.lower() not in OFFICE_SUFFIXES:
            continue

        text = read_file_text(path)
        if not text:
            continue

        for link in extract_links(text):
            if is_internal_link(link):
                ok, detail = resolve_internal_link(root, path, link)
                if not ok:
                    findings.append({
                        "kind": "internal",
                        "source": str(path.relative_to(root)),
                        "target": link,
                        "status": "broken",
                        "detail": detail,
                    })
            elif external:
                clean_url = link.rstrip("/.")
                if clean_url not in external_cache:
                    ok, detail = check_external_link(clean_url, timeout)
                    external_cache[clean_url] = (ok, detail)
                ok, detail = external_cache[clean_url]
                if not ok:
                    findings.append({
                        "kind": "external",
                        "source": str(path.relative_to(root)),
                        "target": clean_url,
                        "status": "broken",
                        "detail": detail,
                    })

    return {
        "root": str(root.resolve()),
        "external_checks": external,
        "findings": findings,
        "broken_count": len(findings),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", default=".", type=Path)
    parser.add_argument("--external", action="store_true", help="check external HTTP links")
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    root = args.root.resolve()
    if not root.is_dir():
        print(f"error: repository root is not a directory: {root}", file=sys.stderr)
        return 2

    report = scan(root, args.timeout, args.external)
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)

    return 1 if report["broken_count"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
