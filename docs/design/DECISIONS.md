# Tunnilo: product and design decisions

Everything decided during design, including what was dropped and why. Give this file to your coding agent together with the design boards (`design/*.dc.html`) and their screenshots. When a board and this file disagree, this file wins.

## Contents
1. What Tunnilo is
2. Glossary
3. Information architecture
4. Dropped concepts
5. Agents
6. Operations
7. Tasks
8. Routines
9. Approvals and suggestions (ivory)
10. Home brief
11. UI rules that apply everywhere
12. Coming soon
13. Out of scope

## 1. What Tunnilo is

An AI agent platform for teams of roughly 20 to 300 people. Each person hires agents with a clear role, writes down (or is helped to write down) how each job is done, and hands them work in Slack. Every agent has a named owner who keeps it current. Positioning: the context that makes work go lives in people's heads; Tunnilo turns it into agents people own, instead of one company-wide "brain" that nobody owns.

The product is sold with implementation help (we set up the first agents with the customer), so the app must be good for both an expert setting things up and a team member reviewing them.

## 2. Glossary

| Term | Meaning |
|---|---|
| Team | A workspace inside the organization (shown as a tile in the rail, e.g. "Content Team"). Agents, tasks and routines belong to a team. |
| Agent | A named AI worker with a role, goal, backstory, model, owner and operations. Draft until published. |
| Operation | One job an agent knows how to do, written as a single instructions page with attached tools and knowledge. |
| Tool | A connected capability an operation may use (an app integration or custom tool). Configured per operation with Run as and Approval. |
| Knowledge | Documents in the team Library attached to an operation. |
| Task | One piece of work, usually started by tagging @Tunnilo in a Slack thread. Routed to one or more agents. |
| Routine | A chain of task templates. Starts from a trigger (schedule or Slack message). Each Work step becomes a real task when the routine runs; an Approval step waits on a person; an End step finishes the run. |
| Run | One execution of a routine (or of a task step), with a status and a log. |
| Session | One conversation handled by an agent: a Slack thread, a routine step or a test chat. Shown in Activity. |
| Task manager | The built-in router that reads an ask and assigns it to the agent(s) whose role and operations fit. |
| Approval request | A pause where an agent needs a named person to approve an action before it continues. |
| Suggested update | A drafted change to an operation, produced from real work, waiting for the owner (coming soon). |

## 3. Information architecture

- **App shell:** plum frame, then the rail (64px), the sidebar (228px) and the white panel (radius 14px).
- **Rail (app-wide):** workspace tile, divider, one tile per team (active team is a white tile with plum initials), a dashed "add team" tile. At the bottom: What's new, Notifications, Dark mode (placeholder), Help, Settings, then the user avatar with a presence dot. The rail never repeats sidebar items.
- **Sidebar (inside a team):** team name with switcher chevron and a collapse button; Home, Tasks, Routines, Library; AGENTS section with a "+" to add, folders (with counts) and agents (with Draft or live status); a full-width primary "Create new" button at the bottom.
- **There is no GROUPS section.** (See Dropped.)
- **Top bar (per page):** breadcrumb on the left, page-level actions on the right (search, visibility dropdown, save state, the one primary action such as Publish, a "More" button).

## 4. Dropped concepts

### Agent groups (and the Content Group screen)
- Groups of agents with shared group instructions and "how tasks are shared" (best fit / take turns) are **removed entirely**: no model, no page, no sidebar section, no group chip on routine steps, no "Agent groups" nav item, no group activity in Home.
- Why: collaboration is task-specific. A group couples agents globally, so editing a group silently changes every routine and task that uses it. It also added a second place to write instructions.
- Replacement: when a task needs several agents, the requester picks them and writes **coordination notes** for the task manager (per task). A Work step in a routine uses the same task modal, so it can name one or more agents the same way.
- The one thing kept from the group screen is its visual language: the header, stat cards, members-style table and the instructions box styling. These now define the look of every entity page.

### Tabs in the agent page center
- The old agent page had Workspace · Logs · Configuration tabs in the center. Replaced by the config-first Agent details layout (see Agents).

### Inline toggles in table rows
- Turning an operation on or off is not an everyday action, so it moved into the row's vertical three-dot menu.

### Read-only config with an Edit button
- Tried and dropped. Config is always editable and saves automatically.

## 5. Agents

### Agent details page (board: `AgentDetails.dc.html`)
- **Center, no tabs:** header (44px agent-mark tile, name as title, "Draft" status pill, "N operations" pill in light plum, a one-line role underneath), then three stat cards (Operations: count and how many are on; Tasks handled; Routine runs), then the Operations card, then the Recent runs card.
- **Operations card:** heading with count, secondary "Add operation" button; columns NAME, TOOLS, KNOWLEDGE and a narrow actions column. Each row is 52px: a 32px icon tile, two lines (operation name; its "when to use" line or "No 'when to use' line yet"), tool count, knowledge count, and a vertical three-dot menu (Turn off/on, Duplicate, Delete). Clicking a row opens the Operation editor.
- **Recent runs card:** columns TASK OR ROUTINE, OPERATION, WHEN, STATUS; empty state "No runs yet". "See all logs" opens the Activity tab.
- **Right pane, 440px, tabs Config · Test chat · Activity (Config default).**
  - **Config:** header "Agent setup" with "Saved" on the right. Sections separated by hairlines:
    - PROFILE: Name (text), Role (text, one line), Goal (3-line textarea), Backstory (3-line textarea). All as label-left, field-right rows.
    - GENERAL: Model (dropdown), Visibility (Private / Team / Organization), Approvals default (e.g. "Ask for sensitive actions").
    - SLACK: Answers in (channel chips, multi-select), Direct messages (On/Off), Reply without mention (On/Off). No switch on the Slack heading.
    - Meta (plain text): Owner, Created, Team.
    - Every field autosaves on change or blur; the header shows "Saved" / "Saving…".
  - **Test chat:** the private chat with the agent before (and after) publishing. "Test as" account picker, history, clear; messages show which operation was used; tool calls render as expandable cards; approval requests render as ivory cards with Approve/Decline. Composer at the bottom with "Try an operation" chips. See `AgentPage.dc.html` right pane for the exact look.
  - **Activity:** sessions list (WHEN, SOURCE, STARTED BY, OPERATION, STATUS) with filters (status, source, operation, date range); selecting a session shows its details and step timeline (message received, operation picked, tool calls, approvals, reply). See `AgentActivity.dc.html`.
- **Top bar:** breadcrumb (Team › Agents › Folder › Agent), visibility dropdown, "Draft saved" state, **Publish** (the one primary button), More.

### Agent lifecycle
- `draft` → `live` via Publish. Publishing makes the agent available in its Slack channels. Unpublish returns it to draft. The test chat works in both states.
- Agents live in folders in the sidebar. Every agent has exactly one owner (a user). Ownership can be transferred.

## 6. Operations

### Operation editor (board: `Operation.dc.html`; filled example `DemoOperation.dc.html`)
- Breadcrumb switcher "Agents › Agent › Operation ⌄" (dropdown lists the agent's operations), plus previous/next arrows with "1 of N" and ⌘[ / ⌘] shortcuts.
- Title row: inline-editable name, On/Off switch (operation-level; "Live" is reserved for the agent).
- "When to use" one-line field, directly under the title.
- A single rich-text instructions page (no markdown tab): toolbar with Heading, Bold, Italic, List, Link, Image, `{{ }}` reference, and "Help write instructions" (AI assist). Default sections: Operation role, Inputs, Actions, Output, Rules. Typing `{{` opens a picker listing tools and knowledge; picked items render as inline chips and are stored as references, not text.
- Footer hint: "Type {{ to reference a tool or knowledge" and "Paste or drop images and videos".
- Right pane tabs: Tools (with count), Knowledge, Approvals. Each tool card: name, source, "Used N× in instructions", on/off, **Run as** (Requester, using their access / Agent), **Approval** (Not needed / Ask owner / Ask a named person).
- Checks card (bottom of the pane): Uses at least one tool; Has a "When to use" line; Output and Rules filled in. Checks are advisory (shown with ✓ or !), not blocking.

## 7. Tasks

### Tasks page (board: `TasksIvory.dc.html`; filled example `DemoTasks.dc.html`; board view `TasksKanban.dc.html`)
- A task is normally a Slack thread started by tagging @Tunnilo. Tasks can also be created in the app.
- Keys look like `TUN129` (team prefix + sequence).
- Statuses (fixed order): **In queue**, **In progress**, **Need human**, **Done**, **Failed**. The list view shows five fixed-height sections that scroll independently.
- Top bar: title with count, period segmented control (7 days / 30 days / All time), member filter, agent filter, search, primary "New task".
- Row: key, title, assigned agent (or "Routing…" / "Unassigned"), requester avatar, date. Selected row uses light plum.
- **Task pane (420px):** key, title, properties (Status and Agents and Repeats are editable dropdowns; Requested by, Created and Thread are read-only), then Chat / Activity tabs, then a reply composer. Approval requests appear inside the chat as ivory cards. If the task manager cannot route a task, an ivory "Task manager suggestion" card explains why and offers actions (e.g. "Hire a content writer", "Assign an agent").
- Board view (kanban, five columns) is a secondary view with no detail pane. Build it after the list.
- **Create task modal (`TaskModal.dc.html`):** opens when you type in the bottom bar and press Enter. Fields: Title, Description (rich editor), Who works on it (Automatic / Choose agents). With two or more agents chosen, a **Coordination notes for the task manager** box appears (per-task instructions appended to the task manager's prompt). Footer: repeat dropdown ("Does not repeat"), Cancel, Create task.
- Repeats: a task can repeat (daily, weekly, custom); a repeating task creates a new task each period.

## 8. Routines

### Routines page (board: `Routines.dc.html`; filled example `DemoRoutines.dc.html`; trigger modal `RoutinesTrigger.dc.html`)
- Three columns: routine list (rectangular cards: name + truncated goal; dashed "Add a routine" under the list), the flow editor, a right pane (360px) for editing the selected step or trigger.
- Create asks for **Name** and **Goal**. Goal is the why; shown under the name in the list and on Settings.
- Header: routine name, Active/Paused pill, meta line, goal. Tabs: Flow, Runs, Settings.
- Top bar: search, **Run now**, **Publish** (or **Pause** when active). Publish requires ≥1 Task step and a usable trigger.
- Flow reads top to bottom: **Trigger** → numbered Task/Wait steps → "Add a step". No End node.
- **Trigger:** Schedule with optional Slack on-demand. Edit opens in the right pane.
- **Step kinds:** Task (Work) and Wait. Tools stay on operations.
- Connectors read "Passes \<Hands over\> to the next step". At run time the prior step's outcome summary (+ Bunny URI) seeds the next task brief.
- Each run creates a `RoutineRun`; every Work step becomes a `TunnelTask` (`origin=routine`) linked via `routine_run` / `routine_step`.

### Publish, schedule, and artifacts
- **Publish** → `status=active` and, when the trigger uses a schedule with cron, a django-q `Schedule` named `routine:{pk}` calling `routines.tasks.run_scheduled_routine`. **Pause** clears that Schedule.
- **Run now** enqueues `routines.tasks.start_routine_run` regardless of Active.
- Preference lives on the Routine; orchestration’s `RoutineScheduler` mirrors `TaskScheduler` via `ROUTINE_SCHEDULED` / publish / pause / delete events. Schedule rows exist only when Active + schedule trigger + non-empty cron. `next_run_at` is written on sync.
- Step outcomes are written to Bunny under `{org_id}/tasks/{task_id}/…` (also `teams/` and `persons/` prefixes for library and personal files). Orchestration stores pointers + short summaries only — never durable blobs on the web box.
- **boat.dev (later):** heavy crew work moves to one VM per org (or per team when large). Shared contract is DB + Bunny URLs; no local-disk outcomes. Until then, shared django-q `qcluster` runs everything.

## 9. Approvals and suggestions (ivory)

- Ivory (`#FFFFF3` with `#ECEAD2` hairline and a ✦ icon) means **Tunnilo proposes, you decide**. Use it only for: approval requests, task manager suggestions, suggested updates, draft diffs.
- At most one ivory element per area of a screen; group several into one banner ("5 suggestions to review").
- Never for selection, hover, news, or large areas (the chat canvas stays grey).
- Light plum means "where you are" (selection, active nav, avatar tiles, brand pills). Amber means something is wrong or blocked. These three tints are never swapped.
- News uses a white card with a light-plum NEW pill (e.g. "New: Coordination notes · Try it →" at the bottom of the sidebar).

## 10. Home brief (board: `HomeBrief.dc.html`; filled example `DemoHome.dc.html`)

- Opening sentence card: "Good morning · <weekday, date>", a period dropdown ("This month"), then a generated sentence with icon tiles: "Your agents ☰ ran N tasks / and ⏱ saved you about X. / ✓ Nothing is waiting on you right now." (or "N approvals are waiting on you.").
- Sentence rules: at most three clauses; order is work done, time saved, then what waits on you; the last clause is always what waits on the user. Routines count as tasks. Time saved is estimated (a per-operation typical manual time set by the owner); until that exists, hide the time clause rather than invent a number.
- **Next up** card (full width, below the brief): the single most important item waiting (approval, unroutable task), with its ivory suggestion when relevant. Hide the card when nothing is waiting.
- Below: Your agents (list with status) and Lately (activity feed), side by side.

## 11. UI rules that apply everywhere

- One filled primary button per view. Everything else is secondary, a link or an icon button.
- Row actions: vertical three-dot menu at the end of the row.
- Entity page layout: page padding 20px 24px, 16px between blocks, header then stat cards then cards. Right panes: 380px default, 440px on Agent details, 420px on Tasks, 360px on Routines (step editor).
- Tables: 48px card header (title, count chip, action), 34px column header (11px uppercase, `surface-subtle`), 52px rows with a 32px icon tile and a two-line cell.
- Property panes: label and icon on the left, value on the right; editable values sit in a soft field (`surface-subtle` with a faint border); dropdowns show a chevron; read-only meta is plain text.
- Copy: sentence case, no em dashes, verbs on buttons, empty states invite ("No runs yet" + one sentence).
- Icons are outline, 1.6px stroke, `currentColor`, always with a label except icon-only buttons (which have `aria-label`).

## 12. Coming soon (build behind a feature flag, off by default)

- **Keep-current loop:** cc Tunnilo on threads, connect meeting transcripts, follow Linear/Gmail; Tunnilo drafts operation updates; the owner approves. UI: "1 update" ivory chip on the operation row, an ivory "Suggested from #channel" diff block in the editor with Accept/Dismiss, and a "Suggested updates" line in Home. Build the `SuggestedUpdate` model and the review flow; hide the entry points while the flag is off.
- **Teams, WhatsApp and Telegram** as additional channels. Keep channel handling behind an interface so Slack is not hard-coded everywhere.

## 13. Out of scope (do not implement now)

- **Lead agent interview onboarding** (`DemoInterview`): a voice or chat interview that discovers repetitive work, asks tool permissions and drafts teams and agents. Planned for later. Do not build its models, routes or screens.
- Marketing website pages. They are designed separately and are not part of this app port.
- Dark theme (the rail toggle stays a placeholder).

## 14. Which boards to build from

| Screen | Build from | Use for sample data |
|---|---|---|
| App shell and sidebar | AgentDetails | |
| Agent details (center + Config tab) | AgentDetails | DemoAgent |
| Agent details: Test chat tab | AgentPage (right pane) | DemoAgent |
| Agent details: Activity tab | AgentActivity | |
| Operation editor | Operation | DemoOperation |
| Tasks list + task pane | TasksIvory | DemoTasks |
| Tasks board view (later) | TasksKanban | |
| Create task modal | TaskModal | |
| Home brief | HomeBrief | DemoHome |
| Routines | Routines | DemoRoutines |
| Routine step edit modal | DemoRoutines (modal open) | |
| Routine trigger modal | RoutinesTrigger | |

Do not build from: Group (dropped), AgentConfig (superseded by the Config tab), DemoInterview (onboarding, later), any Web* board (marketing site).
