"""Operations — what an agent can be asked to do, and what each job may reach.

Three things live here, in the order they matter:

  * `OperationReferences` — the `{{tool:slug}}` / `{{knowledge:slug}}` syntax
    the instructions are written in. A reference is how a person says "use
    this one, here", which is both clearer than naming a tool in prose and the
    thing that decides what the operation is allowed to touch at all.
  * `OperationService` — making, writing and wiring one.
  * The blank an operation opens with.
"""
import re
from dataclasses import dataclass

from django.db.models import Count
from django.utils.text import slugify

from agents.models import Operation, OperationKnowledge, OperationTool
from core.markdown import render_markdown
from core.naming import AutoName
from knowledge.access import LibraryAccess
from knowledge.models import KnowledgeSource
from skills.models import Skill
from tools.models import Tool

TOOL, KNOWLEDGE = 'tool', 'knowledge'

# kind → (join model, the FK name on it, the model it points at)
LINKS = {
    TOOL:      (OperationTool, 'tool', Tool),
    KNOWLEDGE: (OperationKnowledge, 'source', KnowledgeSource),
}

NEW_OPERATION = 'New operation'

# What a new operation opens with. Prose, not a form: the agent reads this
# verbatim, so the headings are for the person writing and the sentences under
# them are the questions they are answering.
TEMPLATE_MARKDOWN = (
    '## Operation role\n'
    'What is this operation responsible for?\n\n'
    '## Inputs\n'
    'What information does this operation receive?\n\n'
    '## Actions\n'
    '- What should this operation do?\n'
    '- When should it use tools or APIs? Type `{{` to name one.\n\n'
    '## Output\n'
    '- What should the response look like?\n'
    '- Include any structure, formatting, or fields required.\n\n'
    '## Rules\n'
    'Any constraints this operation must follow.\n'
)


@dataclass(frozen=True)
class Reference:
    """One `{{...}}` in an operation's instructions."""
    kind: str
    slug: str

    @property
    def token(self) -> str:
        return '{{%s:%s}}' % (self.kind, self.slug)


class OperationReferences:
    """The `{{ }}` syntax, in both directions.

    Stored as `{{tool:read-file}}` rather than as the tool's display name,
    because a name is a thing people rename and a reference that breaks on a
    rename is worse than no reference. What the model is handed is the
    resolved name, expanded at prompt time.
    """

    PATTERN = re.compile(r'\{\{\s*(tool|knowledge)\s*:\s*([a-z0-9][a-z0-9_-]*)\s*\}\}', re.IGNORECASE)

    @staticmethod
    def parse(text: str) -> list:
        """Every reference in the body, in order, deduplicated."""
        seen, found = set(), []
        for kind, slug in OperationReferences.PATTERN.findall(text or ''):
            reference = Reference(kind.lower(), slug.lower())
            if reference.token not in seen:
                seen.add(reference.token)
                found.append(reference)
        return found

    @staticmethod
    def resolve(org, text: str) -> dict:
        """Referenced rows this org actually has, by kind then slug. A
        reference to something that was deleted resolves to nothing and is
        rendered as plain text rather than left as `{{...}}` — the agent
        should read a sentence, not a template it cannot fill."""
        wanted = OperationReferences.parse(text)
        slugs = {kind: {r.slug for r in wanted if r.kind == kind} for kind in LINKS}
        return {
            TOOL: {t.slug: t for t in Tool.objects.filter(org=org, slug__in=slugs[TOOL])},
            KNOWLEDGE: {k.slug: k for k in KnowledgeSource.objects.filter(org=org, slug__in=slugs[KNOWLEDGE])},
        }

    @staticmethod
    def render(org, text: str) -> str:
        """The body as a prompt sees it — every reference expanded to the
        real name of the thing it points at."""
        found = OperationReferences.resolve(org, text)

        def expand(match):
            kind, slug = match.group(1).lower(), match.group(2).lower()
            row = found.get(kind, {}).get(slug)
            if row is None:
                return slug.replace('-', ' ')
            return f'`{row.name}`' if kind == TOOL else f'“{row.name}”'

        return OperationReferences.PATTERN.sub(expand, text or '')


class OperationService:
    """Making, writing and wiring one operation."""

    @staticmethod
    def rows(agent):
        """The agent's operations, with how much each one reaches — the table
        on the agent's page."""
        return (Operation.objects.filter(agent=agent)
                .annotate(tool_count=Count('operation_tools', distinct=True),
                          knowledge_count=Count('operation_knowledge_links', distinct=True))
                .select_related('skill')
                .order_by('order', 'name'))

    @staticmethod
    def open(agent, slug):
        """The operation being edited, or None. Scoped to the agent because a
        slug in a form post is whatever was typed."""
        if not slug:
            return None
        return (Operation.objects.filter(agent=agent, slug=slug)
                .select_related('skill', 'org').first())

    @staticmethod
    def open_by_public_id(org, public_id):
        """Resolve an operation by its opaque URL id inside this org."""
        if not public_id:
            return None
        return (Operation.objects.filter(org=org, public_id=public_id)
                .select_related('skill', 'org', 'agent', 'agent__team',
                                'agent__owner', 'agent__folder')
                .first())

    @staticmethod
    def create(agent, user=None, *, name: str = '') -> Operation:
        """Make an operation from the new-operation modal and open it.

        `name` comes from the modal. Empty falls back to "New operation"
        (numbered if needed). Its skill is born with it: an operation with no
        instructions is the thing you came here to write.
        """
        taken = Operation.objects.filter(agent=agent)
        name = (name or '').strip()[:200]
        if not name:
            name = AutoName.next(NEW_OPERATION, taken.values_list('name', flat=True))
        slug = AutoName.unique_slug(slugify(name) or 'operation',
                                    taken.values_list('slug', flat=True))

        skills = Skill.objects.filter(org=agent.org)
        skill = Skill.objects.create(
            org=agent.org, name=name[:64],
            slug=AutoName.unique_slug(f'{agent.slug}-{slug}', skills.values_list('slug', flat=True)),
            # `body_html` is what the instructions editor actually renders —
            # leaving it blank here left every new operation opening on an
            # empty page even though the questions to answer were sitting
            # right there in markdown_body, unrendered.
            description='', markdown_body=TEMPLATE_MARKDOWN,
            body_html=render_markdown(TEMPLATE_MARKDOWN),
            status=Skill.Status.DRAFT, created_by=user,
        )
        order = (taken.count() or 0)
        return Operation.objects.create(
            org=agent.org, agent=agent, name=name, slug=slug,
            skill=skill, order=order,
            # Off by default: a fresh operation is a page of unanswered
            # questions, not something the agent should try running yet.
            is_enabled=False,
        )

    @staticmethod
    def autosave(operation, *, name=None, description=None,
                 markdown=None, body_html=None) -> Operation:
        """One keystroke-driven write.

        Two ways into the body, one pair of columns. Whichever form was edited
        is the source and the other is derived from it, so the two can never
        drift into the agent reading something the author never wrote.

        Writing a reference is also how a tool gets attached. Naming one in
        the instructions and then having to tick a box to allow it is asking
        the same question twice, and the second question is the one people
        forget — which is an agent told to use a tool it cannot reach.
        """
        from core.html_text import HtmlToMarkdown
        from core.markdown import render_markdown

        if operation.library_operation_id:
            # A linked copy follows its library operation; edits happen there
            # (agents.library), or after detaching.
            return operation

        fields = ['updated_at']
        if name is not None and name.strip() and name.strip() != operation.name:
            operation.name = name.strip()[:200]
            # The slug does NOT follow the name. The editor URL is the opaque
            # public_id, but slug still keys skill uniqueness and a few form
            # posts — freezing it keeps those from drifting.
            fields += ['name']
        name_changed = 'name' in fields
        description_changed = False
        if description is not None:
            new_desc = description.strip()[:500]
            description_changed = new_desc != (operation.description or '')
            operation.description = new_desc
            fields.append('description')
        operation.save(update_fields=fields)

        skill = operation.skill
        if markdown is not None:
            skill.markdown_body = markdown
            skill.body_html = render_markdown(markdown) if markdown.strip() else ''
        elif body_html is not None:
            skill.body_html = body_html
            skill.markdown_body = HtmlToMarkdown.convert(body_html)
        skill.name = operation.name[:64]
        skill.description = operation.description[:1024]
        skill.save(update_fields=['name', 'description', 'body_html',
                                  'markdown_body', 'updated_at'])

        OperationService.sync_references(operation)
        # Strip any legacy baked Composio block from the editor body. The
        # runtime note is injected at prompt time, not stored here.
        if markdown is not None or body_html is not None:
            OperationService.refresh_composio_guidance(operation)
        return operation

    @staticmethod
    def sync_references(operation):
        """Attach everything the instructions name. Never detaches: a tool
        someone attached deliberately and then stopped mentioning is still a
        tool they attached deliberately."""
        found = OperationReferences.resolve(operation.org, operation.skill.markdown_body)
        for kind, rows in found.items():
            join, field, _ = LINKS[kind]
            for row in rows.values():
                # Naming a file in the instructions is not a way around its
                # scope: one this agent's team cannot use is left unattached.
                if kind == KNOWLEDGE and not LibraryAccess.can_use(row, operation.agent):
                    continue
                join.objects.get_or_create(operation=operation, **{field: row})

    @staticmethod
    def attached(operation) -> dict:
        return {
            TOOL: set(operation.operation_tools.values_list('tool_id', flat=True)),
            KNOWLEDGE: set(operation.operation_knowledge_links.values_list('source_id', flat=True)),
        }

    @staticmethod
    def toggle(operation, kind, pk):
        """Attach or detach one resource. Returns None when the kind or the id
        was not something this operation may reach — a posted id is whatever
        the form said, not whatever exists."""
        if kind not in LINKS or not str(pk).isdigit():
            return None
        if kind == KNOWLEDGE and operation.library_operation_id:
            return None  # a linked copy's knowledge is the library operation's
        join, field, model = LINKS[kind]
        row = model.objects.filter(pk=int(pk), org=operation.org).first()
        if row is None:
            return None

        existing = join.objects.filter(operation=operation, **{field: row})
        if existing.exists():
            existing.delete()
            return False
        if kind == KNOWLEDGE and not LibraryAccess.can_use(row, operation.agent):
            return None
        join.objects.create(operation=operation, **{field: row})
        return True

    @staticmethod
    def attach_actions(operation, action_ids: list) -> int:
        """Pin explicit Composio actions (advanced; prefer attach_platform).

        Prefer `attach_platform` / `sync_platform_actions(..., mode='app')` for
        the default whole-app attach. This path narrows a link to the union of
        posted IntegrationTool slugs (converting a prior null whole-app link
        into pins). Returns how many new action slugs were added.
        """
        from tools.models import IntegrationTool

        ids = []
        for raw in action_ids or []:
            if str(raw).isdigit():
                ids.append(int(raw))
        if not ids:
            return 0

        actions = list(
            IntegrationTool.objects.filter(
                pk__in=ids, is_enabled=True, integration__org=operation.org,
            ).select_related('integration')
        )
        if not actions:
            return 0

        by_toolkit = {}
        for action in actions:
            by_toolkit.setdefault(action.integration.toolkit_slug, []).append(action)

        added = 0
        for toolkit_slug, chosen in by_toolkit.items():
            stub = Tool.objects.filter(
                org=operation.org, slug=f'composio-{toolkit_slug}',
                kind=Tool.Kind.COMPOSIO, is_active=True,
            ).first()
            if stub is None:
                continue
            link, _ = OperationTool.objects.get_or_create(
                operation=operation, tool=stub)
            # null (whole app) → [] before union; picking pins narrows it.
            slugs = list(link.action_slugs or [])
            before = set(slugs)
            for action in chosen:
                if action.slug not in before:
                    slugs.append(action.slug)
                    added += 1
            link.action_slugs = slugs
            link.save(update_fields=['action_slugs'])
        OperationService.refresh_composio_guidance(operation)
        return added

    @staticmethod
    def sync_actions(operation, action_ids: list) -> None:
        """Replace this operation's selected actions with exactly the posted ids.

        The Add tools dropdown is the source of truth: checking adds, unchecking
        removes, and clearing every action under a platform detaches that app.
        Non-Composio tool links are left alone.
        """
        from tools.models import IntegrationTool

        ids = [int(raw) for raw in (action_ids or []) if str(raw).isdigit()]
        actions = list(
            IntegrationTool.objects.filter(
                pk__in=ids, is_enabled=True, integration__org=operation.org,
            ).select_related('integration')
        ) if ids else []

        by_toolkit = {}
        for action in actions:
            by_toolkit.setdefault(action.integration.toolkit_slug, []).append(action)

        keep_tool_ids = set()
        for toolkit_slug, chosen in by_toolkit.items():
            stub = Tool.objects.filter(
                org=operation.org, slug=f'composio-{toolkit_slug}',
                kind=Tool.Kind.COMPOSIO, is_active=True,
            ).first()
            if stub is None:
                continue
            link, _ = OperationTool.objects.get_or_create(
                operation=operation, tool=stub)
            link.action_slugs = [action.slug for action in chosen]
            link.save(update_fields=['action_slugs'])
            keep_tool_ids.add(stub.pk)

        for link in list(operation.operation_tools.select_related('tool')):
            if link.tool.kind == Tool.Kind.COMPOSIO and link.tool_id not in keep_tool_ids:
                link.delete()
        OperationService.refresh_composio_guidance(operation)

    @staticmethod
    def attach_platform(operation, toolkit_slug: str):
        """Attach a toolkit stub as whole-app (search discovers actions)."""
        slug = (toolkit_slug or '').strip()
        if not slug:
            return None
        stub = Tool.objects.filter(
            org=operation.org, slug=f'composio-{slug}',
            kind=Tool.Kind.COMPOSIO, is_active=True,
        ).first()
        if stub is None:
            return None
        link, _ = OperationTool.objects.get_or_create(
            operation=operation, tool=stub)
        if link.action_slugs is not None:
            link.action_slugs = None
            link.save(update_fields=['action_slugs'])
        OperationService.refresh_composio_guidance(operation)
        return link

    @staticmethod
    def sync_platform_actions(operation, toolkit_slug: str, action_ids: list,
                              *, mode: str = '') -> None:
        """Sync one toolkit on this operation; leave other apps alone.

        mode='app'  — whole app (action_slugs=None); search discovers actions.
        otherwise   — pin exactly the posted IntegrationTool ids; empty = detach.
        """
        from tools.models import IntegrationTool

        slug = (toolkit_slug or '').strip()
        if not slug:
            return

        stub = Tool.objects.filter(
            org=operation.org, slug=f'composio-{slug}',
            kind=Tool.Kind.COMPOSIO, is_active=True,
        ).first()
        if stub is None:
            return

        if (mode or '').strip().lower() in ('app', 'whole', 'whole_app'):
            link, _ = OperationTool.objects.get_or_create(
                operation=operation, tool=stub)
            link.action_slugs = None
            link.save(update_fields=['action_slugs'])
            OperationService.refresh_composio_guidance(operation)
            return

        ids = [int(raw) for raw in (action_ids or []) if str(raw).isdigit()]
        enabled_qs = IntegrationTool.objects.filter(
            is_enabled=True,
            integration__org=operation.org,
            integration__toolkit_slug=slug,
            lane=IntegrationTool.Lane.PERSONAL,
        )
        enabled_ids = set(enabled_qs.values_list('pk', flat=True))
        # Selecting every org-enabled tool is the same as Entire app.
        if ids and enabled_ids and set(ids) == enabled_ids:
            link, _ = OperationTool.objects.get_or_create(
                operation=operation, tool=stub)
            link.action_slugs = None
            link.save(update_fields=['action_slugs'])
            OperationService.refresh_composio_guidance(operation)
            return

        actions = list(
            IntegrationTool.objects.filter(
                pk__in=ids, is_enabled=True,
                integration__org=operation.org,
                integration__toolkit_slug=slug,
            )
        ) if ids else []

        if not actions:
            OperationTool.objects.filter(operation=operation, tool=stub).delete()
            OperationService.refresh_composio_guidance(operation)
            return

        link, _ = OperationTool.objects.get_or_create(
            operation=operation, tool=stub)
        link.action_slugs = [action.slug for action in actions]
        link.save(update_fields=['action_slugs'])
        OperationService.refresh_composio_guidance(operation)

    @staticmethod
    def refresh_composio_guidance(operation):
        """Strip baked Composio notes from the editor skill (prompt injects them)."""
        from agents.composio_guidance import strip_from_skill
        try:
            strip_from_skill(operation)
        except Exception:
            # Never block tool attach / save on the cleanup.
            import logging
            logging.getLogger(__name__).exception(
                'Composio guidance strip failed for operation %s', operation.pk)

    @staticmethod
    def set_enabled(operation, on: bool):
        operation.is_enabled = bool(on)
        operation.save(update_fields=['is_enabled', 'updated_at'])
        return operation

    @staticmethod
    def delete(operation):
        """The skill goes with it — see the post_delete receiver on Operation,
        which does that for every path, not only this one."""
        operation.delete()

    # ── What the engine is handed ───────────────────────────────────

    @staticmethod
    def for_prompt(agent) -> list:
        """This agent's enabled operations, each as a resolved SKILL.md body.

        Published only, and non-empty only: an operation nobody has written
        yet would otherwise teach the agent a page of placeholder questions.
        """
        operations = (Operation.objects.filter(agent=agent, is_enabled=True)
                      .select_related('skill').order_by('order', 'name'))
        return [op for op in operations if (op.skill.markdown_body or '').strip()]

    @staticmethod
    def tools_for(agent):
        """Every tool any enabled operation of this agent may call.

        The union rather than a per-operation split, because CrewAI provisions
        tools on the Agent and picks between them itself. Narrowing is still
        real — a tool no operation names is a tool this agent never sees.
        """
        return Tool.objects.filter(
            is_active=True, tool_operations__operation__agent=agent,
            tool_operations__operation__is_enabled=True,
        ).distinct()

    @staticmethod
    def knowledge_for(agent):
        # Intersected with what the agent may use *now*, not only what it was
        # allowed when the link was made.
        return LibraryAccess.for_agent(agent).filter(
            source_operations__operation__agent=agent,
            source_operations__operation__is_enabled=True,
        ).distinct()


class OperationPicker:
    """What the `{{ }}` picker offers once tools are attached.

    Tools come from the agent's team Integrations — apps the org enabled and
    made available to this team. The Add tools dropdown attaches them; the
    picker only lists what is already on the operation.
    """

    @staticmethod
    def team_apps(agent, operation, user=None) -> list:
        """Connected apps this team can use, with attach state for the operation.

        Only apps the current user can actually run (personal or shared
        credentials). Enabled-but-not-connected apps stay on Integrations —
        this tab is for picking tools, not managing connections.
        """
        from integrations.service import IntegrationService
        from tools.models import Approval

        attached_ids = OperationService.attached(operation)[TOOL]
        uses = OperationChecks.tool_uses(operation)
        links = list(operation.operation_tools.select_related('tool'))
        picked_by_tool = {
            link.tool_id: set(link.action_slugs or [])
            for link in links
        }
        whole_app_ids = {
            link.tool_id for link in links if link.action_slugs is None
        }
        rows = []
        for integration in IntegrationService.for_team(agent.team):
            if user is None or not IntegrationService.usable_for(integration, user):
                continue
            tool = Tool.objects.filter(
                org=agent.org,
                slug=f'composio-{integration.toolkit_slug}',
                kind=Tool.Kind.COMPOSIO,
                is_active=True,
            ).first()
            if tool is None:
                continue
            # Full catalogue for pinning — not the sparse sensitive-exceptions
            # list (`team_tool_rows`) used on the Integrations pane.
            actions = IntegrationService.catalogue_tool_rows(
                integration, agent.team, show='enabled')
            picked = picked_by_tool.get(tool.pk, set())
            whole = tool.pk in whole_app_ids
            # Whole-app = all org-enabled tools selected in the picker UI.
            action_rows = [
                {
                    'tool': action.tool,
                    'grant': action.grant,
                    'selected': whole or action.tool.slug in picked,
                    'sensitive': action.grant.approval > Approval.NONE,
                    'approval_label': (
                        action.grant.approval_label
                        if action.grant.approval > Approval.NONE else ''
                    ),
                }
                for action in actions
            ]
            on_operation = [a for a in action_rows if a['selected']]
            sensitive_all = [a for a in action_rows if a['sensitive']]
            # What the author needs to know will pause for a human yes.
            if whole:
                sensitive_in_scope = sensitive_all
            elif on_operation:
                sensitive_in_scope = [a for a in on_operation if a['sensitive']]
            else:
                sensitive_in_scope = []
            by_risk = {r: [] for r in ('read', 'write', 'external', 'irreversible')}
            for action in on_operation:
                by_risk.setdefault(action['tool'].risk, []).append(action)
            user_connected = IntegrationService.is_connected_for(
                integration, user, lane='personal')
            shared_connected = IntegrationService.is_connected_for(
                integration, user, lane='shared')
            rows.append({
                'integration': integration,
                'tool': tool,
                'attached': tool.pk in attached_ids,
                'whole_app': whole,
                'enabled_tools': len(action_rows),
                'selected_count': len(action_rows) if whole else len(on_operation),
                'uses': uses.get(tool.slug, 0),
                'actions': action_rows,
                'sensitive_count': len(sensitive_all),
                'sensitive_in_scope': sensitive_in_scope,
                'actions_by_risk': [
                    {'risk': risk, 'rows': by_risk[risk]}
                    for risk in ('read', 'write', 'external', 'irreversible')
                    if by_risk.get(risk)
                ],
                'user_connected': user_connected,
                'shared_connected': shared_connected,
                'usable': True,
            })
        rows.sort(key=lambda r: r['integration'].name.lower())
        return rows

    @staticmethod
    def resources(operation) -> dict:
        """What the `{{ }}` picker may offer — only resources already attached.

        Platforms and knowledge that have not been added yet stay out of the
        picker; the Tools tab (and the knowledge tab) are how they get attached.
        """
        attached = OperationService.attached(operation)
        return {
            'tools': [
                (tool, True) for tool in
                Tool.objects.filter(pk__in=attached[TOOL], is_active=True).order_by('name')
            ],
            'knowledge': [(source, True)
                          for source in KnowledgeSource.objects.filter(
                              org=operation.org, is_active=True,
                              pk__in=attached[KNOWLEDGE]).order_by('name')],
        }


class OperationChecks:
    """The advisory checklist in the editor's right pane.

    Advisory and never blocking (DECISIONS section 6). A checklist that
    refuses to let you save is one people learn to game; a checklist that
    tells you what is missing is one they use.

    Each check is a fact about the operation as written, not a rule about how
    it ought to be written — "uses at least one tool" is worth saying because
    an operation with none can only produce prose, not because prose is wrong.
    """

    @staticmethod
    def of(operation) -> list:
        body = (operation.skill.markdown_body or '').lower()
        return [
            {
                'ok': operation.operation_tools.exists(),
                'label': 'Uses at least one tool',
            },
            {
                'ok': bool((operation.description or '').strip()),
                'label': 'Has a "when to use" line',
            },
            {
                'ok': 'output' in body and 'rules' in body,
                'label': 'Output and Rules filled in',
            },
        ]

    @staticmethod
    def tool_uses(operation) -> dict:
        """How many times each attached tool is named in the instructions.

        Counted from the body rather than stored, so "Used N× in instructions"
        can never disagree with the prose it is describing.
        """
        found = OperationReferences.parse(operation.skill.markdown_body or '')
        counts = {}
        for reference in found:
            if reference.kind == TOOL:
                counts[reference.slug] = counts.get(reference.slug, 0) + 1
        return counts
