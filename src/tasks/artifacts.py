"""Files produced by (or attached to) a TunnelTask.

New files go to private R2 when it is configured, and to Bunny otherwise. Which
one holds a given row is read off `url`: Bunny rows carry their CDN address, R2
rows carry none — they are only ever reached through `ArtifactStore.link`.
"""
from __future__ import annotations

import ssl
import urllib.error
import urllib.request

from django.conf import settings
from django.db import models

from core import r2
from core.bunny import delete_file, slugify_filename
from core.models import BaseModel

SUMMARY_LIMIT = 2000


class TaskArtifact(BaseModel):
    """A pointer to a stored object — the blob itself never lives on the box."""

    class Kind(models.TextChoices):
        OUTCOME    = 'outcome',    'Outcome'
        ATTACHMENT = 'attachment', 'Attachment'
        LIBRARY    = 'library',    'Library'

    org    = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='artifacts')
    task   = models.ForeignKey(
        'tasks.TunnelTask', on_delete=models.CASCADE,
        null=True, blank=True, related_name='artifacts',
    )
    team   = models.ForeignKey(
        'teams.Team', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='artifacts',
    )
    person = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='artifacts',
    )

    kind          = models.CharField(max_length=20, choices=Kind.choices, default=Kind.OUTCOME)
    storage_key   = models.CharField(max_length=500)
    url           = models.URLField(max_length=500, blank=True, default='')
    summary       = models.TextField(blank=True, default='')
    content_type  = models.CharField(max_length=100, blank=True, default='')
    size          = models.PositiveIntegerField(default=0)
    original_name = models.CharField(max_length=255, blank=True, default='')

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['org', 'kind'], name='artifact_org_kind_idx'),
            models.Index(fields=['task', 'kind'], name='artifact_task_kind_idx'),
        ]

    def __str__(self):
        return self.original_name or self.storage_key


class ArtifactStore:
    """Puts bytes on Bunny and records a TaskArtifact row.

    Layout:
        {org_id}/tasks/{task_id}/{slug}
        {org_id}/teams/{team_id}/library/{slug}
        {org_id}/persons/{user_id}/{slug}
    """

    @classmethod
    def put(
        cls,
        org,
        *,
        body: bytes | str,
        filename: str,
        kind: str = TaskArtifact.Kind.OUTCOME,
        task=None,
        team=None,
        person=None,
        summary: str = '',
        content_type: str = 'text/markdown; charset=utf-8',
    ) -> TaskArtifact:
        data = body.encode('utf-8') if isinstance(body, str) else body
        key = cls._path(org, kind=kind, task=task, team=team, person=person, filename=filename)
        if r2.configured():
            r2.put(key, data, content_type)
            url = ''
        else:
            url = cls._upload(key, data, content_type)
        return TaskArtifact.objects.create(
            org=org,
            task=task,
            team=team,
            person=person,
            kind=kind,
            storage_key=key,
            url=url,
            summary=(summary or '')[:SUMMARY_LIMIT],
            content_type=content_type,
            size=len(data),
            original_name=filename,
        )

    @classmethod
    def put_task_outcome(cls, task, body: str, *, summary: str = '') -> TaskArtifact:
        text = (body or '').strip()
        return cls.put(
            task.org,
            body=text,
            filename='outcome.md',
            kind=TaskArtifact.Kind.OUTCOME,
            task=task,
            team=task.team,
            summary=(summary or text)[:SUMMARY_LIMIT],
        )

    @classmethod
    def link(cls, artifact: TaskArtifact) -> str:
        """An address the file can be fetched from right now: its public CDN
        URL on Bunny, a short-lived signed one on R2."""
        if artifact.url:
            return artifact.url
        if artifact.storage_key and r2.configured():
            return r2.presigned_url(artifact.storage_key)
        return ''

    @classmethod
    def read(cls, artifact: TaskArtifact) -> bytes:
        if artifact.url or not r2.configured():
            raise RuntimeError('Only R2-stored artifacts can be read back here.')
        return r2.get(artifact.storage_key)

    @classmethod
    def delete(cls, artifact: TaskArtifact) -> None:
        if artifact.storage_key:
            if artifact.url:
                delete_file(artifact.storage_key)
            elif r2.configured():
                r2.delete(artifact.storage_key)
        artifact.delete()

    @staticmethod
    def _path(org, *, kind, task, team, person, filename) -> str:
        safe = slugify_filename(filename)
        org_id = org.pk
        if kind == TaskArtifact.Kind.LIBRARY and team is not None:
            return f'{org_id}/teams/{team.pk}/library/{safe}'
        if person is not None and kind != TaskArtifact.Kind.OUTCOME:
            return f'{org_id}/persons/{person.pk}/{safe}'
        if task is not None:
            return f'{org_id}/tasks/{task.pk}/{safe}'
        if team is not None:
            return f'{org_id}/teams/{team.pk}/{safe}'
        return f'{org_id}/misc/{safe}'

    @staticmethod
    def _upload(object_path: str, data: bytes, content_type: str) -> str:
        endpoint = settings.BUNNY_STORAGE_ENDPOINT.rstrip('/')
        zone = settings.BUNNY_STORAGE_ZONE
        url = f'{endpoint}/{zone}/{object_path}'
        cdn_url = f'{settings.BUNNY_CDN_BASE.rstrip("/")}/{object_path}'

        req = urllib.request.Request(
            url,
            data=data,
            method='PUT',
            headers={
                'AccessKey': settings.BUNNY_ACCESS_KEY,
                'Content-Type': content_type or 'application/octet-stream',
            },
        )
        ssl_ctx = ssl._create_unverified_context() if settings.DEBUG else None
        try:
            with urllib.request.urlopen(req, context=ssl_ctx) as resp:
                if resp.status not in (200, 201):
                    raise RuntimeError(f'Bunny returned {resp.status}')
        except urllib.error.HTTPError as e:
            body = e.read().decode('utf-8', errors='replace')
            raise RuntimeError(f'Bunny {e.code}: {body}') from e
        return cdn_url
