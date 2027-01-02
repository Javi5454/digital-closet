import json
import logging
import tempfile
from datetime import UTC, date, datetime, timedelta
from http.client import IncompleteRead
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

import torch
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.templatetags.static import static
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from wardrobe import ai, tagging
from wardrobe.forms import ItemForm, OutfitForm
from wardrobe.models import DEFAULT_OCCASIONS, SEASONS, Item, Occasion, Outfit, Wear
from wardrobe.weather import get_weather

IMAGE_CONTENT = b"fake image content"
CUTOUT_CONTENT = b"fake cutout content"


class ItemPrivacyTests(TestCase):
    def setUp(self):
        # Save uploads in a temporary folder, never in the real media folder
        media_root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(self.settings(MEDIA_ROOT=media_root))

        users = get_user_model().objects
        self.owner = users.create_user("owner")
        self.other_user = users.create_user("other")
        self.item = Item.objects.create(
            name="Blue shirt",
            owner=self.owner,
            image=ContentFile(IMAGE_CONTENT, name="photo.jpg"),
        )
        self.image_url = reverse("wardrobe:image", args=[self.item.pk])
        self.edit_url = reverse("wardrobe:edit", args=[self.item.pk])
        self.delete_url = reverse("wardrobe:delete", args=[self.item.pk])

    def test_owner_gets_image(self):
        self.client.force_login(self.owner)
        response = self.client.get(self.image_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.getvalue(), IMAGE_CONTENT)

    def test_other_user_cannot_get_image(self):
        self.client.force_login(self.other_user)
        response = self.client.get(self.image_url)
        self.assertEqual(response.status_code, 404)

    def test_visitor_is_redirected_to_login(self):
        response = self.client.get(self.image_url)
        self.assertRedirects(response, f"{reverse('login')}?next={self.image_url}")

    def test_other_user_cannot_edit_item(self):
        self.client.force_login(self.other_user)
        response = self.client.post(self.edit_url, {"name": "Stolen", "category": "TOP"})
        self.assertEqual(response.status_code, 404)
        self.item.refresh_from_db()
        self.assertEqual(self.item.name, "Blue shirt")

    def test_other_user_cannot_delete_item(self):
        self.client.force_login(self.other_user)
        response = self.client.post(self.delete_url)
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Item.objects.filter(pk=self.item.pk).exists())


class ItemImageCleanupTests(TestCase):
    # TestCase never commits, so captureOnCommitCallbacks runs the on_commit functions

    def setUp(self):
        # Save uploads in a temporary folder, never in the real media folder
        media_root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(self.settings(MEDIA_ROOT=media_root))
        self.owner = get_user_model().objects.create_user("owner")
        self.item = Item.objects.create(
            name="Blue shirt",
            owner=self.owner,
            image=ContentFile(IMAGE_CONTENT, name="photo.jpg"),
        )
        self.storage = self.item.image.storage
        self.old_name = self.item.image.name

    def test_deleting_item_deletes_image(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.item.delete()
        self.assertFalse(self.storage.exists(self.old_name))

    def test_deleting_user_deletes_images(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.owner.delete()
        self.assertFalse(self.storage.exists(self.old_name))

    def test_replacing_image_deletes_old_one(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.item.image = ContentFile(b"new image", name="new.jpg")
            self.item.save()
        self.assertFalse(self.storage.exists(self.old_name))
        self.assertTrue(self.storage.exists(self.item.image.name))

    def test_editing_name_keeps_image(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.item.name = "Red shirt"
            self.item.save()
        self.assertTrue(self.storage.exists(self.old_name))


class ItemCutoutTests(TestCase):
    def setUp(self):
        # Save uploads in a temporary folder, never in the real media folder
        media_root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(self.settings(MEDIA_ROOT=media_root))
        self.owner = get_user_model().objects.create_user("owner")
        # An item that the worker has already processed
        self.item = Item.objects.create(
            name="Blue shirt",
            owner=self.owner,
            image=ContentFile(IMAGE_CONTENT, name="photo.jpg"),
            cutout=ContentFile(CUTOUT_CONTENT, name="cutout.jpg"),
            embedding=[0.1, 0.2],
            status=Item.Status.READY,
        )
        self.storage = self.item.cutout.storage
        self.cutout_name = self.item.cutout.name

    def test_deleting_item_deletes_cutout(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.item.delete()
        self.assertFalse(self.storage.exists(self.cutout_name))

    def test_replacing_image_resets_results(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.item.image = ContentFile(b"new image", name="new.jpg")
            self.item.save()
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, Item.Status.PENDING)
        self.assertFalse(self.item.cutout)
        self.assertIsNone(self.item.embedding)
        self.assertFalse(self.storage.exists(self.cutout_name))

    def test_editing_name_keeps_results(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.item.name = "Red shirt"
            self.item.save()
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, Item.Status.READY)
        self.assertEqual(self.item.cutout.name, self.cutout_name)
        self.assertEqual(self.item.embedding, [0.1, 0.2])
        self.assertTrue(self.storage.exists(self.cutout_name))

    def test_replacing_cutout_deletes_old_one(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.item.cutout = ContentFile(b"new cutout", name="new.jpg")
            self.item.save(update_fields=["cutout"])
        self.assertFalse(self.storage.exists(self.cutout_name))
        self.assertTrue(self.storage.exists(self.item.cutout.name))
        self.assertTrue(self.storage.exists(self.item.image.name))

    def test_view_serves_cutout(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("wardrobe:image", args=[self.item.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.getvalue(), CUTOUT_CONTENT)

    def get_image(self, **params):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("wardrobe:image", args=[self.item.pk]), params)
        return response.getvalue()

    def save_form(self, **data):
        self.client.force_login(self.owner)
        url = reverse("wardrobe:edit", args=[self.item.pk])
        response = self.client.post(url, {"name": "Blue shirt", **data})
        self.assertRedirects(response, reverse("wardrobe:list"))
        self.item.refresh_from_db()

    def test_user_can_show_the_original_and_go_back(self):
        self.save_form(show_original="on")
        self.assertTrue(self.item.show_original)
        self.assertEqual(self.get_image(), IMAGE_CONTENT)
        # The cutout is kept, so the user can change their mind
        self.assertTrue(self.storage.exists(self.cutout_name))
        self.save_form()
        self.assertEqual(self.get_image(), CUTOUT_CONTENT)

    def test_each_version_can_be_previewed(self):
        self.assertEqual(self.get_image(version="original"), IMAGE_CONTENT)
        self.item.show_original = True
        self.item.save()
        self.assertEqual(self.get_image(version="cutout"), CUTOUT_CONTENT)

    def test_new_photo_shows_its_cutout_again(self):
        self.item.show_original = True
        self.item.save()
        self.save_form(show_original="on", image=make_photo())
        self.assertFalse(self.item.show_original)

    def test_choice_is_only_offered_with_a_cutout(self):
        self.assertIn("show_original", ItemForm(instance=self.item, user=self.owner).fields)
        self.assertNotIn("show_original", ItemForm(user=self.owner).fields)

    def test_worker_with_old_data_keeps_new_image(self):
        # The worker loads the item, and then the user replaces the photo
        worker_item = Item.objects.get(pk=self.item.pk)
        self.item.image = ContentFile(b"new image", name="new.jpg")
        self.item.save()
        with self.captureOnCommitCallbacks(execute=True):
            worker_item.status = Item.Status.READY
            worker_item.save(update_fields=["status"])
        self.item.refresh_from_db()
        self.assertTrue(self.storage.exists(self.item.image.name))


def make_photo(color="red"):
    """Return a small but real JPEG, because the worker opens it with PIL."""
    buffer = BytesIO()
    Image.new("RGB", (20, 20), color).save(buffer, format="JPEG")
    return ContentFile(buffer.getvalue(), name="photo.jpg")


class ProcessItemsTests(TestCase):
    def setUp(self):
        # Save uploads in a temporary folder, never in the real media folder
        media_root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(self.settings(MEDIA_ROOT=media_root))
        # Never load the real models: they are slow and need a download
        self.enterContext(patch("wardrobe.ai.get_session"))
        self.remove_background = self.enterContext(patch("wardrobe.ai.remove_background"))
        self.remove_background.side_effect = lambda photo: photo.copy()
        self.enterContext(patch("wardrobe.tagging.get_clip"))
        self.embed_image = self.enterContext(patch("wardrobe.tagging.embed_image"))
        self.embed_image.return_value = [0.6, 0.8]
        guess_category = self.enterContext(patch("wardrobe.tagging.guess_category"))
        guess_category.return_value = "SHOES"
        guess_season = self.enterContext(patch("wardrobe.tagging.guess_season"))
        guess_season.return_value = ("autumn", "winter")
        guess_occasion = self.enterContext(patch("wardrobe.tagging.guess_occasion"))
        guess_occasion.return_value = "work"

        owner = get_user_model().objects.create_user("owner")
        self.work = Occasion.objects.create(name="work")
        self.first = Item.objects.create(name="Shirt", owner=owner, image=make_photo())
        self.second = Item.objects.create(name="Dress", owner=owner, image=make_photo())

    def replace_first_photo(self):
        """Do what the user does when they edit the item while the worker is busy."""
        item = Item.objects.get(pk=self.first.pk)
        item.name = "New shirt"
        item.image = make_photo("blue")
        item.save()

    def test_pending_items_become_ready(self):
        call_command("process_items", once=True)
        for item in (self.first, self.second):
            item.refresh_from_db()
            self.assertEqual(item.status, Item.Status.READY)
            self.assertTrue(item.cutout.storage.exists(item.cutout.name))

    def test_empty_category_is_detected(self):
        call_command("process_items", once=True)
        self.first.refresh_from_db()
        self.assertEqual(self.first.category, Item.Category.SHOES)
        self.assertEqual(self.first.embedding, [0.6, 0.8])

    def test_chosen_category_is_kept(self):
        self.first.category = Item.Category.DRESS
        self.first.save()
        call_command("process_items", once=True)
        self.first.refresh_from_db()
        self.assertEqual(self.first.category, Item.Category.DRESS)
        self.assertEqual(self.first.embedding, [0.6, 0.8])

    def test_category_chosen_while_processing_is_kept(self):
        self.second.delete()

        def embed_image(photo):
            Item.objects.filter(pk=self.first.pk).update(category=Item.Category.DRESS)
            return [0.6, 0.8]

        self.embed_image.side_effect = embed_image
        call_command("process_items", once=True)
        self.first.refresh_from_db()
        self.assertEqual(self.first.category, Item.Category.DRESS)

    def test_empty_seasons_are_detected(self):
        call_command("process_items", once=True)
        self.first.refresh_from_db()
        seasons = [season for season in SEASONS if getattr(self.first, season)]
        self.assertEqual(seasons, ["autumn", "winter"])

    def test_chosen_seasons_are_kept(self):
        self.first.summer = True
        self.first.save()
        call_command("process_items", once=True)
        self.first.refresh_from_db()
        seasons = [season for season in SEASONS if getattr(self.first, season)]
        self.assertEqual(seasons, ["summer"])

    def test_empty_occasion_is_detected(self):
        # Another user's occasion with the same name must never be used
        other_user = get_user_model().objects.create_user("other")
        Occasion.objects.create(name="work", owner=other_user)
        call_command("process_items", once=True)
        self.assertEqual(list(self.first.occasions.all()), [self.work])

    def test_chosen_occasion_is_kept(self):
        gym = Occasion.objects.create(name="gym", owner=self.first.owner)
        self.first.occasions.add(gym)
        call_command("process_items", once=True)
        self.assertEqual(list(self.first.occasions.all()), [gym])

    def test_missing_occasion_does_not_fail(self):
        self.work.delete()
        call_command("process_items", once=True)
        self.first.refresh_from_db()
        self.assertEqual(self.first.status, Item.Status.READY)
        self.assertFalse(self.first.occasions.exists())

    def test_failure_does_not_stop_the_next_item(self):
        self.remove_background.side_effect = [ValueError("bad photo"), Image.new("RGB", (20, 20))]
        with self.assertLogs("wardrobe.management", level="ERROR"):
            call_command("process_items", once=True)
        self.first.refresh_from_db()
        self.second.refresh_from_db()
        self.assertEqual(self.first.status, Item.Status.FAILED)
        self.assertFalse(self.first.cutout)
        self.assertEqual(self.second.status, Item.Status.READY)

    def test_photo_replaced_while_processing(self):
        def remove_background(photo):
            if self.remove_background.call_count == 1:
                self.replace_first_photo()
            return photo.copy()

        self.remove_background.side_effect = remove_background
        call_command("process_items", once=True)

        self.first.refresh_from_db()
        self.assertEqual(self.first.name, "New shirt")
        self.assertEqual(self.first.status, Item.Status.READY)
        # The old photo, the second item and the new photo
        self.assertEqual(self.remove_background.call_count, 3)
        # The cutout comes from the new photo, which is blue
        with self.first.cutout.open("rb") as file, Image.open(file) as cutout:
            red, _, blue = cutout.getpixel((10, 10))
        self.assertGreater(blue, red)

    def get_logs(self):
        with self.assertLogs("wardrobe.management", "INFO") as logs:
            call_command("process_items", once=True)
        return "\n".join(logs.output)

    def test_result_of_each_item_is_logged(self):
        self.remove_background.side_effect = [ValueError("bad photo"), Image.new("RGB", (20, 20))]
        logs = self.get_logs()
        self.assertIn(f"Failed to process item {self.first.pk}", logs)
        self.assertNotIn(f"Item {self.first.pk} ready", logs)
        self.assertRegex(logs, rf"Item {self.second.pk} ready in \d+\.\d s: SHOES")
        self.assertNotIn("Dress", logs)

    def test_ignored_result_is_logged(self):
        self.second.delete()

        def remove_background(photo):
            Item.objects.filter(pk=self.first.pk).delete()
            return photo.copy()

        self.remove_background.side_effect = remove_background
        self.assertIn(f"Item {self.first.pk} was deleted or has a new photo", self.get_logs())

    def test_old_photo_failure_does_not_mark_new_photo(self):
        def remove_background(photo):
            if self.remove_background.call_count == 1:
                self.replace_first_photo()
                raise ValueError("bad photo")
            return photo.copy()

        self.remove_background.side_effect = remove_background
        with self.assertLogs("wardrobe.management", level="ERROR"):
            call_command("process_items", once=True)
        self.first.refresh_from_db()
        self.assertEqual(self.first.status, Item.Status.READY)


class RemoveBackgroundTests(TestCase):
    @patch("wardrobe.ai.get_session")
    @patch("wardrobe.ai.remove")
    def test_transparent_background_becomes_white(self, remove, get_session):
        remove.return_value = Image.new("RGBA", (4, 4), (255, 0, 0, 0))
        result = ai.remove_background(Image.new("RGB", (4, 4)))
        self.assertEqual(result.mode, "RGB")
        self.assertEqual(result.getpixel((0, 0)), (255, 255, 255))


class TaggingTests(TestCase):
    def test_every_label_has_prompts(self):
        self.assertEqual(set(tagging.CATEGORY_PROMPTS), set(Item.Category.values))
        self.assertEqual(set(tagging.OCCASION_PROMPTS), set(DEFAULT_OCCASIONS))

    @patch("wardrobe.tagging.score")
    def test_guess_season_returns_season_names(self, score):
        # Returning one text would make the worker read it letter by letter
        score.side_effect = lambda embedding, prompts: dict.fromkeys(prompts, 0.2)
        for category in Item.Category.values:
            seasons = tagging.guess_season(category, [0.6, 0.8])
            self.assertIsInstance(seasons, tuple)
            self.assertLessEqual(set(seasons), set(SEASONS))

    @patch("wardrobe.tagging.embed_texts")
    def test_best_prompt_of_each_category_counts(self, embed_texts):
        vectors = {"shirt": [1.0, 0.0], "sweater": [0.0, 1.0], "boots": [0.8, 0.6]}
        embed_texts.side_effect = lambda texts: torch.tensor([vectors[text] for text in texts])
        scores = tagging.score([0.0, 1.0], {"TOP": ["shirt", "sweater"], "SHOES": ["boots"]})
        self.assertAlmostEqual(scores["TOP"], 1.0, places=5)
        self.assertAlmostEqual(scores["SHOES"], 0.6, places=5)
        self.assertEqual(tagging.best(scores), "TOP")


class ItemFormTests(TestCase):
    def test_empty_choice_means_detect(self):
        form = ItemForm(user=get_user_model().objects.create_user("owner"))
        field = form.fields["category"]
        empty_labels = [str(label) for value, label in field.choices if not value]
        self.assertEqual(empty_labels, ["Detect automatically"])
        self.assertFalse(field.required)


class ImportLabelsTests(TestCase):
    HEADER = "photo,username,category,seasons,occasions"

    def setUp(self):
        # Save uploads in a temporary folder, never in the real media folder
        media_root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(self.settings(MEDIA_ROOT=media_root))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("one.jpg", "two.jpg"):
            (self.folder / name).write_bytes(make_photo().read())
        self.user = get_user_model().objects.create_user("tuning")
        Occasion.objects.create(name="work")
        Occasion.objects.create(name="dinner")

    def run_import(self, *rows, header=HEADER):
        csv_file = self.folder / "labels.csv"
        csv_file.write_text("\n".join([header, *rows]), encoding="utf-8-sig")
        output = StringIO()
        call_command("import_labels", str(csv_file), "tuning", stdout=output)
        return output.getvalue()

    def test_labels_are_saved(self):
        self.run_import("one.jpg,tuning,top,spring summer,work dinner")
        item = self.user.items.get()
        self.assertEqual((item.name, item.category), ("one", "TOP"))
        self.assertEqual([s for s in SEASONS if getattr(item, s)], ["spring", "summer"])
        self.assertEqual({o.name for o in item.occasions.all()}, {"work", "dinner"})
        self.assertEqual(item.status, Item.Status.PENDING)
        self.assertTrue(item.image.storage.exists(item.image.name))

    def test_semicolons_are_accepted(self):
        self.run_import("one.jpg;tuning;TOP;winter;work", header=self.HEADER.replace(",", ";"))
        self.assertEqual(self.user.items.count(), 1)

    def test_empty_rows_and_other_users_are_skipped(self):
        output = self.run_import("one.jpg,tuning,,,", "two.jpg,final,TOP,winter,work")
        self.assertIn("Without labels: 1", output)
        self.assertFalse(Item.objects.exists())

    def test_running_twice_does_not_repeat_items(self):
        row = "one.jpg,tuning,TOP,winter,work"
        self.run_import(row)
        self.assertIn("Already uploaded: 1", self.run_import(row))
        self.assertEqual(self.user.items.count(), 1)

    def test_one_mistake_uploads_nothing(self):
        good = "one.jpg,tuning,TOP,winter,work"
        mistakes = {
            "two.jpg,tuning,,winter,work": "category is empty",
            "two.jpg,tuning,HAT,winter,work": "category: ",
            "two.jpg,tuning,TOP,monsoon,work": "unknown season monsoon",
            "two.jpg,tuning,TOP,winter,party": "unknown occasion party",
            "missing.jpg,tuning,TOP,winter,work": "the photo cannot be read",
        }
        for bad, message in mistakes.items():
            with self.subTest(message), self.assertRaisesMessage(CommandError, message):
                self.run_import(good, bad)
            self.assertFalse(Item.objects.exists())


class EvaluateTaggerTests(TestCase):
    def setUp(self):
        # Never load the real model: each test decides what it "guesses"
        self.guess_category = self.enterContext(patch("wardrobe.tagging.guess_category"))
        self.guess_category.return_value = "TOP"
        self.guess_season = self.enterContext(patch("wardrobe.tagging.guess_season"))
        self.guess_season.return_value = ("autumn", "winter")
        self.guess_occasion = self.enterContext(patch("wardrobe.tagging.guess_occasion"))
        self.guess_occasion.return_value = "work"

        self.user = get_user_model().objects.create_user("tuning")
        self.work = Occasion.objects.create(name="work")
        self.daily = Occasion.objects.create(name="daily")

    def add_item(self, name, category="TOP", occasion=None, **values):
        values = {"owner": self.user, "status": Item.Status.READY, "winter": True, **values}
        item = Item.objects.create(
            name=name, category=category, image="photo.jpg", embedding=[0.6, 0.8], **values
        )
        item.occasions.add(occasion or self.work)
        return item

    def evaluate(self):
        output = StringIO()
        call_command("evaluate_tagger", "tuning", stdout=output)
        return output.getvalue()

    def test_mistakes_are_counted_and_listed(self):
        self.add_item("shirt")
        self.add_item("boots", category="SHOES", occasion=self.daily, winter=False, summer=True)
        output = self.evaluate()
        self.assertIn("Category: 1/2 (50%)", output)
        self.assertIn("  boots: SHOES -> TOP", output)
        self.assertIn("Seasons: 1/2 (50%)", output)
        self.assertIn("  boots: summer -> autumn, winter", output)
        self.assertIn("Occasion: 1/2 (50%)", output)
        self.assertIn("  boots: daily -> work", output)
        self.assertNotIn("  shirt:", output)

    def test_one_shared_label_is_enough(self):
        self.add_item("shirt", spring=True).occasions.add(self.daily)
        output = self.evaluate()
        self.assertIn("Seasons: 1/1", output)
        self.assertIn("Occasion: 1/1", output)

    def test_baseline_is_the_best_constant_answer(self):
        # The model is always wrong, but answering SHOES would be right 3 times out of 4
        for name in ("one", "two", "three"):
            self.add_item(name, category="SHOES")
        self.add_item("four", category="DRESS")
        self.assertIn("Category: 0/4 (0%), always the same answer: 75%", self.evaluate())

    def test_fixed_season_rule_is_not_measured(self):
        for category in tagging.ALL_SEASON_CATEGORIES:
            self.add_item(category, category=category)
        self.assertNotIn("Seasons", self.evaluate())
        self.guess_season.assert_not_called()

    def test_other_users_and_unprocessed_items_are_ignored(self):
        self.add_item("shirt")
        self.add_item("pending", status=Item.Status.PENDING)
        self.add_item("other", owner=get_user_model().objects.create_user("final"))
        self.assertIn("Category: 1/1", self.evaluate())

    def test_user_without_items_is_an_error(self):
        with self.assertRaisesMessage(CommandError, "tuning has no processed items"):
            self.evaluate()


class ItemFilterTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user("owner")
        self.other_user = users.create_user("other")
        self.work = Occasion.objects.create(name="work")
        self.private = Occasion.objects.create(name="secret plan", owner=self.other_user)
        self.add_item("shirt", self.owner, category="TOP", summer=True).occasions.add(self.work)
        self.add_item("boots", self.owner, category="SHOES", winter=True)
        # Matches every filter, but belongs to another user
        other_item = self.add_item("hidden", self.other_user, category="TOP", summer=True)
        other_item.occasions.add(self.work, self.private)
        self.client.force_login(self.owner)

    def add_item(self, name, owner, **values):
        values = {"status": Item.Status.READY, **values}
        return Item.objects.create(name=name, owner=owner, image="photo.jpg", **values)

    def get_list(self, **filters):
        response = self.client.get(reverse("wardrobe:list"), filters)
        self.assertEqual(response.status_code, 200)
        return response

    def get_names(self, **filters):
        return {item.name for item in self.get_list(**filters).context["items"]}

    def test_each_filter(self):
        self.assertEqual(self.get_names(), {"shirt", "boots"})
        self.assertEqual(self.get_names(category="TOP"), {"shirt"})
        self.assertEqual(self.get_names(season="winter"), {"boots"})
        self.assertEqual(self.get_names(occasion=self.work.pk), {"shirt"})

    def test_filters_are_combined(self):
        self.assertEqual(self.get_names(category="TOP", season="summer"), {"shirt"})
        self.assertEqual(self.get_names(category="TOP", season="winter"), set())

    def test_search_ignores_accents_capitals_and_word_order(self):
        self.add_item("Pantalón Azul", self.owner, category="BOTTOM")
        for search in ("pantalon", "AZUL pantalón", " azul "):
            with self.subTest(search):
                self.assertEqual(self.get_names(q=search), {"Pantalón Azul"})
        self.assertEqual(self.get_names(q="pantalon rojo"), set())
        self.assertEqual(self.get_names(q=" "), {"shirt", "boots", "Pantalón Azul"})

    def test_search_is_combined_with_filters_and_private(self):
        self.assertEqual(self.get_names(q="shirt", category="TOP"), {"shirt"})
        self.assertEqual(self.get_names(q="shirt", category="SHOES"), set())
        self.assertEqual(self.get_names(q="hidden"), set())

    def test_search_without_results_keeps_the_text(self):
        response = self.get_list(q="<hat>")
        self.assertContains(response, "Nothing matches these filters")
        self.assertContains(response, 'value="&lt;hat&gt;"')

    def test_invalid_values_are_ignored(self):
        for filters in ({"category": "HAT"}, {"season": "owner"}, {"occasion": "work"}):
            with self.subTest(filters):
                self.assertEqual(self.get_names(**filters), {"shirt", "boots"})

    def test_occasions_of_other_users_are_hidden(self):
        self.assertEqual(self.get_names(occasion=self.private.pk), set())
        self.assertNotContains(self.get_list(), "secret plan")

    def test_chosen_filters_stay_selected(self):
        response = self.get_list(category="TOP", occasion=self.work.pk)
        self.assertContains(response, '<option value="TOP" selected>Top</option>', html=True)
        option = f'<option value="{self.work.pk}" selected>Work</option>'
        self.assertContains(response, option, html=True)

    def test_empty_result_is_not_an_empty_closet(self):
        response = self.get_list(category="BAG")
        self.assertContains(response, "Nothing matches these filters")
        self.assertNotContains(response, "Your closet is empty")

    def test_only_pending_items_are_marked(self):
        self.assertNotContains(self.get_list(), "Processing…")
        self.add_item("new", self.owner, status=Item.Status.PENDING)
        self.assertContains(self.get_list(), "Processing…", count=1)


class AddOccasionTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user("owner")
        self.other_user = users.create_user("other")
        Occasion.objects.create(name="work")
        Occasion.objects.create(name="wedding", owner=self.other_user)
        self.url = reverse("wardrobe:occasion_add")
        self.client.force_login(self.owner)

    def add(self, name, language="en", **data):
        headers = {"accept-language": language}
        return self.client.post(self.url, {"name": name, **data}, headers=headers)

    def test_occasion_belongs_to_the_user(self):
        self.assertEqual(self.client.get(self.url).status_code, 200)
        response = self.add("Gym", owner=self.other_user.pk)
        self.assertRedirects(response, reverse("wardrobe:list"))
        self.assertEqual(Occasion.objects.get(name="Gym").owner, self.owner)

    def test_visible_names_are_rejected(self):
        self.add("Gym")
        # "Trabajo" is how the default occasion "work" looks in Spanish
        for name, language in (("gym", "en"), ("WORK", "en"), ("Trabajo", "es"), (" ", "en")):
            with self.subTest(name):
                response = self.add(name, language)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
        self.assertEqual(self.owner.occasions.count(), 1)

    def test_name_used_by_another_user_is_allowed(self):
        self.add("wedding")
        self.assertTrue(self.owner.occasions.filter(name="wedding").exists())

    def test_visitor_is_redirected_to_login(self):
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), f"{reverse('login')}?next={self.url}")


class OutfitTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user("owner")
        self.other_user = users.create_user("other")
        self.shirt = Item.objects.create(name="Shirt", owner=self.owner)
        self.skirt = Item.objects.create(name="Skirt", owner=self.owner)
        self.other_item = Item.objects.create(name="Coat", owner=self.other_user)
        self.list_url = reverse("wardrobe:outfit_list")
        self.add_url = reverse("wardrobe:outfit_add")
        self.client.force_login(self.owner)

    def add(self, *items, name=""):
        data = {"name": name, "items": [item.pk for item in items]}
        return self.client.post(self.add_url, data)

    def create(self, *items, owner=None, name=""):
        outfit = Outfit.objects.create(owner=owner or self.owner, name=name)
        outfit.items.set(items)
        return outfit

    def edit_url(self, outfit):
        return reverse("wardrobe:outfit_edit", args=[outfit.pk])

    def delete_url(self, outfit):
        return reverse("wardrobe:outfit_delete", args=[outfit.pk])

    def search(self, text):
        return self.client.get(self.list_url, {"q": text})

    def test_name_is_optional(self):
        self.add(self.shirt)
        self.add(self.skirt, name="Office")
        self.assertEqual({outfit.name for outfit in Outfit.objects.all()}, {"", "Office"})

    def test_edit_name_and_items(self):
        outfit = self.create(self.shirt)
        data = {"name": "Office", "items": [self.shirt.pk, self.skirt.pk]}
        self.assertRedirects(self.client.post(self.edit_url(outfit), data), self.list_url)
        outfit.refresh_from_db()
        self.assertEqual(outfit.name, "Office")
        self.assertCountEqual(outfit.items.all(), [self.shirt, self.skirt])

    def test_edit_only_the_name(self):
        outfit = self.create(self.shirt)
        self.client.post(self.edit_url(outfit), {"name": "Office", "items": [self.shirt.pk]})
        outfit.refresh_from_db()
        self.assertEqual(outfit.name, "Office")

    def test_edit_cannot_repeat_another_outfit(self):
        self.create(self.shirt)
        outfit = self.create(self.skirt)
        self.client.post(self.edit_url(outfit), {"items": [self.shirt.pk]})
        self.assertEqual(outfit.items.get(), self.skirt)

    def test_items_of_a_worn_outfit_cannot_change(self):
        outfit = self.create(self.shirt)
        Wear.objects.create(outfit=outfit)
        response = self.client.get(self.edit_url(outfit))
        self.assertContains(response, "You already wore this outfit")
        self.client.post(self.edit_url(outfit), {"name": "Office", "items": [self.skirt.pk]})
        outfit.refresh_from_db()
        self.assertEqual(outfit.name, "Office")
        self.assertEqual(outfit.items.get(), self.shirt)

    def test_delete_outfit_keeps_its_items(self):
        outfit = self.create(self.shirt)
        Wear.objects.create(outfit=outfit)
        response = self.client.get(self.delete_url(outfit))
        self.assertContains(response, "You wore it 1 time")
        self.assertTrue(Outfit.objects.exists())
        self.assertRedirects(self.client.post(self.delete_url(outfit)), self.list_url)
        self.assertFalse(Outfit.objects.exists())
        self.assertFalse(Wear.objects.exists())
        self.assertTrue(Item.objects.filter(pk=self.shirt.pk).exists())

    def test_other_user_cannot_edit_or_delete_outfit(self):
        outfit = self.create(self.other_item, owner=self.other_user, name="Private")
        for url in (self.edit_url(outfit), self.delete_url(outfit)):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)
                response = self.client.post(url, {"name": "Stolen", "items": [self.shirt.pk]})
                self.assertEqual(response.status_code, 404)
        outfit.refresh_from_db()
        self.assertEqual(outfit.name, "Private")

    def wear_url(self, outfit):
        return reverse("wardrobe:outfit_wear", args=[outfit.pk])

    def rate_url(self, outfit):
        return reverse("wardrobe:outfit_rate", args=[outfit.pk])

    def test_wearing_twice_on_one_day_saves_one_wear(self):
        outfit = self.create(self.shirt)
        self.assertContains(self.client.get(self.list_url), "I wore this today")
        for _ in range(2):
            response = self.client.post(self.wear_url(outfit))
            self.assertRedirects(response, f"{self.list_url}#outfit-{outfit.pk}")
        self.assertEqual(outfit.wears.get().date, timezone.localdate())
        self.assertContains(self.client.get(self.list_url), "Worn today")

    def test_wearing_on_another_day_saves_another_wear(self):
        outfit = self.create(self.shirt)
        Wear.objects.create(outfit=outfit, date=timezone.localdate() - timedelta(days=1))
        self.assertContains(self.client.get(self.list_url), "I wore this today")
        self.client.post(self.wear_url(outfit))
        self.assertEqual(outfit.wears.count(), 2)

    def test_wear_after_midnight_in_spain_uses_the_new_day(self):
        outfit = self.create(self.shirt)
        # 00:30 in Madrid is still the day before in UTC
        now = datetime(2027, 1, 1, 23, 30, tzinfo=UTC)
        with patch("django.utils.timezone.now", return_value=now):
            self.client.post(self.wear_url(outfit))
        self.assertEqual(outfit.wears.get().date, date(2027, 1, 2))

    def test_rate_outfit_and_remove_the_rating(self):
        outfit = self.create(self.shirt)
        for rating in (1, -1, 0):
            with self.subTest(rating=rating):
                response = self.client.post(self.rate_url(outfit), {"rating": rating})
                self.assertRedirects(response, f"{self.list_url}#outfit-{outfit.pk}")
                outfit.refresh_from_db()
                self.assertEqual(outfit.rating, rating)

    def test_wrong_rating_is_refused(self):
        outfit = self.create(self.shirt)
        Outfit.objects.update(rating=Outfit.Rating.LIKE)
        for data in ({"rating": "5"}, {"rating": "hello"}, {"rating": ""}, {}):
            with self.subTest(data):
                self.assertEqual(self.client.post(self.rate_url(outfit), data).status_code, 400)
                outfit.refresh_from_db()
                self.assertEqual(outfit.rating, Outfit.Rating.LIKE)

    def test_other_user_cannot_wear_or_rate_outfit(self):
        outfit = self.create(self.other_item, owner=self.other_user)
        for url in (self.wear_url(outfit), self.rate_url(outfit)):
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url, {"rating": 1}).status_code, 404)
        outfit.refresh_from_db()
        self.assertEqual(outfit.rating, Outfit.Rating.NONE)
        self.assertFalse(outfit.wears.exists())

    def test_wear_and_rate_only_accept_post(self):
        outfit = self.create(self.shirt)
        for url in (self.wear_url(outfit), self.rate_url(outfit)):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 405)
        self.assertFalse(outfit.wears.exists())

    def test_wear_and_rate_keep_the_search(self):
        outfit = self.create(self.shirt, name="Día & noche")
        query = "?q=D%C3%ADa%20%26%20noche"
        self.assertContains(self.search("Día & noche"), f"{self.wear_url(outfit)}{query}")
        response = self.client.post(f"{self.wear_url(outfit)}{query}")
        self.assertEqual(self.client.get(response.url).context["search"], "Día & noche")

    def test_search_by_outfit_or_item_name(self):
        office = self.create(self.shirt, name="Reunión")
        party = self.create(self.skirt)
        self.create(self.other_item, owner=self.other_user, name="Reunión")
        self.assertEqual(self.search("reunion").context["outfits"], [office])
        self.assertEqual(self.search("SKIRT").context["outfits"], [party])
        self.assertContains(self.search("hat"), "No outfit matches your search")

    def test_outfit_is_saved_with_its_owner_and_items(self):
        self.assertRedirects(self.add(self.shirt, self.skirt), self.list_url)
        outfit = Outfit.objects.get()
        self.assertEqual(outfit.owner, self.owner)
        self.assertCountEqual(outfit.items.all(), [self.shirt, self.skirt])

    def test_outfit_cannot_include_item_of_another_user(self):
        form = OutfitForm({"items": [self.shirt.pk, self.other_item.pk]}, user=self.owner)
        self.assertFalse(form.is_valid())
        self.assertIn("items", form.errors)

        self.assertEqual(self.add(self.shirt, self.other_item).status_code, 200)
        self.assertFalse(Outfit.objects.exists())

    def test_outfit_needs_items(self):
        response = self.add()
        self.assertEqual(response.status_code, 200)
        self.assertIn("items", response.context["form"].errors)
        self.assertFalse(Outfit.objects.exists())

    def test_same_items_do_not_create_second_outfit(self):
        self.add(self.shirt, self.skirt)
        response = self.add(self.skirt, self.shirt)
        self.assertContains(response, "You already have an outfit with these clothes.")
        self.assertEqual(Outfit.objects.count(), 1)

    def test_some_of_the_same_items_create_another_outfit(self):
        self.add(self.shirt, self.skirt)
        self.add(self.shirt)
        self.assertEqual(Outfit.objects.count(), 2)

    def test_same_items_of_another_user_do_not_block_an_outfit(self):
        Outfit.objects.create(owner=self.other_user).items.set([self.shirt])
        self.add(self.shirt)
        self.assertEqual(Outfit.objects.filter(owner=self.owner).count(), 1)

    def test_form_only_shows_own_items(self):
        response = self.client.get(self.add_url)
        self.assertContains(response, "Shirt")
        self.assertNotContains(response, "Coat")

    def test_list_only_shows_own_outfits_newest_first(self):
        self.add(self.shirt)
        self.add(self.skirt)
        Outfit.objects.create(owner=self.other_user).items.set([self.other_item])
        response = self.client.get(self.list_url)
        names = [outfit.items.get().name for outfit in response.context["outfits"]]
        self.assertEqual(names, ["Skirt", "Shirt"])
        self.assertNotContains(response, "Coat")

    def test_list_shows_how_often_an_outfit_was_worn(self):
        self.add(self.shirt)
        self.assertContains(self.client.get(self.list_url), "Not worn yet")
        Wear.objects.create(outfit=Outfit.objects.get())
        self.assertContains(self.client.get(self.list_url), "Worn 1 time")

    def test_list_makes_the_same_queries_with_more_outfits(self):
        self.add(self.shirt)
        # Session, user, outfits, items and wears
        with self.assertNumQueries(5):
            self.client.get(self.list_url)
        self.add(self.skirt)
        with self.assertNumQueries(5):
            self.client.get(self.list_url)

    def test_visitor_is_redirected_to_login(self):
        self.client.logout()
        outfit = Outfit.objects.create(owner=self.owner)
        for url in (self.list_url, self.add_url, self.edit_url(outfit), self.delete_url(outfit)):
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")


class ArchiveItemTests(TestCase):
    def setUp(self):
        self.enterContext(
            self.settings(MEDIA_ROOT=self.enterContext(tempfile.TemporaryDirectory()))
        )
        self.owner = get_user_model().objects.create_user("owner")
        self.client.force_login(self.owner)
        self.shirt = self.add_item("Shirt")
        self.skirt = self.add_item("Skirt")
        self.worn = self.add_outfit(self.shirt, self.skirt)
        Wear.objects.create(outfit=self.worn, date=date(2027, 1, 1))
        self.list_url = reverse("wardrobe:outfit_list")

    def add_item(self, name):
        image = ContentFile(IMAGE_CONTENT, name="photo.jpg")
        return Item.objects.create(name=name, owner=self.owner, image=image)

    def add_outfit(self, *items):
        outfit = Outfit.objects.create(owner=self.owner)
        outfit.items.set(items)
        return outfit

    def delete_item(self, item):
        url = reverse("wardrobe:delete", args=[item.pk])
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(url), reverse("wardrobe:list"))

    def delete_outfit(self, outfit):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("wardrobe:outfit_delete", args=[outfit.pk]))

    def test_worn_item_is_archived_and_stays_in_the_history(self):
        self.delete_item(self.shirt)
        self.shirt.refresh_from_db()
        self.assertTrue(self.shirt.archived)
        self.assertCountEqual(self.worn.items.all(), [self.shirt, self.skirt])
        response = self.client.get(reverse("wardrobe:image", args=[self.shirt.pk]))
        self.assertEqual(response.getvalue(), IMAGE_CONTENT)

    def test_item_that_was_never_worn_is_deleted(self):
        coat = self.add_item("Coat")
        self.add_outfit(coat, self.shirt)
        self.delete_item(coat)
        self.assertFalse(Item.objects.filter(pk=coat.pk).exists())
        self.assertFalse(coat.image.storage.exists(coat.image.name))

    def test_archived_item_leaves_the_closet(self):
        self.delete_item(self.shirt)
        response = self.client.get(reverse("wardrobe:list"))
        self.assertEqual(list(response.context["items"]), [self.skirt])
        self.assertNotIn(self.shirt, OutfitForm(user=self.owner).fields["items"].queryset)
        for name in ("edit", "delete"):
            with self.subTest(name):
                url = reverse(f"wardrobe:{name}", args=[self.shirt.pk])
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_archived_item_leaves_only_the_outfits_never_worn(self):
        planned = self.add_outfit(self.shirt, self.add_item("Coat"))
        self.delete_item(self.shirt)
        self.assertEqual(planned.items.get().name, "Coat")
        self.assertIn(self.shirt, self.worn.items.all())

    def test_outfit_with_archived_items_cannot_be_worn_again(self):
        self.delete_item(self.shirt)
        response = self.client.get(self.list_url)
        self.assertContains(response, "You no longer have all these clothes.")
        response = self.client.post(reverse("wardrobe:outfit_wear", args=[self.worn.pk]))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.worn.wears.count(), 1)

    def test_delete_page_explains_what_will_happen(self):
        page = self.client.get(reverse("wardrobe:delete", args=[self.shirt.pk]))
        self.assertContains(page, "it will still appear in the outfits of your history")
        page = self.client.get(reverse("wardrobe:delete", args=[self.add_item("Coat").pk]))
        self.assertContains(page, "its photo will be deleted")

    def test_archived_item_is_deleted_with_its_last_outfit(self):
        other = self.add_outfit(self.shirt)
        Wear.objects.create(outfit=other)
        self.delete_item(self.shirt)
        self.delete_outfit(self.worn)
        self.assertTrue(Item.objects.filter(pk=self.shirt.pk).exists())
        self.delete_outfit(other)
        self.assertFalse(Item.objects.filter(pk=self.shirt.pk).exists())
        self.assertFalse(self.shirt.image.storage.exists(self.shirt.image.name))
        self.assertTrue(Item.objects.filter(pk=self.skirt.pk).exists())


class WeatherTests(TestCase):
    """The real service is never called: urlopen is always replaced."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.urlopen = self.enterContext(patch("wardrobe.weather.urlopen"))

    def answer(self, data):
        self.urlopen.side_effect = lambda *args, **kwargs: BytesIO(json.dumps(data).encode())

    def answer_forecast(self):
        self.answer(
            {
                "daily": {
                    "temperature_2m_max": [12.3],
                    "temperature_2m_min": [6.4],
                    "precipitation_probability_max": [70],
                }
            }
        )

    def test_forecast_is_returned(self):
        self.answer_forecast()
        expected = {"temp_max": 12.3, "temp_min": 6.4, "rain_chance": 70}
        self.assertEqual(get_weather(40.4168, -3.7038), expected)

    def test_only_a_rounded_location_is_sent(self):
        self.answer_forecast()
        get_weather(40.4168, -3.7038)
        query = parse_qs(urlsplit(self.urlopen.call_args.args[0]).query)
        self.assertEqual((query["latitude"], query["longitude"]), (["40.4"], ["-3.7"]))

    def test_same_area_is_asked_only_once(self):
        self.answer_forecast()
        self.assertEqual(get_weather(40.4168, -3.7038), get_weather(40.42, -3.69))
        self.assertEqual(self.urlopen.call_count, 1)
        get_weather(41.4, 2.2)
        self.assertEqual(self.urlopen.call_count, 2)

    def test_failures_return_none_without_logging_the_location(self):
        address = "https://example.com/?latitude=40.4"
        for error in (URLError(address), TimeoutError(address), IncompleteRead(b"40.4")):
            with self.subTest(type(error).__name__):
                self.urlopen.side_effect = error
                with self.assertLogs("wardrobe.weather", "WARNING") as logs:
                    self.assertIsNone(get_weather(40.4, -3.7))
                self.assertIn(type(error).__name__, logs.output[0])
                self.assertNotIn("40.4", logs.output[0])

    def test_unexpected_answers_return_none(self):
        for data in ({}, {"daily": {}}, {"daily": {"temperature_2m_max": []}}):
            with self.subTest(data), self.assertLogs("wardrobe.weather", "WARNING"):
                self.answer(data)
                self.assertIsNone(get_weather(40.4, -3.7))

    def test_failures_are_not_cached(self):
        self.urlopen.side_effect = TimeoutError
        with self.assertLogs("wardrobe.weather", "WARNING"):
            self.assertIsNone(get_weather(40.4, -3.7))
        self.answer_forecast()
        self.assertIsNotNone(get_weather(40.4, -3.7))


class LocationTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner")
        self.client.force_login(self.owner)
        self.url = reverse("wardrobe:set_location")
        self.outfit = Outfit.objects.create(owner=self.owner)
        self.wear_url = reverse("wardrobe:outfit_wear", args=[self.outfit.pk])
        self.get_weather = self.enterContext(patch("wardrobe.views.get_weather"))

    def send(self, latitude, longitude):
        return self.client.post(self.url, {"latitude": latitude, "longitude": longitude})

    def test_location_is_stored_rounded(self):
        self.assertEqual(self.send("40.4168", "-3.7038").status_code, 204)
        self.assertEqual(self.client.session["location"], [40.4, -3.7])

    def test_limits_are_valid(self):
        for location in (("90", "180"), ("-90", "-180"), ("0", "0")):
            with self.subTest(location):
                self.assertEqual(self.send(*location).status_code, 204)

    def test_wrong_location_is_refused(self):
        wrong = [("hello", "0"), ("", "0"), ("nan", "0"), ("0", "nan"), ("inf", "0")]
        wrong += [("90.1", "0"), ("-90.1", "0"), ("0", "180.1"), ("0", "-180.1")]
        for location in wrong:
            with self.subTest(location):
                self.assertEqual(self.send(*location).status_code, 400)
        self.assertEqual(self.client.post(self.url, {"latitude": "40"}).status_code, 400)
        self.assertNotIn("location", self.client.session)

    def test_only_logged_in_users_can_post(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.client.logout()
        self.assertRedirects(self.send("40", "-3"), f"{reverse('login')}?next={self.url}")

    def test_location_is_forgotten_after_logging_out(self):
        self.send("40.4", "-3.7")
        self.client.post(reverse("logout"))
        self.client.force_login(self.owner)
        self.assertNotIn("location", self.client.session)

    def test_wear_stores_the_weather(self):
        self.get_weather.return_value = {"temp_max": 12.3, "temp_min": 6.4, "rain_chance": 70}
        self.send("40.4168", "-3.7038")
        self.client.post(self.wear_url)
        self.get_weather.assert_called_once_with(40.4, -3.7)
        wear = self.outfit.wears.get()
        self.assertEqual((wear.temp_max, wear.temp_min, wear.rain_chance), (12.3, 6.4, 70))

    def test_wear_is_saved_without_location(self):
        self.client.post(self.wear_url)
        self.get_weather.assert_not_called()
        self.assertIsNone(self.outfit.wears.get().temp_max)

    def test_wear_is_saved_if_the_weather_fails(self):
        self.get_weather.return_value = None
        self.send("40.4", "-3.7")
        response = self.client.post(self.wear_url)
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(self.outfit.wears.get().temp_max)


class EventLogTests(TestCase):
    def setUp(self):
        self.enterContext(
            self.settings(MEDIA_ROOT=self.enterContext(tempfile.TemporaryDirectory()))
        )
        self.owner = get_user_model().objects.create_user("owner")
        self.client.force_login(self.owner)
        self.outfit = Outfit.objects.create(owner=self.owner, name="Private name")

    def post(self, name, data=None, pk=None):
        """Post to a page, and return what it logged."""
        with self.assertLogs("wardrobe.views", "INFO") as logs:
            self.client.post(reverse(f"wardrobe:{name}", args=[pk] if pk else []), data)
        return [record.getMessage() for record in logs.records]

    def test_upload_and_edit_are_logged(self):
        photo = make_photo()
        messages = self.post("add", {"name": "Private shirt", "image": photo})
        item = Item.objects.get()
        self.assertEqual(messages, [f"User {self.owner.pk} uploaded item {item.pk}"])
        messages = self.post("edit", {"name": "New"}, pk=item.pk)
        self.assertEqual(messages, [f"User {self.owner.pk} edited item {item.pk}"])

    def test_refused_photo_is_logged_without_its_name(self):
        photo = SimpleUploadedFile("private.heic", b"not a photo", content_type="image/heic")
        messages = self.post("add", {"name": "Private shirt", "image": photo})
        expected = (
            f"User {self.owner.pk} sent a photo that was refused: type 'image/heic', 11 bytes"
        )
        self.assertEqual(messages, [expected])

    def test_form_without_photo_is_not_a_refused_photo(self):
        with self.assertNoLogs("wardrobe.views", "INFO"):
            self.client.post(reverse("wardrobe:add"), {"name": "Private shirt"})

    def test_deleted_and_archived_items_are_told_apart(self):
        for worn, action in ((False, "deleted"), (True, "archived")):
            with self.subTest(action):
                item = Item.objects.create(name="Private", owner=self.owner, image=make_photo())
                if worn:
                    self.outfit.items.add(item)
                    Wear.objects.create(outfit=self.outfit)
                messages = self.post("delete", pk=item.pk)
                self.assertEqual(messages, [f"User {self.owner.pk} {action} item {item.pk}"])

    def test_new_occasion_is_logged(self):
        messages = self.post("occasion_add", {"name": "Private plan"})
        occasion = Occasion.objects.get(owner=self.owner)
        self.assertEqual(messages, [f"User {self.owner.pk} created occasion {occasion.pk}"])

    def test_outfit_changes_are_logged(self):
        item = Item.objects.create(name="Private", owner=self.owner, image=make_photo())
        user = f"User {self.owner.pk}"
        messages = self.post("outfit_add", {"name": "Secret", "items": [item.pk]})
        pk = Outfit.objects.get(name="Secret").pk
        self.assertEqual(messages, [f"{user} created outfit {pk}"])
        messages = self.post("outfit_edit", {"name": "Hidden", "items": [item.pk]}, pk=pk)
        self.assertEqual(messages, [f"{user} edited outfit {pk}"])
        Wear.objects.create(outfit_id=pk)
        messages = self.post("outfit_delete", pk=pk)
        self.assertEqual(messages, [f"{user} deleted outfit {pk}, worn 1 times"])

    def test_wear_is_logged_once_a_day(self):
        messages = self.post("outfit_wear", pk=self.outfit.pk)
        expected = f"User {self.owner.pk} wore outfit {self.outfit.pk}, without weather"
        self.assertEqual(messages, [expected])
        with self.assertNoLogs("wardrobe.views", "INFO"):
            self.client.post(reverse("wardrobe:outfit_wear", args=[self.outfit.pk]))

    def test_rating_is_logged(self):
        messages = self.post("outfit_rate", {"rating": "-1"}, pk=self.outfit.pk)
        expected = f"User {self.owner.pk} rated outfit {self.outfit.pk} with -1"
        self.assertEqual(messages, [expected])

    def test_page_errors_keep_their_traceback(self):
        self.client.raise_request_exception = False
        with patch("wardrobe.views.render", side_effect=ValueError("Test of a broken page")):
            response = self.client.get(reverse("wardrobe:list"))
        self.assertEqual(response.status_code, 500)
        log = (settings.LOG_DIR / "web.log").read_text(encoding="utf-8")
        self.assertIn("Traceback", log)
        self.assertIn("ValueError: Test of a broken page", log)

    def test_location_is_never_logged(self):
        with self.assertNoLogs(level="INFO"):
            data = {"latitude": "40.4168", "longitude": "-3.7038"}
            self.client.post(reverse("wardrobe:set_location"), data)


class LogFileTests(SimpleTestCase):
    def read(self, name):
        path = settings.LOG_DIR / name
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def test_tests_do_not_write_to_the_real_logs(self):
        self.assertFalse(settings.LOG_DIR.is_relative_to(settings.BASE_DIR))

    def test_web_and_worker_use_different_files(self):
        for name in ("wardrobe.views", "wardrobe.weather", "accounts.signals"):
            logging.getLogger(name).info("Web test of %s", name)
            self.assertIn(f"Web test of {name}", self.read("web.log"))
        logging.getLogger("wardrobe.management.commands.process_items").info("Worker test")
        self.assertIn("Worker test", self.read("worker.log"))
        self.assertNotIn("Worker test", self.read("web.log"))
        self.assertNotIn("Web test", self.read("worker.log"))

    def test_files_rotate(self):
        for name in ("web_file", "worker_file"):
            with self.subTest(name):
                handler = settings.LOGGING["handlers"][name]
                self.assertGreater(handler["maxBytes"], 0)
                self.assertGreater(handler["backupCount"], 0)


class StaticFilesTests(TestCase):
    def test_address_changes_with_the_file(self):
        # Without a version, browsers may keep using an old script or stylesheet
        self.assertRegex(static("wardrobe/app.css"), r"/static/wardrobe/app\.css\?v=\d+$")
        self.assertEqual(static("wardrobe/missing.css"), "/static/wardrobe/missing.css")
