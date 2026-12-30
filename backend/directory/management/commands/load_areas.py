import csv

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from directory.models import Area


class Command(BaseCommand):
    help = "Load areas from a CSV with the columns division,district,thana,area. Safe to run again."

    def add_arguments(self, parser):
        parser.add_argument("csv_file")

    @transaction.atomic
    def handle(self, *args, **options):
        before = Area.objects.count()
        try:
            with open(options["csv_file"], newline="", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                if not {"division", "district", "thana", "area"} <= set(reader.fieldnames or []):
                    raise CommandError("The first line must have the columns division,district,thana,area.")
                for row in reader:
                    self.load_row(row, reader.line_num)
        except OSError as error:
            raise CommandError(f"Cannot read the file: {error}")
        self.stdout.write(f"Added {Area.objects.count() - before} areas.")

    def load_row(self, row, line):
        names = [(row[key] or "").strip() for key in ("division", "district", "thana", "area")]
        division, district, thana, area = names
        if not division or not district or (area and not thana):
            raise CommandError(
                f"Line {line}: division and district are required, and an area needs a thana. Nothing was loaded."
            )
        parent = None
        levels = [Area.Level.DIVISION, Area.Level.DISTRICT, Area.Level.THANA, Area.Level.AREA]
        for name, level in zip(names, levels):
            if not name:  # an empty column ends the row
                return
            parent, _ = Area.objects.get_or_create(parent=parent, name_en=name, defaults={"level": level})
