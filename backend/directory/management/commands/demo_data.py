"""Made-up providers for trying the site on your own computer. Never for the real site.

python manage.py demo_data           add them (running again replaces them)
python manage.py demo_data --clear   remove them
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from directory.models import Area, Category, Provider, ProviderPhone

# 010 numbers are not issued to anyone. Everything with this start is demo data.
PREFIX = "+8801000"

DHAKA_CITY = ["Dhaka", "Dhaka City"]
MIRPUR = [*DHAKA_CITY, "Mirpur"]
UTTARA = [*DHAKA_CITY, "Uttara"]
GAZIPUR = ["Dhaka", "Gazipur", "Gazipur Sadar"]
SYLHET = ["Sylhet", "Sylhet", "Sylhet Sadar"]

# (name, category, area served, shop address, status)
PROVIDERS = [
    ("Alo Electric", "Electrician", [*MIRPUR, "Mirpur 10"], "Mirpur 10, beside the roundabout", "published"),
    ("Bijli Ghar", "Electrician", [*MIRPUR, "Mirpur 2"], "Mirpur 2, near the stadium", "published"),
    ("Jonaki Electric Works", "Electrician", [*MIRPUR, "Mirpur 11"], "Mirpur 11, main bazar", "published"),
    ("Shokti Electric Service", "Electrician", MIRPUR, "Pallabi, Mirpur 12", "published"),
    ("Torongo Wiring", "Electrician", [*MIRPUR, "Kazipara"], "Kazipara, main road", "published"),
    ("Prodip Electric", "Electrician", [*MIRPUR, "Shewrapara"], "Shewrapara, ground floor shop", "published"),
    ("Pani Line Plumbing", "Plumber", MIRPUR, "Mirpur 10, lane 3", "published"),
    ("Nodi Sanitary", "Plumber", UTTARA, "", "published"),
    ("Agun Gas Supply", "Gas cylinder", MIRPUR, "Mirpur 2, market road", "published"),
    ("Shitol Cooling", "AC & fridge", UTTARA, "Uttara, sector 7", "published"),
    ("Swachho Water Care", "Water filter", GAZIPUR, "", "published"),
    ("Jhokjhoke Cleaners", "Cleaner", SYLHET, "", "published"),
    # These must never show up in results.
    ("Waiting For A Call", "Electrician", MIRPUR, "", "pending"),
    ("Under Review", "Electrician", MIRPUR, "", "suspended"),
    ("Taken Down", "Plumber", MIRPUR, "", "removed"),
]


class Command(BaseCommand):
    help = "Add or remove made-up providers. Works only with DEBUG=1."

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="only remove the demo providers")

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo data is for local work only. Set DEBUG=1.")

        old = Provider.objects.filter(phones__number__startswith=PREFIX)
        removed = old.count()
        Provider.objects.filter(pk__in=old.values("pk")).delete()
        if options["clear"]:
            self.stdout.write(f"Removed {removed} demo providers.")
            return

        now = timezone.now()
        for number, (name, category, path, address, status) in enumerate(PROVIDERS, start=1):
            checked = now if status != "pending" else None
            provider = Provider.objects.create(
                display_name=f"{name} (demo)",
                status=status,
                shop_address=address,
                verified_at=checked,
                consent_at=checked,
            )
            provider.categories.add(Category.objects.get(name_en=category))
            provider.areas.add(self.find_area(path))
            ProviderPhone.objects.create(provider=provider, number=f"{PREFIX}{number:06d}", is_primary=True)
        self.stdout.write(f"Added {len(PROVIDERS)} demo providers.")

    def find_area(self, path):
        area = None
        for name in path:
            area = Area.objects.filter(parent=area, name_en=name).first()
            if area is None:
                raise CommandError("Areas are missing. First run: load_areas data/areas.csv")
        return area
