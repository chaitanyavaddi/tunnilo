"""A library file reaches exactly the agents its scope says, and no others.

These are the leak tests: every way a file could reach an agent it should not
— listing, attaching, naming it in instructions, an existing link outliving a
narrowed scope — is asserted closed here.
"""
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase

from agents.models import Agent
from agents.operations import KNOWLEDGE, OperationService
from knowledge.access import LibraryAccess, Scope, ScopeBlocked
from knowledge.models import KnowledgeSource
from knowledge.service import KnowledgeService
from orgs.models import OrgMember, Organization
from teams.models import Team, TeamMember

User = get_user_model()
Level = KnowledgeSource.Level
Availability = KnowledgeSource.Availability
Kind = KnowledgeSource.Kind
Status = KnowledgeSource.Status


class LibraryFixture(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        self.admin = User.objects.create_user(email='ada@acme.test', password='x', name='Ada')
        self.member = User.objects.create_user(email='sam@acme.test', password='x', name='Sam')
        OrgMember.objects.create(org=self.org, user=self.admin, role=OrgMember.Role.OWNER)
        OrgMember.objects.create(org=self.org, user=self.member, role=OrgMember.Role.VIEWER)

        self.sales = Team.objects.create(org=self.org, name='Sales', slug='sales')
        self.legal = Team.objects.create(org=self.org, name='Legal', slug='legal')
        TeamMember.objects.create(team=self.sales, user=self.member)

        self.seller = self.agent(self.sales, 'seller')
        self.closer = self.agent(self.sales, 'closer')
        self.lawyer = self.agent(self.legal, 'lawyer')

    def agent(self, team, slug):
        return Agent.objects.create(
            org=self.org, team=team, owner=self.admin, name=slug.title(), slug=slug,
            role=slug, goal='Help', status=Agent.Status.LIVE)

    def file(self, slug, **scope):
        teams = scope.pop('teams', ())
        scope.setdefault('content', 'x')
        source = KnowledgeSource.objects.create(org=self.org, name=slug, slug=slug, **scope)
        source.teams.set(teams)
        return source

    def visible(self, agent):
        return set(LibraryAccess.for_agent(agent).values_list('slug', flat=True))


class WhoCanUseAFile(LibraryFixture):

    def test_each_level_reaches_exactly_its_audience(self):
        self.file('handbook')                                       # org, all teams
        self.file('playbook', availability=Availability.SELECTED, teams=[self.sales])
        self.file('pricing', level=Level.TEAM, team=self.sales)
        self.file('notes', level=Level.AGENT, agent=self.seller)

        self.assertEqual(self.visible(self.seller), {'handbook', 'playbook', 'pricing', 'notes'})
        self.assertEqual(self.visible(self.closer), {'handbook', 'playbook', 'pricing'})
        self.assertEqual(self.visible(self.lawyer), {'handbook'})

    def test_inactive_files_reach_nobody(self):
        self.file('old', is_active=False)
        self.assertEqual(self.visible(self.seller), set())

    def test_another_orgs_file_never_appears(self):
        other = Organization.objects.create(name='Other', subdomain='other')
        KnowledgeSource.objects.create(org=other, name='theirs', slug='theirs', content='x')
        self.assertEqual(self.visible(self.seller), set())

    def test_a_level_must_name_its_owner_and_no_other(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            KnowledgeSource.objects.create(org=self.org, name='a', slug='a', level=Level.TEAM)
        with self.assertRaises(IntegrityError), transaction.atomic():
            KnowledgeSource.objects.create(
                org=self.org, name='b', slug='b', level=Level.ORG, team=self.sales)


class AttachingRespectsScope(LibraryFixture):

    def test_a_file_outside_the_agents_scope_cannot_be_attached(self):
        pricing = self.file('pricing', level=Level.TEAM, team=self.sales)
        operation = OperationService.create(self.lawyer, self.admin)
        self.assertIsNone(OperationService.toggle(operation, KNOWLEDGE, pricing.pk))
        self.assertFalse(operation.operation_knowledge_links.exists())

    def test_naming_a_file_in_instructions_does_not_get_round_its_scope(self):
        self.file('pricing', level=Level.TEAM, team=self.sales)
        operation = OperationService.create(self.lawyer, self.admin)
        operation.skill.markdown_body = 'Read {{knowledge:pricing}} first.'
        operation.skill.save()
        OperationService.sync_references(operation)
        self.assertFalse(operation.operation_knowledge_links.exists())

    def test_a_link_that_outlives_its_scope_is_not_used_at_run_time(self):
        handbook = self.file('handbook')
        operation = OperationService.create(self.lawyer, self.admin)
        OperationService.toggle(operation, KNOWLEDGE, handbook.pk)
        # Narrowed behind the service's back, as a bad migration might.
        KnowledgeSource.objects.filter(pk=handbook.pk).update(availability=Availability.SELECTED)
        self.assertFalse(OperationService.knowledge_for(self.lawyer).exists())


class NarrowingIsBlockedWhileInUse(LibraryFixture):

    def test_narrowing_away_from_a_user_is_refused_and_names_them(self):
        handbook = self.file('handbook')
        operation = OperationService.create(self.lawyer, self.admin)
        OperationService.toggle(operation, KNOWLEDGE, handbook.pk)

        with self.assertRaises(ScopeBlocked) as caught:
            KnowledgeService.set_scope(handbook, Scope(level=Level.TEAM, team_id=self.sales.pk))
        self.assertEqual(caught.exception.operations, [operation])
        handbook.refresh_from_db()
        self.assertEqual(handbook.level, Level.ORG)

    def test_narrowing_that_keeps_every_user_goes_through(self):
        handbook = self.file('handbook')
        operation = OperationService.create(self.seller, self.admin)
        OperationService.toggle(operation, KNOWLEDGE, handbook.pk)

        KnowledgeService.set_scope(handbook, Scope(
            level=Level.ORG, availability=Availability.SELECTED,
            team_ids=frozenset({self.sales.pk})))
        self.assertEqual(list(handbook.teams.all()), [self.sales])

    def test_deleting_a_file_in_use_is_refused(self):
        handbook = self.file('handbook')
        operation = OperationService.create(self.seller, self.admin)
        OperationService.toggle(operation, KNOWLEDGE, handbook.pk)
        with self.assertRaises(ScopeBlocked):
            KnowledgeService.delete(handbook)
        self.assertTrue(KnowledgeSource.objects.filter(pk=handbook.pk).exists())


class Permissions(LibraryFixture):

    def test_any_team_member_adds_to_their_team_library_only(self):
        self.assertTrue(self.member.has_perm('knowledge.add_to_team_library', self.sales))
        self.assertFalse(self.member.has_perm('knowledge.add_to_team_library', self.legal))

    def test_only_org_admins_add_to_the_org_library(self):
        self.assertTrue(self.admin.has_perm('knowledge.add_to_org_library', self.org))
        self.assertFalse(self.member.has_perm('knowledge.add_to_org_library', self.org))

    def test_org_admins_see_every_teams_files_members_see_their_own(self):
        legal_file = self.file('contracts', level=Level.TEAM, team=self.legal)
        self.assertTrue(self.admin.has_perm('knowledge.view_source', legal_file))
        self.assertFalse(self.member.has_perm('knowledge.view_source', legal_file))

    def test_any_member_of_the_team_manages_a_team_file(self):
        pricing = self.file('pricing', level=Level.TEAM, team=self.sales)
        self.assertTrue(self.member.has_perm('knowledge.edit_source', pricing))
        self.assertTrue(self.member.has_perm('knowledge.delete_source', pricing))



# ── The engine ───────────────────────────────────────────────────────

from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile

from knowledge import engine
from knowledge.engine import IngestError, Ingested
from knowledge.engine import ingest as ingest_module
from knowledge.engine.formats import check_file
from knowledge.engine.links import PAGE, YOUTUBE, classify, require_public

HOST = {'host': 'acme.lvh.me:8000'}


class Formats(TestCase):

    def test_files_are_checked_by_name_and_by_their_bytes(self):
        self.assertEqual(check_file('a.pdf', b'%PDF-1.7 ...'), 'application/pdf')
        self.assertTrue(check_file('deck.pptx', b'PK\x03\x04...').startswith('application/'))
        self.assertEqual(check_file('scan.png', b'\x89PNG...'), 'image/png')
        for name, data in {'tool.exe': b'MZ', 'fake.pdf': b'nope', 'fake.docx': b'nope',
                           'binary.txt': b'a\x00b', 'empty.txt': b''}.items():
            with self.subTest(name=name), self.assertRaises(IngestError):
                check_file(name, data)

    def test_files_over_the_limit_are_refused(self):
        with mock.patch('knowledge.engine.formats.MAX_BYTES', 10), self.assertRaises(IngestError):
            check_file('big.txt', b'x' * 11)


class Links(TestCase):

    def test_routes_and_refusals(self):
        self.assertEqual(classify('https://example.com/guide'), PAGE)
        self.assertEqual(classify('https://youtu.be/abc'), YOUTUBE)
        self.assertEqual(classify('https://www.youtube.com/watch?v=1'), YOUTUBE)
        for url in ('ftp://x.com', 'example.com', 'https://www.linkedin.com/in/a', 'https://www.g2.com/p'):
            with self.subTest(url=url), self.assertRaises(IngestError):
                classify(url)

    def test_fallback_fetches_never_reach_a_private_address(self):
        for url in ('http://127.0.0.1/x', 'http://localhost/x', 'http://10.0.0.5/x',
                    'http://169.254.169.254/latest', 'http://[::1]/x'):
            with self.subTest(url=url), self.assertRaises(IngestError):
                require_public(url)


class ManagedFirst(TestCase):
    """Firecrawl answers first; the fallback only runs when it cannot."""

    def setUp(self):
        patcher = mock.patch('knowledge.engine.providers.firecrawl.available', return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_file_is_parsed_by_firecrawl(self):
        with mock.patch('knowledge.engine.providers.firecrawl.parse',
                        return_value=Ingested('# Doc', provider='firecrawl', credits=2)) as parse,                 mock.patch('knowledge.engine.providers.fallbacks.anydoc') as anydoc:
            result = engine.ingest_file(b'%PDF-1.7', 'a.pdf')
        self.assertEqual((result.markdown, result.provider, result.credits), ('# Doc', 'firecrawl', 2))
        parse.assert_called_once()
        anydoc.assert_not_called()

    def test_when_firecrawl_fails_the_file_falls_back_to_anydoc(self):
        with mock.patch('knowledge.engine.providers.firecrawl.parse', side_effect=RuntimeError('503')),                 mock.patch('knowledge.engine.providers.fallbacks.anydoc',
                           return_value=Ingested('# Local', provider='anydoc')):
            self.assertEqual(engine.ingest_file(b'%PDF-1.7', 'a.pdf').provider, 'anydoc')

    def test_when_everything_fails_the_person_is_told_plainly(self):
        with mock.patch('knowledge.engine.providers.firecrawl.parse', side_effect=RuntimeError('x')),                 mock.patch('knowledge.engine.providers.fallbacks.anydoc', side_effect=RuntimeError('y')),                 self.assertRaises(IngestError) as caught:
            engine.ingest_file(b'%PDF-1.7', 'a.pdf')
        self.assertEqual(str(caught.exception), 'That file could not be read.')

    def test_plain_text_files_skip_the_parser(self):
        with mock.patch('knowledge.engine.providers.firecrawl.parse') as parse:
            self.assertEqual(engine.ingest_file(b'just words', 'notes.txt').markdown, 'just words')
        parse.assert_not_called()

    def test_a_page_falls_back_to_jina(self):
        with mock.patch('knowledge.engine.providers.firecrawl.scrape', side_effect=RuntimeError('x')),                 mock.patch('knowledge.engine.providers.fallbacks.jina',
                           return_value=Ingested('# Page', provider='jina')):
            self.assertEqual(engine.ingest_page('https://example.com').provider, 'jina')

    def test_a_youtube_link_pasted_as_a_page_is_watched(self):
        with mock.patch('knowledge.engine.providers.firecrawl.video',
                        return_value=Ingested('## Transcript', provider='firecrawl')) as video:
            engine.ingest_page('https://youtu.be/abc')
        video.assert_called_once()

    def test_a_video_falls_back_to_gemini(self):
        with mock.patch('knowledge.engine.providers.firecrawl.video', side_effect=IngestError('no')),                 mock.patch('knowledge.engine.providers.fallbacks.gemini_available', return_value=True),                 mock.patch('knowledge.engine.providers.fallbacks.gemini_video',
                           return_value=Ingested('## Transcript', provider='gemini')):
            self.assertEqual(engine.ingest_youtube('https://youtu.be/abc').provider, 'gemini')

    def test_website_pages_need_firecrawl(self):
        with mock.patch('knowledge.engine.providers.firecrawl.available', return_value=False),                 self.assertRaises(IngestError):
            engine.ingest_pages(['https://example.com/a'])


class VideoMarkdown(TestCase):

    def test_transcript_and_what_is_shown_become_sections(self):
        from knowledge.engine.providers.firecrawl import _video_markdown
        md = _video_markdown({'title': 'Demo', 'transcript': 'Hello.', 'visual_notes': 'A chart.'})
        self.assertEqual(md, '# Demo\n\n## Transcript\n\nHello.\n\n## What is shown\n\nA chart.')


# ── Reading a source (the background half) ───────────────────────────

class Processing(LibraryFixture):

    def setUp(self):
        super().setUp()
        for target in ('knowledge.service.KnowledgeService.queue_process',):
            patcher = mock.patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)
        r2 = mock.patch('knowledge.files.r2')
        self.r2 = r2.start()
        self.addCleanup(r2.stop)
        self.r2.configured.return_value = True
        self.r2.get.return_value = b'%PDF-1.7'
        self.scope = Scope(level=Level.TEAM, team_id=self.sales.pk)

    def upload(self, name='brief.pdf', data=b'%PDF-1.7'):
        return KnowledgeService.create_file(self.org, self.admin, upload=SimpleUploadedFile(name, data),
                                            scope=self.scope)

    def test_a_new_file_waits_in_the_queue_with_its_original_stored(self):
        source = self.upload()
        self.assertEqual((source.kind, source.status), (Kind.FILE, Status.QUEUED))
        self.assertTrue(source.storage_key.startswith(f'{self.org.pk}/library/'))
        self.assertTrue(source.busy)

    def test_reading_keeps_the_markdown_on_the_row_and_in_storage(self):
        source = self.upload()
        with mock.patch('knowledge.engine.ingest_file',
                        return_value=Ingested('# Brief', title='Brief', provider='firecrawl', credits=3)):
            KnowledgeService.process(source)
        source.refresh_from_db()
        self.assertEqual((source.status, source.extracted_text, source.provider, source.credits_used),
                         (Status.READY, '# Brief', 'firecrawl', 3))
        self.assertTrue(source.markdown_key.endswith('/content.md'))
        self.assertEqual(source.markdown_key.rsplit('/', 1)[0], source.storage_key.rsplit('/', 1)[0])

    def test_a_failure_is_said_plainly_and_keeps_the_last_good_reading(self):
        source = self.upload()
        with mock.patch('knowledge.engine.ingest_file', return_value=Ingested('# v1', provider='firecrawl')):
            KnowledgeService.process(source)
        with mock.patch('knowledge.engine.ingest_file', side_effect=IngestError('That file could not be read.')):
            KnowledgeService.process(source)
        source.refresh_from_db()
        self.assertEqual((source.status, source.error, source.extracted_text),
                         (Status.FAILED, 'That file could not be read.', '# v1'))

    def test_an_unexpected_crash_is_not_shown_raw(self):
        source = self.upload()
        with mock.patch('knowledge.engine.ingest_file', side_effect=KeyError('secret internals')):
            KnowledgeService.process(source)
        source.refresh_from_db()
        self.assertEqual(source.status, Status.FAILED)
        self.assertNotIn('secret', source.error)

    def test_a_page_takes_its_title(self):
        source = KnowledgeService.create_link(self.org, self.admin, url='https://example.com/pricing',
                                              scope=self.scope)
        with mock.patch('knowledge.engine.ingest_page',
                        return_value=Ingested('# P', title='Pricing | Example', provider='firecrawl')):
            KnowledgeService.process(source)
        source.refresh_from_db()
        self.assertEqual(source.name, 'Pricing | Example')

    def test_text_is_ready_without_the_queue(self):
        with self.captureOnCommitCallbacks(execute=True):
            source = KnowledgeService.create_text(self.org, self.admin, name='Voice', content='Be plain.',
                                                  scope=self.scope)
        self.assertEqual(source.kind, Kind.TEXT)

    def test_only_web_sources_past_their_interval_are_refreshed(self):
        from datetime import timedelta
        from django.utils import timezone
        from knowledge.tasks import refresh_due
        old = KnowledgeService.create_link(self.org, self.admin, url='https://e.com/old',
                                           scope=self.scope, refresh='daily')
        fresh = KnowledgeService.create_link(self.org, self.admin, url='https://e.com/new',
                                             scope=self.scope, refresh='daily')
        video = KnowledgeService.create_link(self.org, self.admin, url='https://youtu.be/x',
                                             scope=self.scope, refresh='daily')
        KnowledgeSource.objects.filter(pk__in=[old.pk, video.pk]).update(
            status='ready', processed_at=timezone.now() - timedelta(days=2))
        KnowledgeSource.objects.filter(pk=fresh.pk).update(
            status='ready', processed_at=timezone.now() - timedelta(hours=2))
        with mock.patch('knowledge.service.KnowledgeService.read_again') as again:
            refresh_due()
        self.assertEqual([c.args[0].pk for c in again.call_args_list], [old.pk])
        self.assertEqual(KnowledgeSource.objects.get(pk=video.pk).refresh, 'manual')


# ── The Add knowledge dialog ─────────────────────────────────────────

class AddDialog(LibraryFixture):

    def setUp(self):
        super().setUp()
        r2 = mock.patch('knowledge.files.r2')
        self.r2 = r2.start()
        self.addCleanup(r2.stop)
        self.r2.configured.return_value = True
        queue = mock.patch('knowledge.service.KnowledgeService.queue_process')
        self.queue = queue.start()
        self.addCleanup(queue.stop)
        self.client.force_login(self.member)

    def post(self, path, data, context='library'):
        return self.client.post(f'/library/add/{path}', {'context': context, **data}, headers=HOST)

    def drafts(self, user=None):
        return KnowledgeService.drafts(user or self.member, self.org, 'library')

    def test_queued_items_are_drafts_that_survive_a_reload_and_hide_elsewhere(self):
        self.post('files/', {'files': [SimpleUploadedFile('a.csv', b'x,y'), SimpleUploadedFile('b.txt', b'hi')]})
        self.post('links/', {'urls': 'https://example.com/a\nhttps://youtu.be/v1', 'tab': 'page'})
        self.post('text/', {'name': 'Voice', 'content': 'Be plain.'})
        self.assertEqual(sorted(self.drafts().values_list('kind', flat=True)),
                         ['file', 'file', 'page', 'text', 'youtube'])

        reopened = self.client.get('/library/add/', {'context': 'library', 'tab': 'file'}, headers=HOST)
        self.assertContains(reopened, 'a.csv')
        self.assertContains(reopened, 'Add 5 sources')
        # Nobody else sees a draft, and no agent can use one.
        self.assertEqual(KnowledgeService.team_library(self.sales).count(), 0)
        self.assertEqual(self.visible(self.seller), set())

    def test_adding_commits_the_batch_with_one_scope_and_starts_reading(self):
        self.post('text/', {'name': 'Voice', 'content': 'Be plain.'})
        self.post('links/', {'urls': 'https://example.com/a', 'tab': 'page'})
        response = self.post('commit/', {'destination': str(self.sales.pk)})
        self.assertIn('/library/?library=', response['HX-Redirect'])
        self.assertFalse(self.drafts().exists())
        sources = KnowledgeSource.objects.filter(org=self.org)
        self.assertEqual(set(sources.values_list('level', 'team_id')), {(Level.TEAM, self.sales.pk)})
        self.assertEqual(set(sources.values_list('status', flat=True)), {Status.QUEUED})
        self.assertEqual(self.queue.call_count, 2)

    def test_a_member_cannot_commit_to_another_teams_library_or_the_org(self):
        self.post('text/', {'name': 'Voice', 'content': 'x'})
        self.assertEqual(self.post('commit/', {'destination': str(self.legal.pk)}).status_code, 403)
        self.assertEqual(self.post('commit/', {'destination': 'org'}).status_code, 403)
        self.assertEqual(self.drafts().count(), 1)

    def test_removing_a_draft_deletes_its_stored_file(self):
        self.post('files/', {'files': [SimpleUploadedFile('a.csv', b'x,y')]})
        draft = self.drafts().get()
        self.post(f'{draft.pk}/remove/', {})
        self.assertFalse(self.drafts().exists())
        self.r2.delete.assert_called_once_with(draft.storage_key)

    def test_someone_elses_draft_cannot_be_removed(self):
        other = KnowledgeService.draft_text(self.org, self.admin, 'library', 'Mine', 'x')
        self.assertEqual(self.post(f'{other.pk}/remove/', {}).status_code, 404)

    def test_rejected_items_say_why_and_the_rest_are_queued(self):
        response = self.post('links/', {'urls': 'https://example.com/ok https://www.linkedin.com/in/a',
                                        'tab': 'page'})
        self.assertContains(response, 'looked up live by tools')
        self.assertEqual(self.drafts().count(), 1)

    def test_a_website_lists_its_pages_then_queues_the_picked_ones(self):
        from knowledge.engine import PageLink
        with mock.patch('knowledge.engine.discover_pages',
                        return_value=[PageLink('https://d.example/a', 'A'), PageLink('https://d.example/b', 'B')]):
            listed = self.post('website/find/', {'url': 'https://d.example'})
        self.assertContains(listed, '2 pages found')
        self.post('website/', {'url': 'https://d.example', 'pages': ['https://d.example/b']})
        draft = self.drafts().get()
        self.assertEqual((draft.kind, draft.page_urls), (Kind.WEBSITE, ['https://d.example/b']))

    def test_every_tab_renders(self):
        for tab in ('file', 'page', 'website', 'youtube', 'text'):
            with self.subTest(tab=tab):
                response = self.client.get('/library/add/', {'context': 'library', 'tab': tab}, headers=HOST)
                self.assertEqual(response.status_code, 200)


class LibraryPages(LibraryFixture):

    def test_pages_render_and_poll_only_while_something_is_busy(self):
        self.client.force_login(self.admin)
        self.file('handbook')
        idle = self.client.get('/library/', headers=HOST)
        self.assertNotContains(idle, 'every 3s')
        self.file('reading', status=Status.PROCESSING, progress='Parsing the file')
        busy = self.client.get('/library/', headers=HOST)
        self.assertContains(busy, 'every 3s')
        self.assertContains(busy, 'Parsing the file')
        self.assertEqual(self.client.get('/library/new/', headers=HOST).status_code, 302)

    def test_the_source_page_renders(self):
        self.client.force_login(self.member)
        pricing = self.file('pricing', level=Level.TEAM, team=self.sales)
        self.assertEqual(self.client.get(f'/library/{pricing.slug}/edit/', headers=HOST).status_code, 200)

    def test_a_member_does_not_see_another_teams_tab(self):
        self.client.force_login(self.member)
        response = self.client.get('/library/', headers=HOST)
        self.assertContains(response, 'Sales')
        self.assertNotContains(response, 'Legal')

    def test_downloading_needs_access_to_the_source(self):
        contracts = self.file('contracts', level=Level.TEAM, team=self.legal,
                              storage_key='1/library/x/contracts.pdf')
        with mock.patch('knowledge.views.r2') as r2:
            r2.configured.return_value = True
            r2.presigned_url.return_value = 'https://signed.example/c'
            self.client.force_login(self.member)
            refused = self.client.get(f'/library/{contracts.slug}/file/', headers=HOST)
            self.client.force_login(self.admin)
            allowed = self.client.get(f'/library/{contracts.slug}/file/', headers=HOST)
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(allowed['Location'], 'https://signed.example/c')


class OperationKnowledgeTab(LibraryFixture):
    """Attaching from inside an operation, and its own dialog."""

    def setUp(self):
        super().setUp()
        self.operation = OperationService.create(self.seller, self.admin)
        # Editing an agent needs a seat on its team, org role or not.
        TeamMember.objects.create(team=self.sales, user=self.admin, role=TeamMember.Role.ADMIN)
        self.client.force_login(self.admin)
        self.base = f'/agents/ops/{self.operation.public_id}'
        self.context = f'op:{self.operation.public_id}'
        queue = mock.patch('knowledge.service.KnowledgeService.queue_process')
        queue.start()
        self.addCleanup(queue.stop)

    def test_its_dialog_defaults_to_this_agent_and_attaches_what_it_adds(self):
        self.client.post('/library/add/text/', {'context': self.context, 'name': 'Notes', 'content': 'x'},
                         headers=HOST)
        response = self.client.post('/library/add/commit/', {'context': self.context, 'destination': 'agent'},
                                    headers=HOST)
        self.assertIn('?tab=knowledge', response['HX-Redirect'])
        source = KnowledgeSource.objects.get(name='Notes')
        self.assertEqual((source.level, source.agent), (Level.AGENT, self.seller))
        self.assertTrue(self.operation.operation_knowledge_links.filter(source=source).exists())

    def test_someone_who_cannot_edit_the_agent_cannot_use_its_dialog(self):
        self.client.force_login(self.member)
        response = self.client.get('/library/add/', {'context': self.context}, headers=HOST)
        self.assertEqual(response.status_code, 403)

    def test_attaching_another_teams_file_is_refused(self):
        contracts = self.file('contracts', level=Level.TEAM, team=self.legal)
        self.client.post(f'{self.base}/knowledge/attach/', {'source': contracts.pk}, headers=HOST)
        self.assertFalse(self.operation.operation_knowledge_links.exists())

    def test_attach_then_detach(self):
        handbook = self.file('handbook')
        for _ in range(2):
            self.client.post(f'{self.base}/knowledge/attach/', {'source': handbook.pk}, headers=HOST)
        self.assertFalse(self.operation.operation_knowledge_links.exists())

    def test_the_knowledge_tab_renders_with_its_dialog(self):
        self.file('handbook')
        response = self.client.get(f'{self.base}/', {'tab': 'knowledge'}, headers=HOST)
        self.assertContains(response, 'Add knowledge')
        self.assertContains(response, f'data-context="{self.context}"')
        self.assertContains(response, 'handbook')


class KnowledgeTools(LibraryFixture):
    """What an agent can read through its tools, and nothing more."""

    def setUp(self):
        super().setUp()
        self.operation = OperationService.create(self.seller, self.admin)
        self.operation.is_enabled = True
        self.operation.save(update_fields=['is_enabled'])

    def attach(self, source):
        OperationService.toggle(self.operation, KNOWLEDGE, source.pk)
        return source

    def tool(self, cls):
        return cls(agent_id=self.seller.pk)

    def test_no_documents_means_no_tools(self):
        from knowledge.tools import tools_for
        self.assertEqual(tools_for(self.seller), [])

    def test_list_read_and_search_cover_attached_documents(self):
        from knowledge.tools import ListKnowledgeTool, ReadKnowledgeTool, SearchKnowledgeTool, tools_for
        self.attach(self.file('refunds', content='Customers may return items within 30 days for a refund.'))
        self.attach(self.file('shipping', content='Orders ship from Lyon within two working days.'))

        self.assertEqual(len(tools_for(self.seller)), 3)
        listed = self.tool(ListKnowledgeTool)._run()
        self.assertIn('id: refunds', listed)
        self.assertIn('within 30 days', self.tool(ReadKnowledgeTool)._run(id='refunds'))
        found = self.tool(SearchKnowledgeTool)._run(question='how long do customers have to return items?')
        self.assertTrue(found.startswith('[refunds (id: refunds)]'))

    def test_a_document_taken_away_disappears_from_every_tool(self):
        from knowledge.tools import ReadKnowledgeTool, SearchKnowledgeTool
        source = self.attach(self.file('refunds', content='Return within 30 days.'))
        KnowledgeSource.objects.filter(pk=source.pk).update(
            availability=Availability.SELECTED)  # sales not selected
        self.assertIn('No document', self.tool(ReadKnowledgeTool)._run(id='refunds'))
        self.assertIn('no documents', self.tool(SearchKnowledgeTool)._run(question='return'))

    def test_an_unattached_document_cannot_be_read_by_id(self):
        from knowledge.tools import ReadKnowledgeTool
        self.attach(self.file('refunds', content='x'))
        self.file('secret-plans', content='launch date')
        self.assertIn('No document', self.tool(ReadKnowledgeTool)._run(id='secret-plans'))

    def test_long_documents_are_read_in_parts(self):
        from knowledge.tools import PART_CHARS, ReadKnowledgeTool
        self.attach(self.file('manual', content='a' * (PART_CHARS + 10)))
        second = self.tool(ReadKnowledgeTool)._run(id='manual', part=2)
        self.assertIn('part 2 of 2', second)
        self.assertTrue(second.endswith('a' * 10))


class LocalSearch(TestCase):

    def test_chunks_cover_the_whole_text_and_overlap(self):
        from knowledge.engine.index import CHUNK_CHARS, chunks
        text = ' '.join(f'word{i}.' for i in range(2000))
        pieces = list(chunks(text))
        self.assertGreater(len(pieces), 1)
        self.assertTrue(all(len(p) <= CHUNK_CHARS for p in pieces))
        self.assertIn('word1999.', pieces[-1])

    def test_a_question_of_only_stopwords_finds_nothing(self):
        from knowledge.engine.index import Doc, LocalIndex
        self.assertEqual(LocalIndex().search([Doc('a', 'A', 'the and of')], 'what is the'), [])




# ── Folders ──────────────────────────────────────────────────────────

class LibraryFolders(LibraryFixture):

    def setUp(self):
        super().setUp()
        from knowledge.folders import Folders
        self.Folders = Folders

    def test_filing_stays_inside_one_library(self):
        from knowledge.folders import FolderRefused
        sales_folder = self.Folders.create(self.member, self.org, self.sales, 'Pricing')
        org_folder = self.Folders.create(self.admin, self.org, None, 'Policies')
        pricing = self.file('pricing', level=Level.TEAM, team=self.sales)
        handbook = self.file('handbook')

        self.Folders.file(pricing, sales_folder)
        self.Folders.file(handbook, org_folder)
        for source, folder in ((pricing, org_folder), (handbook, sales_folder)):
            with self.subTest(source=source.slug), self.assertRaises(FolderRefused):
                self.Folders.file(source, folder)

    def test_a_folder_never_changes_who_can_use_anything(self):
        folder = self.Folders.create(self.member, self.org, self.sales, 'Pricing')
        pricing = self.file('pricing', level=Level.TEAM, team=self.sales)
        before = self.visible(self.lawyer), self.visible(self.seller)
        self.Folders.file(pricing, folder)
        self.assertEqual((self.visible(self.lawyer), self.visible(self.seller)), before)

    def test_deleting_a_folder_keeps_what_was_in_it(self):
        folder = self.Folders.create(self.member, self.org, self.sales, 'Pricing')
        pricing = self.Folders.file(self.file('pricing', level=Level.TEAM, team=self.sales), folder)
        self.Folders.delete(folder)
        pricing.refresh_from_db()
        self.assertIsNone(pricing.folder)

    def test_moving_a_source_to_another_library_unfiles_it(self):
        folder = self.Folders.create(self.member, self.org, self.sales, 'Pricing')
        pricing = self.Folders.file(self.file('pricing', level=Level.TEAM, team=self.sales), folder)
        KnowledgeService.set_scope(pricing, Scope(level=Level.ORG))
        pricing.refresh_from_db()
        self.assertIsNone(pricing.folder)

    def test_who_may_shelve(self):
        self.assertTrue(self.Folders.can_manage(self.member, self.org, self.sales))
        self.assertFalse(self.Folders.can_manage(self.member, self.org, self.legal))
        self.assertFalse(self.Folders.can_manage(self.member, self.org, None))
        self.assertTrue(self.Folders.can_manage(self.admin, self.org, None))

    def test_names_are_unique_within_a_library(self):
        from knowledge.folders import FolderRefused
        self.Folders.create(self.member, self.org, self.sales, 'Pricing')
        with self.assertRaises(FolderRefused):
            self.Folders.create(self.member, self.org, self.sales, 'pricing')
        self.Folders.create(self.admin, self.org, None, 'Pricing')  # another library: fine

    def test_the_pages_create_drop_and_render(self):
        self.client.force_login(self.member)
        self.client.post('/library/folders/new/', {'library': str(self.sales.pk), 'name': 'Pricing'}, headers=HOST)
        folder = self.Folders.of(self.org, self.sales).get()
        pricing = self.file('pricing', level=Level.TEAM, team=self.sales)
        dropped = self.client.post('/library/move/', {'source': pricing.pk, 'folder': folder.pk}, headers=HOST)
        self.assertEqual(dropped.status_code, 204)
        page = self.client.get('/library/', {'library': self.sales.pk}, headers=HOST)
        self.assertContains(page, 'Pricing')
        self.assertContains(page, 'draggable="true"')
        refused = self.client.post('/library/folders/new/', {'library': 'org', 'name': 'X'}, headers=HOST)
        self.assertEqual(refused.status_code, 403)

    def test_a_drop_is_refused_without_edit_rights(self):
        contracts = self.file('contracts', level=Level.TEAM, team=self.legal)
        self.client.force_login(self.member)
        self.assertEqual(self.client.post('/library/move/', {'source': contracts.pk}, headers=HOST).status_code, 403)
