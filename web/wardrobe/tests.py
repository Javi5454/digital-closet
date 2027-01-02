import tempfile
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch

import torch
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management import CommandError, call_command
from django.templatetags.static import static
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from wardrobe import ai, tagging
from wardrobe.forms import ItemForm
from wardrobe.models import DEFAULT_OCCASIONS, SEASONS, Item, Occasion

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
        with self.assertLogs("wardrobe", level="ERROR"):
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

    def test_old_photo_failure_does_not_mark_new_photo(self):
        def remove_background(photo):
            if self.remove_background.call_count == 1:
                self.replace_first_photo()
                raise ValueError("bad photo")
            return photo.copy()

        self.remove_background.side_effect = remove_background
        with self.assertLogs("wardrobe", level="ERROR"):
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


class StaticFilesTests(TestCase):
    def test_address_changes_with_the_file(self):
        # Without a version, browsers may keep using an old script or stylesheet
        self.assertRegex(static("wardrobe/app.css"), r"/static/wardrobe/app\.css\?v=\d+$")
        self.assertEqual(static("wardrobe/missing.css"), "/static/wardrobe/missing.css")
