import tempfile

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase
from django.urls import reverse

from wardrobe.models import Item

IMAGE_CONTENT = b"fake image content"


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
