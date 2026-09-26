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

# Every app page that has been rebuilt. This list shrank during the frontend
# rebuild and grows back one phase at a time — a page is added here the moment
# its template lands, which is what stops a phase being called done while its
# screen 500s.
#
# Still to come (see PORT_PLAN.md section 9):
#   Phase 8  the tasks board (kanban) view; the list is up
#   Phase 10 the routines flow editor; the page itself is up
#   Phase 13 the keep-current loop, behind a flag
#
# Gone for good: /agents/groups/ (DECISIONS section 4) and /pipelines/
# (replaced by routines).
PAGES = [
    '/dashboard/', '/dashboard/notifications/', '/dashboard/settings/',
    '/tasks/', '/agents/', '/routines/', '/library/', '/teams/',
    '/channels/', '/platform/',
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
        # follow=True because some of these are front doors: /agents/ sends
        # you to the first agent you own, and "the page renders" has to mean
        # the page you land on.
        return self.client.get(path, params, follow=True,
                               headers={'host': 'acme.lvh.me:8000'})

    def test_every_pane_of_the_agent_page_renders(self):
        """Panes are ?pane=, so PAGES cannot reach them — and the Test chat
        pane 500'd on exactly that gap: it had nowhere to send to until the
        view fetched the agent's bench."""
        for pane in ('config', 'test', 'activity'):
            with self.subTest(pane=pane):
                response = self.get(f'/agents/{self.agent.slug}/', pane=pane)
                self.assertEqual(response.status_code, 200)

    def test_the_operation_editor_renders(self):
        """Not in PAGES because it needs an operation to exist, and PAGES is
        deliberately a list of bare routes anybody can hit."""
        from agents.operations import OperationService
        operation = OperationService.create(self.agent, self.user)
        response = self.get(f'/agents/{self.agent.slug}/operations/{operation.slug}/')
        self.assertEqual(response.status_code, 200)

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


class EveryPermissionExists(TestCase):
    """A view may not ask for a permission nobody defined.

    `rules` denies an unknown permission rather than raising, so a typo is a
    silent 403 on exactly the paths a GET-only smoke test never touches. This
    shipped once: the agent page asked for `agents.change_agent` (Django's
    default naming) where the rules define `agents.edit_agent`, and every
    write on that page — autosave, publish, add operation, delete — was
    refused while every page still rendered.
    """

    def test_no_view_asks_for_a_permission_that_does_not_exist(self):
        import pathlib
        import re

        import rules

        root = pathlib.Path(__file__).resolve().parent.parent
        asked = {}
        for path in root.rglob('views.py'):
            for match in re.finditer(r"permission_required\s*=\s*'([^']+)'", path.read_text()):
                asked.setdefault(match.group(1), []).append(path.relative_to(root))

        known = set(rules.permissions.permissions)
        missing = {name: files for name, files in asked.items() if name not in known}
        self.assertEqual(missing, {}, f'permissions asked for but never defined: {missing}')
