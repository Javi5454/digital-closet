from django.conf import settings
from django.db import models, transaction
from django.utils import timezone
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


class ItemQuerySet(models.QuerySet):
    def in_closet_of(self, user):
        return self.filter(owner=user, archived=False)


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

    archived = models.BooleanField(
        _("archived"),
        default=False,
        help_text=_("Deleted by its owner, but kept because it is part of the history"),
    )

    objects = ItemQuerySet.as_manager()

    def __str__(self):
        return self.name

    @property
    def was_worn(self):
        return Wear.objects.filter(outfit__items=self).exists()

    @transaction.atomic
    def remove_from_closet(self):
        """Delete the item, or archive it if it was worn, to keep the history true."""
        if not self.was_worn:
            self.delete()
            return
        self.archived = True
        self.save(update_fields=["archived"])
        # Outfits that were never worn have no history, so they just lose the item
        self.outfits.remove(*self.outfits.filter(wears=None))

    @property
    def photo(self):
        """Return the file to show: the cutout, unless it is missing or not wanted."""
        return self.cutout if self.cutout and not self.show_original else self.image


class Outfit(models.Model):
    class Rating(models.IntegerChoices):
        DISLIKE = -1, _("Dislike")
        NONE = 0, _("No rating")
        LIKE = 1, _("Like")

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="outfits"
    )
    name = models.CharField(_("name"), max_length=100, blank=True)
    items = models.ManyToManyField(Item, related_name="outfits")
    rating = models.SmallIntegerField(choices=Rating.choices, default=Rating.NONE)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name or f"{self.owner} - {timezone.localtime(self.created_at):%Y-%m-%d %H:%M}"

    @property
    def worn_today(self):
        # Look in all() and not with a filter, to use the wears that the list already loaded
        today = timezone.localdate()
        return any(wear.date == today for wear in self.wears.all())

    @property
    def has_archived_items(self):
        return any(item.archived for item in self.items.all())

    @transaction.atomic
    def delete_with_archived_items(self):
        """Delete the outfit, and the archived items that no other outfit needs."""
        archived = list(self.items.filter(archived=True))
        result = self.delete()
        for item in archived:
            if not item.outfits.exists():
                item.delete()
        return result


class Wear(models.Model):
    outfit = models.ForeignKey(Outfit, on_delete=models.CASCADE, related_name="wears")
    date = models.DateField(default=timezone.localdate)
    temp_max = models.FloatField(null=True, blank=True)
    temp_min = models.FloatField(null=True, blank=True)
    rain_chance = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["outfit", "date"], name="one_wear_per_day")]

    def __str__(self):
        return f"{self.outfit} - {self.date:%Y-%m-%d}"
