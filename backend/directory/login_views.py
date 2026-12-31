import secrets

from django.conf import settings
from django.contrib.auth import login, logout
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.crypto import constant_time_compare
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import services
from .utils import normalize_phone


def safe_next(request, url):
    """Only return to pages of this site, never to another website."""
    if url and url_has_allowed_host_and_scheme(url, {request.get_host()}, require_https=request.is_secure()):
        return url
    return reverse("landing")


def client_ip(request):
    # In production every request comes from Caddy on this machine, which sets X-Real-IP.
    ip = request.META.get("REMOTE_ADDR")
    if ip == "127.0.0.1":
        ip = request.headers.get("X-Real-IP", ip)
    return ip


def clean_contact(text):
    """The email address or +8801... number the visitor typed, or None if it is neither."""
    text = text.strip()
    if "@" not in text:
        return normalize_phone(text)
    try:
        validate_email(text)
    except ValidationError:
        return None
    return text if len(text) <= 254 else None


def show_login(request, next_url, error="", contact=""):
    return render(request, "login.html", {"next": next_url, "error": error, "contact": contact})


def finish_login(request, user):
    next_url = safe_next(request, request.session.get("login_next"))
    for key in ("login_next", "login_code", "login_to", "google_state"):
        request.session.pop(key, None)
    login(request, user)
    return redirect(next_url)


def login_page(request):
    data = request.POST if request.method == "POST" else request.GET
    next_url = safe_next(request, data.get("next"))
    if request.user.is_authenticated:
        return redirect(next_url)
    if request.method != "POST":
        return show_login(request, next_url)

    typed = request.POST.get("contact", "")
    contact = clean_contact(typed)
    if not contact:
        return show_login(request, next_url, "Enter an email address or a mobile number like 01XXXXXXXXX.", typed)
    try:
        row = services.send_code(contact, client_ip(request))
    except services.LoginError as error:
        return show_login(request, next_url, str(error), typed)

    # The code works only in the browser that asked for it.
    request.session["login_code"] = row.pk
    request.session["login_to"] = row.sent_to
    request.session["login_next"] = next_url
    return redirect("verify")


def verify(request):
    sent_to = request.session.get("login_to")
    if not sent_to:
        return redirect("login")
    error = ""
    if request.method == "POST":
        try:
            user = services.check_code(request.session["login_code"], request.POST.get("code", ""))
            return finish_login(request, user)
        except services.LoginError as problem:
            error = str(problem)
    return render(request, "verify.html", {
        "sent_to": sent_to,
        # On your own computer the code is printed, not sent.
        "printed": settings.DEBUG and ("@" not in sent_to or "console" in settings.EMAIL_BACKEND),
        "next": safe_next(request, request.session.get("login_next")),
        "error": error,
    })


@require_POST
def google_start(request):
    next_url = safe_next(request, request.POST.get("next"))
    if not services.google_ready():
        return show_login(request, next_url, "Google login is not set up yet. Use your email or phone number.")
    state = secrets.token_urlsafe(32)
    request.session["google_state"] = state
    request.session["login_next"] = next_url
    return redirect(services.google_login_url(state, request.build_absolute_uri(reverse("google_callback"))))


def google_callback(request):
    next_url = safe_next(request, request.session.get("login_next"))
    # The state proves that this browser started the login.
    state = request.session.pop("google_state", "")
    if not state or not constant_time_compare(state, request.GET.get("state", "")) or not request.GET.get("code"):
        return show_login(request, next_url, "Google login was cancelled or timed out. Try again.")
    try:
        user = services.google_user(request.GET["code"], request.build_absolute_uri(reverse("google_callback")))
    except services.LoginError as error:
        return show_login(request, next_url, str(error))
    return finish_login(request, user)


@require_POST
def log_out(request):
    next_url = safe_next(request, request.POST.get("next"))
    logout(request)
    return redirect(next_url)
