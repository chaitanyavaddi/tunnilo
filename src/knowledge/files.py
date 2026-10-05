"""Where a source's bytes live: the private R2 bucket, laid out per org.

    {org_id}/library/{source_uuid}/{original file name}
    {org_id}/library/{source_uuid}/content.md

The original is kept so a file can be downloaded or re-read; the markdown is
what was made of it, kept beside it so the reading survives the database and
can be handed to another index later. Nothing here is ever served publicly —
downloads go through a permission check and a short-lived signed link.
"""
import uuid
from dataclasses import dataclass

from core import r2
from core.bunny import slugify_filename
from knowledge.engine import IngestError, check_file

MARKDOWN_NAME = 'content.md'


class FileRejected(IngestError):
    """Something the person did, said in words fit to show them."""


@dataclass(frozen=True)
class StoredFile:
    storage_key: str
    original_name: str
    content_type: str
    size: int


def _folder(org) -> str:
    return f'{org.pk}/library/{uuid.uuid4().hex}'


def store_original(org, upload) -> StoredFile:
    if not r2.configured():
        raise FileRejected('File uploads are not set up on this server yet.')
    name = (upload.name or 'file').strip()
    data = upload.read()
    try:
        content_type = check_file(name, data)
    except IngestError as error:
        raise FileRejected(str(error))
    key = f'{_folder(org)}/{slugify_filename(name)}'
    r2.put(key, data, content_type)
    return StoredFile(key, name[:255], content_type, len(data))


def read_original(source) -> bytes:
    return r2.get(source.storage_key)


def store_markdown(source, markdown: str) -> str:
    """Write the reading beside the original (or in a folder of its own for a
    source with no file) and return its key. Skipped without R2 — the text is
    on the row either way."""
    if not r2.configured():
        return source.markdown_key
    folder = (source.markdown_key or source.storage_key).rsplit('/', 1)[0] \
        if (source.markdown_key or source.storage_key) else _folder(source.org)
    key = f'{folder}/{MARKDOWN_NAME}'
    r2.put(key, markdown.encode('utf-8'), 'text/markdown; charset=utf-8')
    return key


def remove(*keys) -> None:
    if not r2.configured():
        return
    for key in keys:
        if key:
            r2.delete(key)
