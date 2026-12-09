"""Word documents as their source page shows them (Babel; owner 2026-12-09: «as imagens dos docx não estão a aparecer»).

content-core reads a .docx with python-docx: text only — the pictures and the equations (Word's OMML) are lost, so a
page of a course reads «O retorno logarítmico segue . Consequentemente:». When the image has pandoc, a .docx is read by
pandoc instead: CommonMark with the equations as LaTeX (``$…$``, which the source page renders with KaTeX), tables as
pipe tables, and the pictures as files kept per source in the owner's data folder (``media/<source key>/``), linked as
``/api/sources/<id>/media/<name>`` — the API serves them to the source's owner only (``api/routers/sources.py``).
Without pandoc, or when it fails, content-core reads the file as before.

pandoc runs with ``--sandbox`` (it reads only the file it is given), within a time limit; only raster pictures a browser
shows are kept (an EMF/WMF/SVG one, or a picture the document only links to elsewhere, becomes its caption in italics),
at most MAX_MEDIA of them, each at most MAX_MEDIA_BYTES. A new reading replaces the source's pictures whole.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, Optional

from open_notebook import config
from open_notebook.babel.config import is_multiuser_enabled
from open_notebook.babel.context import current_owner
from open_notebook.babel.paths import is_within, user_data_dir

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# CommonMark with pandoc's extensions (math as $…$, pipe tables, figures), without the attribute blocks ({width=…})
# and the raw HTML (<img style=…>) a Markdown renderer would show as text or drop
PANDOC_WRITER = "commonmark_x-attributes-raw_html"
PANDOC_TIMEOUT_S = 180
MAX_MEDIA = 2000
MAX_MEDIA_BYTES = 25 * 1024 * 1024
MEDIA_TYPES: Dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}
# the names this module gives its pictures (img0001.png …): nothing else is ever served
_MEDIA_NAME = re.compile(r"^img[0-9]{4,5}\.(png|jpg|jpeg|gif|webp|bmp)$")
_SOURCE_KEY = re.compile(r"^[A-Za-z0-9_]{1,64}$")
# ![alt](destination) as pandoc writes it: the alt may hold escaped brackets; the destination has no spaces (ours)
_IMAGE = re.compile(r"!\[((?:[^\]\\]|\\.)*)\]\(([^)\s]+)\)")


def pandoc_path() -> Optional[str]:
    return shutil.which("pandoc")


def is_docx(file_path: object) -> bool:
    return isinstance(file_path, str) and file_path.lower().endswith(".docx")


def source_key(source_id: str) -> str:
    """The record key of a source id (``source:abc`` → ``abc``) — the folder of its pictures."""
    key = source_id.split(":", 1)[1] if source_id.startswith("source:") else source_id
    key = key.strip("⟨⟩`")
    if not _SOURCE_KEY.match(key):
        raise ValueError("Invalid source id")
    return key


def media_root() -> Path:
    """``<DATA_FOLDER>/users/<owner>/media`` in a user scope, else ``<DATA_FOLDER>/media`` (single-user installs)."""
    owner = current_owner() if is_multiuser_enabled() else None
    base = user_data_dir(owner) if owner else Path(config.DATA_FOLDER)
    return base / "media"


def media_dir(source_id: str) -> Path:
    return media_root() / source_key(source_id)


def media_url(source_id: str, name: str) -> str:
    return f"/api/sources/{source_id}/media/{name}"


def media_file(source_id: str, name: str) -> Optional[Path]:
    """One of the source's pictures, by the name this module gave it — None for anything else (or a link)."""
    if not _MEDIA_NAME.match(name):
        return None
    try:
        folder = media_dir(source_id)
    except ValueError:
        return None
    path = folder / name
    if folder.is_symlink() or path.is_symlink() or not path.is_file():
        return None
    if not is_within(path, folder):
        return None
    return path


def remove_media(source_id: str) -> None:
    """The source's pictures go with it (never following a link)."""
    try:
        folder = media_dir(source_id)
    except ValueError:
        return
    if folder.is_symlink():
        folder.unlink(missing_ok=True)
    elif folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)


def _caption(alt: str) -> str:
    alt = alt.strip()
    return f"*{alt}*" if alt else ""


def relink(markdown: str, extracted: Path, keep: Path, source_id: str) -> str:
    """
    The pictures pandoc wrote under ``extracted`` copied into ``keep`` (``img0001.png`` …) and their links pointed at the
    API; a picture of another kind, too big, beyond MAX_MEDIA, or not one of the document's own (a link elsewhere)
    becomes its caption. The same picture used twice is kept once.
    """
    prefix = str(extracted).rstrip("/") + "/"
    given: Dict[str, str] = {}

    def swap(m: re.Match) -> str:
        alt, dest = m.group(1), m.group(2)
        if dest in given:
            return f"![{alt}]({given[dest]})"
        if not dest.startswith(prefix):
            return _caption(alt)
        source = Path(dest)
        ext = source.suffix.lower()
        try:
            ok = (
                ext in MEDIA_TYPES
                and len(given) < MAX_MEDIA
                and not source.is_symlink()
                and source.is_file()
                and is_within(source, extracted)
                and source.stat().st_size <= MAX_MEDIA_BYTES
            )
        except OSError:
            ok = False
        if not ok:
            return _caption(alt)
        name = f"img{len(given) + 1:04d}{'.jpg' if ext == '.jpeg' else ext}"
        shutil.copyfile(source, keep / name)
        given[dest] = media_url(source_id, name)
        return f"![{alt}]({given[dest]})"

    return _IMAGE.sub(swap, markdown)


def docx_to_markdown(file_path: str, source_id: str) -> str:
    """
    The .docx read by pandoc: its text as Markdown (equations in LaTeX) and its pictures kept for the source, replacing
    any it had. Raises when pandoc is missing or fails (the caller reads the file with content-core instead).
    """
    pandoc = pandoc_path()
    if not pandoc:
        raise RuntimeError("pandoc is not installed")
    target = media_dir(source_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    # beside the target (one filesystem): the new pictures replace the old with a rename
    with tempfile.TemporaryDirectory(prefix=".docx-", dir=target.parent) as tmp:
        work = Path(tmp)
        extracted = work / "extracted"
        result = subprocess.run(
            [
                pandoc,
                "--sandbox",
                "--from=docx",
                f"--to={PANDOC_WRITER}",
                "--wrap=none",
                f"--extract-media={extracted}",
                os.fspath(Path(file_path).absolute()),
            ],
            capture_output=True,
            timeout=PANDOC_TIMEOUT_S,
            check=False,
        )
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()[:300]
            raise RuntimeError(f"pandoc failed ({result.returncode}): {detail}")
        keep = work / "media"
        keep.mkdir()
        markdown = relink(
            result.stdout.decode("utf-8", errors="replace"), extracted, keep, source_id
        )
        if target.is_symlink():
            target.unlink()
        elif target.exists():
            target.rename(work / "previous")
        keep.rename(target)
    return markdown
