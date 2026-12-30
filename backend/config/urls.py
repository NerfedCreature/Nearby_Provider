from django.shortcuts import render
from django.urls import path

from directory import views


def landing(request):
    return render(request, "landing.html", {"page": "home"})


urlpatterns = [
    path("", landing, name="landing"),
    path("areas/", views.areas, name="areas"),
    path("search/", views.search, name="search"),
    path("search/<slug:service>/", views.search, name="service"),
    path("search/<slug:service>/results/", views.results, name="results"),
]
