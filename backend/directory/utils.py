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


def send_sms(phone, text):
    """With DEBUG=1 the SMS is printed in the runserver window. The real gateway comes in Phase 7."""
    if not settings.DEBUG:
        raise SmsError("No SMS gateway is set up.")
    print(f"SMS to {phone}: {text}", flush=True)
