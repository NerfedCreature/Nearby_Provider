import tempfile
from io import StringIO
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.test import TestCase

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
