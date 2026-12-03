"""Upload validation: extension allow-list + magic-byte sniffing + size limits.

The client-supplied Content-Type header is never trusted; the file's bytes decide.
"""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import PurePath

from app.domain.errors import FileTooLargeError, UnsupportedFileTypeError, ValidationFailedError

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TXT = "text/plain"
MARKDOWN = "text/markdown"

_EXTENSIONS: dict[str, str] = {".pdf": PDF, ".docx": DOCX, ".txt": TXT, ".md": MARKDOWN}
_MAX_DOCX_UNCOMPRESSED = 200 * 1024 * 1024  # zip-bomb guard
_FILENAME_SAFE = re.compile(r"[^A-Za-z0-9._ -]+")


@dataclass(frozen=True, slots=True)
class ValidatedFile:
    filename: str
    extension: str
    content_type: str
    size_bytes: int


def sanitize_filename(filename: str) -> str:
    name = PurePath(filename.replace("\\", "/")).name  # strip any path components
    name = unicodedata.normalize("NFKC", name)
    name = _FILENAME_SAFE.sub("_", name).strip(" .")
    return name[:200] or "upload"


def validate_upload(filename: str, data: bytes, *, max_bytes: int) -> ValidatedFile:
    safe_name = sanitize_filename(filename)
    extension = PurePath(safe_name).suffix.lower()
    content_type = _EXTENSIONS.get(extension)
    if content_type is None:
        allowed = ", ".join(sorted(_EXTENSIONS))
        raise UnsupportedFileTypeError(
            f"unsupported file extension {extension!r}; allowed: {allowed}"
        )
    if len(data) == 0:
        raise ValidationFailedError("file is empty")
    if len(data) > max_bytes:
        raise FileTooLargeError(f"file exceeds the {max_bytes // (1024 * 1024)} MB limit")

    if content_type == PDF:
        if not data.startswith(b"%PDF-"):
            raise UnsupportedFileTypeError("file content is not a PDF")
    elif content_type == DOCX:
        _check_docx(data)
    else:
        _check_text(data)
    return ValidatedFile(safe_name, extension, content_type, len(data))


def _check_docx(data: bytes) -> None:
    if not data.startswith(b"PK\x03\x04"):
        raise UnsupportedFileTypeError("file content is not a DOCX (zip) archive")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
            if "word/document.xml" not in names:
                raise UnsupportedFileTypeError("zip archive is not a Word document")
            if sum(i.file_size for i in archive.infolist()) > _MAX_DOCX_UNCOMPRESSED:
                raise FileTooLargeError("DOCX expands beyond the allowed uncompressed size")
    except zipfile.BadZipFile as exc:
        raise UnsupportedFileTypeError("corrupt DOCX archive") from exc


def _check_text(data: bytes) -> None:
    if b"\x00" in data[:8192]:
        raise UnsupportedFileTypeError("text file contains binary content")
