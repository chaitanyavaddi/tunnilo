"""CrewAI event-bus → Frame drain used by chat's why-trail."""
from django.test import SimpleTestCase

from crewai.events import crewai_event_bus
from crewai.events.types.reasoning_events import AgentReasoningCompletedEvent

from engine.adapters.crewai_adapter import _BusFrameStream, stream_bus_frames
from engine.frames import Frame, FrameKind


def _handler_count():
    with crewai_event_bus._rwlock.r_locked():
        return sum(len(v) for v in crewai_event_bus._sync_handlers.values())


class StreamBusFrames(SimpleTestCase):

    def test_reasoning_completed_becomes_a_plan_thought(self):
        with stream_bus_frames() as bus:
            crewai_event_bus.emit(
                None,
                AgentReasoningCompletedEvent(
                    agent_role='Scout', task_id='t1', attempt=1,
                    plan='Ask for a full email first.', ready=True,
                ),
            )
            crewai_event_bus.flush(timeout=2.0)
            frames = list(bus.drain())

        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].kind, FrameKind.THOUGHT)
        self.assertEqual(frames[0].label, 'Plan')
        self.assertEqual(frames[0].text, 'Ask for a full email first.')

    def test_subscription_does_not_strip_crewai_listeners(self):
        """scoped_handlers() cleared EventListener and hung stream=True
        kickoffs after the first tool call. Additive register must keep them."""
        before = _handler_count()
        self.assertGreater(before, 50)  # EventListener is already wired
        with stream_bus_frames():
            during = _handler_count()
            self.assertGreater(during, before)  # our 3 handlers added
        self.assertEqual(_handler_count(), before)

    def test_thinking_coalesce_flag_and_tool_result_shape(self):
        """Queue semantics the event handlers share — start vs append, and
        tool_result meta the chat view merges into the open tool step."""
        bus = _BusFrameStream()
        bus.put(Frame(
            kind=FrameKind.THOUGHT, label='Thinking', text='one',
            meta={'stream': 'start'},
        ))
        bus._thinking_open = True
        bus.put(Frame(
            kind=FrameKind.THOUGHT, label='Thinking', text=' two',
            meta={'stream': 'append'},
        ))
        bus.close_thinking()
        self.assertFalse(bus._thinking_open)
        bus.put(Frame(
            kind=FrameKind.THOUGHT, label='SLACK_FIND', text='[]',
            meta={'tool_result': True},
        ))

        frames = list(bus.drain())
        self.assertEqual(
            [(f.label, f.text, f.meta.get('stream') or f.meta.get('tool_result'))
             for f in frames],
            [
                ('Thinking', 'one', 'start'),
                ('Thinking', ' two', 'append'),
                ('SLACK_FIND', '[]', True),
            ],
        )
