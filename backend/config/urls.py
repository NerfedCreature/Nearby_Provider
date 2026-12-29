from django.shortcuts import render
from django.urls import path


def landing(request):
    return render(request, "landing.html")


urlpatterns = [
    path("", landing, name="landing"),
]
