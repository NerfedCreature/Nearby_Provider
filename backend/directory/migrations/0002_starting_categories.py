from django.db import migrations

NAMES = ["Plumber", "Electrician", "Gas cylinder", "AC & fridge", "Water filter", "Cleaner"]


def add_categories(apps, schema_editor):
    Category = apps.get_model("directory", "Category")
    for name in NAMES:
        Category.objects.get_or_create(name_en=name)


class Migration(migrations.Migration):
    dependencies = [("directory", "0001_initial")]
    operations = [migrations.RunPython(add_categories, migrations.RunPython.noop)]
