"""Library operations: one job, shared by several agents, fixed in one place.

A library operation is the source; each agent that uses it holds a linked
Operation that `sync` overwrites — name, description, instructions and the
knowledge it reads. Tools stay with each agent's own operation, because what a
team may call is that team's integrations policy, not something a shared
operation can grant.

Three rules keep sharing safe, and every one is enforced here rather than in a
view:

* An agent can only link an operation its team can use.
* Knowledge on a shared operation must be usable by every team the operation
  is available to — otherwise linking it would hand a document to a team its
  own scope keeps it from.
* Narrowing an operation, or deleting it, is refused while agents outside the
  new audience still link it. The person detaches those first.

A save reaches live agents as "needs republish", the same signal any edit to a
live agent gives, so a shared change never goes live silently.
"""
from dataclasses import dataclass

from django.db import transaction

from agents.models import LibraryOperation, Operation, OperationKnowledge
from knowledge.access import LibraryAccess
from orgs.rules import is_org_admin
from teams.models import Team

Level = LibraryOperation.Level
Availability = LibraryOperation.Availability


class LibraryRefused(Exception):
    """Said to the person, in words fit to show them."""


@dataclass(frozen=True)
class OpScope:
    level: str
    team_id: int = None
    availability: str = Availability.ALL
    team_ids: frozenset = frozenset()

    @classmethod
    def of(cls, op) -> 'OpScope':
        return cls(op.level, op.team_id, op.availability,
                   frozenset(op.teams.values_list('pk', flat=True)) if op.pk else frozenset())

    def audience(self, org):
        """The teams this scope makes the operation available to."""
        if self.level == Level.TEAM:
            return Team.objects.filter(org=org, pk=self.team_id)
        if self.availability == Availability.ALL:
            return Team.objects.filter(org=org)
        return Team.objects.filter(org=org, pk__in=self.team_ids)

    def covers_team(self, team_id) -> bool:
        if self.level == Level.TEAM:
            return self.team_id == team_id
        return self.availability == Availability.ALL or team_id in self.team_ids


class LibraryOps:

    # ── Seeing ────────────────────────────────────────────────────────

    @staticmethod
    def visible_to(user, org):
        """Org admins see every library operation; others, those available to
        one of their teams."""
        ops = LibraryOperation.objects.filter(org=org)
        if is_org_admin(user, org):
            return ops
        mine = list(Team.objects.filter(org=org, members__user=user).values_list('pk', flat=True))
        return (ops.filter(level=Level.TEAM, team_id__in=mine)
                | ops.filter(level=Level.ORG, availability=Availability.ALL)
                | ops.filter(level=Level.ORG, teams__in=mine)).distinct()

    @staticmethod
    def available_to_agent(agent):
        team = agent.team_id
        ops = LibraryOperation.objects.filter(org_id=agent.org_id)
        return (ops.filter(level=Level.TEAM, team_id=team)
                | ops.filter(level=Level.ORG, availability=Availability.ALL)
                | ops.filter(level=Level.ORG, teams=team)).distinct().order_by('name')

    @staticmethod
    def can_manage(user, op) -> bool:
        if op.level == Level.ORG:
            return is_org_admin(user, op.org)
        return user.has_perm('knowledge.add_to_team_library', op.team) or is_org_admin(user, op.org)

    @staticmethod
    def can_add(user, org, team) -> bool:
        if team is None:
            return is_org_admin(user, org)
        return user.has_perm('knowledge.add_to_team_library', team)

    # ── Creating ──────────────────────────────────────────────────────

    @staticmethod
    def create(user, org, scope: OpScope, *, name, description='', markdown='') -> LibraryOperation:
        name = (name or '').strip()[:200]
        if not name:
            raise LibraryRefused('Give the operation a name.')
        with transaction.atomic():
            op = LibraryOperation.objects.create(
                org=org, name=name, description=(description or '').strip()[:500],
                markdown_body=markdown or '', level=scope.level, team_id=scope.team_id,
                availability=scope.availability, created_by=user)
            if scope.level == Level.ORG and scope.availability == Availability.SELECTED:
                op.teams.set(scope.team_ids)
        return op

    @staticmethod
    def promote(operation, user, scope: OpScope) -> LibraryOperation:
        """Make an agent's operation a library one, and keep that agent linked.

        Its knowledge comes along only where every team in the new audience
        may use it; anything narrower stays on this agent's operation alone
        would be lost, so promotion is refused and the reason named instead.
        """
        if operation.library_operation_id:
            raise LibraryRefused('This operation is already in the library.')
        if not scope.covers_team(operation.agent.team_id):
            raise LibraryRefused(f"{operation.agent.name}'s team would not be able to use it.")
        sources = list(operation.knowledge_sources.all())
        LibraryOps._check_knowledge(operation.org, scope, sources)
        with transaction.atomic():
            op = LibraryOps.create(user, operation.org, scope, name=operation.name,
                                   description=operation.description,
                                   markdown=operation.skill.markdown_body)
            op.knowledge_sources.set(sources)
            operation.library_operation = op
            operation.save(update_fields=['library_operation', 'updated_at'])
        return op

    @staticmethod
    def link(op, agent, user) -> Operation:
        """Give an agent this operation, as a linked copy."""
        if op.org_id != agent.org_id or not OpScope.of(op).covers_team(agent.team_id):
            raise LibraryRefused(f'{op.name} is not available to {agent.name}\'s team.')
        if agent.operations.filter(library_operation=op).exists():
            raise LibraryRefused(f'{agent.name} already has {op.name}.')
        from agents.operations import OperationService
        with transaction.atomic():
            operation = OperationService.create(agent, user, name=op.name)
            operation.library_operation = op
            operation.save(update_fields=['library_operation', 'updated_at'])
            LibraryOps.sync_one(op, operation)
        return operation

    @staticmethod
    def detach(operation) -> Operation:
        """Keep the content as this agent's own and stop following the library."""
        operation.library_operation = None
        operation.save(update_fields=['library_operation', 'updated_at'])
        return operation

    # ── Changing ──────────────────────────────────────────────────────

    @staticmethod
    def save(op, *, name=None, description=None, markdown=None) -> LibraryOperation:
        if name is not None:
            if not name.strip():
                raise LibraryRefused('Give the operation a name.')
            op.name = name.strip()[:200]
        if description is not None:
            op.description = description.strip()[:500]
        if markdown is not None:
            op.markdown_body = markdown
        op.save()
        LibraryOps.sync(op)
        return op

    @staticmethod
    def set_knowledge(op, sources) -> LibraryOperation:
        sources = [s for s in sources if s.org_id == op.org_id]
        LibraryOps._check_knowledge(op.org, OpScope.of(op), sources)
        op.knowledge_sources.set(sources)
        LibraryOps.sync(op)
        return op

    @staticmethod
    def set_scope(op, scope: OpScope) -> LibraryOperation:
        stranded = [o for o in op.linked.select_related('agent')
                    if not scope.covers_team(o.agent.team_id)]
        if stranded:
            raise LibraryRefused('Still linked by ' + ', '.join(o.agent.name for o in stranded)
                                 + '. Detach it there first.')
        LibraryOps._check_knowledge(op.org, scope, list(op.knowledge_sources.all()))
        op.level, op.team_id, op.availability = scope.level, scope.team_id, scope.availability
        op.save(update_fields=['level', 'team', 'availability', 'updated_at'])
        op.teams.set(scope.team_ids if (scope.level == Level.ORG and
                                        scope.availability == Availability.SELECTED) else [])
        return op

    @staticmethod
    def delete(op) -> None:
        linked = list(op.linked.select_related('agent'))
        if linked:
            raise LibraryRefused('Still linked by ' + ', '.join(o.agent.name for o in linked)
                                 + '. Detach it there first.')
        op.delete()

    # ── Keeping linked copies in step ─────────────────────────────────

    @staticmethod
    def sync(op) -> None:
        for operation in op.linked.select_related('agent', 'skill'):
            LibraryOps.sync_one(op, operation)

    @staticmethod
    def sync_one(op, operation) -> None:
        from core.markdown import render_markdown
        operation.name, operation.description = op.name, op.description
        operation.save(update_fields=['name', 'description', 'updated_at'])
        skill = operation.skill
        skill.markdown_body = op.markdown_body
        skill.body_html = render_markdown(op.markdown_body) if op.markdown_body.strip() else ''
        skill.name, skill.description = op.name[:64], op.description[:1024]
        skill.save()

        wanted = {s.pk for s in op.knowledge_sources.all()
                  if LibraryAccess.can_use(s, operation.agent)}
        OperationKnowledge.objects.filter(operation=operation).exclude(source_id__in=wanted).delete()
        have = set(OperationKnowledge.objects.filter(operation=operation).values_list('source_id', flat=True))
        OperationKnowledge.objects.bulk_create(
            OperationKnowledge(operation=operation, source_id=pk) for pk in wanted - have)

        agent = operation.agent
        if agent.is_live and not agent.needs_republish:
            agent.needs_republish = True
            agent.save(update_fields=['needs_republish', 'updated_at'])

    @staticmethod
    def _check_knowledge(org, scope: OpScope, sources) -> None:
        teams = list(scope.audience(org))
        blocked = []
        for source in sources:
            if source.level == source.Level.AGENT:
                blocked.append(source.name)
                continue
            for team in teams:
                if not LibraryAccess.for_team(team).filter(pk=source.pk).exists():
                    blocked.append(source.name)
                    break
        if blocked:
            raise LibraryRefused(
                'Not every team that can use this operation can read '
                + ', '.join(f'"{n}"' for n in blocked)
                + '. Widen who can use those, or narrow the operation.')
