"""Safe document parsing for PDF, DOCX, TXT, Markdown and CSV."""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import UnsupportedMediaType, ValidationProblem

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".markdown", ".csv"}
MAX_FILENAME_LENGTH = 180
_UNSAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")

MIME_BY_EXTENSION = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".csv": "text/csv",
}


@dataclass
class ParsedDocument:
    text: str
    page_count: int | None
    warnings: list[str]


def sanitize_filename(raw_name: str) -> str:
    """Strip directories, control characters and traversal sequences."""
    name = Path(str(raw_name).replace("\\", "/")).name
    name = _UNSAFE_NAME_RE.sub("_", name).strip("._") or "document"
    if len(name) > MAX_FILENAME_LENGTH:
        stem, dot, suffix = name.rpartition(".")
        name = (stem[: MAX_FILENAME_LENGTH - len(suffix) - 1] + dot + suffix) if dot else name[:MAX_FILENAME_LENGTH]
    return name


def detect_extension(filename: str) -> str:
    extension = Path(sanitize_filename(filename)).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise UnsupportedMediaType(
            f"Unsupported file type '{extension or 'unknown'}'. "
            f"Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}."
        )
    return extension


def _validate_signature(extension: str, data: bytes) -> None:
    if not data:
        raise ValidationProblem("The uploaded file is empty.")
    if extension == ".pdf" and not data.startswith(b"%PDF"):
        raise ValidationProblem("File does not look like a valid PDF (missing %PDF signature).")
    if extension == ".docx":
        if not data.startswith(b"PK"):
            raise ValidationProblem("File does not look like a valid DOCX archive.")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = set(archive.namelist())
        except zipfile.BadZipFile as exc:
            raise ValidationProblem("Corrupt DOCX archive.") from exc
        if "word/document.xml" not in names:
            raise ValidationProblem("DOCX archive has no word/document.xml.")
    if extension in {".txt", ".md", ".markdown", ".csv"}:
        if b"\x00" in data[:4096]:
            raise ValidationProblem("Text upload contains binary content.")


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValidationProblem("Unable to decode text file as UTF-8 or CP1252.")


def parse_document(filename: str, data: bytes) -> ParsedDocument:
    extension = detect_extension(filename)
    _validate_signature(extension, data)

    if extension == ".pdf":
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(data))
            pages = [page.extract_text() or "" for page in reader.pages]
        except Exception as exc:
            raise ValidationProblem("PDF could not be parsed.") from exc
        text = "\n\n".join(page.strip() for page in pages if page.strip())
        if not text.strip():
            raise ValidationProblem("PDF contains no extractable text (scanned images need OCR).")
        return ParsedDocument(text=text, page_count=len(pages), warnings=[])

    if extension == ".docx":
        import docx

        try:
            document = docx.Document(io.BytesIO(data))
        except Exception as exc:
            raise ValidationProblem("DOCX could not be parsed.") from exc
        parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
        for table in document.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        text = "\n\n".join(parts)
        if not text.strip():
            raise ValidationProblem("DOCX contains no extractable text.")
        return ParsedDocument(text=text, page_count=None, warnings=[])

    raw = _decode_text(data)
    if extension == ".csv":
        reader = csv.reader(io.StringIO(raw))
        rows = []
        for row_number, row in enumerate(reader):
            if row_number > 20_000:
                raise ValidationProblem("CSV exceeds the supported row limit.")
            rows.append(" | ".join(cell.strip() for cell in row if cell.strip()))
        text = "\n".join(line for line in rows if line.strip())
        return ParsedDocument(text=text, page_count=None, warnings=["csv_flattened"])

    return ParsedDocument(text=raw, page_count=None, warnings=[])


def strip_markdown_front_matter(text: str) -> tuple[dict[str, str], str]:
    """Return (metadata, body) for a Markdown document with YAML-ish front matter."""
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    metadata: dict[str, str] = {}
    for line in parts[1].splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        metadata[key.strip()] = value.strip().strip("'\"")
    return metadata, parts[2].lstrip("\n")
