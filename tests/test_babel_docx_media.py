"""A .docx read with its pictures and equations (Babel: open_notebook/babel/docx_media.py).

Owner 2026-12-09: «as imagens dos docx não estão a aparecer» — content-core's python-docx reading drops the pictures
and the equations; pandoc keeps both. The pandoc runs are skipped where pandoc is not installed (the image has it).
"""

import io
import os
import shutil
import struct
import zlib
from pathlib import Path
from unittest.mock import patch

import pytest

from open_notebook.babel import docx_media

SOURCE = "source:abc123"


def _png() -> bytes:
    """A valid 1×1 PNG (python-docx reads its chunks to size the picture)."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\x00\x00\xff")
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )


PNG = _png()


@pytest.fixture
def data_folder(tmp_path, monkeypatch):
    """A single-user data folder: the pictures go to <DATA_FOLDER>/media/<source key>."""
    from open_notebook import config

    monkeypatch.delenv("BABEL_MULTIUSER", raising=False)
    monkeypatch.setattr(config, "DATA_FOLDER", str(tmp_path / "data"))
    return tmp_path / "data"


def test_source_key_and_paths(data_folder):
    assert docx_media.source_key("source:abc123") == "abc123"
    assert docx_media.source_key("source:⟨abc123⟩") == "abc123"
    for bad in ["source:../x", "source:a/b", "source:", "source:a b", "x" * 80]:
        with pytest.raises(ValueError):
            docx_media.source_key(bad)
    assert docx_media.media_dir(SOURCE) == data_folder / "media" / "abc123"
    assert (
        docx_media.media_url(SOURCE, "img0001.png")
        == "/api/sources/source:abc123/media/img0001.png"
    )


def test_relink_keeps_the_documents_own_raster_pictures_only(tmp_path):
    extracted = tmp_path / "extracted"
    (extracted / "media").mkdir(parents=True)
    (extracted / "media" / "rId20.png").write_bytes(PNG)
    (extracted / "media" / "rId21.jpeg").write_bytes(b"jpeg")
    (extracted / "media" / "rId22.emf").write_bytes(b"emf")
    keep = tmp_path / "keep"
    keep.mkdir()
    markdown = (
        f"Texto.\n\n![Figura 13. Densidades \\[lognormais\\]]({extracted}/media/rId20.png)\n\n"
        f"![Foto]({extracted}/media/rId21.jpeg)\n\n"
        f"![Diagrama EMF]({extracted}/media/rId22.emf)\n\n"
        "![Ligada lá fora](https://example.com/x.png)\n\n"
        f"![]({extracted}/media/rId99.png)\n\n"
        f"![De novo]({extracted}/media/rId20.png)\n"
    )
    out = docx_media.relink(markdown, extracted, keep, SOURCE)
    assert (
        "![Figura 13. Densidades \\[lognormais\\]](/api/sources/source:abc123/media/img0001.png)"
        in out
    )
    assert "![Foto](/api/sources/source:abc123/media/img0002.jpg)" in out
    # a kind a browser does not show, a picture elsewhere, one missing: the caption (or nothing)
    assert "*Diagrama EMF*" in out
    assert "*Ligada lá fora*" in out
    assert "example.com" not in out
    assert "rId99" not in out
    # the same picture twice: kept once
    assert "![De novo](/api/sources/source:abc123/media/img0001.png)" in out
    assert sorted(os.listdir(keep)) == ["img0001.png", "img0002.jpg"]
    assert str(extracted) not in out


def test_relink_never_follows_a_link_out_of_the_extraction(tmp_path):
    extracted = tmp_path / "extracted"
    (extracted / "media").mkdir(parents=True)
    secret = tmp_path / "secret.png"
    secret.write_bytes(PNG)
    os.symlink(secret, extracted / "media" / "rId1.png")
    keep = tmp_path / "keep"
    keep.mkdir()
    out = docx_media.relink(
        f"![x]({extracted}/media/rId1.png)", extracted, keep, SOURCE
    )
    assert out == "*x*"
    assert os.listdir(keep) == []


def test_media_file_serves_only_the_names_given(data_folder):
    folder = docx_media.media_dir(SOURCE)
    folder.mkdir(parents=True)
    (folder / "img0001.png").write_bytes(PNG)
    (folder / "notes.txt").write_text("x")
    os.symlink(folder / "img0001.png", folder / "img0002.png")
    assert docx_media.media_file(SOURCE, "img0001.png") == folder / "img0001.png"
    for bad in [
        "notes.txt",
        "../img0001.png",
        "img0002.png",
        "img0003.png",
        "img0001.svg",
        "IMG0001.PNG",
    ]:
        assert docx_media.media_file(SOURCE, bad) is None, bad
    assert docx_media.media_file("source:../x", "img0001.png") is None


def test_remove_media(data_folder):
    folder = docx_media.media_dir(SOURCE)
    folder.mkdir(parents=True)
    (folder / "img0001.png").write_bytes(PNG)
    docx_media.remove_media(SOURCE)
    assert not folder.exists()
    docx_media.remove_media(SOURCE)  # nothing there: no error
    docx_media.remove_media("source:../x")  # never outside


def test_without_pandoc_it_raises(data_folder, tmp_path):
    with patch.object(docx_media, "pandoc_path", return_value=None):
        with pytest.raises(RuntimeError):
            docx_media.docx_to_markdown(str(tmp_path / "x.docx"), SOURCE)


def _docx_with_picture_and_equation(path: Path) -> None:
    from docx import Document
    from docx.oxml import parse_xml

    doc = Document()
    doc.add_heading("Capítulo 7", level=1)
    p = doc.add_paragraph("O retorno logarítmico segue ")
    p._p.append(
        parse_xml(
            '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
            "<m:r><m:t>x+1</m:t></m:r></m:oMath>"
        )
    )
    p.add_run(". Consequentemente:")
    doc.add_picture(io.BytesIO(PNG))
    doc.save(str(path))


@pytest.mark.skipif(
    shutil.which("pandoc") is None,
    reason="pandoc is not installed here (the image has it)",
)
def test_pandoc_reads_pictures_and_equations(data_folder, tmp_path):
    docx = tmp_path / "s.docx"
    _docx_with_picture_and_equation(docx)
    old = docx_media.media_dir(SOURCE)
    old.mkdir(parents=True)
    (old / "img0009.png").write_bytes(PNG)
    out = docx_media.docx_to_markdown(str(docx), SOURCE)
    assert "# Capítulo 7" in out
    assert "$x + 1$" in out or "$x+1$" in out
    assert "](/api/sources/source:abc123/media/img0001.png)" in out
    # the pictures of an earlier reading are replaced whole
    assert sorted(os.listdir(docx_media.media_dir(SOURCE))) == ["img0001.png"]
    # nothing left beside it
    assert sorted(os.listdir(docx_media.media_root())) == ["abc123"]


@pytest.mark.asyncio
async def test_content_process_reads_a_docx_with_pandoc_else_content_core(
    data_folder, tmp_path
):
    from open_notebook.graphs import source as graph

    state = {"file_path": str(tmp_path / "s.docx")}
    with (
        patch.object(docx_media, "pandoc_path", return_value="/usr/bin/pandoc"),
        patch.object(
            docx_media, "docx_to_markdown", return_value="texto ![f](/api/x)"
        ) as read,
    ):
        out = await graph._read_docx(state, SOURCE)
    assert out is not None and out.content == "texto ![f](/api/x)" and out.title == "s"
    read.assert_called_once_with(str(tmp_path / "s.docx"), SOURCE)
    # pandoc failed: content-core reads it
    with (
        patch.object(docx_media, "pandoc_path", return_value="/usr/bin/pandoc"),
        patch.object(
            docx_media,
            "docx_to_markdown",
            side_effect=RuntimeError("pandoc failed (1)"),
        ),
    ):
        assert await graph._read_docx(state, SOURCE) is None
    # not a .docx, no pandoc, no source id: content-core
    with patch.object(docx_media, "pandoc_path", return_value="/usr/bin/pandoc"):
        assert (
            await graph._read_docx({"file_path": str(tmp_path / "s.pdf")}, SOURCE)
            is None
        )
        assert await graph._read_docx(state, None) is None
    with patch.object(docx_media, "pandoc_path", return_value=None):
        assert await graph._read_docx(state, SOURCE) is None
