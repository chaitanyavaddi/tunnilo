import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

logger = logging.getLogger(__name__)

# Where a "See Tunnilo" box sits on the home page. Echoed back in the redirect
# so the thank-you lands under the box that was used, not the other one.
SEE_SOURCES = {"hero", "cta"}

CUSTOMER_DOMAINS = [
    ("medhaedutech.com", "Medha EduTech"),
    ("digitalmedha.com", "Digital Medha"),
    ("ultimatefencingacademy.com", "Ultimate Fencing Academy"),
    ("pluzproductions.in", "Pluz Productions"),
    ("liforavision.com", "Lifora Vision"),
    ("hymnote.com", "Hymnote"),
]


def home(request):
    logos = [
        {
            "name": name,
            "src": f"https://img.logo.dev/{domain}?token={settings.LOGO_DEV_TOKEN}&greyscale=true&format=png&size=120&retina=true",
        }
        for domain, name in CUSTOMER_DOMAINS
    ]
    return render(request, "pages/marketing/home.html", {"logos": logos})


def why(request):
    return render(request, "pages/marketing/why.html")


@require_POST
def see_tunnilo(request):
    """The "See Tunnilo" email box.

    Deliberately thin for now: validate the address and write it to the log
    under `marketing.leads`, so nothing typed into the box is lost before the
    follow-up automation (booking link, or a walkthrough video) exists. That
    automation replaces the logger call; the form and redirect stay as they
    are.
    """
    source = request.POST.get("source", "hero")
    if source not in SEE_SOURCES:
        source = "hero"
    email = (request.POST.get("email") or "").strip()
    try:
        validate_email(email)
    except ValidationError:
        return redirect(f"/?see_error={source}#see-{source}")
    logging.getLogger("marketing.leads").info("See Tunnilo request: %s (from %s)", email, source)
    return redirect(f"/?seen={source}#see-{source}")


def book_demo(request):
    return render(request, "pages/marketing/book_demo.html")


def privacy(request):
    return render(request, "pages/marketing/legal.html", {"page": "privacy"})


def terms(request):
    return render(request, "pages/marketing/legal.html", {"page": "terms"})
