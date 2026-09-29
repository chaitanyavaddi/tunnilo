import json
import logging

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import StreamingHttpResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.html import escape
from django.views import View

from agents.models import Agent
from core import sse
from chats.mixins import ChatPermissionRequiredMixin
from chats.schemas import ChatMessageSchema
from chats.services import ChatRunner, ChatService, ResumeChatTurn, SendChatMessage
from core.mixins import OrgMemberRequiredMixin
from engine.commands import memory_forget_chat, memory_scope_for, missing_credential
from utils.view_helper import htmx, redirect_to

logger = logging.getLogger(__name__)

# Plain Django partials, deliberately NOT cotton components: they are rendered
# both by render_to_string here and by {% include %} from the chat organism, so
# a streamed bubble and a reloaded bubble are the same markup by construction.
# They also stay out of templates/cotton/, which the cotton loader owns.
FRAGMENTS = 'partials/chat/'

ACCESS_DRAFT_PREFIX = 'ACCESS_REQUEST_DRAFT::'


def _sse_response(frame_iter):
    response = StreamingHttpResponse(frame_iter, content_type='text/event-stream')
    # Nothing about a live stream should be cached or buffered.
    response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response['X-Accel-Buffering'] = 'no'   # nginx would otherwise hold it
    return response


def _css_attr(value):
    """Escape a value for use inside a double-quoted CSS attribute selector."""
    return (value or '').replace('\\', '\\\\').replace('"', '\\"')


def _css_ident(value):
    """Strip to a CSS identifier safe in an unquoted attribute selector."""
    import re
    return re.sub(r'[^A-Za-z0-9_-]', '', value or '')


def _access_draft_html(raw_json, chat):
    """Ivory card for a drafted AccessRequest — human clicks to send."""
    from agents.access_requests import AccessDraft
    try:
        draft = AccessDraft.from_json(raw_json)
    except (TypeError, ValueError, json.JSONDecodeError):
        return ''
    tools_url = ''
    if draft.can_enable and draft.operation_public_id:
        try:
            tools_url = (
                reverse('agents:operation', kwargs={'public_id': draft.operation_public_id})
                + '?tab=tools'
            )
        except Exception:
            tools_url = draft.operation_tools_path
    return render_to_string(f'{FRAGMENTS}chat_access_request.html', {
        'draft': draft,
        'draft_json': draft.to_json(),  # template escapes the attr value
        'operation_tools_url': tools_url,
        'action_url': reverse('chats:access_request', kwargs={'chat_id': chat.pk}),
    })


def _merge_step_text(steps, label, text, *, prefix='\n\n'):
    """Append text onto the latest matching step (tool result → tool args)."""
    if not text:
        return
    for step in reversed(steps):
        if step.get('label') == label:
            prior = (step.get('text') or '').rstrip()
            step['text'] = f'{prior}{prefix}{text}'.strip() if prior else text
            return
    steps.append({'kind': 'tool', 'label': label, 'text': text})


def _append_step_text(steps, label, text):
    """Append a thinking delta onto the latest matching step."""
    if not text:
        return
    for step in reversed(steps):
        if step.get('label') == label:
            step['text'] = (step.get('text') or '') + text
            return
    steps.append({'kind': 'thought', 'label': label, 'text': text})


def _explore_counts(steps):
    thoughts = sum(1 for s in steps if s.get('kind') == 'thought')
    tools = sum(1 for s in steps if s.get('kind') == 'tool')
    return thoughts, tools


def _explore_label(thoughts, tools, *, done=False):
    """One-line trail summary — updated in place while the stream runs."""
    verb = 'Explored' if done else 'Exploring'
    bits = []
    if thoughts:
        bits.append(f'{thoughts} thought{"s" if thoughts != 1 else ""}')
    if tools:
        bits.append(f'{tools} tool{"s" if tools != 1 else ""}')
    if not bits:
        return f'{verb}…'
    return f'{verb} · ' + ' · '.join(bits)


def _attach_explore(message, steps, *, done=True):
    """Stamp counts onto the message so the final bubble template can render
    the collapsed Exploring/Explored line without re-deriving kinds."""
    thoughts, tools = _explore_counts(steps)
    message.tool_calls = steps
    message.explore_thoughts = thoughts
    message.explore_tools = tools
    return thoughts, tools


def _chat_url(agent, chat=None):
    """Back to the agent workspace with the chat tab open — view state stays
    in the URL, same as every other pane in this screen."""
    base = reverse('agents:detail', kwargs={'public_id': agent.public_id})
    return f'{base}?tab=chat&chat={chat.pk}' if chat else f'{base}?tab=chat'


def _pane_ctx(org, agent, chat):
    """Everything the chat organism needs, and nothing else — the workspace's
    own context builder does far more work (agent tree, operations, run
    metrics) than switching conversations requires.
    """
    return {
        'agent': agent,
        'chats': list(ChatService.direct_chats(agent)),
        'active_chat': chat,
        'chat_messages': ChatService.messages(chat),
        'llm_credential_missing': missing_credential(agent.llm_model or 'openai/gpt-4o'),
        # Only an htmx swap needs the tab row's actions re-sent out-of-band;
        # on first paint the workspace renders them itself.
        'oob': True,
    }


class ChatPaneView(OrgMemberRequiredMixin, View):
    """The chat pane on its own, for switching conversations without a page
    load.

    Renders the same organism the workspace embeds, so a conversation opened
    by htmx and one opened by a full page load are identical. `?chat=` is still
    honoured on the full page, so the URL stays the source of truth and a
    deep link keeps working — this is purely a faster path to the same state.
    """

    def get(self, request, public_id):
        agent = get_object_or_404(Agent, org=request.org, public_id=public_id)
        if not request.user.has_perm('agents.view_agent', agent):
            raise PermissionDenied('Missing permission: agents.view_agent')

        raw_id = request.GET.get('chat', '')
        chat = None
        if raw_id.isdigit():
            # Scoped to this agent, so a chat id from elsewhere can't be
            # opened by editing the query string.
            chat = ChatService.direct_chats(agent).filter(pk=int(raw_id)).first()
        if chat is None:
            chat = ChatService.direct_chats(agent).first()

        response = render(request, f'{FRAGMENTS}chat_pane.html',
                          _pane_ctx(request.org, agent, chat))
        # Keeps the address bar honest after an htmx swap, so a reload or a
        # copied link lands on the thread the user is actually looking at.
        if chat:
            response['HX-Replace-Url'] = _chat_url(agent, chat)
        return response


class ChatCreateView(OrgMemberRequiredMixin, View):
    def post(self, request, public_id):
        agent = get_object_or_404(Agent, org=request.org, public_id=public_id)
        if not request.user.has_perm('agents.view_agent', agent):
            raise PermissionDenied('Missing permission: agents.view_agent')
        chat = ChatService.for_agent(request.org, agent, request.user)

        # Created from the pane's "+" button: swap the new (empty)
        # conversation in rather than reloading the whole workspace.
        if htmx(request):
            response = render(request, f'{FRAGMENTS}chat_pane.html',
                              _pane_ctx(request.org, agent, chat))
            response['HX-Replace-Url'] = _chat_url(agent, chat)
            return response
        return redirect_to(request, _chat_url(agent, chat))


class ChatSendView(ChatPermissionRequiredMixin, View):
    """POST a message into a conversation, stream the reply back over the
    same request.

    The permission gate is the mixin, so it runs before a single byte is
    written — a streaming response can't be un-sent once it has started, which
    makes "check first, then stream" the only safe order.
    """
    permission_required = 'chats.send_message'

    def post(self, request, chat_id):
        chat = self.chat
        data = ChatMessageSchema.from_post(request)
        if not data.is_valid():
            # Validation failures are not worth a stream: re-render the
            # composer with the message in it.
            return self._composer_only(request, chat)

        command = SendChatMessage(chat, data.content, request.user)
        return _sse_response(self._frames(chat, ChatRunner.stream(command), request.user))

    def _frames(self, chat, frame_iter, user):
        agent = chat.agent
        yield sse.comment('open')

        # A ticket's conversation gets its own pair of templates instead of
        # the plain 1:1 ones — see partials/chat/task_chat_message.html for
        # why that's a structural difference, not a style one. hasattr is the
        # safe way to probe a reverse OneToOne: Django's
        # RelatedObjectDoesNotExist subclasses AttributeError specifically so
        # this works.
        is_task_chat = hasattr(chat, 'task')
        message_template = 'task_chat_message.html' if is_task_chat else 'chat_message.html'
        pending_template = 'task_chat_pending.html' if is_task_chat else 'chat_pending.html'

        # Collected so the final message can be re-rendered with the step
        # rail still attached. The terminal swap replaces the whole pending
        # bubble, so anything only present in that bubble is discarded with
        # it — which is how the chips used to disappear the moment the reply
        # arrived. Shaped as label/text to match the ChatRunEvent fields the
        # reload path supplies, so one template renders both. Includes
        # thoughts (Plan / Thinking) in seq order with tool calls.
        steps = []
        run = None

        try:
            for frame in frame_iter:
                if frame.kind == 'start':
                    run = frame.run
                    # The user's own bubble plus the shell the reply grows into,
                    # in one event so the log never shows a lone pending bubble
                    # with nothing above it — unless that bubble is already on
                    # the page (ChatRunner.resume()), in which case there's only
                    # the shell.
                    html = self._render(pending_template, {'agent': agent, 'run': run})
                    if frame.message:
                        html = self._render(message_template, {
                            'agent': agent, 'message': frame.message, 'chat': chat,
                        }) + html
                    yield sse.partial(html, target='#chat-log')
                    # NOTE: the composer is deliberately never swapped from here.
                    # #chat-composer is the element the hx-post came from, so it
                    # owns the SSE connection — replacing it tears the stream down
                    # mid-reply and everything after this frame is lost. The
                    # textarea is cleared client-side on submit instead, which is
                    # also more responsive than waiting for a round trip.

                elif frame.kind == 'status':
                    yield sse.partial(
                        self._render('chat_status.html', {'label': frame.label}),
                        target=f'#run-{frame.run.pk}-status', swap='innerHTML',
                    )

                elif frame.kind == 'heartbeat':
                    # Comment-only SSE keeps proxies/browsers from treating a
                    # long tool/LLM gap as a dead connection (list-users was
                    # dying around 15s while CrewAI still had ~30s of work).
                    yield sse.comment('ping')

                elif frame.kind == 'tool':
                    # The arguments live on the engine's ToolCall, not on the
                    # frame — a frame may carry a label with no call behind it.
                    call = frame.tool
                    label = (call.name if call else frame.label) or 'tool'
                    detail = call.arguments if call else ''
                    steps.append({'kind': 'tool', 'label': label, 'text': detail})
                    run_pk = frame.run.pk
                    yield sse.partial(
                        self._render('chat_tool_call.html', {
                            'label': label,
                            'detail': detail,
                            'tool_name': _css_ident(label) or 'tool',
                        }),
                        target=f'#run-{run_pk}-tools',
                    )
                    thoughts, tools = _explore_counts(steps)
                    yield sse.partial(
                        escape(_explore_label(thoughts, tools)),
                        target=f'#run-{run_pk}-explore-label',
                        swap='innerHTML',
                    )

                elif frame.kind == 'thought':
                    meta = getattr(frame, 'meta', None) or {}
                    label = frame.label or 'Thought'
                    text = frame.text or ''
                    run_pk = frame.run.pk

                    if meta.get('tool_result'):
                        # Merge into the open tool step — not a second rail entry.
                        # Unquoted CSS attr selector — quoted values inside
                        # hx-target="..." used to abort the SSE stream.
                        draft_html = None
                        detail = text
                        if text.startswith(ACCESS_DRAFT_PREFIX):
                            draft_html = _access_draft_html(
                                text[len(ACCESS_DRAFT_PREFIX):], chat)
                            detail = 'Drafted a tool permission request for the user.'
                        _merge_step_text(steps, label, detail, prefix='\n\n→ ')
                        safe = _css_ident(label) or 'tool'
                        target = (
                            f'#run-{run_pk}-tools '
                            f'[data-tool-name={safe}] [data-tool-out]'
                        )
                        yield sse.partial(
                            f'<pre class="chat-tool-step__detail mt-1">{escape(detail)}</pre>',
                            target=target,
                            swap='innerHTML',
                        )
                        if draft_html:
                            yield sse.partial(
                                draft_html,
                                target=f'#run-{run_pk}-tools',
                            )
                        continue

                    if meta.get('stream') == 'append':
                        _append_step_text(steps, label, text)
                        yield sse.partial(
                            escape(text),
                            target=f'#run-{run_pk}-thinking',
                        )
                        continue

                    # Plan, or the opening Thinking chunk.
                    detail_id = f'run-{run_pk}-thinking' if label == 'Thinking' else ''
                    steps.append({'kind': 'thought', 'label': label, 'text': text})
                    yield sse.partial(
                        self._render('chat_thought.html', {
                            'label': label,
                            'detail': text,
                            'detail_id': detail_id,
                            'status': 'in-progress',
                        }),
                        target=f'#run-{run_pk}-tools',
                    )
                    thoughts, tools = _explore_counts(steps)
                    yield sse.partial(
                        escape(_explore_label(thoughts, tools)),
                        target=f'#run-{run_pk}-explore-label',
                        swap='innerHTML',
                    )

                elif frame.kind == 'text':
                    # Appended as a text node, so the growing reply keeps its own
                    # newlines under whitespace-pre-wrap.
                    yield sse.partial(
                        escape(frame.text),
                        target=f'#run-{frame.run.pk}-text',
                    )

                elif frame.kind in ('done', 'error'):
                    # Replace the whole pending bubble with the persisted one, so
                    # what's on screen after the stream is byte-identical to what
                    # a page reload would render — including the tool calls, which
                    # get read back from the run's events on reload. Collapsed by
                    # default; open-state during the stream is intentionally not
                    # carried across this final swap.
                    _attach_explore(frame.message, steps, done=True)
                    yield sse.partial(
                        self._render(message_template, {
                            'agent': agent, 'message': frame.message, 'chat': chat,
                        }),
                        target=f'#run-{frame.run.pk}-bubble', swap='outerHTML',
                    )
                    yield sse.release()
        except Exception as exc:
            # A mid-stream bug used to leave the pending bubble spinning forever
            # (NameError on tool_result was one). Surface the failure and tear
            # the runner down so the run settles instead of looking hung.
            #
            # Clear-chat deletes the run while SSE is still open — that is not
            # a user-facing failure; writing an error bubble after clear is what
            # made the pane look "stuck" on NotUpdated.
            logger.exception('Chat SSE stream failed')
            run_gone = (
                run is not None
                and not type(run).objects.filter(pk=run.pk).exists()
            )
            if run is not None and not run_gone:
                message = ChatService.add_assistant_message(
                    chat,
                    f'The reply stream failed: {type(exc).__name__}: {exc}',
                    agent=agent,
                    is_error=True,
                )
                _attach_explore(message, steps, done=True)
                yield sse.partial(
                    self._render(message_template, {
                        'agent': agent, 'message': message, 'chat': chat,
                    }),
                    target=f'#run-{run.pk}-bubble', swap='outerHTML',
                )
                yield sse.release()
            try:
                frame_iter.close()
            except Exception:
                pass

    def _render(self, name, ctx):
        return render_to_string(f'{FRAGMENTS}{name}', ctx)

    def _composer_only(self, request, chat):
        return render(request, f'{FRAGMENTS}chat_composer.html', {
            'agent': chat.agent, 'chat': chat,
        })


class ChatResumeView(ChatSendView):
    """Runs the agent against a conversation's existing opening message
    instead of a freshly-typed one — for a ticket, whose first turn is
    recorded before anyone visits the page."""

    permission_required = 'chats.send_message'

    def post(self, request, chat_id):
        command = ResumeChatTurn(self.chat, request.user)
        return _sse_response(self._frames(self.chat, ChatRunner.resume(command), request.user))


class ChatAccessRequestView(ChatPermissionRequiredMixin, View):
    """Human confirms a drafted tool-permission ask from the chat card."""
    permission_required = 'chats.send_message'

    def post(self, request, chat_id):
        from agents.access_requests import AccessDraft, submit_access_request

        raw = request.POST.get('draft', '')
        try:
            draft = AccessDraft.from_json(raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            return render(request, f'{FRAGMENTS}chat_access_request_sent.html', {
                'action_slug': '?', 'approver': 'an admin',
            })
        # Scope the draft to this chat's org — never trust client org_id alone.
        draft.org_id = self.chat.org_id
        if self.chat.agent_id:
            draft.agent_id = self.chat.agent_id
            draft.team_id = self.chat.agent.team_id
        row = submit_access_request(user=request.user, draft=draft)
        return render(request, f'{FRAGMENTS}chat_access_request_sent.html', {
            'action_slug': draft.tool_slug or draft.action_slug,
            'approver': draft.approver if row else draft.approver,
        })


class ChatClearView(ChatPermissionRequiredMixin, View):
    """Empties the bench without destroying it.

    The test chat is one conversation per person per agent (item 2
    feedback), so "clear" has to leave that row in place — deleting it and
    letting the next render make another is how the pane ended up with a
    pile of abandoned empty chats. The runs go with the messages: they were
    only ever this transcript's own attempts, and a Logs tab still listing
    runs whose conversation no longer exists is a dead end.
    """
    permission_required = 'chats.delete_chat'

    def post(self, request, chat_id):
        chat = self.chat
        agent = chat.agent

        memory_forget_chat(
            memory_scope_for(chat.org_id, chat.agent_id, chat.created_by_id), chat.pk)
        chat.runs.all().delete()
        chat.messages.all().delete()

        if htmx(request):
            return render(request, f'{FRAGMENTS}chat_pane.html',
                          _pane_ctx(request.org, agent, chat))
        return redirect_to(request, _chat_url(agent, chat))


class ChatDeleteView(ChatPermissionRequiredMixin, View):
    permission_required = 'chats.delete_chat'

    def post(self, request, chat_id):
        agent = self.chat.agent
        chat_pk = self.chat.pk

        # Memories derived from this conversation live outside the ORM, so
        # CASCADE won't touch them. Without this the delete button would be
        # lying: the content would stay recallable by the same agent.
        memory_forget_chat(
            memory_scope_for(self.chat.org_id, self.chat.agent_id, self.chat.created_by_id),
            chat_pk,
        )
        self.chat.delete()

        if htmx(request):
            # Fall through to whichever thread is now most recent.
            chat = ChatService.direct_chats(agent).first()
            response = render(request, f'{FRAGMENTS}chat_pane.html',
                              _pane_ctx(request.org, agent, chat))
            response['HX-Replace-Url'] = _chat_url(agent, chat)
            return response

        messages.success(request, 'Chat deleted')
        return redirect_to(request, _chat_url(agent))
