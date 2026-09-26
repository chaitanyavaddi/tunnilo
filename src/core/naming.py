"""Names for things a person made with one click.

"New agent" from a `+` menu has no name yet — the person names it on its own
page afterwards — so it needs one that is unique, obviously provisional, and
does not make them think. Finder and every file manager since has settled this:
the base name, then the base name with a number.
"""
import re


class AutoName:
    SUFFIX = re.compile(r'^(?P<base>.*?)(?: \((?P<n>\d+)\))?$')

    @staticmethod
    def unique_slug(base: str, taken) -> str:
        """`base`, or the first "base-n" nobody is using.

        A separate question from `next`, and the reason is a real collision:
        a name is renamed freely while a slug is deliberately frozen (it is
        what every link and every attachment already resolves through), so
        the two drift apart and a free name is no proof of a free slug.
        """
        used = {str(slug).strip() for slug in taken}
        if base not in used:
            return base
        number = 2
        while f'{base}-{number}' in used:
            number += 1
        return f'{base}-{number}'

    @staticmethod
    def next(base: str, taken) -> str:
        """`base`, or the first "base (n)" nobody is using.

        Counts from the names already taken rather than from how many exist,
        so deleting "New agent (2)" hands that name back instead of leaving a
        permanent hole.
        """
        used = {str(name).strip() for name in taken}
        if base not in used:
            return base
        number = 1
        while f'{base} ({number})' in used:
            number += 1
        return f'{base} ({number})'
