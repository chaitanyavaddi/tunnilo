# Tunnel — how the platform is put together

The vocabulary first, because most of the confusion in this codebase used to
come from three different things all being called a "task".

| Name | What it is |
|---|---|
| **TunnelTask** | One real piece of inbound work — a Slack thread, or a ticket opened from the board — and the conversation about it. Has a status, and no phase. |
| **Chat** | A conversation surface. A task's, or the bench an agent is tested on. Nothing else has one. |
| **Operation** | One named job an agent can be asked to do: instructions, plus the tools and reading that job may reach. An agent's abilities are exactly its operations. |
| **AgentGroup** | A roster: a name, a goal, and the agents on it. No channel, no process, no manager. |
| **AgentFolder** | A shelf to organise one person's agents on. Purely visual, nothing to do with AgentGroup. |

---

## The layers

```
        orchestration          the default journey a request takes
     ┌──────┴───────┐
   chats          dashboard    conversation, and the pages over it
     └──────┬───────┘
  agents tasks knowledge       entities: CRUD for one thing each
  teams tools skills …
     ┌──────┴───────┐
  engine          events       infrastructure everyone may use
                               provisioning: the rows an org starts with
```

Four contracts, enforced by import-linter (`pyproject.toml`):

1. **An entity app never imports a domain app.** `tasks` does not know `chats`
   exists. It publishes a fact and something above it reacts.
2. **The engine never reaches above itself.** It takes our Agent rows and a
   CrewSpec and gives back Frames. It has never heard of a Chat or an Event,
   which is what keeps swapping CrewAI a one-file job.
3. **The event bus knows only the engine** — it reads Frames so it can
   translate them, and nothing else.
4. **Provisioning is not orchestration.** It creates the rows a request needs
   in order to exist at all, at team-creation and seed time, never mid-flight.

The only exemptions are presentation composition (a page assembling chat data
for its own template) and tests observing what an event caused.

### Where the aggregates sit

**A task owns its conversation.** `TunnelTask.chat` is a OneToOne created with
the ticket and deleted with it. The task is the subject and the chat is the
conversation about that subject, so neither is useful without the other — and
a requester who says more before the ticket has been routed has somewhere for
it to land.

**A group owns nothing but its roster.** It used to carry a channel, a
process, a manager and its own skills; every one of those was a second place
to configure something the agents already carry, and the channel was a second
place to talk about work the task already owns. `agents.AgentGroup` is a name,
a goal and a list of agents.

**An agent owns its operations, and an operation owns what it may reach.** An
agent has no open-ended tools or skills. `agents.Operation` holds one
`skills.Skill` (the SKILL.md the engine is handed) plus its own tools and
knowledge — because what a listicle may reach is not what a case study may,
and putting every tool in front of every job is how a model reaches for one
that has no business being there.

---

## Events

`src/events/` is the one vocabulary for "something happened".

```python
from events.commands import Envelope, EventBus, EventType

EventBus.publish(Envelope.of(
    EventType.TASK_CREATED, task.org,
    summary=f'{task.ref} created — {task.title}',
    actor=task.requester, task=task,
))
```

* **Types** are `<namespace>:<subject>_<verb>` — `chats:message_added`,
  `groups:group_created`, `tasks:task_status_changed`, `engine:crew_started`.
  The whole list is `events/catalogue.py`.
* **Publishers** live in each app's own `events.py` (`TaskEvents`,
  `ChatEvents`, `GroupEvents`, `TeamEvents`, `ChannelEvents`). Nothing builds
  an Envelope by hand in a view.
* **Subscribers** are classes registered in `AppConfig.ready()`. One
  (`EventRecorder`) is subscribed to everything and persists every event as an
  `events.Event` row — that table is what the Activity tab reads *and* what
  every live stream tails.
* A subscriber that raises is logged and skipped. Publishing must never cost
  the caller the thing it actually did.
* Engine Frames become `engine:*` events through
  `events.translators.FrameTranslator`, so a CrewAI kickoff and a user typing
  produce the same shape of record.
* **Every scope on an Event row is SET_NULL.** An audit trail a delete can
  erase is not an audit trail: deleting a ticket used to take its own history
  with it, including the record that it was deleted.

**Scheduling rides the same rail.** A ticket stores the repeat the user picked
and the cron it compiles to (`tasks/schedule.py`); `tasks:task_scheduled`
reaches `orchestration.scheduling.TaskScheduler`, which keeps one django-q
`Schedule` row per ticket in step with it — created, replaced, or removed when
the ticket is.

**Outbound platform I/O is always enqueued, never inline.** A subscriber
publishes a django-q job (`channels.tasks.notify_task`); posting to Slack from
the thread that caused the event would block an SSE stream mid-reply, or a
webhook Slack is timing.

---

## A request's journey

```
Slack mention ─▶ SlackWebhookView verifies and enqueues, nothing more
                 (Slack waits ~3s; a crew takes longer)
              ─▶ channels.tasks.receive_callback hands the payload to that
                 medium's translator, which resolves who sent it, and
                 publishes channels:message_received — an InboundMessage
              ─▶ ChannelIntake opens a TunnelTask, with the ask already
                 in its conversation
              ─▶ tasks:task_created ─▶ orchestration.tasks.advance_task
```

`TaskFlowRunner.advance` walks four steps; each decides for itself whether it
applies, so the same entry point works whatever state the ticket is in. The
runner itself is `flows.TaskFlow` — the steps are orchestration's, and each
composes a named crew from `orchestration.crews` rather than assembling one
inline.

| Step | What it does |
|---|---|
| `RoutingStep` | Honours a target the requester named (`@scout`, `#desk`) without a kickoff; otherwise `TaskRoutingCrew` — the Task Manager chairing one Team Manager per team the requester is on, each bringing its own roster — picks an agent, a group, or nobody. Routing is not mandatory: a request no team is for is declined in words rather than guessed at. It writes into the conversation the ticket already has; it opens nothing. |
| `IntroductionStep` | "What can you do?" has nothing to do, so the Staff Chief answers it and stops the flow. |
| `ClosureStep` | Ends the request when the requester says to — ahead of the working step, because "close the task" is not a brief. |
| `ExecuteStep` | `TaskExecutionCrew` does the work and posts the outcome. Whatever reaches the requester goes through `flows.Reply`, which strips the tool-call syntax and delegation narration a model writes around its answer. |

**There is no planning step.** A request used to enter a holding phase where a
crew worked out what was still missing. On a genuinely ambiguous ask that was
worth a round trip; on everything else it was an interrogation about work the
agent already knew how to do, and it cost a reply every time. An agent that
truly cannot start without an answer asks for one in its own reply, which is a
conversation rather than a process.

**Every ticket is on the board.** There is no waiting room: a request that has
just arrived sits in In Queue, visible and draggable. It is normal for a ticket
to move backwards, and nothing stops it.

**A request that cannot proceed says so.** `tasks:task_blocked` goes out and
the manager says what is in the way in the ticket's own conversation. Silence
and thinking are indistinguishable from the outside.

---

## Conversation

```
TunnelTask  (the subject)
 └── Chat  (the conversation about it)
      └── ChatMessage …

Agent
 └── Chat  (kind=direct — the bench you test it on)
```

There are no threads. A thread existed so a channel — a conversation about
nothing in particular — stayed readable once several tasks were live in it at
once. A task already *is* the subject, so its chat is one transcript.

* Every message records who said it — `user` for a person, `agent` for an
  agent — so a ticket answered by several agents shows several speakers
  without guessing from the role.
* `origin` says which platform a turn arrived through. It is what stops a
  Slack reply being echoed back into the thread it came from.
* `external_ref` is the turn's id on the platform it came from, which is what
  makes a webhook Slack retried land once rather than twice.
* `kind=THINKING` is internal deliberation. It stays in the transcript behind
  a disclosure, is never replayed to the model as history, and never leaves
  the platform.

---

## Watching it happen

The crew runs on a django-q worker; the page is served by a web process. The
in-memory bus cannot cross that, and the thing that already does is the Event
table — every publisher writes to it anyway.

So `events.stream.EventStream` tails it. The browser gets real server-sent
events and never polls; the stream asks the database for anything newer than
the last row it handed out, in batches, because that is how they arrive — a
crew finishing writes its deliberation, its reply and its status change in the
same moment.

* The **task pane** (`tasks.stream.TaskStream`) and the **group channel**
  (`chats.stream.ChannelStream`) each hold one connection, feeding the activity
  feed, the chat log and the header at once.
* Everything pushed is a partial the page already renders, so a row that
  arrives live and the same row after a reload are identical by construction.
  `tasks.activity.ActivityFeed` does the grouping for both.
* **Ordering answers itself.** A reply typed in Slack and one typed in the app
  both become rows before either is read, so they come back in the order they
  happened rather than the order two sockets delivered them.
* A stream caps its own life so an abandoned tab gives its worker back, then
  closes by sending a fresh copy of its own connecting element carrying the
  resume point — which reconnects exactly where it stopped.

Two things about the redraw partials are worth knowing before touching them,
because neither fails loudly: `innerMorph` with `hx-select` and `hx-target`
naming the same id is a no-op (morph matches them and patches nothing), and an
element that replaces itself with identical markup is not a change, so its
`load` trigger never fires again. Both are pinned by tests in `core/tests.py`.

---

## Connected platforms

`channels` owns everything platform-shaped and nothing above it.

* **One Slack app, one callback URL, every workspace.** The org comes from
  Slack's own `team_id`, never from the hostname — the endpoint is mounted on
  both urlconfs (`channels/webhook_urls.py`) and is authenticated by Slack's
  request signature.
* **`channels.inbound.InboundMessage` is the seam.** Orchestration deals in
  that and never in a Slack payload, a ChannelConnection or a WebClient. The
  round-trip that turns a Slack user id into an email happens below it, on a
  worker.
* **Slack's event vocabulary is a table**, not a chain of ifs
  (`connections/slack_events.py`): one entry per event we understand, saying
  where its thread ids live and whether it is addressed to us. Everything else
  is ignored by omission.
* Agent replies are converted to Slack's mrkdwn (`connections/mrkdwn.py`) —
  our markdown posted verbatim showed people `**bold**`.

---

## Platform defaults

`provisioning` owns what every org gets free: the org's **Task Manager**, one
**manager per team**, their playbooks (each one an Operation, like any other
agent's), each person's **routing roster** (the Task Manager plus a manager
for each team they're on — so there is always somewhere for a request to
land), and a **CrewDefinition** per platform crew — the brief routing,
introduction and execution are each given, and the shape of answer each has to
return.

`provisioning.blueprints` is the factory setting, in the repo; the rows are
what actually run. Everything is `is_internal`: real rows on exactly the same
machinery as anything a user builds, invisible in every user-facing list, and
editable by an org admin on **Platform** (`/platform/`) or by a superuser in
the Django admin. That is the whole reason they are rows and not hardcoded
prompts — and it is what lets one org be retuned without retuning everybody.

They provision themselves — creating a team publishes `teams:team_created` and
a subscriber makes its manager. `manage.py seed_platform` back-fills orgs that
predate this.

---

## Extension seams

* **A new flow step** — subclass `flows.FlowStep` and add it to
  `DEFAULT_STEPS`. The runner is a list, not a branch.
* **A new crew** — subclass `orchestration.crews.TunnelCrew`, answer `roster()`
  and `facts()`, and add its brief to `provisioning.blueprints`.
* **A new tool for a turn** — implement `chats.services.TurnToolProvider` and
  register its dotted path on `TurnToolRegistry`. By path, not instance:
  importing a CrewAI tool at boot pulls that whole dependency tree.
* **A new channel** — a package under `channels/connections/` with a
  `ChannelPlatform` and a `MessageTranslator`, plus an entry in `PLATFORMS`.
  The translator returns an `InboundMessage` and owns any round trip to the
  vendor's API; `ChannelsService.notify` takes a use case, never a platform.
* **A new Slack event** — one row in `connections.slack.events.READINGS`.
* **A new event** — one line in `events/catalogue.py`, one publisher method,
  and whoever cares subscribes.
