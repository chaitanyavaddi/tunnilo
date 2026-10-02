from django.shortcuts import render


def home(request):
    return render(request, "pages/marketing/home.html")
