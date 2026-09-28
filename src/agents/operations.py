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
        slug in the query string is whatever was typed."""
        if not slug:
            return None
        return (Operation.objects.filter(agent=agent, slug=slug)
                .select_related('skill', 'org').first())

    @staticmethod
    def create(agent, user=None) -> Operation:
        """A nameless operation, made in one click and opened where it will
        be written. Its skill is born with it: an operation with no
        instructions is the thing you came here to write."""
        taken = Operation.objects.filter(agent=agent)
        name = AutoName.next(NEW_OPERATION, taken.values_list('name', flat=True))
        slug = AutoName.unique_slug(slugify(name), taken.values_list('slug', flat=True))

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

        fields = ['updated_at']
        if name is not None and name.strip() and name.strip() != operation.name:
            operation.name = name.strip()[:200]
            # The slug does NOT follow the name. It used to, on the grounds
            # that an operation's slug was only ever a `?op=` scoped to one
            # agent and nothing linked to it.
            #
            # That stopped being true when the operation editor became a page
            # of its own at /agents/<agent>/operations/<slug>/. Renaming then
            # moved the URL out from under the editor you were typing in: the
            # autosave 404'd on blur and the next keystroke was lost. A slug
            # is frozen here for the same reason it is frozen everywhere else
            # in this codebase — it is what links resolve through.
            fields += ['name']
        if description is not None:
            operation.description = description.strip()[:500]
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
        join, field, model = LINKS[kind]
        row = model.objects.filter(pk=int(pk), org=operation.org).first()
        if row is None:
            return None

        existing = join.objects.filter(operation=operation, **{field: row})
        if existing.exists():
            existing.delete()
            return False
        join.objects.create(operation=operation, **{field: row})
        return True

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
        return KnowledgeSource.objects.filter(
            is_active=True, source_operations__operation__agent=agent,
            source_operations__operation__is_enabled=True,
        ).distinct()


class OperationPicker:
    """What the `{{ }}` picker offers, and whether it is already attached.

    Everything in the org, not only what this operation already has —
    the picker is how a tool gets attached in the first place, and one that
    only listed what was attached would be a list nobody could add to.
    """

    @staticmethod
    def resources(operation) -> dict:
        attached = OperationService.attached(operation)
        return {
            'tools': [(tool, tool.pk in attached[TOOL])
                      for tool in Tool.objects.filter(org=operation.org, is_active=True).order_by('name')],
            'knowledge': [(source, source.pk in attached[KNOWLEDGE])
                          for source in KnowledgeSource.objects.filter(
                              org=operation.org, is_active=True).order_by('name')],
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
