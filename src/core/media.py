"""Files a person dropped into a document, on the box's own disk.

Deliberately not Bunny, not S3. A deployment here is one machine with a volume
attached, and an object store is a second thing to configure, a second set of
credentials to rotate, and a second way for an upload to fail — for files that
only ever need to come back to the same app that stored them.

What that costs is worth naming: media lives on the instance, so it is only as
durable as the volume it sits on, and a second web container would not see the
first one's uploads. Both are fine for one box and both stop being fine the
day there are two; see MEDIA_ROOT in settings for where to point it when that
happens.

The filename is always ours. An uploaded name is attacker-controlled text that
would otherwise decide a path on disk, and "../../" is only the most obvious
of the ways that goes wrong.
"""
import uuid
from pathlib import Path

from django.conf import settings

# What a document can hold. Anything else is refused rather than stored and
# served back later: this directory is reachable over HTTP, so what goes into
# it is decided here and not by whatever a browser happened to send.
IMAGE_TYPES = {
    'image/jpeg': '.jpg',
    'image/png': '.png',
    'image/gif': '.gif',
    'image/webp': '.webp',
}
VIDEO_TYPES = {
    'video/mp4': '.mp4',
    'video/webm': '.webm',
    'video/quicktime': '.mov',
}

IMAGE = 'image'
VIDEO = 'video'

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_VIDEO_BYTES = 50 * 1024 * 1024

# Everything this module writes lives under one directory inside MEDIA_ROOT,
# so a delete can prove a path belongs to it before unlinking anything.
UPLOADS = 'uploads'


class MediaError(Exception):
    """Something a person did, said in words fit to show them."""


class MediaStore:
    """Save an upload, hand back the URL it will be served at."""

    @staticmethod
    def kind_of(content_type: str) -> str:
        if content_type in IMAGE_TYPES:
            return IMAGE
        if content_type in VIDEO_TYPES:
            return VIDEO
        raise MediaError('That file type is not supported here.')

    @staticmethod
    def save(upload, *, folder: str) -> dict:
        """`folder` scopes one org's files apart from another's. It is slugged
        by the caller and never taken from the request."""
        kind = MediaStore.kind_of(upload.content_type or '')
        MediaStore._check_size(upload, kind)

        suffix = (IMAGE_TYPES | VIDEO_TYPES)[upload.content_type]
        name = f'{uuid.uuid4().hex}{suffix}'
        relative = Path(UPLOADS) / folder / name

        destination = MediaStore.root() / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open('wb') as out:
            for chunk in upload.chunks():
                out.write(chunk)

        return {'url': f'{settings.MEDIA_URL}{relative.as_posix()}', 'type': kind}

    @staticmethod
    def delete(url: str) -> bool:
        """Removes a file this module stored, or does nothing.

        The path is resolved and checked to be inside our own uploads
        directory before anything is unlinked. A URL arrives from a browser,
        so it is a request to delete something, not proof of what.
        """
        path = MediaStore._path_of(url)
        if path is None or not path.is_file():
            return False
        path.unlink()
        return True

    @staticmethod
    def root() -> Path:
        return Path(settings.MEDIA_ROOT)

    @staticmethod
    def _check_size(upload, kind: str) -> None:
        limit = MAX_IMAGE_BYTES if kind == IMAGE else MAX_VIDEO_BYTES
        if upload.size > limit:
            raise MediaError(f'{kind.capitalize()} must be under '
                             f'{limit // (1024 * 1024)} MB.')

    @staticmethod
    def _path_of(url: str) -> Path:
        prefix = settings.MEDIA_URL
        if not url or not url.startswith(prefix):
            return None
        uploads = (MediaStore.root() / UPLOADS).resolve()
        try:
            path = (MediaStore.root() / url[len(prefix):]).resolve()
        except OSError:
            return None
        return path if path.is_relative_to(uploads) else None
