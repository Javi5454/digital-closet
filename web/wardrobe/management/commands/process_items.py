import logging
import time
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from PIL import Image

from wardrobe import ai, tagging
from wardrobe.models import SEASONS, Item, Occasion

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
        start = time.monotonic()
        logger.info("Loading the models...")
        tagging.get_clip()
        ai.get_session()  # Initialize the session
        logger.info("Worker ready in %.1f s", time.monotonic() - start)
        while True:
            item = Item.objects.filter(status=Item.Status.PENDING).order_by("updated_at").first()

            if item:
                self.process_item(item)
            elif once:
                return
            else:
                time.sleep(WAIT_SECONDS)

    def process_item(self, item):
        start = time.monotonic()
        logger.info("Processing item %s...", item.pk)
        # Only matches while the item exists and still has the photo we are processing
        same_photo = Item.objects.filter(pk=item.pk, image=item.image.name)

        try:
            with item.image.open("rb") as file, Image.open(file) as photo:
                cutout = ai.remove_background(photo.convert("RGB"))
                buffer = BytesIO()
                cutout.save(buffer, format="JPEG", quality=90)
                embedding = tagging.embed_image(cutout)
                category = tagging.guess_category(embedding)

                fresh_item = same_photo.first()
                if fresh_item is None:
                    logger.info("Item %s was deleted or has a new photo: result ignored", item.pk)
                    return

                fields = ["cutout", "status", "updated_at", "embedding"]
                fresh_item.embedding = embedding

                # Only fill what is empty: a person's choice always wins
                if not fresh_item.category:
                    fresh_item.category = category
                    fields.append("category")

                if not any(getattr(fresh_item, season) for season in SEASONS):
                    for season in tagging.guess_season(fresh_item.category, embedding):
                        setattr(fresh_item, season, True)
                        fields.append(season)

                if not fresh_item.occasions.exists():
                    name = tagging.guess_occasion(embedding)
                    fresh_item.occasions.add(*Occasion.objects.filter(owner=None, name=name))

                fresh_item.cutout = ContentFile(buffer.getvalue(), name="cutout.jpg")
                fresh_item.status = Item.Status.READY
                fresh_item.save(update_fields=fields)
                seconds = time.monotonic() - start
                logger.info("Item %s ready in %.1f s: %s", item.pk, seconds, fresh_item.category)
        except Exception:
            logger.exception("Failed to process item %s", item.pk)
            same_photo.update(status=Item.Status.FAILED)
