import re

from django.conf import settings


class SmsError(Exception):
    """The SMS was not sent."""


def digits_only(text):
    """Keep the digits and turn Bangla digits into 0-9."""
    return "".join(str(int(c)) for c in text if c.isdecimal())


def normalize_phone(text):
    """Turn 01712-345678, 8801712345678 or Bangla digits into +8801712345678. None if it is not a mobile number."""
    if re.search(r"[^\d\s()+.-]", text):
        return None
    match = re.fullmatch(r"(?:00)?(?:88)?(01\d{9})", digits_only(text))
    return "+88" + match.group(1) if match else None


def has_hidden_phone(text):
    """True if the text contains something like a phone number, also when split up as in "01712, 345-678"."""
    joined = "".join(str(int(c)) if c.isdecimal() else c for c in text if c.isalnum())
    return re.search(r"[0-9]{9}", joined) is not None


def show_phone(number):
    """Turn +8801712345678 into 01712-345 678, as in the design."""
    local = number.removeprefix("+88")
    return f"{local[:5]}-{local[5:8]} {local[8:]}"


def client_ip(request):
    # In production every request comes from Caddy on this machine, which sets X-Real-IP.
    ip = request.META.get("REMOTE_ADDR")
    if ip == "127.0.0.1":
        ip = request.headers.get("X-Real-IP", ip)
    return ip


def send_sms(phone, text):
    """With DEBUG=1 the SMS is printed in the runserver window. The real gateway comes in Phase 7."""
    if not settings.DEBUG:
        raise SmsError("No SMS gateway is set up.")
    print(f"SMS to {phone}: {text}", flush=True)
