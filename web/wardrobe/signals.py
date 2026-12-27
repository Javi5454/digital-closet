from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from wardrobe.models import Item


def delete_file_on_commit(storage, name):
    """Delete the file only once the databese transaction has been successfully committed."""
    if name:
        transaction.on_commit(lambda: storage.delete(name))


@receiver(post_delete, sender=Item)
def delete_item_image(sender, instance, **kwargs):
    """Delete the image file associated with the Item instance after it has been deleted."""
    delete_file_on_commit(instance.image.storage, instance.image.name)


@receiver(pre_save, sender=Item)
def remember_old_image(sender, instance, **kwargs):
    """Store the old image name before saving the Item instance."""
    old_item = Item.objects.filter(pk=instance.pk).first()
    instance._old_image_name = old_item.image.name if old_item else None


@receiver(post_save, sender=Item)
def delete_replaced_image(sender, instance, **kwargs):
    """Delete the old image file if it has been replaced."""
    if instance._old_image_name and instance._old_image_name != instance.image.name:
        delete_file_on_commit(instance.image.storage, instance._old_image_name)
