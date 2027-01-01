from django.contrib import admin
from django.shortcuts import render
from django.urls import path

from directory import login_views, views


def landing(request):
    return render(request, "landing.html", {"page": "home"})


urlpatterns = [
    path("admin/", admin.site.urls),
    path("", landing, name="landing"),
    path("areas/", views.areas, name="areas"),
    path("search/", views.search, name="search"),
    path("search/emergency-contacts/", views.emergency, name="emergency"),  # before the line below
    path("search/<slug:service>/", views.search, name="service"),
    path("search/<slug:service>/results/", views.results, name="results"),
    path("p/<uuid:public_id>/", views.provider_page, name="provider"),
    path("p/<uuid:public_id>/reveal/", views.reveal, name="reveal"),
    path("add/", views.add_provider, name="add"),
    path("add/thanks/", views.add_thanks, name="add_thanks"),
    path("login/", login_views.login_page, name="login"),
    path("login/google/", login_views.google_start, name="google_start"),
    path("login/google/callback/", login_views.google_callback, name="google_callback"),
    path("verify/", login_views.verify, name="verify"),
    path("logout/", login_views.log_out, name="logout"),
]
