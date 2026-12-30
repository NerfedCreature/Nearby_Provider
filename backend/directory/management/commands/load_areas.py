import csv

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from directory.models import Area


class Command(BaseCommand):
    help = "Load areas from a CSV with the columns district,thana,area. Safe to run again."

    def add_arguments(self, parser):
        parser.add_argument("csv_file")

    @transaction.atomic
    def handle(self, *args, **options):
        before = Area.objects.count()
        try:
            with open(options["csv_file"], newline="", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                if not {"district", "thana", "area"} <= set(reader.fieldnames or []):
                    raise CommandError("The first line must have the columns district,thana,area.")
                for row in reader:
                    self.load_row(row, reader.line_num)
        except OSError as error:
            raise CommandError(f"Cannot read the file: {error}")
        self.stdout.write(f"Added {Area.objects.count() - before} areas.")

    def load_row(self, row, line):
        district, thana, area = ((row[key] or "").strip() for key in ("district", "thana", "area"))
        if not district or not thana:
            raise CommandError(f"Line {line}: district and thana are required. Nothing was loaded.")
        parent, _ = Area.objects.get_or_create(
            parent=None, name_en=district, defaults={"level": Area.Level.DISTRICT}
        )
        parent, _ = Area.objects.get_or_create(
            parent=parent, name_en=thana, defaults={"level": Area.Level.THANA}
        )
        if area:  # an empty area column adds only the thana
            Area.objects.get_or_create(parent=parent, name_en=area, defaults={"level": Area.Level.AREA})
