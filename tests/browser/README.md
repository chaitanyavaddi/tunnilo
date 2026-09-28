# Browser flows

Drives the real app in a real browser. Not a substitute for `manage.py test` —
a complement to it, and the reason is empirical: the rebuild shipped eight
bugs that a green suite and a 200 on every route did not catch, because they
all lived in the space between a rendered page and a working one.

    pip install playwright && playwright install chromium
    ./manage.py runserver 8000 &
    ./manage.py qcluster &            # only for agents.py
    SP=/tmp/flow python tests/browser/flows.py

`SP` is where screenshots land. `agents.py` makes real LLM calls.

What each covers:

| File | Flow |
|---|---|
| `flows.py` | sign in, create a team, switch to it, create an agent, configure it, add an operation, publish |
| `agents.py` | create a task, pick agents, coordination notes, and wait for the agent to actually answer |
| `controls.py` | every menu in the sidebar and rail opens AND does what it says |

## Why this exists

Every one of these was green in the unit suite and 200 on the route:

- a view asking for a permission the rules never defined (silent 403 on every write)
- htmx 4 event names and request shape (CSRF never attached; every POST 403'd)
- htmx not inheriting request verbs (controls that fired nothing)
- cotton not chaining `{{ attrs }}` into a nested component (fields that never saved)
- a stale `select_related` on the worker path (tasks stuck In Queue forever)
- four buttons with no behaviour attached at all (the team switcher, the
  AGENTS +, Create new, the rail's add-team tile) — they rendered perfectly
  and did nothing

A status code tells you the server did not crash. It does not tell you the
button did anything.
