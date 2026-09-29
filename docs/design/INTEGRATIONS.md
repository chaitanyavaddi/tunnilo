# Integrations — the three-layer permission model

Boards: `docs/design/pb/*.dc.html`. Screenshots beside them. FRONTEND.md rule 9
applies — the boards are the spec.

## What an integration is

An **integration** is one Composio toolkit the organization has connected:
Gmail, Slack, Notion. It carries **tools** — the individual actions
(`GMAIL_SEND_EMAIL`). Integrations provide tools; operations use them. That is
why the org page is called Integrations and the operation editor tab stays
Tools, with each tool labelled by its source: "Send email · Gmail".

## Three layers, each narrows the one above

| Layer | Who | Decides |
|---|---|---|
| Organization | org admin, on Integrations | connects the app, which tools exist at all, each tool's default approval, which teams may use it |
| Team | team admin, on the team's Integrations | which of the org's tools are on for this team, and a *stricter* approval |
| Operation | agent owner, in the tool card | which *apps* this operation uses (default: entire app via search); optional action pins; Run as; *stricter* approval |

Two rules make it predictable:

- **Access is the intersection.** A tool is usable only where all three layers allow it.
- **Approval is the maximum.** The strictest level set by any layer wins.

Nothing below can loosen what is set above, and every locked control says where
its value came from — "Approval: Team admin · set by organization".

## Operation grain = apps (pins optional)

Org and team policy still decide which *actions* exist and are enabled. On the
operation, the durable choice is which **apps** (toolkits) the agent may use:

- **Whole app** (`OperationTool.action_slugs = null`) — default. Runtime enables
  the toolkit and `COMPOSIO_SEARCH_TOOLS`; the model discovers current action
  slugs. No 1,500-slug ACL to maintain; renames do not wipe the session.
- **Pins** (`action_slugs = [...]`) — optional tighter list. Those slugs preload
  as direct tools; search stays on so the agent can still find playbooks or
  request missing tools.

Team/org risk tags and enablement remain the hard gate. To lock down a
risky action later, disable it (or raise approval) on Integrations — do not
maintain a long pin list on every operation. Operation pins never grant more
than the team intersection allows.

## Approval ladder

`none < team_member < team_admin < org_admin`, compared by ordinal so "strictest
wins" is a `max()`. A named approver is a separate optional FK on top of a
level; it does not sit in the ladder, because "Priya" is not stricter or looser
than "Dana" — it is the same rung with a name on it.

Defaults come from risk, and risk comes from the Composio tool's own MCP
annotation tags, so the catalogue classifies itself instead of being curated by
hand:

| Tag | Risk | Default approval |
|---|---|---|
| `readOnlyHint` | Read | none |
| `destructiveHint` | Irreversible | org_admin |
| (slug matches send/reply/post/publish/share/invite/pay) | External | team_admin |
| otherwise | Write | team_member |

`openWorldHint` is on ~80% of tools and carries no signal, so it is ignored.
External cannot be derived from the tags — nothing distinguishes
`GMAIL_SEND_EMAIL` from `GMAIL_CREATE_EMAIL_DRAFT` — so it falls back to a slug
pattern. Risk is stored, not computed at render, so an org admin can correct a
misfiled tool and the correction sticks.

## Connection mode

Default is **personal**. Configure on the org Integration Connection pane.

- **Personal** — each person connects their own. A `PersonalConnection` row per
  user, and "6 of 8 connected" on the detail pane. With Run as requester the
  agent acts with the requester's own access; if they have not connected, the
  agent asks them to first. One connection is valid across every team that
  has the app available.
- **Shared** — one org account, e.g. the support inbox. One
  `Integration.connected_account_id`.

## The Composio API

`https://backend.composio.dev/api/v3`, `x-api-key: COMPOSIO_API_KEY`.

- `GET /toolkits` — 1,562 items. `{slug, name, meta:{logo, description, tools_count, categories}}`. Cursor-paged.
- `GET /toolkits/categories` — noisy: duplicated ids and mixed casing, so dedupe on `id`.
- `GET /tools?toolkit_slug=<slug>` — `{slug, name, description, tags, scopes, version}`.

The catalogue is **not** mirrored into our database wholesale. Only a connected
integration's own tools are stored, because those are the rows policy hangs off.
Browsing hits the API live and is cached per-process for a few minutes.

## Approvals page ≠ task approvals

`DECISIONS.md` §9 stands: a pending *tool call* is decided inline, in the
conversation, where the context is. The org **Approvals** page is a different
thing — access requests: "Karan asked for GitHub in Engineering", "Meera asked
to use Notion · Create a page". Those have no conversation to sit in.

## Deviations from the boards, and why

- **Topbar height.** These six boards draw 58px; the original eleven draw 50px
  and `--topbar-h` is 50. The org console sits in the same shell as every other
  page, so an 8px jump when switching context via the rail would read as a bug.
  Kept at 50.
- **Role names.** The boards say "Owner / Admin / Member". Ours are
  `OrgMember.Role` OWNER/EDITOR/VIEWER and `TeamMember.Role` ADMIN/MEMBER.
  Kept ours; the labels are presentation.

## Tokens used

Risk pills map cleanly onto existing tokens — no new colours:

| Risk | Board | Token |
|---|---|---|
| Read | `#F1F0EE` / `#67615C` | `bg-surface-muted text-muted` |
| Write | `#F3E6EF` / `#6D3B60` | `bg-accent-soft text-primary` |
| External | `#FFF1D6` / `#9A6B12` | `bg-amber-soft text-amber` |
| Irreversible | `#FBEAEA` / `#B42318` | `bg-danger-soft text-danger` |

New layout var: `--pane-w-integration: 430px` (the boards' detail pane).
