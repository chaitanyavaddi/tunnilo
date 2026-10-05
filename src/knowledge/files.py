"""Uploaded library files: what we accept, where the bytes go, what an agent reads.

The bytes go to the private R2 bucket and are never served from it directly.
What an agent reads is the text pulled out here at upload — once, so a run
never parses a PDF, and so a file whose text cannot be extracted says so to the
person who uploaded it rather than to an agent mid-task.

The type is decided by the extension *and* the first bytes. A browser's
content type is whatever the browser guessed, and a renamed executable is not
a PDF because its name ends in .pdf.
"""
import csv
import io
import uuid
from dataclasses import dataclass

from core import r2
from core.bunny import slugify_filename

MAX_BYTES = 25 * 1024 * 1024

# Generous for a reference document, small enough that one file cannot crowd
# every other file out of an agent's context.
MAX_TEXT_CHARS = 500_000

PDF, DOCX, XLSX, CSV, TEXT = 'pdf', 'docx', 'xlsx', 'csv', 'text'

KINDS = {
    '.pdf':  (PDF,  'application/pdf'),
    '.docx': (DOCX, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
    '.xlsx': (XLSX, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
    '.csv':  (CSV,  'text/csv'),
    '.txt':  (TEXT, 'text/plain'),
    '.md':   (TEXT, 'text/markdown'),
}

ACCEPT = ','.join(KINDS)  # for <input accept="...">


class FileRejected(Exception):
    """Something the person did, said in words fit to show them."""


@dataclass(frozen=True)
class StoredFile:
    storage_key: str
    original_name: str
    content_type: str
    size: int
    text: str


def _extension(name: str) -> str:
    dot = (name or '').rfind('.')
    return name[dot:].lower() if dot >= 0 else ''


def _check(name: str, data: bytes) -> tuple:
    kind_and_type = KINDS.get(_extension(name))
    if kind_and_type is None:
        raise FileRejected('Upload a PDF, Word (.docx), Excel (.xlsx), CSV, TXT or Markdown file.')
    if len(data) > MAX_BYTES:
        raise FileRejected(f'Files must be under {MAX_BYTES // (1024 * 1024)} MB.')
    if not data:
        raise FileRejected('That file is empty.')

    kind, _ = kind_and_type
    if kind == PDF and not data.startswith(b'%PDF'):
        raise FileRejected('That file is not a valid PDF.')
    if kind in (DOCX, XLSX) and not data.startswith(b'PK'):
        raise FileRejected('That file is not a valid Office document.')
    if kind in (CSV, TEXT) and b'\x00' in data[:8192]:
        raise FileRejected('That file is not plain text.')
    return kind_and_type


def extract_text(kind: str, data: bytes) -> str:
    """Plain text from a file we already accepted. Never raises: an unreadable
    file comes back as '' and the caller decides what to tell the person."""
    try:
        text = _EXTRACTORS[kind](data)
    except Exception:
        return ''
    return text.strip()[:MAX_TEXT_CHARS]


def _pdf(data):
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return '\n\n'.join(page.extract_text() or '' for page in pdf.pages)


def _docx(data):
    import docx
    document = docx.Document(io.BytesIO(data))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(' | '.join(cell.text for cell in row.cells))
    return '\n'.join(parts)


def _xlsx(data):
    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    parts = []
    for sheet in book.worksheets:
        parts.append(f'## {sheet.title}')
        for row in sheet.iter_rows(values_only=True):
            if any(cell is not None for cell in row):
                parts.append(' | '.join('' if cell is None else str(cell) for cell in row))
    return '\n'.join(parts)


def _decode(data):
    for encoding in ('utf-8-sig', 'cp1252'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode('utf-8', errors='replace')


def _csv(data):
    rows = csv.reader(io.StringIO(_decode(data)))
    return '\n'.join(' | '.join(row) for row in rows)


_EXTRACTORS = {PDF: _pdf, DOCX: _docx, XLSX: _xlsx, CSV: _csv, TEXT: _decode}


def store(org, upload) -> StoredFile:
    """Check, extract and put one uploaded file in private storage.

    Library files never fall back to Bunny the way task artifacts do: Bunny
    serves what it holds publicly, and these are an org's own documents.
    """
    if not r2.configured():
        raise FileRejected('File uploads are not set up on this server yet.')

    name = (upload.name or 'file').strip()
    data = upload.read()
    kind, content_type = _check(name, data)
    text = extract_text(kind, data)

    key = f'{org.pk}/library/{uuid.uuid4().hex}/{slugify_filename(name)}'
    r2.put(key, data, content_type)
    return StoredFile(key, name[:255], content_type, len(data), text)


def remove(storage_key: str) -> None:
    if storage_key and r2.configured():
        r2.delete(storage_key)
