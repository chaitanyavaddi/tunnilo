"""Folders over a flat list, one level deep.

A shelf a person made and the things they filed on it. The shape is built
once here and fed by whichever app owns the items — `agents` keeps AgentFolder,
because a folder belongs to the aggregate whose things it holds; what an app
shares with this module is how a tree is assembled, not a table.

One level is a rule, not an accident. A folder holds items and never another
folder, so `children` is only ever populated on a folder node and the template
that draws it never has to recurse past depth two.
"""
from dataclasses import dataclass, field


@dataclass
class Node:
    """One row in the sidebar.

    A dict would have done, and used to — but every template reading it then
    has to guess which keys exist for which kind, and a typo'd key renders as
    nothing at all rather than as an error. The kinds are closed and small
    enough to name.
    """
    key: str
    kind: str          # 'folder' | 'item' | 'person'
    label: str
    url: str = ''
    slug: str = ''
    icon: str = ''
    # Tooltip for a trailing glyph (e.g. agent visibility). Empty when unused.
    icon_title: str = ''
    badge: str = ''
    avatar_seed: str = ''
    # Where a drag can drop this, and what it is. Empty for a row that cannot
    # be picked up (a person).
    draggable: str = ''
    folder_id: int = None
    # What a folder row offers on hover. The URLs are the owning app's
    # business — core knows the shape of a tree, not the shape of a URL — so
    # they arrive already built. `add_post` is what separates making a thing
    # outright (an agent, named for you) from opening a dialog to describe it
    # (a group), which cannot be a POST because there is nothing to post yet.
    add_url: str = ''
    add_post: bool = False
    add_label: str = ''
    rename_url: str = ''
    delete_url: str = ''
    children: list = field(default_factory=list)

    @property
    def has_children(self) -> bool:
        return bool(self.children)


class FolderTree:
    """Folders first, then whatever was left loose."""

    @staticmethod
    def key_for(folder_id, prefix: str) -> str:
        """A folder's row key. Here rather than spelled out at each call site
        because the rename flow has to name a row it has not drawn yet."""
        return f'{prefix}f-{folder_id}'

    @staticmethod
    def build(folders, items, *, node_of, prefix: str, folder_node=None) -> list:
        """`folders` and `items` are already scoped to one person.

        `node_of` turns one item into a Node and `folder_node`, where given,
        does the same for a folder — that is where an app hangs its own URLs.
        `prefix` keys the folder rows apart from any other tree on the same
        page, since expand state is one shared list in the query string.
        """
        def shelf(folder):
            node = folder_node(folder) if folder_node else Node(
                key='', kind='folder', label=folder.name)
            node.key = node.key or FolderTree.key_for(folder.pk, prefix)
            node.kind, node.folder_id = 'folder', folder.pk
            return node

        shelves = {folder.pk: shelf(folder) for folder in folders}
        loose = []
        for item in items:
            node = node_of(item)
            filed = shelves.get(item.folder_id) if item.folder_id else None
            (filed.children if filed is not None else loose).append(node)
        # How much is on the shelf, so a collapsed folder still says something.
        for node in shelves.values():
            node.badge = str(len(node.children)) if node.children else ''
        return [*shelves.values(), *loose]


class PeopleTree:
    """The same thing, one level further out: who, then their shelves.

    What the "Others" tab shows — everyone on the team flat, each opening
    onto the folders and items they own.
    """

    @staticmethod
    def build(items, *, folders_of, node_of, prefix: str, label_of, seed_of) -> list:
        by_owner = {}
        for item in items:
            by_owner.setdefault(item.owner_id, []).append(item)

        people = []
        for owner_id, owned in by_owner.items():
            owner = owned[0].owner
            people.append(Node(
                key=f'{prefix}p-{owner_id or 0}',
                kind='person',
                label=label_of(owner),
                avatar_seed=seed_of(owner),
                children=FolderTree.build(
                    folders_of(owner_id), owned,
                    node_of=node_of, prefix=f'{prefix}{owner_id or 0}-'),
            ))
        people.sort(key=lambda node: node.label.lower())
        return people
