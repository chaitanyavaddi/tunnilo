from django.conf import settings
from django.shortcuts import render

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
