from engine.commands import FrameKind
from events.catalogue import EventType
from events.envelope import Envelope

# CrewAI's run lifecycle, already reduced to our Frames by the engine, mapped
# onto the platform's own vocabulary. One table rather than a chain of ifs:
# adding a frame kind is a line here, not a new branch everywhere.
FRAME_EVENTS = {
    FrameKind.CREW_STARTED:   EventType.CREW_STARTED,
    FrameKind.CREW_FINISHED:  EventType.CREW_FINISHED,
    FrameKind.AGENT_STARTED:  EventType.AGENT_STARTED,
    FrameKind.AGENT_FINISHED: EventType.AGENT_FINISHED,
    FrameKind.TOOL:           EventType.TOOL_CALLED,
    FrameKind.ERROR:          EventType.RUN_FAILED,
}


class FrameTranslator:
    """Engine Frames in, platform Envelopes out.

    The engine never learns that events exist — it yields Frames and this
    turns the ones worth keeping into events. Frames with no event (text
    deltas, status ticks) translate to None and the caller drops them.

    When a ChatRun is bound, its id rides on every envelope so the task
    stream can open a pending Exploring shell and swap it for the final
    bubble — the same run id test chat uses.
    """

    def __init__(self, org, *, task=None, chat=None, actor=None):
        self._org = org
        self._task = task
        self._chat = chat
        self._actor = actor
        self._run = None

    def bind_run(self, run):
        self._run = run

    def to_envelope(self, frame, agent=None) -> Envelope:
        event_type = FRAME_EVENTS.get(frame.kind)
        if event_type is None:
            return None
        payload = {
            'frame_kind': frame.kind,
            'tool': frame.tool.name if getattr(frame, 'tool', None) else '',
            'arguments': (frame.tool.arguments if getattr(frame, 'tool', None) else '')[:2000],
            'detail': (getattr(frame, 'text', '') or '')[:2000],
            **(getattr(frame, 'meta', None) or {}),
        }
        if self._run is not None:
            payload['run_id'] = self._run.pk
            payload['agent_name'] = getattr(self._run.agent, 'name', '') or ''
        return Envelope.of(
            event_type, self._org,
            summary=self._summary(frame, agent),
            actor=self._actor, agent=agent, task=self._task,
            chat=self._chat,
            **payload,
        )

    def _summary(self, frame, agent) -> str:
        who = agent.name if agent is not None else 'The crew'
        if frame.kind == FrameKind.TOOL:
            name = frame.tool.name if frame.tool else frame.label
            return f'{who} called {name}'
        if frame.kind == FrameKind.ERROR:
            return f'{who} failed: {(frame.text or "").strip()[:160]}'
        if frame.kind == FrameKind.CREW_STARTED:
            return f'{frame.label or "Crew"} started'
        if frame.kind == FrameKind.CREW_FINISHED:
            return f'{frame.label or "Crew"} finished'
        if frame.kind == FrameKind.AGENT_STARTED:
            return f'{who} started working'
        return f'{who} finished'
