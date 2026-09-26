"""The Home brief.

These live here rather than beside the approvals they read, because the
import-linter contract is right: an entity app (tasks) may not import a
domain app (dashboard). A test that reaches across that line is the first
sign the code is about to.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase

from agents.models import Agent
from dashboard.brief import build
from orgs.models import OrgMember, Organization
from tasks.approvals import ApprovalService
from tasks.service import TunnelTaskService
from teams.models import Team, TeamMember

User = get_user_model()


class HomeBrief(TestCase):

    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        self.user = User.objects.create_user(email='sam@acme.test', password='x', name='Sam Reed')
        OrgMember.objects.create(org=self.org, user=self.user, role=OrgMember.Role.OWNER)
        self.team = Team.objects.create(org=self.org, name='Ops', slug='ops')
        TeamMember.objects.create(team=self.team, user=self.user)
        self.agent = Agent.objects.create(
            org=self.org, team=self.team, owner=self.user, name='Scout', slug='scout',
            role='Researcher', goal='Find things', status=Agent.Status.LIVE)
        self.task = TunnelTaskService.create_ticket(
            self.org, self.team, self.user, 'Look into the outage', '')

    def _ask(self):
        return ApprovalService.ask(
            org=self.org, chat=self.task.chat, agent=self.agent, of=self.user,
            summary='wants to post the weekly digest to #content', task=self.task)

    def test_the_last_clause_is_always_what_waits_on_you(self):
        """DECISIONS section 10. Even with nothing waiting, the sentence ends
        on the user — that is the clause the brief exists for."""
        brief = build(self.org, self.user, self.team)
        self.assertIn('Nothing is waiting on you', brief.clauses[-1].text)

    def test_an_approval_becomes_the_last_clause_in_ivory(self):
        self._ask()
        last = build(self.org, self.user, self.team).clauses[-1]
        self.assertEqual(last.text, '1 approval is waiting on you.')
        self.assertEqual(last.tone, 'ivory')

    def test_the_verb_agrees(self):
        """'1 approval are waiting on you' is the kind of sentence that makes
        a reader trust nothing else on the page."""
        self._ask()
        self._ask()
        self.assertIn('2 approvals are waiting', build(self.org, self.user, self.team).clauses[-1].text)

    def test_the_time_clause_is_absent_until_somebody_estimates_one(self):
        """DECISIONS section 10: hide it rather than invent a number. A made-up
        saving is the one figure a sceptical reader will check."""
        brief = build(self.org, self.user, self.team)
        self.assertNotIn('saved', ' '.join(c.text for c in brief.clauses))

    def test_the_time_clause_appears_once_one_is_set(self):
        from agents.models import Operation
        from skills.models import Skill
        from tasks.models import TunnelTask

        skill = Skill.objects.create(org=self.org, name='op', slug='op')
        Operation.objects.create(org=self.org, agent=self.agent, name='Look',
                                 slug='look', skill=skill, typical_manual_minutes=20)
        TunnelTaskService.assign(self.task, [self.agent])
        TunnelTaskService.update_status(self.task, TunnelTask.Status.SUCCESS)

        text = ' '.join(c.text for c in build(self.org, self.user, self.team).clauses)
        self.assertIn('saved you about 20 minutes', text)

    def test_there_are_never_more_than_three_clauses(self):
        self._ask()
        self.assertLessEqual(len(build(self.org, self.user, self.team).clauses), 3)
