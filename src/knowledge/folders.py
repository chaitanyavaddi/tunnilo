"""Folders in a library: creating, renaming, deleting, and filing items.

Who may shelve things follows who may add to that library: any member of a
team for the team's library, org admins for the org's. Moving an item also
needs the right to edit that item.
"""
from knowledge.models import KnowledgeSource, LibraryFolder

Kind = LibraryFolder.Kind


class FolderRefused(Exception):
    """Said to the person, in words fit to show them."""


class Folders:

    @staticmethod
    def of(org, team, kind=Kind.KNOWLEDGE):
        return LibraryFolder.objects.filter(org=org, team=team, kind=kind).order_by('name')

    @staticmethod
    def can_manage(user, org, team) -> bool:
        if team is None:
            return user.has_perm('knowledge.add_to_org_library', org)
        return user.has_perm('knowledge.add_to_team_library', team)

    @staticmethod
    def create(user, org, team, name: str, kind=Kind.KNOWLEDGE) -> LibraryFolder:
        name = (name or '').strip()[:120]
        if not name:
            raise FolderRefused('Give the folder a name.')
        if Folders.of(org, team, kind).filter(name__iexact=name).exists():
            raise FolderRefused(f'There is already a folder called "{name}".')
        return LibraryFolder.objects.create(org=org, team=team, kind=kind, name=name, created_by=user)

    @staticmethod
    def rename(folder, name: str) -> LibraryFolder:
        name = (name or '').strip()[:120]
        if not name:
            raise FolderRefused('Give the folder a name.')
        clash = Folders.of(folder.org, folder.team, folder.kind).filter(
            name__iexact=name).exclude(pk=folder.pk)
        if clash.exists():
            raise FolderRefused(f'There is already a folder called "{name}".')
        folder.name = name
        folder.save(update_fields=['name'])
        return folder

    @staticmethod
    def delete(folder) -> None:
        """What was inside goes back to the top of the library — a folder is
        only ever where things were filed, so deleting it deletes nothing else."""
        folder.delete()

    @staticmethod
    def file(source, folder) -> KnowledgeSource:
        """Put a source in a folder, or at the top of its library (folder=None).
        Refused across libraries."""
        if folder is not None and not Folders.belongs(source, folder):
            raise FolderRefused('That folder is in a different library.')
        source.folder = folder
        source.save(update_fields=['folder', 'updated_at'])
        return source

    @staticmethod
    def belongs(source, folder) -> bool:
        if folder.org_id != source.org_id or folder.kind != Kind.KNOWLEDGE:
            return False
        if source.level == KnowledgeSource.Level.ORG:
            return folder.team_id is None
        if source.level == KnowledgeSource.Level.TEAM:
            return folder.team_id == source.team_id
        return False
