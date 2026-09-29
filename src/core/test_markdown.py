"""Chat markdown rendering — spacing-safe HTML and readable links."""
from django.test import SimpleTestCase

from core.markdown import render_markdown


class RenderMarkdownTests(SimpleTestCase):
    def test_escapes_raw_html(self):
        html = render_markdown('<script>alert(1)</script> hi')
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)

    def test_linkifies_and_shortens_long_bare_urls(self):
        url = (
            'https://docs.google.com/forms/d/e/'
            '1FAIpQLScQw5e86Rx6pdSbjP1121NNk7vOrLbt9HUxRM2ytOdirT6bvg/'
            'viewform?usp=header'
        )
        html = render_markdown(f'See {url}')
        self.assertIn(f'href="{url}"', html)
        self.assertIn('target="_blank"', html)
        self.assertIn('rel="noopener noreferrer"', html)
        self.assertIn('title="' + url + '"', html)
        self.assertNotIn(f'>{url}<', html)
        self.assertIn('docs.google.com/', html)

    def test_custom_markdown_link_text_is_kept(self):
        html = render_markdown('[Register here](https://example.com/very/long/path/to/form)')
        self.assertIn('>Register here</a>', html)
        self.assertIn('href="https://example.com/very/long/path/to/form"', html)

    def test_labeled_fields_become_separate_paragraphs(self):
        html = render_markdown(
            '**Subject:** Hello\n'
            '**Sender:** a@b.com\n'
            '**Link:** https://example.com/x'
        )
        self.assertEqual(html.count('<p>'), 3)
        self.assertIn('<strong>Subject:</strong>', html)
        self.assertIn('<strong>Sender:</strong>', html)
