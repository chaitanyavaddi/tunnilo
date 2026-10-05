"""Which files we accept, decided by extension *and* the first bytes.

The list is what Firecrawl Parse handles (it reports its own formats); the
byte check is ours, because a browser's content type is whatever the browser
guessed, and a renamed executable is not a PDF because its name ends in .pdf.
"""
from knowledge.engine.errors import IngestError

MAX_BYTES = 25 * 1024 * 1024

_ZIP, _OLE = b'PK\x03\x04', b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'

# extension -> (label, content type, how to recognise the bytes)
_FORMATS = {
    '.pdf':  ('PDF', 'application/pdf', (b'%PDF',)),
    '.docx': ('Word', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', (_ZIP,)),
    '.doc':  ('Word', 'application/msword', (_OLE,)),
    '.odt':  ('Word', 'application/vnd.oasis.opendocument.text', (_ZIP,)),
    '.rtf':  ('Word', 'application/rtf', (b'{\\rtf',)),
    '.xlsx': ('Excel', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', (_ZIP,)),
    '.xls':  ('Excel', 'application/vnd.ms-excel', (_OLE,)),
    '.ods':  ('Excel', 'application/vnd.oasis.opendocument.spreadsheet', (_ZIP,)),
    '.pptx': ('PowerPoint', 'application/vnd.openxmlformats-officedocument.presentationml.presentation', (_ZIP,)),
    '.ppt':  ('PowerPoint', 'application/vnd.ms-powerpoint', (_OLE,)),
    '.odp':  ('PowerPoint', 'application/vnd.oasis.opendocument.presentation', (_ZIP,)),
    '.epub': ('Book', 'application/epub+zip', (_ZIP,)),
    '.csv':  ('CSV', 'text/csv', None),
    '.txt':  ('Text', 'text/plain', None),
    '.md':   ('Markdown', 'text/markdown', None),
    '.html': ('Web page', 'text/html', None),
    '.png':  ('Image', 'image/png', (b'\x89PNG',)),
    '.jpg':  ('Image', 'image/jpeg', (b'\xff\xd8\xff',)),
    '.jpeg': ('Image', 'image/jpeg', (b'\xff\xd8\xff',)),
    '.webp': ('Image', 'image/webp', (b'RIFF',)),
    '.tif':  ('Image', 'image/tiff', (b'II*\x00', b'MM\x00*')),
    '.tiff': ('Image', 'image/tiff', (b'II*\x00', b'MM\x00*')),
}

ACCEPT = ','.join(_FORMATS)  # for <input accept="...">
TEXT_EXTENSIONS = frozenset({'.csv', '.txt', '.md', '.html'})


def extension(name: str) -> str:
    dot = (name or '').rfind('.')
    return name[dot:].lower() if dot >= 0 else ''


def label_of(name: str) -> str:
    entry = _FORMATS.get(extension(name))
    return entry[0] if entry else 'File'


def check_file(name: str, data: bytes) -> str:
    """The content type to send, or IngestError saying why not."""
    entry = _FORMATS.get(extension(name))
    if entry is None:
        raise IngestError('That file type is not supported. Upload a document '
                          '(PDF, Word, Excel, PowerPoint, CSV, text) or an image.')
    if not data:
        raise IngestError('That file is empty.')
    if len(data) > MAX_BYTES:
        raise IngestError(f'Files must be under {MAX_BYTES // (1024 * 1024)} MB.')
    _, content_type, magic = entry
    if magic is not None and not data.startswith(magic):
        raise IngestError("That file's contents do not match its name.")
    if magic is None and b'\x00' in data[:8192]:
        raise IngestError('That file is not plain text.')
    return content_type
