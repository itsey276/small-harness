"""Unit tests for extensions in extensions.py (including pdf_to_text)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import PyPDF2

import extensions
import tools


def _escape_pdf_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_minimal_pdf_bytes(page_texts: list[str]) -> bytes:
    """Build a minimal valid PDF 1.4 document with one page per entry in page_texts."""
    objects: list[bytes] = []

    # 1: Catalog, 2: Pages, 3: Helvetica font
    page_ids: list[int] = []
    next_id = 4
    page_entries: list[tuple[int, int, str]] = []
    for text in page_texts:
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_ids.append(page_id)
        page_entries.append((page_id, content_id, text))

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>\nendobj\n".encode(
            "ascii"
        )
    )
    objects.append(
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
    )

    for page_id, content_id, text in page_entries:
        page_obj = (
            f"{page_id} 0 obj\n"
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>\n"
            f"endobj\n"
        ).encode("ascii")
        if text:
            escaped = _escape_pdf_text(text)
            stream_data = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET\n".encode("latin-1")
        else:
            stream_data = b""
        content_obj = (
            f"{content_id} 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode(
                "ascii"
            )
            + stream_data
            + b"endstream\nendobj\n"
        )
        objects.append(page_obj)
        objects.append(content_obj)

    header = b"%PDF-1.4\n"
    parts = [header]
    offsets = [0]
    current_offset = len(header)
    for obj in objects:
        offsets.append(current_offset)
        parts.append(obj)
        current_offset += len(obj)

    xref_offset = current_offset
    xref_lines = [f"xref\n0 {len(offsets)}\n".encode("ascii")]
    xref_lines.append(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        xref_lines.append(f"{off:010d} 00000 n \n".encode("ascii"))

    trailer = (
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    ).encode("ascii")

    return b"".join(parts + xref_lines + [trailer])


def _write_pdf(
    path: Path,
    page_texts: list[str],
    password: str | None = None,
) -> Path:
    raw = _build_minimal_pdf_bytes(page_texts)
    if password is None:
        path.write_bytes(raw)
        return path

    temp_plain = path.with_suffix(".plain.pdf")
    temp_plain.write_bytes(raw)
    try:
        reader = PyPDF2.PdfReader(str(temp_plain))
        writer = PyPDF2.PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        writer.encrypt(password, use_128bit=True)
        with path.open("wb") as out_f:
            writer.write(out_f)
    finally:
        temp_plain.unlink(missing_ok=True)
    return path


class PdfToTextExtensionTests(unittest.TestCase):
    def test_registration_and_schema(self) -> None:
        self.assertIn("pdf_to_text", extensions.list_extensions())
        ext = extensions.get_extension("pdf_to_text")
        self.assertEqual(ext.name, "pdf_to_text")

        schemas = extensions.get_extension_schemas(["pdf_to_text"])
        self.assertEqual(len(schemas), 1)
        schema = schemas[0]
        self.assertEqual(schema["type"], "function")
        self.assertEqual(schema["name"], "pdf_to_txt")
        self.assertEqual(schema["parameters"]["required"], ["pdf_path"])

        reg = tools.create_default_registry()
        loaded = extensions.load_extensions(reg, ["pdf_to_text"])
        self.assertEqual(loaded, ["pdf_to_text"])
        self.assertIn("pdf_to_txt", [s["name"] for s in reg.schemas()])

    def test_basic_conversion_default_output_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_file = _write_pdf(
                Path(tmpdir) / "sample.pdf",
                ["Hello from page one.", "Second page content."],
            )
            reg = tools.create_default_registry()
            extensions.load_extensions(reg, ["pdf_to_text"])

            result = reg.execute("pdf_to_txt", {"pdf_path": str(pdf_file)})
            expected_txt = pdf_file.with_suffix(".txt")

            self.assertIn(f"Converted '{pdf_file}' to '{expected_txt}'.", result)
            self.assertIn("pages 1-2 (2 of 2 pages)", result)
            self.assertTrue(expected_txt.exists())
            content = expected_txt.read_text(encoding="utf-8")
            self.assertIn("Hello from page one.", content)
            self.assertIn("Second page content.", content)

    def test_custom_output_path_page_range_and_headers(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_file = _write_pdf(
                Path(tmpdir) / "multi.pdf",
                ["Alpha", "Beta", "Gamma", "Delta"],
            )
            out_file = Path(tmpdir) / "nested" / "dir" / "slice.txt"

            result = extensions.pdf_to_txt(
                pdf_path=str(pdf_file),
                output_path=str(out_file),
                start_page=2,
                end_page=3,
                include_page_headers=True,
            )

            self.assertIn("pages 2-3 (2 of 4 pages)", result)
            self.assertTrue(out_file.exists())
            content = out_file.read_text(encoding="utf-8")
            self.assertEqual(
                content,
                "--- Page 2 ---\nBeta\n\n--- Page 3 ---\nGamma\n",
            )

    def test_overwrite_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_file = _write_pdf(Path(tmpdir) / "doc.pdf", ["Fresh text"])
            out_file = Path(tmpdir) / "doc.txt"
            out_file.write_text("Original content", encoding="utf-8")

            err = extensions.pdf_to_txt(str(pdf_file), overwrite=False)
            self.assertTrue(err.startswith("Error:"))
            self.assertIn("overwrite is false", err)
            self.assertEqual(out_file.read_text(encoding="utf-8"), "Original content")

            ok = extensions.pdf_to_txt(str(pdf_file), overwrite=True)
            self.assertNotIn("Error:", ok)
            self.assertIn("Fresh text", out_file.read_text(encoding="utf-8"))

    def test_encrypted_pdf_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_file = _write_pdf(
                Path(tmpdir) / "secret.pdf",
                ["Top secret line"],
                password="s3cr3t",
            )

            missing_pw = extensions.pdf_to_txt(str(pdf_file))
            self.assertTrue(missing_pw.startswith("Error:"))
            self.assertIn("encrypted", missing_pw.lower())

            wrong_pw = extensions.pdf_to_txt(str(pdf_file), password="wrong")
            self.assertTrue(wrong_pw.startswith("Error:"))
            self.assertIn("incorrect password", wrong_pw.lower())

            ok = extensions.pdf_to_txt(str(pdf_file), password="s3cr3t")
            self.assertIn("Converted", ok)
            txt = pdf_file.with_suffix(".txt").read_text(encoding="utf-8")
            self.assertIn("Top secret line", txt)

    def test_blank_pdf_notes_no_extractable_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_file = _write_pdf(Path(tmpdir) / "blank.pdf", [""])
            result = extensions.pdf_to_txt(str(pdf_file), include_page_headers=True)
            self.assertIn("Converted", result)
            self.assertIn("no extractable text", result)
            self.assertEqual(
                pdf_file.with_suffix(".txt").read_text(encoding="utf-8"),
                "--- Page 1 ---\n",
            )

    def test_validation_and_error_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            pdf_file = _write_pdf(tmp / "two_pages.pdf", ["One", "Two"])
            corrupt_file = tmp / "corrupt.pdf"
            corrupt_file.write_text("not actually a pdf", encoding="utf-8")

            self.assertTrue(extensions.pdf_to_txt("").startswith("Error:"))
            self.assertTrue(
                extensions.pdf_to_txt(str(tmp / "missing.pdf")).startswith("Error:")
            )
            self.assertTrue(extensions.pdf_to_txt(str(tmp)).startswith("Error:"))
            self.assertTrue(
                extensions.pdf_to_txt(str(pdf_file), output_path=str(tmp)).startswith(
                    "Error:"
                )
            )
            self.assertTrue(
                extensions.pdf_to_txt(
                    str(pdf_file), output_path=str(pdf_file)
                ).startswith("Error:")
            )
            self.assertTrue(
                extensions.pdf_to_txt(str(pdf_file), start_page=0).startswith("Error:")
            )
            self.assertTrue(
                extensions.pdf_to_txt(str(pdf_file), start_page=True).startswith(  # type: ignore[arg-type]
                    "Error:"
                )
            )
            self.assertTrue(
                extensions.pdf_to_txt(str(pdf_file), start_page=1.5).startswith(  # type: ignore[arg-type]
                    "Error:"
                )
            )
            self.assertTrue(
                extensions.pdf_to_txt(
                    str(pdf_file), start_page=2, end_page=1
                ).startswith("Error:")
            )
            self.assertTrue(
                extensions.pdf_to_txt(str(pdf_file), start_page=5).startswith("Error:")
            )
            self.assertTrue(
                extensions.pdf_to_txt(str(pdf_file), end_page=5).startswith("Error:")
            )
            self.assertTrue(
                extensions.pdf_to_txt(str(corrupt_file)).startswith("Error:")
            )

            with mock.patch.object(extensions, "PyPDF2", None):
                missing_dep = extensions.pdf_to_txt(str(pdf_file))
                self.assertTrue(missing_dep.startswith("Error:"))
                self.assertIn("PyPDF2 is not installed", missing_dep)


if __name__ == "__main__":
    unittest.main()
