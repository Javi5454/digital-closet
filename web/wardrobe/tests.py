import tempfile
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from wardrobe import ai
from wardrobe.models import Item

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
        # Never load the real model: it is slow and needs a download
        self.enterContext(patch("wardrobe.ai.get_session"))
        self.remove_background = self.enterContext(patch("wardrobe.ai.remove_background"))
        self.remove_background.side_effect = lambda photo: photo.copy()

        owner = get_user_model().objects.create_user("owner")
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
