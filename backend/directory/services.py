"""Rules for login (codes by email or SMS, and Google), showing phone numbers, adding providers and checking them."""
import json
import secrets
from datetime import timedelta
from smtplib import SMTPException
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from .models import LoginCode, PhoneReveal, Provider, ProviderPhone, Submission, User
from .utils import SmsError, digits_only, send_sms

CODE_LIFETIME = timedelta(minutes=5)
MAX_TRIES = 5
REVEALS_PER_DAY = 10
REVEALS_PER_WEEK = 30
SUBMISSIONS_PER_DAY = 5


class LoginError(Exception):
    """The message is shown to the visitor."""


class RevealError(Exception):
    """The message is shown to the visitor."""


class SubmitError(Exception):
    """The message is shown to the visitor."""


# Codes by email or SMS

def hash_code(code):
    # Uses SECRET_KEY, so a copy of the database is not enough to work out a code.
    return salted_hmac("directory.login_code", code, algorithm="sha256").hexdigest()


def send_code(contact, ip):
    """Send a new code to an email address or a +8801... number. Returns its LoginCode row."""
    contact = contact.lower()
    now = timezone.now()
    hour, day = now - timedelta(hours=1), now - timedelta(days=1)
    LoginCode.objects.filter(created_at__lt=day).delete()

    codes = LoginCode.objects.all()  # only the last 24 hours are left
    if (
        codes.filter(sent_to=contact, created_at__gte=hour).count() >= 3
        or codes.filter(sent_to=contact).count() >= 5
        or codes.filter(ip=ip, created_at__gte=hour).count() >= 10
        or codes.count() >= settings.CODE_DAILY_CAP
    ):
        raise LoginError("Too many codes were requested. Try again later.")

    code = f"{secrets.randbelow(1_000_000):06d}"
    row = LoginCode.objects.create(sent_to=contact, code_hash=hash_code(code), ip=ip)

    # Staff use the admin login. Send nothing, but do not reveal that this is a staff account.
    user = find_user(contact)
    if user and not may_log_in(user):
        return row

    try:
        if "@" in contact:
            send_mail(
                "Your Nearby Provider login code",
                f"Your code is {code}\n\nIt works for 5 minutes. If you did not ask for it, ignore this email.",
                None,
                [contact],
            )
        else:
            send_sms(contact, f"Your Nearby Provider code is {code}. It works for 5 minutes.")
    except (SMTPException, SmsError, OSError):
        row.delete()
        raise LoginError("We couldn't send the code. Try again.")
    return row


def check_code(code_id, typed):
    """Return the user if the code is right. Each code works once."""
    typed = digits_only(typed)
    rows = LoginCode.objects.filter(pk=code_id, used=False)

    # Count the try in the database first, so parallel guesses cannot pass the limit.
    counted = rows.filter(tries__lt=MAX_TRIES, created_at__gt=timezone.now() - CODE_LIFETIME).update(tries=F("tries") + 1)
    if not counted:
        raise LoginError("This code no longer works. Ask for a new one.")

    row = LoginCode.objects.get(pk=code_id)
    if not constant_time_compare(row.code_hash, hash_code(typed)):
        raise LoginError("That code is not right. Check it and try again.")
    if not rows.update(used=True):
        raise LoginError("This code no longer works. Ask for a new one.")
    return user_for(row.sent_to)


def may_log_in(user):
    return user.is_active and not user.is_staff and not user.is_superuser


def lookup(contact):
    return {"email": contact} if "@" in contact else {"phone": contact}


def find_user(contact):
    return User.objects.filter(**lookup(contact)).first()


def user_for(contact):
    """Find or create the user. Only call this once the visitor has proved the email or phone is theirs."""
    user = find_user(contact) or User.objects.create_user(**lookup(contact))
    if not may_log_in(user):
        raise LoginError("This account cannot log in here.")
    return user


# Google

def google_ready():
    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


def google_login_url(state, redirect_uri):
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email",
        "state": state,
        "prompt": "select_account",
    })


def fetch_json(url, data=None, headers=None):
    body = urlencode(data).encode() if data else None
    with urlopen(Request(url, data=body, headers=headers or {}), timeout=10) as response:
        return json.load(response)


def google_user(code, redirect_uri):
    """Swap Google's one-time code for the visitor's email, then return the user."""
    try:
        token = fetch_json("https://oauth2.googleapis.com/token", data={
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        })
        profile = fetch_json(
            "https://openidconnect.googleapis.com/v1/userinfo",
            headers={"Authorization": f"Bearer {token['access_token']}"},
        )
    except (OSError, ValueError, KeyError):
        raise LoginError("Google login did not work. Try again.")
    if not profile.get("email") or profile.get("email_verified") is not True:
        raise LoginError("Google has not verified this email address.")
    return user_for(profile["email"].strip().lower())


# Phone numbers

@transaction.atomic
def reveal_number(user, provider, ip):
    """Return the provider's number and record that this user saw it."""
    # Lock the user, so clicks at the same moment cannot pass the limit.
    User.objects.select_for_update().get(pk=user.pk)
    now = timezone.now()
    day = PhoneReveal.objects.filter(user=user, created_at__gt=now - timedelta(days=1))
    week = PhoneReveal.objects.filter(user=user, created_at__gt=now - timedelta(days=7))

    phone = ProviderPhone.objects.filter(provider=provider).order_by("-is_primary", "pk").first()
    if phone is None:
        raise RevealError("This provider has no number right now.")

    # Opening the same provider again within 24 hours is free.
    if not day.filter(provider=provider).exists():
        if day.values("provider").distinct().count() >= REVEALS_PER_DAY:
            raise RevealError(f"You can see {REVEALS_PER_DAY} numbers a day. Try again tomorrow.")
        if week.values("provider").distinct().count() >= REVEALS_PER_WEEK:
            raise RevealError(f"You can see {REVEALS_PER_WEEK} numbers a week. Try again in a few days.")
        PhoneReveal.objects.create(user=user, provider=provider, ip=ip)
    return phone.number


# Adding providers

@transaction.atomic
def submit_provider(user, data):
    """Save a new provider as pending. data is the cleaned AddProviderForm.

    If the number is already known, nothing is saved and nothing is said about it,
    so nobody can use the form to find out which numbers are listed.
    """
    # Lock the user, so forms sent at the same moment cannot pass the limit.
    User.objects.select_for_update().get(pk=user.pk)
    today = Submission.objects.filter(user=user, created_at__gt=timezone.now() - timedelta(days=1))
    if today.count() >= SUBMISSIONS_PER_DAY:
        raise SubmitError(f"You can add {SUBMISSIONS_PER_DAY} providers a day. Try again tomorrow.")
    Submission.objects.create(user=user)

    if ProviderPhone.objects.filter(number=data["phone"]).exists():
        return

    suggested = data["suggested_area"]
    if suggested:
        # The admin needs to know where the typed area is.
        suggested = f"{suggested}, {data['thana']}, {data['thana'].parent}"[:100]
    try:
        with transaction.atomic():
            provider = Provider.objects.create(
                display_name=data["name"],
                shop_address=data["shop_address"],
                suggested_area=suggested,
                relation=data["relation"],
                base_area=data["base_area"],
                submitted_by=user,
            )
            provider.categories.set(data["categories"])
            provider.areas.set(data["areas"])
            ProviderPhone.objects.create(provider=provider, number=data["phone"], is_primary=True)
    except IntegrityError:
        pass  # someone else sent the same number at the same moment


# Checking providers

def mark_checked(provider, admin):
    """Call this when an admin publishes a provider, after phoning them and hearing that they agree."""
    provider.verified_by = admin
    provider.verified_at = provider.consent_at = timezone.now()


def send_back_to_pending(provider):
    """Call this after the name or a number changed. Returns True if the provider was published."""
    changed = Provider.objects.published().filter(pk=provider.pk).update(
        status=Provider.Status.PENDING, updated_at=timezone.now()
    )
    if changed:
        provider.status = Provider.Status.PENDING
    return bool(changed)
