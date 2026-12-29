import logging
import time
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from PIL import Image

from wardrobe import ai
from wardrobe.models import Item

logger = logging.getLogger(__name__)
WAIT_SECONDS = 2


class Command(BaseCommand):
    help = "Remove the background of pending items"

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process what is pending and exit",
        )

    def handle(self, *args, once, **options):
        ai.get_session()  # Initialize the session
        while True:
            item = Item.objects.filter(status=Item.Status.PENDING).order_by("updated_at").first()

            if item:
                logger.info(f"Processing item {item.pk}...")
                self.process_item(item)
                logger.info(f"Finished processing item {item.pk}.")
            elif once:
                return
            else:
                time.sleep(WAIT_SECONDS)

    def process_item(self, item):
        # Only matches while the item exists and still has the photo we are processing
        same_photo = Item.objects.filter(pk=item.pk, image=item.image.name)

        try:
            with item.image.open("rb") as file, Image.open(file) as photo:
                cutout = ai.remove_background(photo.convert("RGB"))
                buffer = BytesIO()
                cutout.save(buffer, format="JPEG", quality=90)

                fresh_item = same_photo.first()
                if fresh_item is None:
                    return

                fresh_item.cutout = ContentFile(buffer.getvalue(), name="cutout.jpg")
                fresh_item.status = Item.Status.READY
                fresh_item.save(update_fields=["cutout", "status", "updated_at"])
        except Exception:
            logger.exception("Failed to process item %s", item.pk)
            same_photo.update(status=Item.Status.FAILED)
