from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from wardrobe.models import Item

FILE_FIELDS = ("image", "cutout")


@receiver(post_delete, sender=Item)
def delete_item_files(sender, instance, **kwargs):
    """Delete the files of an item after it has been deleted."""
    for field in FILE_FIELDS:
        file = getattr(instance, field)
        delete_file_on_commit(file.storage, file.name)


@receiver(pre_save, sender=Item)
def prepare_item_files(sender, instance, update_fields=None, **kwargs):
    """Remember the old files, and reset the results if the image is new."""
    instance._old_files = {}
    old_item = Item.objects.filter(pk=instance.pk).first()
    if old_item is None:
        return

    # With update_fields, only look at the files that are really being saved
    saved = [f for f in FILE_FIELDS if update_fields is None or f in update_fields]
    instance._old_files = {field: getattr(old_item, field).name for field in saved}

    if "image" in saved and old_item.image.name != instance.image.name:
        instance.status = Item.Status.PENDING
        instance.cutout = ""
        instance.embedding = None
        instance.show_original = False  # That choice was about the old photo


@receiver(post_save, sender=Item)
def delete_replaced_files(sender, instance, **kwargs):
    """Delete the old files that have been replaced."""
    for field, old_name in instance._old_files.items():
        file = getattr(instance, field)
        if old_name != file.name:
            delete_file_on_commit(file.storage, old_name)


def delete_file_on_commit(storage, name):
    """Delete the file only once the databese transaction has been successfully committed."""
    if name:
        transaction.on_commit(lambda: storage.delete(name))
