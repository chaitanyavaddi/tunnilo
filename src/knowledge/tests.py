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


# ── Uploads ──────────────────────────────────────────────────────────

import io
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from knowledge import files


def _docx_bytes(text):
    import docx
    document = docx.Document()
    document.add_paragraph(text)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _xlsx_bytes(rows):
    import openpyxl
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


class Extraction(TestCase):

    def test_each_accepted_type_comes_back_as_text(self):
        cases = {
            'notes.txt': (b'plain words', 'plain words'),
            'notes.md': (b'# Title\nbody', '# Title\nbody'),
            'sheet.csv': (b'name,price\nwidget,3', 'widget | 3'),
            'brief.docx': (_docx_bytes('Quarterly brief'), 'Quarterly brief'),
            'prices.xlsx': (_xlsx_bytes([['name', 'price'], ['widget', 3]]), 'widget | 3'),
        }
        for name, (data, expected) in cases.items():
            with self.subTest(name=name):
                kind, _ = files._check(name, data)
                self.assertIn(expected, files.extract_text(kind, data))

    def test_unreadable_files_give_empty_text_rather_than_an_error(self):
        self.assertEqual(files.extract_text(files.PDF, b'%PDF-garbage'), '')

    def test_wrong_types_and_disguised_files_are_refused(self):
        refused = {
            'tool.exe': b'MZ...',
            'fake.pdf': b'not a pdf',
            'fake.docx': b'not a zip',
            'binary.txt': b'abc\x00def',
            'empty.txt': b'',
        }
        for name, data in refused.items():
            with self.subTest(name=name), self.assertRaises(files.FileRejected):
                files._check(name, data)

    def test_files_over_the_limit_are_refused(self):
        with mock.patch.object(files, 'MAX_BYTES', 10), self.assertRaises(files.FileRejected):
            files._check('big.txt', b'x' * 11)


class UploadPages(LibraryFixture):
    """The pages, with R2 replaced by a recorder."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch('knowledge.files.r2')
        self.r2 = patcher.start()
        self.addCleanup(patcher.stop)
        self.r2.configured.return_value = True
        self.client.defaults['headers'] = {'host': 'acme.lvh.me:8000'}

    def post_new(self, user, **data):
        self.client.force_login(user)
        return self.client.post('/library/new/', data, headers={'host': 'acme.lvh.me:8000'})

    def test_a_member_uploads_to_their_team_library(self):
        upload = SimpleUploadedFile('Pricing.csv', b'name,price\nwidget,3', content_type='text/csv')
        self.post_new(self.member, destination=str(self.sales.pk), file=upload)

        source = KnowledgeSource.objects.get(original_name='Pricing.csv')
        self.assertEqual((source.level, source.team), (Level.TEAM, self.sales))
        self.assertIn('widget | 3', source.extracted_text)
        self.assertTrue(source.storage_key.startswith(f'{self.org.pk}/library/'))
        self.r2.put.assert_called_once()

    def test_a_member_cannot_upload_to_another_teams_library(self):
        upload = SimpleUploadedFile('x.txt', b'secret')
        response = self.post_new(self.member, destination=str(self.legal.pk), file=upload)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(KnowledgeSource.objects.exists())
        self.r2.put.assert_not_called()

    def test_a_member_cannot_upload_to_the_org_library(self):
        response = self.post_new(self.member, destination='org', name='Memo', content='hi')
        self.assertEqual(response.status_code, 403)

    def test_an_admin_shares_an_org_file_with_selected_teams(self):
        self.post_new(self.admin, destination='org', availability='selected',
                      teams=[str(self.legal.pk)], name='Policy', content='Rules.')
        source = KnowledgeSource.objects.get(name='Policy')
        self.assertEqual(list(source.teams.all()), [self.legal])
        self.assertEqual(self.visible(self.lawyer), {'policy'})
        self.assertEqual(self.visible(self.seller), set())

    def test_a_rejected_file_stores_nothing(self):
        upload = SimpleUploadedFile('fake.pdf', b'not a pdf')
        self.post_new(self.member, destination=str(self.sales.pk), file=upload)
        self.assertFalse(KnowledgeSource.objects.exists())
        self.r2.put.assert_not_called()

    def test_downloading_needs_access_to_the_file(self):
        contracts = self.file('contracts', level=Level.TEAM, team=self.legal,
                              storage_key='1/library/x/contracts.pdf')
        self.client.force_login(self.member)
        with mock.patch('knowledge.views.r2') as r2:
            r2.configured.return_value = True
            r2.presigned_url.return_value = 'https://signed.example/c'
            refused = self.client.get(f'/library/{contracts.slug}/file/', headers={'host': 'acme.lvh.me:8000'})
            self.client.force_login(self.admin)
            allowed = self.client.get(f'/library/{contracts.slug}/file/', headers={'host': 'acme.lvh.me:8000'})
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(allowed['Location'], 'https://signed.example/c')

    def test_every_library_page_renders(self):
        self.file('handbook')
        pricing = self.file('pricing', level=Level.TEAM, team=self.sales)
        for user in (self.admin, self.member):
            self.client.force_login(user)
            for path in ('/library/', f'/library/?library={self.sales.pk}', '/library/new/'):
                with self.subTest(user=user.name, path=path):
                    response = self.client.get(path, headers={'host': 'acme.lvh.me:8000'})
                    self.assertEqual(response.status_code, 200)
        self.client.force_login(self.member)
        response = self.client.get(f'/library/{pricing.slug}/edit/', headers={'host': 'acme.lvh.me:8000'})
        self.assertEqual(response.status_code, 200)

    def test_a_member_does_not_see_another_teams_tab(self):
        self.client.force_login(self.member)
        response = self.client.get('/library/', headers={'host': 'acme.lvh.me:8000'})
        self.assertContains(response, 'Sales')
        self.assertNotContains(response, 'Legal')


class OperationKnowledgeTab(LibraryFixture):
    """Attaching and uploading from inside an operation."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch('knowledge.files.r2')
        self.r2 = patcher.start()
        self.addCleanup(patcher.stop)
        self.r2.configured.return_value = True
        self.operation = OperationService.create(self.seller, self.admin)
        # Editing an agent needs a seat on its team, org role or not.
        TeamMember.objects.create(team=self.sales, user=self.admin, role=TeamMember.Role.ADMIN)
        self.client.force_login(self.admin)
        self.base = f'/agents/ops/{self.operation.public_id}'

    def post(self, path, data):
        return self.client.post(f'{self.base}/{path}', data, headers={'host': 'acme.lvh.me:8000'})

    def test_an_upload_defaults_to_this_agent_only_and_is_attached(self):
        upload = SimpleUploadedFile('notes.txt', b'Private notes')
        self.post('knowledge/upload/', {'file': upload})
        source = KnowledgeSource.objects.get(original_name='notes.txt')
        self.assertEqual((source.level, source.agent), (Level.AGENT, self.seller))
        self.assertTrue(self.operation.operation_knowledge_links.filter(source=source).exists())
        self.assertEqual(self.visible(self.closer), set())

    def test_an_upload_can_go_to_the_agents_team_library(self):
        upload = SimpleUploadedFile('pricing.csv', b'a,b\n1,2')
        self.post('knowledge/upload/', {'file': upload, 'scope': 'team'})
        source = KnowledgeSource.objects.get(original_name='pricing.csv')
        self.assertEqual((source.level, source.team), (Level.TEAM, self.sales))

    def test_attaching_another_teams_file_is_refused(self):
        contracts = self.file('contracts', level=Level.TEAM, team=self.legal)
        self.post('knowledge/attach/', {'source': contracts.pk})
        self.assertFalse(self.operation.operation_knowledge_links.exists())

    def test_attach_then_detach(self):
        handbook = self.file('handbook')
        self.post('knowledge/attach/', {'source': handbook.pk})
        self.assertTrue(self.operation.operation_knowledge_links.filter(source=handbook).exists())
        self.post('knowledge/attach/', {'source': handbook.pk})
        self.assertFalse(self.operation.operation_knowledge_links.exists())

    def test_the_knowledge_tab_renders(self):
        self.file('handbook')
        response = self.client.get(f'{self.base}/', {'tab': 'knowledge'},
                                   headers={'host': 'acme.lvh.me:8000'})
        self.assertContains(response, 'Add and attach')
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
        from knowledge.index import CHUNK_CHARS, chunks
        text = ' '.join(f'word{i}.' for i in range(2000))
        pieces = list(chunks(text))
        self.assertGreater(len(pieces), 1)
        self.assertTrue(all(len(p) <= CHUNK_CHARS for p in pieces))
        self.assertIn('word1999.', pieces[-1])

    def test_a_question_of_only_stopwords_finds_nothing(self):
        from knowledge.index import LocalIndex
        source = KnowledgeSource(slug='a', name='A', content='the and of')
        self.assertEqual(LocalIndex().search([source], 'what is the'), [])


# ── Web sources ─────────────────────────────────────────────────────

from knowledge import web


def _response(status=200, json=None, text='', content=b'', headers=None):
    r = mock.Mock()
    r.status_code = status
    r.json.return_value = json or {}
    r.text = text
    r.headers = headers or {}
    r.is_redirect = status in (301, 302, 303, 307, 308)
    r.iter_content.return_value = [content]
    return r


class LinkRouting(TestCase):

    def test_each_kind_of_link_takes_its_route(self):
        self.assertEqual(web.classify('https://example.com/guide'), web.PAGE)
        self.assertEqual(web.classify('https://example.com/a/brief.PDF'), web.DOCUMENT)
        self.assertEqual(web.classify('https://docs.example.com', whole_site=True), web.WEBSITE)

    def test_refused_links_say_why(self):
        for url in ('ftp://example.com/x', 'example.com', 'https://youtu.be/abc',
                    'https://www.youtube.com/watch?v=1', 'https://www.linkedin.com/in/someone',
                    'https://www.g2.com/products/x/reviews'):
            with self.subTest(url=url), self.assertRaises(web.LinkRejected):
                web.classify(url)

    def test_direct_downloads_never_reach_a_private_address(self):
        for url in ('http://127.0.0.1/x.pdf', 'http://localhost/x.pdf', 'http://10.0.0.5/x.pdf',
                    'http://169.254.169.254/latest/meta-data', 'http://[::1]/x.pdf'):
            with self.subTest(url=url), self.assertRaises(web.LinkRejected):
                web._public_url(url)

    def test_a_redirect_to_a_private_address_is_refused(self):
        with mock.patch.object(web, '_public_url', side_effect=[None, web.LinkRejected('private')]), \
                mock.patch.object(web.requests, 'get', return_value=_response(
                    302, headers={'Location': 'http://127.0.0.1/secret.pdf'})):
            with self.assertRaises(web.LinkRejected):
                web._download('https://example.com/a.pdf')

    def test_a_page_is_read_through_jina_without_a_firecrawl_key(self):
        with mock.patch.dict('os.environ', {'FIRECRAWL_API_KEY': ''}), \
                mock.patch.object(web.requests, 'get', return_value=_response(text='# Hello')) as get:
            self.assertEqual(web._page('https://example.com'), '# Hello')
        self.assertEqual(get.call_args[0][0], 'https://r.jina.ai/https://example.com')

    def test_a_page_is_read_through_firecrawl_with_a_key(self):
        with mock.patch.dict('os.environ', {'FIRECRAWL_API_KEY': 'k'}), \
                mock.patch.object(web.requests, 'post', return_value=_response(
                    json={'data': {'markdown': '# Hi'}})) as post:
            self.assertEqual(web._page('https://example.com'), '# Hi')
        self.assertTrue(post.call_args[0][0].endswith('/v2/scrape'))

    def test_a_website_needs_firecrawl(self):
        with mock.patch.dict('os.environ', {'FIRECRAWL_API_KEY': ''}), \
                self.assertRaises(web.LinkRejected):
            web._crawl('https://docs.example.com', 10)

    def test_a_website_crawl_joins_its_pages(self):
        done = {'status': 'completed', 'data': [
            {'markdown': 'Install it.', 'metadata': {'sourceURL': 'https://d.example/install'}},
            {'markdown': 'Configure it.', 'metadata': {'sourceURL': 'https://d.example/config'}}]}
        with mock.patch.dict('os.environ', {'FIRECRAWL_API_KEY': 'k'}), \
                mock.patch.object(web.requests, 'post', return_value=_response(json={'id': 'c1'})), \
                mock.patch.object(web.requests, 'get', return_value=_response(json=done)):
            text = web._crawl('https://d.example', 10)
        self.assertIn('# https://d.example/install\n\nInstall it.', text)
        self.assertIn('Configure it.', text)


class WebSources(LibraryFixture):

    def setUp(self):
        super().setUp()
        patcher = mock.patch('knowledge.service.KnowledgeService.queue_fetch')
        self.queue = patcher.start()
        self.addCleanup(patcher.stop)

    def link(self, url, **kwargs):
        return KnowledgeService.create_link(
            self.org, self.admin, url=url, scope=Scope(level=Level.TEAM, team_id=self.sales.pk),
            **kwargs)

    def test_adding_a_link_saves_it_pending_and_queues_the_read(self):
        source = self.link('https://example.com/pricing')
        self.assertEqual((source.source_type, source.fetch_status),
                         (KnowledgeSource.SourceType.URL, KnowledgeSource.Fetch.PENDING))
        self.queue.assert_called_once_with(source)

    def test_a_successful_read_keeps_the_text(self):
        source = self.link('https://example.com/pricing')
        with mock.patch.object(web, 'fetch', return_value=web.Fetched('Widgets cost 3.')):
            KnowledgeService.fetch(source)
        source.refresh_from_db()
        self.assertEqual(source.extracted_text, 'Widgets cost 3.')
        self.assertEqual(source.fetch_status, KnowledgeSource.Fetch.READY)
        self.assertIsNotNone(source.fetched_at)

    def test_a_failed_refresh_keeps_the_last_good_copy(self):
        source = self.link('https://example.com/pricing')
        with mock.patch.object(web, 'fetch', return_value=web.Fetched('Widgets cost 3.')):
            KnowledgeService.fetch(source)
        with mock.patch.object(web, 'fetch', side_effect=web.LinkRejected('Could not read that page (HTTP 500).')):
            KnowledgeService.fetch(source)
        source.refresh_from_db()
        self.assertEqual(source.extracted_text, 'Widgets cost 3.')
        self.assertEqual(source.fetch_status, KnowledgeSource.Fetch.FAILED)
        self.assertIn('HTTP 500', source.fetch_error)

    def test_only_sources_past_their_interval_are_refreshed(self):
        from datetime import timedelta
        from django.utils import timezone
        from knowledge.tasks import refresh_due
        old = self.link('https://example.com/old', refresh=KnowledgeSource.Refresh.DAILY)
        fresh = self.link('https://example.com/fresh', refresh=KnowledgeSource.Refresh.DAILY)
        manual = self.link('https://example.com/manual')
        KnowledgeSource.objects.filter(pk__in=[old.pk, manual.pk]).update(
            fetch_status='ready', fetched_at=timezone.now() - timedelta(days=2))
        KnowledgeSource.objects.filter(pk=fresh.pk).update(
            fetch_status='ready', fetched_at=timezone.now() - timedelta(hours=2))
        self.queue.reset_mock()
        refresh_due()
        self.assertEqual([c.args[0].pk for c in self.queue.call_args_list], [old.pk])

    def test_a_linked_document_is_stored_like_an_upload(self):
        source = self.link('https://example.com/files/terms.txt')
        with mock.patch.object(web, '_download', return_value=(b'Terms apply.', 'terms.txt')), \
                mock.patch('knowledge.files.r2') as r2:
            r2.configured.return_value = True
            KnowledgeService.fetch(source)
        source.refresh_from_db()
        self.assertEqual(source.extracted_text, 'Terms apply.')
        self.assertTrue(source.storage_key.startswith(f'{self.org.pk}/library/'))
        r2.put.assert_called_once()
