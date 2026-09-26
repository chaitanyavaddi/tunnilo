"""The shell renders on every page.

One test class, and it exists because of a real bug: the sidebar's view state
(which shelves are open, which is being renamed) was supplied by the agents
view alone, so every other page rendered a folder it had no state for and blew
up — but only once somebody had made a folder, which no fixture had.

So the fixture makes one. A shell that is on every page has to be proved on
every page.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase

from agents.models import Agent, AgentFolder
from orgs.models import OrgMember, Organization
from tasks.service import TunnelTaskService
from teams.models import Team, TeamMember

PAGES = [
    '/dashboard/', '/dashboard/overview/', '/dashboard/notifications/',
    '/dashboard/settings/', '/tasks/', '/agents/', '/agents/groups/',
    '/library/', '/teams/', '/channels/', '/pipelines/', '/platform/',
]


class EveryPageRendersTheShell(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        self.user = get_user_model().objects.create_user(
            email='sam@acme.test', password='x', name='Sam')
        OrgMember.objects.create(org=self.org, user=self.user, role=OrgMember.Role.OWNER)
        self.team = Team.objects.create(org=self.org, name='Ops', slug='ops')
        TeamMember.objects.create(team=self.team, user=self.user)

        folder = AgentFolder.objects.create(
            org=self.org, team=self.team, owner=self.user, name='Research')
        self.agent = Agent.objects.create(
            org=self.org, team=self.team, owner=self.user, folder=folder,
            name='Scout', slug='scout', role='Researcher', goal='Find things')
        # A loose one too — the sidebar draws the two differently.
        Agent.objects.create(
            org=self.org, team=self.team, owner=self.user,
            name='Writer', slug='writer', role='Writer', goal='Write things')

        self.client.force_login(self.user)
        self.client.defaults['headers'] = {'host': 'acme.lvh.me:8000'}

    def get(self, path, **params):
        return self.client.get(path, params, headers={'host': 'acme.lvh.me:8000'})

    def test_every_page_renders(self):
        for path in PAGES:
            with self.subTest(path=path):
                self.assertEqual(self.get(path).status_code, 200)

    def test_every_page_renders_with_a_shelf_open(self):
        """`?open=` is sidebar state, so it reaches every page — not only the
        one whose view happens to read it."""
        key = f'a-f-{self.agent.folder_id}'
        for path in PAGES:
            with self.subTest(path=path):
                self.assertEqual(self.get(path, open=key).status_code, 200)

    def test_every_page_renders_with_a_shelf_being_renamed(self):
        key = f'a-f-{self.agent.folder_id}'
        for path in PAGES:
            with self.subTest(path=path):
                self.assertEqual(self.get(path, rename=key).status_code, 200)

    def test_an_agent_page_opens_its_own_shelf(self):
        """A bare /agents/<slug>/ has to land with the branch expanded, or the
        selected agent is invisible in the list it is selected in."""
        response = self.get(f'/agents/{self.agent.slug}/')
        self.assertEqual(response.status_code, 200)
        self.assertIn(f'a-f-{self.agent.folder_id}', response.context['open_keys'])

    def test_a_task_page_renders_with_its_pane_either_way(self):
        task = TunnelTaskService.create_ticket(
            self.org, self.team, self.user, 'Look into it', 'Please')
        for pane in ('chat', 'activity', 'nonsense'):
            with self.subTest(pane=pane):
                self.assertEqual(self.get(f'/tasks/{task.ref}/', pane=pane).status_code, 200)
