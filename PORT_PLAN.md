# Tunnilo frontend port plan

How to get from the current UI to the one described in `docs/design/FRONTEND.md`
and `docs/design/DECISIONS.md`. Nothing here is built yet — this is the order of
work, the exact shape of the target, and the model changes the new screens need.

Sources of truth, in precedence order: **decisions taken** (section 2 — these
override the design docs where they differ), then `docs/design/DECISIONS.md`
(product), then `docs/design/FRONTEND.md` (structure and rules), then
`docs/design/boards/*.dc.html` (exact sizes, spacing and copy), with
`docs/design/screenshots/*.png` for visual comparison.

## Contents
1. Before you delete anything
2. Decisions taken
3. What the rebuild inherits
4. Cotton and asset setup
5. Target folder structure
6. What gets deleted
7. Model changes
8. Removing agent groups
9. Build order

---

## 1. Before you delete anything

**This directory is not a git repository.** `git status` fails here, so there is no
undo for the deletions in section 6. Run `git init`, commit the tree as-is, and
branch before the first `rm`. Everything below assumes that has happened.

**Assumption: `db.sqlite3` is disposable.** Every app has only 1–3 migrations, so
the cheapest path is to delete all migration files, regenerate one initial migration
per app, drop the sqlite file and re-seed with `python manage.py seed_platform` and
`python manage.py seed_builtin_tools`. Say so now if any environment holds data
worth keeping — the alternative is a long chain of `RemoveField`/`AddField`
migrations plus data migrations for the visibility and status enum changes.

---

## 2. Decisions taken

These were settled before the plan was written. Where they differ from
`docs/design/FRONTEND.md`, **they win**, and the rest of this document already
reflects them.

### 2.1 `hx-live`, not Alpine — FRONTEND.md rule 7 is amended

FRONTEND.md rule 7 specifies Alpine for local state and lists
`static/js/alpine/{tabs,menu,dropdown,modal,autosave}.js`. **We are staying on
htmx 4 + the `hx-live` extension**, which is what the current shell already uses
and why it has no second framework on the page
([app.html:44-58](templates/cotton/components/layouts/app.html#L44-L58)).

Read rule 7 as: *`hx-live` bindings for local state (tabs, menus, dropdowns,
modals, accordions); HTMX for server actions (autosave, approve/decline, load the
task pane, reorder routine steps). Every HTMX endpoint returns a template from
`partials/`.*

Nothing about the component tree changes — only where the state lives. Every
primitive and component below is written with `hx-live:<attr>` expressions and
`hx-on:` handlers reading and writing `data-*` attributes, classes and properties,
in the same shape as
[partials/tasks/schedule_form.html:35-54](templates/partials/tasks/schedule_form.html#L35-L54)
does today. There is no `static/js/alpine/` directory.

### 2.2 The new tokens are the default theme; org customization comes later

`docs/design/tokens.css` becomes the palette. Org settings is not built yet, so
nothing is customizable in this port — but the theming hook stays, so that when
org settings lands it only has to write values, not re-architect the CSS.

Concretely:

- The new token values become the **defaults in `src/tunnel/settings/base.py`**
  (the `BRAND_*` block at lines 326-336), replacing the current terracotta set.
- A **small themeable subset** is injected per-request as CSS custom properties;
  everything else in `tokens.css` is fixed. The themeable seven are the plum
  family: `--color-frame`, `--color-on-frame`, `--color-primary`,
  `--color-primary-hover`, `--color-accent`, `--color-accent-soft`,
  `--color-accent-soft-border`.
- **Not themeable, ever:** the neutrals, and the three semantic tints. DECISIONS §9
  is explicit that ivory (`#FFFFF3`, "Tunnilo proposes, you decide"), light plum
  ("where you are") and amber ("something is wrong") are never swapped — so ivory
  and amber are not brand colours and must not be exposed to a tenant.
- `core.context_processors.brand` is **kept**, trimmed to emit that subset.

### 2.3 The screens with no board get rebuilt from the design language

Login, signup, forgot/reset password, the 403/404 pages, teams, the Library,
channels, settings, notifications, the org console and the platform/provisioning
admin pages have no board. **Build them anyway**, deriving the layout from the
screenshots and the rules in DECISIONS §11 (entity page layout, tables at
48/34/52px, property panes, one primary button per view, sentence-case copy). They
are phased in section 9 alongside the board-driven screens.

### 2.4 Groups are gone; tasks carry the agents; routines are chains of tasks

Confirmed and extended beyond DECISIONS §4:

- **Every new Slack thread is a new task.** No group channels, no thread trees.
- **A task has a chat box.** The conversation about the work lives on the task.
- **A task is assigned to one or more agents**, either by the user directly or by
  the task manager *if the user has not assigned it*. Routing is the fallback, not
  the default path.
- **A routine is a set of tasks executed sequentially, on a schedule.** Each task
  in a routine can be assigned to a different agent. A routine step is a task
  template; a run instantiates it as a real task in the run's thread.

This settles the `task.agent` question: the single FK is replaced by a
many-to-many, with no "primary agent" field beside it. See 7.5.

---

## 3. What the rebuild inherits

Useful state that survives the port:

- **django-cotton is already wired.** `django_cotton` is first in `INSTALLED_APPS`
  ([base.py:14](src/tunnel/settings/base.py#L14)); the single `DjangoTemplates`
  backend has `DIRS = [BASE_DIR / "templates"]`
  ([base.py:109-131](src/tunnel/settings/base.py#L109-L131)). `COTTON_DIR` is unset,
  so it defaults to `cotton` — which is exactly what FRONTEND.md's
  `templates/cotton/` expects. **No settings change is needed for cotton itself.**
- **There is no Jinja2 backend and no `jinja2` dependency.** FRONTEND.md's "remove
  Jinja2 if no longer needed" is already satisfied; nothing to do.
- **htmx 4 + `hx-sse` + `hx-live` are already loaded and pinned**
  ([app.html:56-58](templates/cotton/components/layouts/app.html#L56-L58)). Per 2.1
  this is the target stack, so the script block carries over as-is.
- **Tailwind v4 is already the build.** `@tailwindcss/cli@^4.3.3` in
  [package.json](package.json), so `docs/design/tailwind-theme.css` drops in as
  `@theme` without a v3 translation.
- **The backend is cleanly layered.** Services, rules, events and the import-linter
  contracts in [pyproject.toml](pyproject.toml) are not UI. Keep all of it.
- **`engine.frames.CrewSpec`** already lets a caller hand the engine "these agents,
  this process, this manager" without any group row
  ([frames.py:121-140](src/engine/frames.py#L121-L140)). This is what makes section 8
  possible without touching the engine.
- **`python manage.py check_templates`** exists in
  [core/management/commands/](src/core/management/commands/check_templates.py) — run it
  after every deletion pass.

Things that still need replacing:

- **`core.svg_icons.ICONS`** is Lucide at a 24×24 viewBox, stroke-width 2. Every
  board icon is a 20×20 viewBox at stroke-width 1.6 (`svg.i` in each board's
  `<helmet>`). The existing dict cannot be reused as-is.
- **`core.templatetags.ui`** is registered as a template builtin and is mostly
  old-UI-specific (`NAV_LINK_BASE`, `nav_link_class`, `agent_team_label`,
  `skill_filter_label`). It needs trimming, not porting.
- **The current stylesheet derives ~30 values from four brand hues** via
  `color-mix()` in [static/css/input.css](static/css/input.css). The new palette is
  a flat token list. The derivation machinery goes; the four-colour input shrinks to
  the themeable seven of 2.2.

---

## 4. Cotton and asset setup

### 4.1 Settings

`src/tunnel/settings/base.py`:

- Leave `INSTALLED_APPS` and the `TEMPLATES` backend alone — both are already right.
- Rewrite the `BRAND_*` block (lines 326-336) to the themeable seven from 2.2, with
  the plum values from `docs/design/tokens.css` as defaults. `BRAND_SOFT` /
  `BRAND_SECONDARY` / `BRAND_BACKGROUND` do not survive as concepts — the new
  palette has no single "soft" or "background" hue driving a greyscale.
- Set `BRAND_FONT_URL` / `BRAND_FONT_FAMILY` to Inter (the tokens say
  `Inter, system-ui, -apple-system, "Segoe UI", sans-serif`); today it is Geist.
- Keep `core.context_processors.brand` in `context_processors`, trimmed to the seven.
- Remove `core.context_processors.sidebar` and rewrite it (section 8): it currently
  imports `AgentGroupService` and publishes `sidebar_group_count`, and DECISIONS §3
  says there is no GROUPS section.
- Keep `"builtins": ["django.templatetags.static", "core.templatetags.ui"]`, but see
  4.4 for what stays inside `ui`.
- Add a feature-flag dict for the keep-current loop (DECISIONS §12):
  ```python
  FEATURES = {"keep_current_loop": False}
  ```
  and a context processor so the entry points can be hidden while the models exist.

`pyproject.toml`: drop `django-cotton-ui>=0.3.2`. It is a declared dependency, is not
in `INSTALLED_APPS`, and has zero usages in `templates/` — a third-party component
library would only collide with the primitives we are about to write.

### 4.2 `templates/base.html`

FRONTEND.md puts `<html>`, `<head>`, fonts and asset includes in `templates/base.html`
with `{% block body %}`. Today that markup lives inside a cotton component
(`cotton/components/layouts/app.html`), which is why there is no `base.html` at all.
The new split:

- `templates/base.html` — doctype, head, Inter, `tokens.css` + `output.css`, the
  themeable-seven `<style>` block, the htmx 4 + `hx-sse` + `hx-live` scripts,
  `{% block head %}`, `{% block body %}`, `{% block scripts %}`.
- `templates/cotton/layouts/app_shell.html` — frame, rail and white panel only, with
  `sidebar`, `main` and `pane` slots. No `<html>`.

Pages in `templates/pages/` `{% extends "base.html" %}` and put
`<c-layouts.app-shell>` inside `{% block body %}`.

### 4.3 CSS

- `static/css/tokens.css` — copy `docs/design/tokens.css` verbatim, then change the
  themeable seven to read through a per-org custom property with the token as
  fallback: `--color-primary: var(--brand-primary, #6D3B60);`. That one edit is the
  whole of the org-settings hook from 2.2. The file also carries the shell
  measurements (`--rail-w`, `--sidebar-w`, `--pane-w-agent`, `--row-h`,
  `--card-head-h`) that the Tailwind theme does not.
- `static/css/app.css` — `@import "tailwindcss";` then the `@theme` block from
  `docs/design/tailwind-theme.css` verbatim. Add explicit source globs so the v4
  scanner sees the templates regardless of where the entry file sits:
  ```css
  @source "../../templates";
  @source "../../src";
  ```
- `static/css/components.css` — only what utilities cannot express: the
  `role="switch"` track/thumb, `<details>` marker reset, and the focus ring.
- Update `package.json` scripts to build from `static/css/app.css`. Delete
  `static/css/input.css` and the generated `static/css/output.css`.

Note `--spacing: 4px` in the theme: Tailwind's numeric spacing scale becomes
4px-based, so `p-5` is the boards' 20px and `px-6` their 24px. The page padding rule
in FRONTEND.md ("20px 24px") is `py-5 px-6`, not an arbitrary value.

### 4.4 Icons and template tags

The `<c-primitives.icon>` primitive needs a new path table matching the boards:
20×20 viewBox, `fill:none`, `stroke:currentColor`, `stroke-width:1.6`, round caps
and joins. Lift the paths from the boards (every board's `<helmet>` defines `svg.i`
identically, and the icons are inline in the markup) into a new `src/core/icons.py`,
then render from the primitive. Delete `src/core/svg_icons.py` and the `svg_icon` /
`svg_icon_duo` tags once nothing references them.

Trim `src/core/templatetags/ui.py` to what the new UI actually uses:

| Keep | Delete |
|---|---|
| `markdown` (agent replies) | `agent_avatar_url`, `agent_avatar_params` (DiceBear — boards use a fixed agent mark) |
| `qs_set`, `qs_toggle`, `in_set` (sidebar/tab state in the URL) | `NAV_LINK_BASE`, `_nav_item_class`, `nav_link_class`, `nav_item_class` |
| `eq`, `is_current` | `skill_filter_label`, `agent_team_label` (old mock filters) |
| `operation_refs_json` (the `{{ }}` picker data source) | `svg_icon`, `svg_icon_duo` (replaced by the icon primitive) |
| | `email_initial`, `email_local` — fold into the `avatar` primitive |

Also delete `src/core/avatars.py` along with the avatar tags.

### 4.5 JS

Per 2.1 there is no Alpine and no `static/js/alpine/`. What remains:

- `static/js/app.js` — htmx configuration, the CSRF header hook, and the global
  `hx-on:` helpers the shell needs. Small.
- **A rich-text editor for the instructions page.** The Operation editor is a single
  rich-text surface with a toolbar (Heading, Bold, Italic, List, Link, Image,
  `{{ }}` reference, Help write instructions), and that is genuinely beyond
  `hx-live`. The current app loads Quill for exactly this and pulls it in through the
  layout's `head` slot rather than on every page
  ([app.html:4-7](templates/cotton/components/layouts/app.html#L4-L7)) — keep that
  arrangement: `base.html` gets a `{% block head %}`, and only
  `pages/operations/editor.html` fills it.
- The `{{ }}` reference picker. Read `static/js/operation-editor.js` before
  rewriting — it already implements the picker and the chip serialisation that
  `features/operations/reference_picker.html` needs — then delete it.

All six existing files in `static/js/` go (`agent-identity.js`,
`operation-editor.js`, `agent-chat.js`, `sidebar-tree.js`, `group-editor.js`,
`dashboard-settings.js`).

---

## 5. Target folder structure

As FRONTEND.md specifies, with the `static/js/` amendment from 2.1. Reproduced here
as the build checklist; tick components off as they land in the gallery.

```
templates/
├── base.html
├── cotton/
│   ├── primitives/
│   │   icon · button · icon_button · pill · count_chip · status_dot · avatar
│   │   agent_mark · switch · input · textarea · select · kbd · divider · spinner
│   ├── components/
│   │   ├── common/
│   │   │   card · stat_card · tabs · tab · menu · menu_item · dropdown · modal
│   │   │   empty_state · breadcrumb · search_field · segmented · ivory_card · news_card
│   │   ├── table/    table · head · row · cell_two_line
│   │   ├── form/     prop_row · textarea_row · section_label
│   │   ├── chat/     message · tool_call · approval_card · day_divider · composer
│   │   └── timeline/ item
│   ├── layouts/
│   │   app_shell · rail · sidebar · sidebar_nav_item · sidebar_folder · sidebar_agent
│   │   topbar · page_content · right_pane
│   └── features/
│       ├── agents/     agent_header · agent_stats · operations_card · operation_row
│       │               recent_runs_card · config_pane · test_chat_pane · activity_pane
│       │               session_detail
│       ├── operations/ editor_header · when_to_use · instructions_editor · reference_chip
│       │               reference_picker · tool_card · operation_pane · checks
│       ├── tasks/      task_toolbar · task_section · task_row · task_pane · task_properties
│       │               suggestion_card · create_modal · coordination_notes
│       │               kanban_column · kanban_card
│       ├── routines/   routine_list_item · routine_header · flow_trigger · flow_step
│       │               flow_connector · flow_finish · schedule_pane · run_row
│       └── home/       brief_card · next_up_card · agents_card · lately_card
├── pages/
│   home/index · tasks/list · tasks/board · routines/detail · agents/detail
│   operations/editor · ui/gallery
│   auth/{login,signup,forgot_password,reset_password}  errors/{403,404}
│   teams/… · library/… · channels/… · settings/… · notifications/… · console/…
└── partials/
    agents/_config_field · agents/_operation_row · tasks/_row · tasks/_pane
    approvals/_card · routines/_step

static/
├── css/  tokens.css · app.css · components.css
├── js/   app.js            (no alpine/ — see 2.1)
└── fonts/  (or Google Fonts in base.html)
```

Tag names follow the folders: `cotton/features/agents/operation_row.html` is
`<c-features.agents.operation-row>`; `cotton/layouts/app_shell.html` is
`<c-layouts.app-shell>`.

Note the structural differences from today, which are the reason this is a rebuild
rather than a move: layouts become their own top-level cotton folder (today the shell
is `components/layouts/app.html` and contains the `<html>`); domain components move
under `features/<domain>/`; `partials/` files gain a leading underscore.

Two things FRONTEND.md's tree does not name but every screen needs — add them under
`components/common/`: a `topbar_actions` grouping if the topbar right slot gets
unwieldy, and a `status_section_header` for the Tasks list's five fixed sections.
Anything else you reach for, add to the gallery first (rule 6).

---

## 6. What gets deleted

### Templates — everything except `templates/emails/`

All 16 `cotton/primitives/*`, all 62 `cotton/components/*`, all 30 `pages/*`, all
28 `partials/*`. Keep `templates/emails/password_reset.html` and
`templates/emails/welcome.html` — transactional mail, not app UI, and no board
replaces them.

Per 2.3 the board-less pages are rebuilt rather than dropped, but they are rebuilt
from scratch on the new tokens — none of the old markup is ported.

### Static

`static/css/input.css`, `static/css/output.css`, and all six files in `static/js/`.

### Python — delete outright

| File | Why |
|---|---|
| `src/agents/groups.py` | `AgentGroupService` — the concept is gone |
| `src/agents/group_views.py` | group screens |
| `src/agents/rail.py` | sidebar context for the old tree |
| `src/agents/overview.py` | old agent page stat/overview builder |
| `src/agents/properties.py` | old property-pane builder |
| `src/core/svg_icons.py`, `src/core/avatars.py` | replaced by the icon primitive and the agent mark |
| `src/flows/views.py`, `src/flows/urls.py` | Pipeline screens, replaced by Routines |

### Python — rewrite against the new pages

`src/agents/views.py` (520 lines), `src/agents/operations.py`,
`src/tasks/views.py` (324), `src/chats/views.py` (261),
`src/dashboard/views.py` (323), `src/core/context_processors.py`,
`src/core/templatetags/ui.py`.

FRONTEND.md rule 3 is the constraint: views call services that return plain
dataclasses or dicts, pages pass them down as props, components never touch the
request or the ORM. Most of what is in those view files today is context assembly
that should move into the app's `service.py`.

---

## 7. Model changes

### 7.1 `agents.Agent`

| Change | Detail |
|---|---|
| `Status` | Collapse `draft/active/inactive/archived` → `DRAFT`, `LIVE`, `ARCHIVED`. DECISIONS §5 has exactly two live states plus Publish/Unpublish. Update `AgentQuerySet.assignable()`, `is_active`, `activate/deactivate` → `publish/unpublish`, and `PlatformDefaults._agent_from` which sets `Status.ACTIVE`. |
| `Visibility` | Add a third value: `PRIVATE`, `TEAM`, `ORGANIZATION`. Data-migrate `public` → `organization`. `visible_to()` grows a team-membership clause. |
| `approvals_default` | New. Choices `never` / `sensitive` / `always`, default `sensitive` ("Ask for sensitive actions" in the Config pane). |
| Slack fields | New: the "Answers in" channel chips, `slack_direct_messages` bool default True, `slack_reply_without_mention` bool default False. Model the channels as a `ChannelSubscription` row (connection + platform channel id + agent) rather than a Slack-shaped JSON column, so the Teams/WhatsApp/Telegram work DECISIONS §12 anticipates slots in behind the same interface. |
| `goal_html`, `backstory_html` | **Drop.** The Config pane's PROFILE section is plain 3-line textareas, not a rich editor. Remove the HTML→text derivation in `AgentService.autosave_identity` with them. |
| `avatar` | **Drop.** Boards use the fixed robot agent-mark tile at 18/32/44px, never a per-agent image. |
| CrewAI knobs | `allow_delegation`, `memory_enabled`, `max_iter`, `max_rpm`, `max_execution_time`, `verbose`, `cache_enabled`, `respect_context_window`, `multimodal`, `reasoning`, `llm_temperature`, `llm_max_tokens`, `is_favorite` — **keep the columns, drop them from the UI**. The Config pane shows only Model, Visibility and Approvals default. Confirm which the engine actually reads before removing any. |

`AgentFolder`: keep. Widen `unique_together` from `('owner', 'name')` to
`('team', 'owner', 'name')` — folders are shown per team in the sidebar.

### 7.2 `agents.Operation`

- Keep `name`, `slug`, `description` (this is the "when to use" line), `skill`,
  `tools`, `knowledge_sources`, `is_enabled`, `order`.
- Add `typical_manual_minutes` (nullable int). This is the per-operation estimate
  the Home brief's "saved you about X" clause needs. DECISIONS §10: while it is
  null, **hide the clause** rather than invent a number.
- References (`{{ }}` picks) stay encoded in `skill.body_html` as marked spans, not
  in a side table — one source of truth, so "Used N× in instructions" can never
  disagree with the prose. `operation_refs_json` already feeds the picker; the
  counts on each tool card are derived by parsing the body.

### 7.3 `agents.OperationTool`

The tool card in the Operation editor's right pane needs per-operation config that
the through-model does not carry today:

- `is_enabled` bool (the card's on/off)
- `run_as` — `REQUESTER` (default, "using their access") / `AGENT`
- `approval` — `NONE` (default) / `OWNER` / `PERSON`
- `approver` FK to user, nullable, used when `approval == PERSON`

### 7.4 `agents.AgentGroup`, `AgentGroupAgent` — delete

Section 8.

### 7.5 `tasks.TunnelTask`

Per 2.4:

- **Remove `group`** (FK to `agents.AgentGroup`).
- **Replace `agent` with a many-to-many**, with no "primary agent" field beside it.
  Add `agents = M2M('agents.Agent', through='TaskAgent')` and drop the single FK.
  There are ~34 `task.agent` / `.agent_id` call sites across `flows`,
  `orchestration` and `chats` — budget for that; it is the largest mechanical part
  of this port. `Chat.agent` follows the rule the old group path used: null when
  several agents are on the task, so every reply names its own speaker.
- Add `coordination_notes` TextField — the per-task instructions appended to the
  task manager's prompt when two or more agents are chosen (DECISIONS §4, §7).
- **Routing becomes the fallback.** `RoutingStep.applies_to` currently fires when
  `task.agent_id is None and task.group_id is None`; it becomes "no agents assigned
  yet". A task the user assigned is never re-routed.
- Update `assignee_label`: agent name / "N agents" / "Routing…" / "Unassigned".
- `TunnelTaskService.route_to_group` → `route_to_agents(task, agents, notes=...)`.
- Statuses already match the design exactly (`in_queue`, `in_progress`,
  `need_human`, `success` labelled "Done", `failed`) — no change.
- One Slack thread is already one task: the `unique_task_per_thread` constraint on
  `(org, platform_channel_id, source_thread_key)` is exactly the rule in 2.4 — no
  change needed, it just stops being one of several paths.
- Repeat scheduling already exists (`schedule_kind` … `next_run_at`) — no change.
- Add nullable `routine_run` and `routine_step` FKs (see 7.7): a routine step's
  execution *is* a task.
- Add `ROUTINE` to `core.conversation.Origin` so a routine-born task is
  distinguishable from a Slack-born or app-born one in the Activity filters.

### 7.6 Approvals — new

Nothing in the codebase implements approvals today (`grep -i approval src/` returns
nothing), and they appear in four places: the task chat, the agent test chat, the
Home brief's last clause, and the Next up card. New model:

```
ApprovalRequest
  org, task (null), chat, run (null), operation (null), tool (null)
  requested_by_agent FK, requested_of FK(user)
  action_summary, payload JSON
  status: pending | approved | declined
  decided_by, decided_at
```

It renders inline in a transcript, so `core.conversation.MessageKind` needs an
`APPROVAL` member and the chat message list needs to resolve it to
`<c-components.chat.approval-card>`. Put the model in `tasks` or a small new
`approvals` app — either way it is an entity app and must not import `dashboard`,
`authentication`, `orchestration` or `provisioning` (import-linter contract 1).

### 7.7 Routines — new, replacing `flows.Pipeline`

Per 2.4: a routine is a set of tasks executed sequentially on a schedule, each
assignable to a different agent. A **step is a task template**; a **run instantiates
each step as a real `TunnelTask`** in the run's thread, in order, with each step's
output feeding the next (DECISIONS §8).

`flows.Pipeline` / `PipelineStep` / `PipelineStepTrigger` is a different thing — a
CrewAI flow graph with `@start`/`@listen`/`@router`, trigger edges and and/or
combinators, no schedule and no run history. It is referenced nowhere outside the
`flows` app's own views and templates, so delete the Pipeline family outright.

```
Routine       org, team, name, slug, description, owner FK
              status: active | paused
              schedule_kind/time/weekday/day_of_month/timezone/cron_expression/next_run_at
                (reuse tasks.schedule.CronExpression — same compile step,
                 same django-q2 cron registration as a repeating task)
              post_connection FK(channels.ChannelConnection), post_channel_id
                ("Runs start a thread in #content")

RoutineStep   routine, order, title, instructions
              agent FK  — exactly one, never a group (DECISIONS §4, §8)
              produces          ("Produces <output name>")
              escalates_to FK(user), null  ("If stuck, asks <person>")

RoutineRun    routine, status, started_by, started_at, finished_at
              platform_channel_id, thread_key   (the Slack thread the run opened)
```

The runner: on schedule, create a `RoutineRun`, open one thread, then walk the steps
in `order` creating a `TunnelTask` per step (`routine_run`, `routine_step`,
`origin=ROUTINE`, `agents=[step.agent]`), each starting only once its predecessor
settles and carrying the predecessor's output as its input. The existing re-entrant
`TaskFlow` already moves one task; the routine runner sits above it and decides when
to make the next one.

**Keep `flows/runtime.py`, `commands.py`, `claim.py`, `deliberation.py`** — that is
the task lifecycle (`TaskFlow`, `FlowClaim`, `CrewRun`), which is not the Pipeline
and is load-bearing. Only the Pipeline models and their views/urls go. Put Routine in
a new `routines` app (rather than reusing `flows`) to keep the naming honest; add it
to `INSTALLED_APPS` and to the import-linter entity-app list.

### 7.8 `chats.ChatRun` — the Activity tab's "session"

The Agent Activity pane lists WHEN / SOURCE / STARTED BY / OPERATION / STATUS and
filters on status, source, operation and date range. `ChatRun` has when, started_by
and status; it needs:

- `operation` FK, nullable — which operation the run used
- `source` — `slack` / `routine` / `test` / `app`

`ChatRunEvent` already covers the step timeline (status changes, tool calls,
errors); the session detail joins it with the transcript and any `ApprovalRequest`.

### 7.9 `events.Event`

- Remove the `group` FK ([events/models.py:28](src/events/models.py#L28)) and the
  `group_id` plumbing in `events/envelope.py:25,31,42` and `events/recorder.py:34`.
- Remove the `GROUP_*` and `MEMBER_*` members of `events.catalogue.EventType`
  (lines 17-21 and their icon entries at 45-49) and the `GroupEvents` class in
  `src/chats/events.py:37-79`.
- Add a nullable `routine` FK so routine runs appear in Home's "Lately" feed.

### 7.10 Suggested updates — built, flagged off

DECISIONS §12 asks for the model and the review flow now, with the entry points
hidden behind `FEATURES["keep_current_loop"]`:

```
SuggestedUpdate  operation FK, source (channel/thread ref), diff_html,
                 status: pending | accepted | dismissed, created_at, decided_by
```

No route, no nav item, no chip while the flag is off.

### 7.11 Not to be built

DECISIONS §13: no lead-agent interview onboarding (`DemoInterview`) — no models,
no routes, no screens. No marketing site pages. No dark theme; the rail toggle
stays a placeholder.

---

## 8. Removing agent groups

DECISIONS §4 removes groups entirely: no model, no page, no sidebar section, no
group chip on routine steps, no group activity in Home. The catch is that
`AgentGroup` is not only a user-facing concept — **the platform uses internal group
rows as the vehicle for its own crews**, so this cannot be done by deleting the
model and fixing imports.

### 8.1 The internal uses that need a replacement first

1. **The routing crew.** `PlatformDefaults.routing_roster`
   ([defaults.py:145-173](src/provisioning/defaults.py#L145-L173)) creates a
   per-user internal group holding the Task Manager plus a manager for every team
   the requester is on. `TaskRoutingCrew` runs it.
   **Replacement:** build the spec directly, no row —
   `CrewSpec(agents=(*team_managers,), process=HIERARCHICAL, manager_agent=task_manager)`.
   `engine.frames.CrewSpec` already accepts exactly this, and the engine never knew
   about `AgentGroup` in the first place.
2. **The introductions panel.** `PlatformDefaults.introduction_group`
   ([defaults.py:90-128](src/provisioning/defaults.py#L90-L128)) exists because
   routing needed somewhere to send a request when the answer is "introduce
   yourselves". Same replacement: assemble the managers into a `CrewSpec` at call
   time. Delete `blueprints.INTRODUCTION_GROUP_SLUG`, `is_introduction_group` and
   `_sync_roster`.
3. **Routing to a group as an outcome.** `RoutingStep`
   ([routing.py:70-90](src/orchestration/routing.py#L70-L90)) binds a task to either
   an agent or a group.
   **Replacement, per 2.4:** the outcomes become one agent, several agents (with
   coordination notes), or nobody — and "nobody" is what renders the ivory
   "Task manager suggestion" card in the task pane (DECISIONS §7). Routing only runs
   at all when the user left the task unassigned.

Do 8.1 **before** 8.2. Deleting the model first breaks routing.

### 8.2 Full removal checklist

Models and services
- `src/agents/models.py:237-295` — `AgentGroupQuerySet`, `AgentGroup`, `AgentGroupAgent`
- `src/agents/groups.py` — whole file
- `src/agents/group_views.py` — whole file
- `src/agents/urls.py:21-26` — the six `groups/…` routes
- `src/agents/admin.py:4,19-20,39-45` — inline, admin class, import

Agents app leftovers
- `src/agents/overview.py:116-118` — `AgentOverview.groups`
- `src/agents/views.py:116,127` — the `agent_groups` context key
- `src/agents/properties.py:61-62` — the `group_memberships` comment/branch

Sidebar
- `src/core/context_processors.py:83,93` — the `AgentGroupService` import and
  `sidebar_group_count`

Tasks
- `src/tasks/models.py:47` — the `group` FK; `assignee_label`
- `src/tasks/service.py:72-81` — `route_to_group`
- `src/tasks/tests.py:93-98`

Flows
- `src/flows/models.py:60` — `PipelineStep.group` (the whole Pipeline family goes anyway, 7.7)
- `src/flows/views.py:6,59` — the `groups` context
- `src/flows/runtime.py` — `FlowContext.group`; `src/flows/deliberation.py` — `CrewRun(group=…)`

Events
- `src/events/models.py:28`, `src/events/recorder.py:34`, `src/events/envelope.py:25,31,42`
- `src/chats/events.py:37-79` — `GroupEvents`
- `src/events/catalogue.py:17-21,45-49` — `GROUP_*` / `MEMBER_*` event types and icons

Orchestration
- `src/orchestration/routing.py` — the whole group branch (`_bind`, `_name_of`, `_announce`)
- `src/orchestration/crews/base.py:135-155` — `GroupCrew`
- `src/orchestration/crews/directory.py:12,75` and its "Groups — a whole roster…" block
- `src/orchestration/crews/roster.py:9,111` — `Targets.add_groups`, `Rosters.elsewhere`
- `src/orchestration/tools/manager_tools.py:13,82,99` — the roster tool's Groups lines
- `src/orchestration/tests.py:103-104`

Provisioning
- `src/provisioning/defaults.py:3-4,90-134,145-173,198-203` — per 8.1
- `src/provisioning/blueprints.py:99,121,180-182,200,210,275` — **prompt text**. The
  Task Manager's routing skill currently tells the model it may return
  `{"target": "agent" | "group" | "none"}` and to "pick a group when the work plainly
  needs several agents". Rewrite to: one agent, a list of agents plus coordination
  notes, or none. Easy to miss, and a stale prompt will keep asking for groups long
  after the model is gone.

Comments only (no behaviour)
- `src/engine/frames.py:127`, `src/chats/urls.py:4`, `src/agents/models.py:1-10`
  docstring, the `chats` note in `pyproject.toml`'s import-linter contract

Templates and JS
- `templates/pages/groups/`, `templates/partials/groups/roster.html`,
  `static/js/group-editor.js` — all covered by the section 6 purge

Tests
- `src/agents/tests.py:9,146,154-193`

---

## 9. Build order

Each phase ends somewhere real: the app boots, `check_templates` passes, and the
gallery renders. Verify every board-driven screen against its screenshot at
1440×900 before moving on (FRONTEND.md rule 9).

**Phase 0 — safety net and scaffolding**
`git init` and commit. Rewrite the `BRAND_*` settings block and add `FEATURES`. Copy
`tokens.css` (with the themeable-seven indirection), write `app.css` with the
`@theme` block, update the package.json scripts, write `base.html`. Nothing is
deleted yet.

**Phase 1 — the purge**
Delete templates, static CSS/JS and the Python files in section 6. Stand up
`pages/ui/gallery.html` as the only route that renders. Run `check_templates`.

**Phase 2 — primitives**
All 15 primitives, each with every variant in the gallery. `icon` first — the new
20×20 / 1.6-stroke set — because every other primitive uses it. Local state is
`hx-live` from here on (2.1).

**Phase 3 — components and layouts**
`common/`, `table/`, `form/`, `chat/`, `timeline/`, then `layouts/`. The shell
(`app_shell`, `rail`, `sidebar`, `topbar`, `page_content`, `right_pane`) is built
from the **AgentDetails** board per DECISIONS §14, with the sidebar's GROUPS section
already absent. Gallery entries for all of them.

**Phase 4 — the way back in**
Auth pages (login, signup, forgot/reset password) and the 403/404 pages, rebuilt per
2.3 from the tokens and the new primitives. Short phase, but the app is unusable
without it and everything after this wants a real login.

**Phase 5 — model changes, part 1: groups**
Section 8, in order: internal-crew replacements (8.1), then the removal checklist
(8.2). Regenerate migrations, reset the dev DB, re-seed. Tests green before moving
on — this phase touches routing, and routing is what makes every other screen have
data.

**Phase 6 — Agent details**
The config-first page from **AgentDetails** + **DemoAgent**: header, three stat
cards, Operations card, Recent runs card, and the 440px right pane with
Config · Test chat · Activity. Config tab first (autosaving fields via HTMX
partials), then Test chat (from **AgentPage**'s right pane), then Activity (from
**AgentActivity**). Needs the 7.1 Agent field changes and 7.8 `ChatRun.operation` /
`source`.

**Phase 7 — Operation editor**
From **Operation** + **DemoOperation**. Breadcrumb switcher, prev/next with ⌘[ / ⌘],
inline-editable name, on/off, "when to use", the single rich-text instructions page
with the `{{ }}` picker (editor loaded through `{% block head %}`, 4.5), and the
Tools / Knowledge / Approvals pane with the Checks card. Needs 7.3
(`OperationTool.run_as` / `approval` / `approver`).

**Phase 8 — Tasks**
List view first, from **TasksIvory** + **DemoTasks**: five fixed-height sections,
toolbar, 420px task pane with Chat / Activity and a composer. Then the create modal
(**TaskModal**) with coordination notes. The board view (**TasksKanban**) comes
last and has no detail pane. Needs 7.5 (task→agents M2M, coordination notes,
routing as fallback).

**Phase 9 — Approvals**
7.6. The ivory approval card in both chats, approve/decline over HTMX returning
`partials/approvals/_card.html`. One ivory element per area; group several into one
banner (DECISIONS §9).

**Phase 10 — Routines**
7.7, then the three-column page from **Routines** + **DemoRoutines**: routine list,
flow editor (trigger, numbered steps, connectors, finish), 320px Schedule pane with
next and recent runs. The runner — run opens a thread, each step becomes a task —
lands with it. Delete the Pipeline models and screens in the same phase.

**Phase 11 — Home brief**
From **HomeBrief** + **DemoHome**. The sentence card (at most three clauses; work
done, time saved, what waits on you — and the time clause hidden until
`typical_manual_minutes` is set), the Next up card (hidden when nothing waits), then
Your agents and Lately side by side.

**Phase 12 — the remaining screens**
Per 2.3, rebuilt from the design language rather than a board: the Library (the
sidebar links to it, and operations attach knowledge from it), teams, channels,
settings, notifications, the org console, and the platform/provisioning admin pages.
Library first — it is a sidebar destination and Phase 7 depends on knowledge
existing.

**Phase 13 — keep-current loop, behind the flag**
7.10: the `SuggestedUpdate` model and the review flow, entry points hidden.

---

## 10. What was built

This plan has been executed. Recorded here because the plan and the result
differed in a few places, and the differences are the useful part.

| Phase | State |
|---|---|
| 0 Tokens, base.html, theming hook | Done |
| 1 The purge | Done |
| 2 Primitives (15) | Done, all in the gallery |
| 3 Components and layouts (30+) | Done, all in the gallery |
| 4 Auth and error pages | Done |
| 5 Group removal + model changes | Done |
| 6 Agent details | Done, verified against the board |
| 7 Operation editor | Done, verified against the board |
| 8 Tasks list + pane + create modal | Done, verified against the board |
| 9 Approvals | Done |
| 10 Routines | Done — models, list, flow editor, schedule pane |
| 11 Home brief | Done, verified against the board |
| 12 Library, teams, channels, settings, notifications, console, platform | Done |
| 13 Keep-current loop | Built, flag off |

146 tests pass. All four import-linter contracts hold. Every route that
rendered before the rebuild renders again, minus `/agents/groups/` and
`/pipelines/`, which are gone on purpose.

**Still open:** the Tasks board (kanban) view, which DECISIONS section 7 calls
a secondary view to build after the list.

### Where the plan was wrong

- **`core/avatars.py` should not have been deleted.** It is listed in section 6
  as UI, and it is not: Slack's `chat.postMessage` needs a hosted PNG for
  `icon_url`, and several agents answering in one thread are told apart by
  that avatar. Restored and retuned to the plum palette. The in-app agent mark
  is the fixed robot, which is a different job.
- **`Organization` still carried the old four brand columns**, which section
  2.2 did not account for. `brand_primary` held `#a03e10`, and the context
  processor read it as an org override — so every button in the rebuilt UI
  came out terracotta until the columns were dropped.
- **The token file's `--topbar-h: 58px` is stale.** All eleven boards draw
  50px. The boards win (rule 9).
- **`routines` had to land earlier than Phase 10.** The sidebar's Routines nav
  item is in every board, and a nav item that goes nowhere is worse than not
  shipping it — so the app, its models and its list page were built during
  Phase 5.

### Four traps worth knowing before touching this code

1. **cotton's `:attr` evaluates a Python expression, not a template
   expression.** `:count="items|length"` and `:selected="tab == 'chat'"` are
   both silently dropped. This bit six times across three phases, and each
   time it rendered as something plausible — a zero, an unselected tab, an
   unhighlighted row — rather than as an error. Compute in the view, or
   compare inside the component.
2. **Tailwind v4 reads a bare custom property as `(--name)`.** `[--name]` is a
   literal value, invalid, and dropped without warning. Every shell
   measurement was written the wrong way at first, so the rail had no width
   and rows had no height.
3. **Django autoescaping is wrong inside `<style>`.** It turned the quotes in
   `'Segoe UI'` into `&#x27;`, which invalidated `font-family` and dropped the
   whole app to the browser's default serif. Brand values are now sanitised
   against an allowlist and marked safe in the context processor.
4. **A table row carrying its own menu cannot be an `<a>`.** `<form>` and
   `<button>` inside an anchor are invalid; the parser hoists them out and the
   row renders as two. Put the link on the first cell
   (`<c-components.table.cell-two-line href="...">`).

Every one of those four rendered as a plausible page and a 200 response. They
were caught by screenshotting each screen against its board, which is worth
doing for anything added from here.
