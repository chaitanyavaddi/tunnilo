# Tunnel: Agent & Skill Platform

## What?
This is the product spec for **Tunnel** — a multitenant Django + Jinja app that onboards every Certa employee, lets them create and manage their own AI agents, and governs the skills those agents run on. CrewAI runs behind the scenes as the orchestration layer. This is separate from **Orbit**, which is its own harness (a Playwright repo) responsible for actually writing/running/reporting on tests — Tunnel is the platform that creates and manages the agents, Orbit is one of the things those agents operate.

## Why?
Skill files (as freeform markdown in a GitHub repo) don't scale as an org-wide unit of knowledge:
- No format — everyone writes skills open-ended, for themselves.
- Not shared, and even when shared, someone has to manually eyeball each file to figure out its scope, whether it's doing too much / too little, and what's missing.
- No usage signal — an MD file doesn't tell you if it's actually being used, by whom, or how often.
- This gets unmanageable as the number of MD files grows.

The fix: stop managing skill files directly. Manage **agents** instead — an agent has a goal, a backstory, and a set of skills attached to it. Skills only need to be governed in the context of the agent(s) that use them, and usage becomes a first-class, queryable signal instead of something a human has to go read prose to figure out.

## How?

### 1. Core unit: Agents, not skill files
- **Agent** = Goal + Backstory + attached Skills.
- An agent can use multiple skills.
- A bunch of agents can work together as a **Crew**.
- A crew can have a **manager agent**.

### 2. Hierarchy is a mix of humans and agents
- Humans are the key prompters / managers. Agents go on loop to achieve an objective.
- Any person can create a manager agent, and sub-agents under it.
- A manager agent can report to a human.
- **"Manager" is derived, not a stored flag.** An agent is a manager because other agents (or people) report to it — same as a real org chart — not because someone manually checked a "this one's a manager" box. `Reports to` already captures the hierarchy (a human or another agent); a separate role toggle would just say the same thing twice. Slack access still gates on this — but by asking "does anything report to me yet," not by reading a flag.

### 3. Org structure: People, Teams, and Agent ownership
People and Teams are two separate structures that link together — a team is **not** derived from the reporting tree, since teams can be cross-cutting/virtual.

| Concept | Shape | Notes |
|---|---|---|
| People tree | `Person.reports_to → Person` | Standard org chart. |
| Team | First-class entity, members = M2M(Person), has a lead | Not nested inside the reporting tree. |
| Agent ownership | `Agent.owner ∈ {Person, Team, Org}` | Gives you personal agents, team-level agents (shared by everyone on that team), and one org-wide agent. |

### 4. Slack access model
- Only **manager agents** are allowed to talk to Slack / people. Worker agents never touch Slack directly — they always report up to their manager.
- One **global Slack agent per org** — the single Slack bot identity/gateway for that org. It knows the people + team hierarchy, routes an inbound @mention to the right manager agent (the mentioned person's own manager, or a team's manager agent), and posts the response back out through itself.
- This keeps one audit point and one set of Slack credentials per org, instead of every manager agent holding its own bot token.

```mermaid
flowchart TD
    SL["💬 Global Slack Agent\n(1 per org)"] -->|routes @mention| MA1["🤖 Manager Agent\n(Person A)"]
    SL -->|routes @mention| MA2["🤖 Manager Agent\n(Team X)"]
    MA1 --> W1["🤖 Worker Agent"]
    MA1 --> W2["🤖 Worker Agent"]
    MA2 --> W3["🤖 Worker Agent"]
    W1 -.reports up.-> MA1
    W2 -.reports up.-> MA1
    W3 -.reports up.-> MA2
    MA1 -.response.-> SL
    MA2 -.response.-> SL
```

### 5. Orchestration behavior (CrewAI)
Reference: [CrewAI — Custom Manager Agent](https://docs.crewai.com/v1.15.17/en/learn/custom-manager-agent)

- Prefer a custom `manager_agent` (goal/backstory of its own) over a bare `manager_llm`, for control over how delegation happens.
- CrewAI's delegation is a **soft gate**, not a formal approval step: the manager creates a transient task, the worker returns plain text, and the manager's own next reasoning step decides accept / re-delegate — there's no structured validation built in.
- We build the human-facing manager agent the same way: it judges the crew's output and decides accept / re-delegate / escalate-to-human. Escalation is just another delegation target the manager can pick when it's not confident (e.g. missing domain knowledge) — not a separate bolted-on approval workflow.
- CrewAI's delegated tasks are transient and not persisted, so **we log delegation events ourselves** — that's the only way to get the usage/escalation analytics this platform is supposed to provide.

CrewAI's actual architecture is four pillars, not the three we started from: **Agent, Task, Crew, Flow** (plus Tools and Knowledge Sources). Two corrections that came out of mapping our UI to that directly:
- **Skill = CrewAI Knowledge Source**, not a made-up abstraction — attachable at agent-level or crew-level, which is exactly why Fork = copying a Knowledge Source's content and Link = referencing the same one.
- **An Agent alone does nothing in CrewAI — it needs a Task.** Our UI didn't have a home for this until the Tasks tab: it auto-derives a Task description from the agent's Goal, with an optional override, so the concept exists without forcing every user to learn CrewAI's raw `description`/`expected_output` fields.
- A **Crew** (agents collaborating on one bounded objective) is not the same as a **Flow** (a deterministic pipeline chaining multiple crews with branching/state) — the original failure-analysis diagram (CI finishes → Allure Reader → branches → Bug Reporter/Fixer → Slack) is a Flow, not a single autonomous Crew. Flow UI is deferred alongside Crews.

### 6. Skill governance
- Skills are **structured**, not freeform markdown — minimal schema: name, owning agent(s), one-line scope/boundary ("does X, not Y"), required inputs/tools.
- Governed by **telemetry, not manual review**: usage count and escalation/failure rate are the quality signal, not a human reading prose.
- Skills carry a simple version number (plain incrementing integer is enough) — needed for "pinned version" / "update available" to mean anything.

### 7. Borrowing skills across agents — Fork vs. Link
Two relationship types, not three — a plain "linked copy" is just a Link with no overrides.

| Type | Behavior |
|---|---|
| **Fork** | Independent snapshot, fully editable by the new owner. Keeps a `forked_from: skill_id@version` pointer for lineage/attribution, so the origin skill's usage analytics still count forks, not just direct use. |
| **Link (no overrides)** | Read-only reference, pinned to a version. Source updates arrive as a proposed bump the borrower must accept (Dependabot-style), with an opt-in auto-sync toggle for teams that want always-latest. Never a silent live symlink — an author shouldn't be able to change a stranger's agent behavior without them knowing. |
| **Link (with overrides)** | The "base spec skill + per-client override" pattern. Override always wins for a given field (cascade, like CSS/OOP). Non-overridden fields flow through live automatically — no accept step needed, since there's no divergence risk. If the base later changes a field the child had overridden, surface a soft warning instead of silently doing nothing. |

- Cap this at **one level** (base → leaf). No base → mid → leaf chains — if something needs more structure than one override layer, that's a sign to use composition (attach multiple skills to one agent) instead of a deeper hierarchy.
- This only works cleanly because skills are structured (§6) — overrides target specific section keys, not a diff over prose.

### 8. Connecting external tools (Claude Code, IDEs, etc.)
Two connection modes:
- **Agent-level (default)** — full agent loop: tools, memory, manager hierarchy.
- **Skill-level (escape hatch)** — read-only, no tool calls, just the knowledge. For cases like an IDE that wants the content of a skill without spinning up the whole agent loop.

### 9. Classification: Feature/Area vs. Team — two different axes, not one
Team answers *who* manages an agent; **Feature/Area** answers *what part of the product* it's about. They're orthogonal, and collapsing them loses real information: on the original org chart, three agents (Batch Import, Records, Screening/RUM, Delink API) all sit under the *same* Platform QA team but are about different features. Team also changes with reorgs; a feature's identity doesn't — coupling classification to current ownership means every reorg silently re-tags your agents.

- **Feature/Area** is a bounded, admin-managed taxonomy (Settings → Features & Areas), not a free-typed tag — same shape as brand colors or logo display config.
- **Every agent must be tagged to a Feature to Publish.** The only opt-out is **Internal**, reserved for genuinely cross-cutting infra agents (the global Slack router, a pure coordination manager) — not a default anyone reaches for when they don't want to think about it. Even a Draft agent (see below) must be tagged; privacy affects *visibility*, never classification, or the ungoverned corner just moves from GitHub skill files into Tunnel.
- **Glossary** (Settings → Glossary) is a shared org vocabulary — Term → Definition — so skill authors stop silently redefining the same words. v1 is a flat, searchable, admin-editable list; auto-linking glossary terms inline inside a skill's writing canvas (Notion/Confluence-style) is a later enhancement, not required now.
- **Teams** (Settings → Teams) are enforced as the real ownership hierarchy — Org → Team → Person → Agent — sitting alongside, not instead of, Feature/Area tagging.

### 10. Draft → Published, not Public/Private
A permanent "private agent" reproduces the exact failure this whole platform exists to fix — an invisible, ungoverned corner, just relocated from a GitHub repo into Tunnel. Instead: agents start as **Draft** (visible only to their creator, like an unshared doc) and move to **Published** (org-visible) via an explicit action — not a permanent privacy toggle. A genuinely personal, not-about-Certa's-product agent is a signal it doesn't belong in Tunnel at all, not a feature to support indefinitely.

## UI surfaces
- **Agents** — a master-detail view, not a separate list page and editor page:
  - *Left*: a collapsible, searchable agent browser — preview cards (title + goal snippet + Feature tag), filterable **Mine / By feature** (both behave as filters, consistently — no mixed filter-vs-group tabs), plus a list ↔ hierarchy-tree view toggle. Opening an agent is just selecting a different card, never a full page navigation.
  - *Center*: the open agent's document — big title (live-bound to the header breadcrumb), a Draft/Published status badge, and **Identity / Skills / Tasks** as horizontal tabs. Identity (Backstory + Goal) and Tasks are short, singular writing surfaces; Skills is the one that's genuinely multi-item, so it keeps its own continuous document with Owned (accent-tinted, editable) vs. Linked (muted, locked, "Fork to edit") sections — visually distinct, not just described in a sentence.
  - *Right*: a single flat Configuration panel (Role, Model, Reports-to, Feature/Internal, Active, Tools) plus a History accordion — not tabbed, since none of this needs to be visible *while* writing. Tools that need Manager role (e.g. Slack) show their lock inline on the row, not in a footnote below the whole list.
  - **People/Teams** is this same browser filtered/grouped by team — not a separate data view.
- **Skills** — its own document-canvas editor (large borderless title + Description/Procedure, "+ Add section", a collapsible right panel for Ownership/Used-by/Fork & Link) plus a matching browsable list, same Mine-first filtering logic as Agents.
- **Dashboard** — org info plus **Analytics** (runs, success rate, skills in use) — analytics spans Agents + Skills + Runs, so it lives here, not bolted onto the Agents section specifically.
- **Settings** — General / Appearance / Domain / **Teams** / **Features & Areas** / **Glossary** / Account / Danger zone.
- **Crews** — deferred until a real crew exists; will show crew composition + manager agent once Failure Analysis / TestGen crews are built.

## Open / Not Yet Decided
- Django schema for Person / Team / Agent / Skill / Feature / GlossaryTerm (including the generic `owner` FK and Fork/Link relationships).
- Exact minimal skill schema fields beyond name/owner/scope/required-tools.
- Default org policy for Link auto-sync (opt-in per team vs. per skill).
- Real Analytics metrics/queries (the Dashboard stub is placeholder tiles only).
- Team management CRUD flows (add/remove members) — Settings currently shows a static mock list.
- Crew and Flow UI, once a first real crew/flow exists.

## References
- [Orbit: Loop Engineering](https://app.notion.com/p/certa/Orbit-Loop-Engineering-3c023941d6998006ab4be37ea74cc392) — original plan, six loop-engineering features, CrewAI vs. alternatives evaluation, cost model.
- [CrewAI — Custom Manager Agent](https://docs.crewai.com/v1.15.17/en/learn/custom-manager-agent)
