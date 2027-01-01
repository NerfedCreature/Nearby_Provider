import re
import tempfile
import uuid
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from django_otp import DEVICE_ID_SESSION_KEY

from .models import Area, Category, EmergencyContact, LoginCode, PhoneReveal, Provider, ProviderPhone, Submission, User
from .utils import has_hidden_phone, normalize_phone, send_sms, show_phone

FAKE_NUMBER = "+8801000000001"  # 010 numbers are not issued to anyone


class UserTests(TestCase):
    def test_phone_or_email_is_enough(self):
        User.objects.create_user(phone=FAKE_NUMBER)
        User.objects.create_user(phone="+8801000000002")  # no email: no clash
        User.objects.create_user(email="a@example.com")
        User.objects.create_user(email="b@example.com")  # no phone: no clash
        self.assertEqual(User.objects.count(), 4)

    def test_needs_phone_or_email(self):
        with self.assertRaises(ValueError):
            User.objects.create_user()
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create()

    def test_validation_keeps_missing_email_empty(self):
        user = User.objects.create_user(phone=FAKE_NUMBER)
        user.full_clean()
        self.assertIsNone(user.email)

    def test_superuser(self):
        admin = User.objects.create_superuser(email="Admin@Example.com", password="test-pass-123")
        self.assertTrue(admin.is_staff and admin.is_superuser)
        self.assertEqual(admin.email, "admin@example.com")


class ProviderTests(TestCase):
    def test_new_provider_is_pending_and_not_published(self):
        provider = Provider.objects.create(display_name="Test Provider")
        self.assertEqual(provider.status, Provider.Status.PENDING)
        self.assertFalse(Provider.objects.published().exists())

    def test_only_published_status_is_public(self):
        for status in Provider.Status:
            Provider.objects.create(display_name=status.value, status=status)
        self.assertEqual([p.status for p in Provider.objects.published()], ["published"])

    def test_number_is_unique_checked_and_not_in_str(self):
        provider = Provider.objects.create(display_name="Test Provider")
        phone = ProviderPhone.objects.create(provider=provider, number=FAKE_NUMBER)
        self.assertNotIn(FAKE_NUMBER, str(phone))
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProviderPhone.objects.create(provider=provider, number=FAKE_NUMBER)
        with self.assertRaises(ValidationError):
            ProviderPhone(provider=provider, number="01000000002").full_clean()


class LoadAreasTests(TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "areas.csv"
            path.write_text(text, encoding="utf-8")
            call_command("load_areas", str(path), stdout=StringIO())

    def test_builds_tree_and_can_run_twice(self):
        text = (
            "division,district,thana,area\n"
            "Dhaka,Dhaka City,Mirpur,Mirpur 10\n"
            "Dhaka,Dhaka City,Mirpur,Kazipara\n"
            "Dhaka,Gazipur,,\n"
        )
        self.load(text)
        self.load(text)
        self.assertEqual(Area.objects.count(), 6)
        kazipara = Area.objects.get(name_en="Kazipara")
        self.assertEqual(kazipara.level, Area.Level.AREA)
        self.assertEqual(kazipara.parent.parent.parent.name_en, "Dhaka")
        self.assertEqual(Area.objects.get(name_en="Gazipur").level, Area.Level.DISTRICT)

    def test_bad_row_loads_nothing(self):
        with self.assertRaises(CommandError):
            self.load("division,district,thana,area\nDhaka,Gazipur,,\nDhaka,,Uttara,\n")
        self.assertFalse(Area.objects.exists())

    def test_wrong_header(self):
        with self.assertRaises(CommandError):
            self.load("a,b,c\n1,2,3\n")

    def test_shipped_file_loads(self):
        call_command("load_areas", str(Path(__file__).parent.parent / "data" / "areas.csv"), stdout=StringIO())
        self.assertEqual(Area.objects.filter(level=Area.Level.DIVISION).count(), 8)
        self.assertEqual(Area.objects.filter(level=Area.Level.DISTRICT).count(), 65)  # 64 and Dhaka City


class SearchPageTests(TestCase):
    def setUp(self):
        dhaka = self.dhaka = Area.objects.create(name_en="Dhaka", level=Area.Level.DIVISION)
        city = self.city = Area.objects.create(name_en="Dhaka City", level=Area.Level.DISTRICT, parent=dhaka)
        Area.objects.create(name_en="Gazipur", level=Area.Level.DISTRICT, parent=dhaka)
        sylhet = Area.objects.create(name_en="Sylhet", level=Area.Level.DIVISION)
        Area.objects.create(name_en="Habiganj", level=Area.Level.DISTRICT, parent=sylhet)
        self.mirpur = Area.objects.create(name_en="Mirpur", level=Area.Level.THANA, parent=city)

    def test_no_service_chosen(self):
        response = self.client.get("/search/")
        self.assertContains(response, "Pick a service, then choose your location.")
        self.assertContains(response, 'href="/search/water-filter/"')
        self.assertNotContains(response, "Where do you need")

    def names(self, response):
        return [[area.name_en for area in level["options"]] for level in response.context["levels"]]

    def test_only_divisions_at_first(self):
        response = self.client.get("/search/electrician/")
        self.assertContains(response, "Where do you need an electrician?")
        self.assertNotContains(response, "Plumber")
        self.assertEqual(self.names(response), [["Dhaka", "Sylhet"], [], []])

    def test_choices_fill_the_next_dropdown_and_are_kept(self):
        query = {"division": self.dhaka.pk, "district": self.city.pk, "thana": self.mirpur.pk}
        response = self.client.get("/search/electrician/", query)
        self.assertEqual(self.names(response)[1:], [["Dhaka City", "Gazipur"], ["Mirpur"]])
        self.assertEqual(response.context["levels"][2]["selected"], self.mirpur)

    def test_areas_json(self):
        response = self.client.get("/areas/", {"parent": self.city.pk})
        self.assertEqual(response.json(), {"areas": [{"id": self.mirpur.pk, "name": "Mirpur"}]})
        for bad in ["", "abc", "9" * 30]:
            self.assertEqual(self.client.get("/areas/", {"parent": bad}).json(), {"areas": []})

    def test_unknown_service_is_not_found(self):
        self.assertEqual(self.client.get("/search/nope/").status_code, 404)

    def test_district_of_another_division_is_ignored(self):
        sylhet = Area.objects.get(name_en="Sylhet")
        response = self.client.get("/search/electrician/", {"division": sylhet.pk, "district": self.city.pk})
        self.assertIsNone(response.context["levels"][1]["selected"])

    def test_inactive_category_is_hidden(self):
        Category.objects.filter(name_en="Cleaner").update(is_active=False)
        self.assertNotContains(self.client.get("/search/"), "/search/cleaner/")
        self.assertEqual(self.client.get("/search/cleaner/").status_code, 404)


class DemoDataTests(TestCase):
    def run_demo(self, *args):
        call_command("demo_data", *args, stdout=StringIO())

    def test_refuses_without_debug(self):
        with self.assertRaises(CommandError):
            self.run_demo()
        self.assertFalse(Provider.objects.exists())

    @override_settings(DEBUG=True)
    def test_adds_once_and_clears_only_demo_rows(self):
        call_command("load_areas", str(Path(__file__).parent.parent / "data" / "areas.csv"), stdout=StringIO())
        kept = Provider.objects.create(display_name="Kept")
        self.run_demo()
        self.run_demo()
        self.assertEqual(Provider.objects.count(), 16)
        self.assertEqual(Provider.objects.published().count(), 12)
        self.run_demo("--clear")
        self.assertEqual(list(Provider.objects.all()), [kept])


class ResultsTests(TestCase):
    def setUp(self):
        self.dhaka = Area.objects.create(name_en="Dhaka", level=Area.Level.DIVISION)
        self.city = Area.objects.create(name_en="Dhaka City", level=Area.Level.DISTRICT, parent=self.dhaka)
        self.mirpur = Area.objects.create(name_en="Mirpur", level=Area.Level.THANA, parent=self.city)
        self.uttara = Area.objects.create(name_en="Uttara", level=Area.Level.THANA, parent=self.city)
        self.block = Area.objects.create(name_en="Mirpur 10", level=Area.Level.AREA, parent=self.mirpur)

    def add(self, name, area, category="Electrician", status="published"):
        provider = Provider.objects.create(display_name=name, status=status)
        provider.categories.add(Category.objects.get(name_en=category))
        provider.areas.add(area)
        return provider

    def get(self, **query):
        query = query or {"division": self.dhaka.pk, "district": self.city.pk, "thana": self.mirpur.pk}
        return self.client.get("/search/electrician/results/", query)

    def test_published_names_in_the_thana_only(self):
        self.add("In Mirpur", self.mirpur)
        self.add("In Mirpur Ten", self.block)
        self.add("In Uttara", self.uttara)
        self.add("A Plumber", self.mirpur, category="Plumber")
        for status in Provider.Status.values:
            if status != "published":
                self.add(f"Hidden {status}", self.mirpur, status=status)
        response = self.get()
        self.assertContains(response, "Electricians in Mirpur")
        self.assertContains(response, "2 providers")
        self.assertEqual([p.display_name for p in response.context["providers"]], ["In Mirpur", "In Mirpur Ten"])

    def test_whole_district(self):
        self.add("In Uttara", self.uttara)
        response = self.get(division=self.dhaka.pk, district=self.city.pk)
        self.assertContains(response, "Electricians in Dhaka City")
        self.assertContains(response, "1 provider")

    def test_no_phone_number_on_the_page(self):
        provider = self.add("In Mirpur", self.mirpur)
        ProviderPhone.objects.create(provider=provider, number=FAKE_NUMBER)
        with CaptureQueriesContext(connection) as queries:
            response = self.get()
        self.assertNotContains(response, FAKE_NUMBER[4:])
        self.assertFalse([q for q in queries if "providerphone" in q["sql"]])

    def test_names_open_the_login_box_for_guests_only(self):
        self.add("In Mirpur", self.mirpur)
        name_link = r'<li><a href="/login/\?next=%2Fsearch%2Felectrician%2Fresults%2F[^"]+" data-login>In Mirpur</a>'
        self.assertRegex(self.get().content.decode(), name_link)
        self.client.force_login(User.objects.create_user(email="a@example.com"))
        response = self.get()
        self.assertNotContains(response, "data-login")
        self.assertContains(response, f'href="/p/{Provider.objects.get().public_id}/?')

    def test_nothing_found_and_nothing_chosen(self):
        self.assertContains(self.get(), "Nobody has submitted an electrician in Mirpur yet")
        self.assertRedirects(self.client.get("/search/electrician/results/"), "/search/electrician/")


class LoginTests(TestCase):
    EMAIL = "a@example.com"

    def ask(self, email=EMAIL, next_url="/search/", **extra):
        return self.client.post("/login/", {"contact": email, "next": next_url}, **extra)

    def code(self):
        return re.search(r"\b\d{6}\b", mail.outbox[-1].body).group()

    def wrong_code(self):
        return "000000" if self.code() != "000000" else "111111"

    def enter(self, code):
        return self.client.post("/verify/", {"code": code})

    def logged_in(self):
        return "_auth_user_id" in self.client.session

    def test_email_code_logs_in_and_returns_to_the_page(self):
        self.assertRedirects(self.ask(" A@Example.com "), "/verify/")
        self.assertEqual(mail.outbox[0].to, [self.EMAIL])
        self.assertRedirects(self.enter(self.code()), "/search/")
        self.assertTrue(self.logged_in())
        self.assertEqual(User.objects.get().email, self.EMAIL)

        # The same person gets the same account next time
        self.client.post("/logout/")
        self.ask()
        self.enter(self.code())
        self.assertEqual(User.objects.count(), 1)

    def test_bangla_digits_work(self):
        self.ask()
        self.enter(self.code().translate(str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")))
        self.assertTrue(self.logged_in())

    def test_code_is_stored_as_a_hash(self):
        self.ask()
        self.assertNotIn(self.code(), LoginCode.objects.get().code_hash)

    def test_code_stops_after_five_wrong_tries(self):
        self.ask()
        for _ in range(5):
            self.assertContains(self.enter(self.wrong_code()), "That code is not right")
        self.assertContains(self.enter(self.code()), "no longer works")
        self.assertFalse(self.logged_in())

    def test_code_expires(self):
        self.ask()
        LoginCode.objects.update(created_at=timezone.now() - timedelta(minutes=6))
        self.assertContains(self.enter(self.code()), "no longer works")

    def test_code_works_once_and_only_in_the_same_browser(self):
        self.ask()
        other = self.client_class()
        self.assertRedirects(other.post("/verify/", {"code": self.code()}), "/login/")
        LoginCode.objects.update(used=True)
        self.assertContains(self.enter(self.code()), "no longer works")

    def test_three_codes_an_hour_per_email(self):
        for _ in range(3):
            self.ask()
        self.assertContains(self.ask(), "Too many codes")
        self.assertEqual(len(mail.outbox), 3)

    def test_five_codes_a_day_per_email(self):
        for _ in range(5):
            self.ask()
            LoginCode.objects.update(created_at=timezone.now() - timedelta(hours=2))
        self.assertContains(self.ask(), "Too many codes")

    def test_ten_codes_an_hour_per_ip(self):
        for number in range(10):
            self.ask(f"user{number}@example.com", HTTP_X_REAL_IP="203.0.113.5")
        self.assertContains(self.ask("new@example.com", HTTP_X_REAL_IP="203.0.113.5"), "Too many codes")
        self.assertRedirects(self.ask("new@example.com", HTTP_X_REAL_IP="203.0.113.6"), "/verify/")

    @override_settings(CODE_DAILY_CAP=1)
    def test_daily_cap(self):
        self.ask()
        self.assertContains(self.ask("b@example.com"), "Too many codes")

    def test_failed_email_is_not_a_server_error(self):
        with patch("directory.services.send_mail", side_effect=OSError):
            self.assertContains(self.ask(), "We couldn&#x27;t send the code. Try again.")
        self.assertFalse(LoginCode.objects.exists())

    def test_bad_email(self):
        for bad in ["nope", "a@", "0171234567", "02123456789", "call 01712345678", ""]:
            self.assertContains(self.ask(bad), "Enter an email address or a mobile number")
        self.assertFalse(LoginCode.objects.exists())

    def test_staff_get_no_code_and_no_hint(self):
        User.objects.create_superuser(email=self.EMAIL, password="test-pass-123")
        self.assertRedirects(self.ask(), "/verify/")
        self.assertFalse(mail.outbox)

    def test_blocked_user_cannot_finish_login(self):
        user = User.objects.create_user(email=self.EMAIL)
        self.ask()
        user.is_active = False
        user.save()
        self.assertContains(self.enter(self.code()), "cannot log in here")
        self.assertFalse(self.logged_in())

    def test_never_returns_to_another_website(self):
        for bad in ["https://evil.example/", "//evil.example", "javascript:alert(1)"]:
            LoginCode.objects.all().delete()
            self.ask(next_url=bad)
            self.assertRedirects(self.enter(self.code()), "/")
            self.assertRedirects(self.client.post("/logout/", {"next": bad}), "/")

    def test_navbar_and_logout(self):
        self.assertContains(self.client.get("/"), "Log in to see phone numbers")
        self.client.force_login(User.objects.create_user(email=self.EMAIL))
        response = self.client.get("/")
        self.assertContains(response, "Log out")
        self.assertNotContains(response, "login-dialog")
        self.assertEqual(self.client.get("/logout/").status_code, 405)
        self.assertRedirects(self.client.post("/logout/", {"next": "/search/"}), "/search/")
        self.assertFalse(self.logged_in())

    def test_link_back_keeps_every_choice(self):
        response = self.client.get("/search/electrician/?division=1&district=2")
        self.assertContains(response, "/login/?next=%2Fsearch%2Felectrician%2F%3Fdivision%3D1%26district%3D2")

    def test_forms_need_a_csrf_token(self):
        strict = self.client_class(enforce_csrf_checks=True)
        self.assertEqual(strict.post("/login/", {"contact": self.EMAIL}).status_code, 403)


class PhoneLoginTests(TestCase):
    def test_number_formats(self):
        for text in ["01000000001", "01000-000 001", "+880 1000-000001", "8801000000001", "০১০০০০০০০০১"]:
            self.assertEqual(normalize_phone(text), FAKE_NUMBER)

    def test_sms_code_logs_in(self):
        with patch("directory.services.send_sms") as sms:
            response = self.client.post("/login/", {"contact": "01000-000001", "next": "/search/"})
        self.assertRedirects(response, "/verify/")
        phone, text = sms.call_args.args
        self.assertEqual(phone, FAKE_NUMBER)
        code = re.search(r"\b\d{6}\b", text).group()
        self.assertRedirects(self.client.post("/verify/", {"code": code}), "/search/")
        user = User.objects.get()
        self.assertEqual((user.phone, user.email), (FAKE_NUMBER, None))
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))

    def test_limit_counts_every_way_of_writing_a_number(self):
        with patch("directory.services.send_sms") as sms:
            for text in ["01000000001", "+8801000000001", "01000-000001", "8801000000001"]:
                response = self.client.post("/login/", {"contact": text})
        self.assertContains(response, "Too many codes")
        self.assertEqual(sms.call_count, 3)

    def test_without_a_gateway_nothing_is_printed(self):
        # Tests run with DEBUG off, like the real site
        with patch("builtins.print") as printed:
            response = self.client.post("/login/", {"contact": "01000000001"})
        self.assertContains(response, "We couldn&#x27;t send the code. Try again.")
        printed.assert_not_called()

    @override_settings(DEBUG=True)
    def test_debug_prints_the_sms(self):
        with patch("builtins.print") as printed:
            send_sms(FAKE_NUMBER, "Hello")
        self.assertIn("Hello", printed.call_args.args[0])


@override_settings(GOOGLE_CLIENT_ID="test-id", GOOGLE_CLIENT_SECRET="test-secret")
class GoogleLoginTests(TestCase):
    def start(self):
        response = self.client.post("/login/google/", {"next": "/search/"})
        self.assertEqual(urlsplit(response["Location"]).netloc, "accounts.google.com")
        return parse_qs(urlsplit(response["Location"]).query)["state"][0]

    def finish(self, state, **profile):
        with patch("directory.services.fetch_json", side_effect=[{"access_token": "t"}, profile]) as fetch:
            response = self.client.get("/login/google/callback/", {"state": state, "code": "c"})
        return response, fetch

    def test_logs_in_and_returns(self):
        response, _ = self.finish(self.start(), email="A@Example.com", email_verified=True)
        self.assertRedirects(response, "/search/")
        self.assertEqual(User.objects.get().email, "a@example.com")

    def test_wrong_state_is_refused(self):
        self.start()
        response, fetch = self.finish("wrong", email="a@example.com", email_verified=True)
        self.assertContains(response, "cancelled or timed out")
        fetch.assert_not_called()

    def test_unverified_email_and_staff_are_refused(self):
        response, _ = self.finish(self.start(), email="a@example.com", email_verified=False)
        self.assertContains(response, "has not verified")
        User.objects.create_superuser(email="a@example.com", password="test-pass-123")
        response, _ = self.finish(self.start(), email="a@example.com", email_verified=True)
        self.assertContains(response, "cannot log in here")
        self.assertNotIn("_auth_user_id", self.client.session)

    @override_settings(GOOGLE_CLIENT_ID="")
    def test_not_set_up(self):
        self.assertContains(self.client.post("/login/google/"), "not set up yet")


class ProviderPageTests(TestCase):
    def setUp(self):
        dhaka = Area.objects.create(name_en="Dhaka", level=Area.Level.DIVISION)
        city = Area.objects.create(name_en="Dhaka City", level=Area.Level.DISTRICT, parent=dhaka)
        mirpur = Area.objects.create(name_en="Mirpur", level=Area.Level.THANA, parent=city)
        self.block = Area.objects.create(name_en="Mirpur 11", level=Area.Level.AREA, parent=mirpur)
        self.query = f"division={dhaka.pk}&district={city.pk}&thana={mirpur.pk}"
        self.provider = self.add(1)
        self.url = f"/p/{self.provider.public_id}/"
        self.user = User.objects.create_user(email="a@example.com")

    def add(self, number):
        provider = Provider.objects.create(
            display_name=f"Test Provider {number}", status="published", shop_address="Main bazar",
            suggested_area="Secret typed area", verified_at=timezone.now(),
        )
        provider.categories.add(Category.objects.get(name_en="Electrician"))
        provider.areas.add(self.block)
        ProviderPhone.objects.create(provider=provider, number=f"+8801000{number:06d}", is_primary=True)
        return provider

    def reveal(self, provider=None):
        return self.client.post(f"/p/{(provider or self.provider).public_id}/reveal/")

    def test_details_and_link_back(self):
        response = self.client.get(f"{self.url}?{self.query}&service=electrician")
        self.assertContains(response, "Electrician in Mirpur")
        self.assertContains(response, "Main bazar")
        self.assertNotContains(response, "Secret typed area")
        self.assertNotContains(response, "last checked")
        self.assertEqual(response.context["back_text"], "All electricians in Mirpur")
        self.assertEqual(response.context["back_url"], f"/search/electrician/results/?{self.query}")
        self.assertEqual(self.client.get(self.url).context["back_url"], "/search/electrician/")

    def test_page_never_loads_the_number(self):
        for logged_in in [False, True]:
            if logged_in:
                self.client.force_login(self.user)
            with CaptureQueriesContext(connection) as queries:
                response = self.client.get(self.url)
            self.assertNotContains(response, "000001")
            self.assertNotContains(response, "tel:")
            self.assertFalse([q for q in queries if "providerphone" in q["sql"]])

    def test_guest_cannot_reveal(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.reveal()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/login/?next=%2Fp%2F"))
        self.assertFalse([q for q in queries if "providerphone" in q["sql"]])
        self.assertFalse(PhoneReveal.objects.exists())

    def test_user_sees_the_number_after_pressing_the_button(self):
        self.client.force_login(self.user)
        response = self.reveal()
        self.assertContains(response, "01000-000 001")
        self.assertContains(response, 'href="tel:+8801000000001"')
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(PhoneReveal.objects.get().user, self.user)
        self.assertRedirects(self.client.get(f"{self.url}reveal/"), self.url)

    def test_only_published_providers_have_a_page(self):
        self.client.force_login(self.user)
        for status in Provider.Status.values:
            if status != "published":
                Provider.objects.update(status=status)
                self.assertEqual(self.client.get(self.url).status_code, 404)
                self.assertEqual(self.reveal().status_code, 404)
        self.assertEqual(self.client.get(f"/p/{uuid.uuid4()}/").status_code, 404)

    def test_ten_providers_a_day_and_reopening_is_free(self):
        self.client.force_login(self.user)
        for number in range(2, 11):
            self.reveal(self.add(number))
        for _ in range(3):
            self.assertContains(self.reveal(), "01000-000 001")
        self.assertEqual(PhoneReveal.objects.count(), 10)
        extra = self.add(11)
        response = self.reveal(extra)
        self.assertContains(response, "10 numbers a day", status_code=429)
        self.assertNotIn("000 011", response.content.decode())
        self.assertContains(self.reveal(), "01000-000 001")  # already opened today
        PhoneReveal.objects.update(created_at=timezone.now() - timedelta(hours=25))
        self.assertContains(self.reveal(extra), "01000-000 011")

    def test_thirty_providers_a_week(self):
        self.client.force_login(self.user)
        for number in range(2, 32):
            PhoneReveal.objects.create(user=self.user, provider=self.add(number))
        PhoneReveal.objects.update(created_at=timezone.now() - timedelta(days=3))
        self.assertContains(self.reveal(), "30 numbers a week", status_code=429)
        PhoneReveal.objects.update(created_at=timezone.now() - timedelta(days=8))
        self.assertContains(self.reveal(), "01000-000 001")

    def test_number_format(self):
        self.assertEqual(show_phone("+8801000407722"), "01000-407 722")


class AddProviderTests(TestCase):
    def setUp(self):
        self.dhaka = Area.objects.create(name_en="Dhaka", level=Area.Level.DIVISION)
        self.city = Area.objects.create(name_en="Dhaka City", level=Area.Level.DISTRICT, parent=self.dhaka)
        self.mirpur = Area.objects.create(name_en="Mirpur", level=Area.Level.THANA, parent=self.city)
        self.uttara = Area.objects.create(name_en="Uttara", level=Area.Level.THANA, parent=self.city)
        self.blocks = [
            Area.objects.create(name_en=f"Mirpur {n}", level=Area.Level.AREA, parent=self.mirpur) for n in range(1, 7)
        ]
        self.user = User.objects.create_user(email="a@example.com")
        self.client.force_login(self.user)

    def send(self, **changes):
        data = {
            "name": "Test Provider", "phone": "01000-000001",
            "categories": [Category.objects.get(name_en="Electrician").pk],
            "division": self.dhaka.pk, "district": self.city.pk, "thana": self.mirpur.pk,
            "base_area": self.blocks[0].pk, "service_areas": [], "suggested_area": "", "shop_address": "", "relation": "customer",
        }
        return self.client.post("/add/", {**data, **changes})

    def test_guest_is_asked_to_log_in(self):
        self.client.logout()
        for response in [self.client.get("/add/"), self.send()]:
            self.assertRedirects(response, "/login/?next=%2Fadd%2F")
        self.assertContains(self.client.get("/login/?next=/add/"), "Log in to add a provider")
        self.assertContains(self.client.get("/login/?next=/add/"), "menu-add active")
        self.assertNotContains(self.client.get("/login/?next=/search/"), "menu-add active")
        self.assertFalse(Provider.objects.exists())

    def test_saved_as_pending_and_not_public(self):
        self.assertRedirects(self.send(shop_address="Main bazar"), "/add/thanks/")
        provider = Provider.objects.get()
        self.assertEqual(provider.status, "pending")
        self.assertEqual(provider.submitted_by, self.user)
        self.assertEqual(provider.phones.get().number, FAKE_NUMBER)
        self.assertEqual(provider.base_area, self.blocks[0])
        self.assertEqual(list(provider.areas.all()), [self.blocks[0]])
        self.assertEqual(self.client.get(f"/p/{provider.public_id}/").status_code, 404)

    def served(self):
        provider = Provider.objects.get()
        return provider.base_area.name_en, [area.name_en for area in provider.areas.all()]

    def test_based_in_one_area_and_serving_others(self):
        self.send(service_areas=[self.blocks[1].pk, self.blocks[4].pk, self.uttara.pk])
        self.assertEqual(self.served(), ("Mirpur 1", ["Mirpur 1", "Mirpur 2", "Mirpur 5", "Uttara"]))

        # Found in both thanas, and the page says where they are based
        provider = Provider.objects.get()
        Provider.objects.update(status="published")
        for thana in [self.mirpur, self.uttara]:
            query = {"division": self.dhaka.pk, "district": self.city.pk, "thana": thana.pk}
            response = self.client.get("/search/electrician/results/", query)
            self.assertEqual(list(response.context["providers"]), [provider])
        response = self.client.get(f"/p/{provider.public_id}/")
        self.assertContains(response, "Electrician in Mirpur")
        self.assertContains(response, "Mirpur 1, Mirpur 2, Mirpur 5, Uttara")

    def test_base_does_not_count_towards_five(self):
        self.send(service_areas=[b.pk for b in self.blocks])
        self.assertEqual(len(self.served()[1]), 6)

    def test_whole_thana(self):
        self.send(service_areas=["whole", self.uttara.pk])
        self.assertEqual(self.served(), ("Mirpur 1", ["Mirpur", "Uttara"]))

    def test_thana_without_smaller_areas(self):
        self.send(thana=self.uttara.pk, base_area="", service_areas=[self.mirpur.pk])
        self.assertEqual(self.served(), ("Uttara", ["Mirpur", "Uttara"]))

    def test_typed_area_keeps_its_place_for_the_admin(self):
        self.send(base_area="", suggested_area="New Block")
        provider = Provider.objects.get()
        self.assertEqual(provider.suggested_area, "New Block, Mirpur, Dhaka City")
        self.assertFalse(provider.areas.exists())
        self.assertEqual(provider.base_area, self.mirpur)

    def test_known_number_gives_the_same_answer(self):
        known = Provider.objects.create(display_name="Known", status="removed")
        ProviderPhone.objects.create(provider=known, number=FAKE_NUMBER)
        self.assertRedirects(self.send(), "/add/thanks/")
        self.assertEqual(Provider.objects.count(), 1)
        self.assertEqual(Submission.objects.count(), 1)  # counts towards the limit, like a new one

    def test_five_a_day(self):
        for number in range(1, 6):
            self.assertRedirects(self.send(phone=f"0100000000{number}"), "/add/thanks/")
        response = self.send(phone="01000000006", name="Kept Name")
        self.assertContains(response, "5 providers a day", status_code=429)
        self.assertContains(response, "Kept Name", status_code=429)
        self.assertEqual(Provider.objects.count(), 5)
        Submission.objects.update(created_at=timezone.now() - timedelta(hours=25))
        self.assertRedirects(self.send(phone="01000000006"), "/add/thanks/")

    def test_wrong_answers_are_refused(self):
        other = Area.objects.create(name_en="Sector 1", level=Area.Level.AREA, parent=self.uttara)
        cases = [
            ("name", {"name": " "}),
            ("name", {"name": "Karim 01712 345678"}),
            ("phone", {"phone": "02123456789"}),
            ("categories", {"categories": []}),
            ("thana", {"thana": ""}),
            ("thana", {"district": ""}),
            ("base_area", {"base_area": ""}),
            ("base_area", {"base_area": other.pk}),
            ("service_areas", {"service_areas": [b.pk for b in self.blocks] + [self.uttara.pk]}),
            ("service_areas", {"service_areas": [other.pk]}),
            ("suggested_area", {"suggested_area": "call 01712-345678"}),
            ("shop_address", {"shop_address": "Shop 2, \u09e6\u09e7\u09ed\u09e7\u09e8\u09e9\u09ea\u09eb\u09ec\u09ed\u09ee"}),
            ("relation", {"relation": ""}),
        ]
        for field, change in cases:
            with self.subTest(change=change):
                response = self.send(**change)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(list(response.context["form"].errors), [field])
        self.assertFalse(Provider.objects.exists() or Submission.objects.exists())

    def test_a_mistake_keeps_every_answer(self):
        response = self.send(phone="123", shop_address="Main bazar", service_areas=[self.blocks[2].pk])
        self.assertContains(response, 'value="Main bazar"')
        self.assertContains(response, f'name="base_area" value="{self.blocks[0].pk}" checked')
        self.assertContains(response, 'value="customer" checked')
        self.assertContains(response, f'name="service_areas" value="{self.blocks[2].pk}" checked')
        self.assertEqual(response.context["levels"][2]["selected"], self.mirpur)

    def test_hidden_phone_check_allows_normal_addresses(self):
        for text in ["House 12, Road 5, Mirpur 10, Dhaka 1216", "Shop 24/7 Electric", ""]:
            self.assertFalse(has_hidden_phone(text))
        for text in ["01712345678", "0 1 7 1 2 3 4 5 6 7 8", "+88 (01712) 345-678", "1712345678"]:
            self.assertTrue(has_hidden_phone(text))


# The quick hasher keeps these tests fast. Real passwords use the strong default.
@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(email="admin@example.com", password="test-pass-123")
        self.device = self.admin.staticdevice_set.create(name="Test")
        dhaka = Area.objects.create(name_en="Dhaka", level=Area.Level.DIVISION)
        self.area = Area.objects.create(name_en="Dhaka City", level=Area.Level.DISTRICT, parent=dhaka)
        self.category = Category.objects.get(name_en="Electrician")
        self.provider = Provider.objects.create(display_name="Test Provider")
        self.provider.categories.add(self.category)
        self.provider.areas.add(self.area)
        self.phone = ProviderPhone.objects.create(provider=self.provider, number=FAKE_NUMBER, is_primary=True)
        self.url = f"/admin/directory/provider/{self.provider.pk}/change/"
        self.log_in()

    def log_in(self):
        self.client.force_login(self.admin)
        session = self.client.session
        session[DEVICE_ID_SESSION_KEY] = self.device.persistent_id
        session.save()

    def status(self):
        self.provider.refresh_from_db()
        return self.provider.status

    def edit(self, **changes):
        data = {
            "status": self.status(), "display_name": "Test Provider", "categories": [self.category.pk], "base_area": "",
            "areas": [self.area.pk], "shop_address": "", "relation": "",
            "phones-TOTAL_FORMS": 1, "phones-INITIAL_FORMS": 1, "phones-MIN_NUM_FORMS": 1, "phones-MAX_NUM_FORMS": 1000,
            "phones-0-id": self.phone.pk, "phones-0-provider": self.provider.pk,
            "phones-0-number": FAKE_NUMBER, "phones-0-is_primary": "on",
        }
        return self.client.post(self.url, {**data, **changes})

    def test_password_alone_is_not_enough(self):
        self.client.logout()
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get("/admin/").status_code, 302)
        login = {"username": "admin@example.com", "password": "test-pass-123"}
        self.client.logout()
        self.client.post("/admin/login/", login)
        self.assertEqual(self.client.get("/admin/").status_code, 302)
        self.device.token_set.create(token="abc123")
        self.client.post("/admin/login/", {**login, "otp_device": self.device.persistent_id, "otp_token": "abc123"})
        self.assertEqual(self.client.get("/admin/").status_code, 200)

    def test_every_list_and_add_page_opens(self):
        for model in ["user", "category", "area", "provider", "emergencycontact"]:
            for page in ["changelist", "add"]:
                with self.subTest(model=model, page=page):
                    response = self.client.get(reverse(f"admin:directory_{model}_{page}"))
                    self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(f"/admin/directory/user/{self.admin.pk}/change/").status_code, 200)
        self.assertContains(self.client.get(self.url), "only after you called")

    def test_admin_can_add_a_user(self):
        self.client.post("/admin/directory/user/add/", {
            "name": "", "email": "new@example.com", "phone": "", "usable_password": "true",
            "password1": "long-test-pass-9", "password2": "long-test-pass-9",
        })
        self.assertTrue(User.objects.get(email="new@example.com").check_password("long-test-pass-9"))

    def test_publishing_by_hand(self):
        self.assertRedirects(self.edit(status="published"), "/admin/directory/provider/")
        self.assertEqual(self.status(), "published")
        self.assertEqual(self.provider.verified_by, self.admin)
        self.assertTrue(self.provider.verified_at and self.provider.consent_at)
        self.assertEqual(self.client.get(f"/p/{self.provider.public_id}/").status_code, 200)

        self.edit(status="removed")
        self.assertEqual(self.status(), "removed")
        self.assertIsNone(self.provider.consent_at)
        self.assertEqual(self.client.get(f"/p/{self.provider.public_id}/").status_code, 404)

    def test_no_publishing_without_area_service_or_number(self):
        for changes, message in [
            ({"areas": []}, "needs at least one service area"),
            ({"categories": []}, "This field is required"),
            ({"phones-0-DELETE": "on"}, "Please submit at least 1 form"),
        ]:
            with self.subTest(changes=changes):
                self.assertContains(self.edit(status="published", **changes), message)
                self.assertEqual(self.status(), "pending")

    def test_publishing_with_a_corrected_name(self):
        self.edit(status="published", display_name="Right Name")
        self.assertEqual(self.status(), "published")

    def test_new_name_or_number_goes_back_to_pending(self):
        for changes, after in [
            ({"shop_address": "New address"}, "published"),
            ({"phones-0-number": "01000-000 001"}, "published"),  # the same number, written differently
            ({"display_name": "New Name"}, "pending"),
            ({"display_name": "New Name", "phones-0-number": "01000000002"}, "pending"),
        ]:
            with self.subTest(changes=changes):
                Provider.objects.update(status="published")
                self.assertRedirects(self.edit(**changes), "/admin/directory/provider/")
                self.assertEqual(self.status(), after)

    def test_only_superusers_manage_emergency_contacts(self):
        url = "/admin/directory/emergencycontact/add/"
        data = {"name": "Test line", "number": "000", "details": "", "position": 10, "is_active": "on"}
        self.client.post(url, data)
        self.assertEqual(EmergencyContact.objects.count(), 1)

        # Another admin is refused, even with every permission
        helper = User.objects.create_user(email="helper@example.com", is_staff=True)
        helper.user_permissions.set(Permission.objects.all())
        self.admin, self.device = helper, helper.staticdevice_set.create(name="Test")
        self.log_in()
        self.assertEqual(self.client.get("/admin/directory/provider/").status_code, 200)
        self.assertEqual(self.client.get("/admin/directory/emergencycontact/").status_code, 403)
        self.assertEqual(self.client.post(url, data).status_code, 403)

    def test_suspend(self):
        Provider.objects.update(status="published")
        self.client.post("/admin/directory/provider/", {"action": "suspend", "_selected_action": [self.provider.pk]})
        self.assertEqual(self.status(), "suspended")

    def test_numbers_stay_out_of_lists_and_logs(self):
        self.edit(**{"phones-0-number": "01000000002"})
        self.assertNotContains(self.client.get("/admin/directory/provider/"), "000000002")
        for entry in LogEntry.objects.all():
            self.assertNotIn("00000", entry.change_message + entry.object_repr)


class EmergencyTests(TestCase):
    URL = "/search/emergency-contacts/"

    def test_guests_see_numbers_in_order(self):
        EmergencyContact.objects.create(name="Second", number="02-0000 0000", position=2)
        EmergencyContact.objects.create(name="First", number="000", details="Free, 24 hours", position=1)
        EmergencyContact.objects.create(name="Hidden", number="001", is_active=False)
        response = self.client.get(self.URL)
        self.assertEqual([contact.name for contact in response.context["contacts"]], ["First", "Second"])
        self.assertContains(response, "Free, 24 hours")
        self.assertContains(response, 'href="tel:000"')
        self.assertContains(response, 'href="tel:0200000000"')

    def test_never_loads_provider_numbers(self):
        with CaptureQueriesContext(connection) as queries:
            self.assertContains(self.client.get(self.URL), "No emergency contacts have been added yet")
        self.assertFalse([q for q in queries if "provider" in q["sql"]])

    def test_card_is_on_the_search_page_only(self):
        self.assertContains(self.client.get("/search/"), self.URL)
        self.assertNotContains(self.client.get("/search/plumber/"), self.URL)
        self.client.force_login(User.objects.create_user(email="a@example.com"))
        self.assertNotContains(self.client.get("/add/"), "Emergency")

    def test_number_check(self):
        for number in ["999", "16263", "02-12345678", "+880 2 12345678"]:
            EmergencyContact(name="Test", number=number).full_clean()
        for number in ["9", "call 999", "999;1", "<b>999</b>"]:
            with self.assertRaises(ValidationError):
                EmergencyContact(name="Test", number=number).full_clean()
