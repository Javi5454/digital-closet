import csv
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from wardrobe.forms import ItemForm
from wardrobe.models import SEASONS, Item, Occasion

LABELS = ("category", "seasons", "occasions")


class Command(BaseCommand):
    help = "Upload the photos of a CSV file with the labels written by a person"

    def add_arguments(self, parser):
        parser.add_argument("csv_file", type=Path)
        parser.add_argument("username", help="Only upload the rows of this user")

    def handle(self, *args, csv_file, username, **options):
        user = get_user_model().objects.filter(username=username).first()
        if user is None:
            raise CommandError(f"The user {username} does not exist")

        uploaded = set(user.items.values_list("name", flat=True))
        forms, errors, empty, repeated = [], [], 0, 0
        for row in self.read_rows(csv_file):
            if row["username"] != username:
                continue
            name = Path(row["photo"]).stem
            if name in uploaded:
                repeated += 1
            elif not any(row[label] for label in LABELS):
                empty += 1
            else:
                form, row_errors = self.make_form(row, name, csv_file.parent, user)
                forms.append(form)
                errors += [f"{row['photo']}: {error}" for error in row_errors]

        # Upload everything or nothing, so a mistake never leaves the work half done
        if errors:
            raise CommandError("Nothing was uploaded:\n" + "\n".join(errors))
        with transaction.atomic():
            for form in forms:
                form.instance.owner = user
                form.save()
        self.stdout.write(
            f"Uploaded: {len(forms)}. Without labels: {empty}. Already uploaded: {repeated}."
        )

    def read_rows(self, csv_file):
        try:
            text = csv_file.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as e:
            raise CommandError(f"Cannot read {csv_file}: {e}") from e
        lines = text.splitlines()
        # Spanish spreadsheets separate the columns with semicolons
        delimiter = ";" if lines and ";" in lines[0] else ","
        reader = csv.DictReader(lines, delimiter=delimiter)
        missing = {"photo", "username", *LABELS} - set(reader.fieldnames or [])
        if missing:
            raise CommandError(f"Missing columns: {', '.join(sorted(missing))}")
        for row in reader:
            yield {key: (value or "").strip() for key, value in row.items() if key}

    def make_form(self, row, name, folder, user):
        """Check a row with the form of the website, so the photo gets the same treatment."""
        # The worker fills what is empty, and then it would be compared with itself
        errors = [f"{label} is empty" for label in LABELS if not row[label]]

        seasons = row["seasons"].lower().split()
        errors += [f"unknown season {season}" for season in seasons if season not in SEASONS]
        occasions = []
        for occasion_name in row["occasions"].lower().split():
            occasion = Occasion.objects.filter(owner=None, name=occasion_name).first()
            if occasion is None:
                errors.append(f"unknown occasion {occasion_name}")
            else:
                occasions.append(occasion.pk)

        files = {}
        try:
            content = (folder / row["photo"]).read_bytes()
            files["image"] = SimpleUploadedFile(row["photo"], content)
        except OSError:
            errors.append("the photo cannot be read")

        data = {
            "name": name,
            "category": row["category"].upper(),
            "occasions": occasions,
            **{season: True for season in seasons},
        }
        form = ItemForm(data, files, user=user, instance=Item(owner=user))
        for field, messages in form.errors.items():
            if field != "image" or files:
                errors += [f"{field}: {message}" for message in messages]
        return form, errors
