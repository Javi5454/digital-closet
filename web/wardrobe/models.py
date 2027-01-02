from django.conf import settings
from django.db import models
from django.utils.translation import gettext, gettext_noop
from django.utils.translation import gettext_lazy as _

from wardrobe.utils import get_item_image_upload_path

# Default occasions live in the database. This marks their names for makemessages
DEFAULT_OCCASIONS = [
    gettext_noop("daily"),
    gettext_noop("work"),
    gettext_noop("dinner"),
    gettext_noop("sports"),
]
SEASONS = ("spring", "summer", "autumn", "winter")


# Create your models here.


# The occassions that can be seen by just one user
class OccasionQuerySet(models.QuerySet):
    def visible_to(self, user):
        return self.filter(models.Q(owner=None) | (models.Q(owner=user)))


class Occasion(models.Model):
    name = models.CharField(_("name"), max_length=100)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="occasions",
        default=None,
        null=True,
        blank=True,
    )

    objects = OccasionQuerySet.as_manager()

    def __str__(self):
        # Translate the default occasions, but never the ones written by a user
        return gettext(self.name) if self.owner_id is None else self.name


class Item(models.Model):
    class Category(models.TextChoices):
        TOP = "TOP", _("Top")
        BOTTOM = "BOTTOM", _("Bottom")
        DRESS = "DRESS", _("Dress")
        OUTERWEAR = "OUTERWEAR", _("Outerwear")
        SHOES = "SHOES", _("Shoes")
        BAG = "BAG", _("Bag")
        JEWELRY = "JEWELRY", _("Jewelry")
        ACCESSORY = "ACCESSORY", _("Accessory")

    name = models.CharField(_("name"), max_length=100)
    category = models.CharField(
        _("category"), max_length=20, choices=Category.choices, default="", blank=True
    )
    occasions = models.ManyToManyField(
        Occasion, verbose_name=_("occasions"), related_name="items", blank=True
    )

    spring = models.BooleanField(_("spring"), default=False)
    summer = models.BooleanField(_("summer"), default=False)
    autumn = models.BooleanField(_("autumn"), default=False)
    winter = models.BooleanField(_("winter"), default=False)

    image = models.ImageField(_("image"), upload_to=get_item_image_upload_path)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="items"
    )

    class Status(models.TextChoices):
        PENDING = "PENDING", _("Pending")
        READY = "READY", _("Ready")
        FAILED = "FAILED", _("Failed")

    status = models.CharField(
        _("status"), max_length=10, choices=Status.choices, default=Status.PENDING
    )

    cutout = models.ImageField(_("cutout"), upload_to=get_item_image_upload_path, blank=True)

    show_original = models.BooleanField(
        _("show the original photo"),
        default=False,
        help_text=_("Show the uploaded photo instead of the cutout"),
    )

    embedding = models.JSONField(
        _("embedding"), null=True, blank=True, help_text=_("Embedding vector for the item")
    )

    def __str__(self):
        return self.name

    @property
    def photo(self):
        """Return the file to show: the cutout, unless it is missing or not wanted."""
        return self.cutout if self.cutout and not self.show_original else self.image
