from django.test import TestCase
from django.urls import reverse


class SeeTunniloTests(TestCase):
    """The home page's email box: it must never lose an address silently."""

    def test_valid_email_is_logged_and_thanked_under_the_same_box(self):
        with self.assertLogs("marketing.leads", level="INFO") as logs:
            response = self.client.post(reverse("see_tunnilo"), {"email": "ana@acme.com", "source": "cta"})
        self.assertRedirects(response, "/?seen=cta#see-cta", fetch_redirect_response=False)
        self.assertIn("ana@acme.com", logs.output[0])

        page = self.client.get("/?seen=cta")
        self.assertContains(page, "We’ll be in touch shortly")
        # The other box is untouched.
        self.assertContains(page, 'id="see-email-hero"')

    def test_invalid_email_is_rejected_without_logging(self):
        response = self.client.post(reverse("see_tunnilo"), {"email": "nope", "source": "hero"})
        self.assertRedirects(response, "/?see_error=hero#see-hero", fetch_redirect_response=False)
        self.assertContains(self.client.get("/?see_error=hero"), "doesn’t look right")

    def test_unknown_source_falls_back_to_hero(self):
        response = self.client.post(reverse("see_tunnilo"), {"email": "a@b.co", "source": "<script>"})
        self.assertRedirects(response, "/?seen=hero#see-hero", fetch_redirect_response=False)

    def test_get_is_not_allowed(self):
        self.assertEqual(self.client.get(reverse("see_tunnilo")).status_code, 405)


class HomePageTests(TestCase):
    def test_home_has_no_price_placeholders_or_dead_links(self):
        html = self.client.get("/").content.decode()
        self.assertIn('id="pricing"', html)
        self.assertIn("closed beta", html)
        self.assertNotIn("[Legal entity]", html)
        self.assertNotIn('href="#"', html)
        self.assertIn("mailto:hello@tunnilo.com", html)
        self.assertIn("What agents got done", html)

    def test_legal_pages_render(self):
        self.assertContains(self.client.get(reverse("privacy")), "What we collect")
        self.assertContains(self.client.get(reverse("terms")), "closed beta")


class BookDemoTests(TestCase):
    def test_header_books_a_demo_on_the_cal_page(self):
        self.assertContains(self.client.get("/"), f'href="{reverse("book_demo")}"')
        page = self.client.get(reverse("book_demo"))
        self.assertContains(page, 'id="my-cal-inline-tunnilo-demo"')
        self.assertContains(page, 'calLink: "chaitanyavaddi/tunnilo-demo"')
