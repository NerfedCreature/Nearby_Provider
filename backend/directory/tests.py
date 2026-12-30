import tempfile
from io import StringIO
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from .models import Area, Category, Provider, ProviderPhone, User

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

    def test_nothing_found_and_nothing_chosen(self):
        self.assertContains(self.get(), "No providers here yet.")
        self.assertRedirects(self.client.get("/search/electrician/results/"), "/search/electrician/")
