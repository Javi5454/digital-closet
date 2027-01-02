from io import BytesIO

from django import forms
from django.core.files.base import ContentFile
from django.utils.translation import gettext_lazy as _
from PIL import Image, ImageOps

from wardrobe.models import Item, Occasion, Outfit

MAX_IMAGE_SIZE = (1536, 1536)  # Maximum width and height for uploaded images


class ItemForm(forms.ModelForm):
    class Meta:
        model = Item
        fields = [
            "name",
            "category",
            "occasions",
            "spring",
            "summer",
            "autumn",
            "winter",
            "image",
            "show_original",
        ]
        widgets = {"image": forms.FileInput, "occasions": forms.CheckboxSelectMultiple}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].choices = [("", _("Detect automatically")), *Item.Category.choices]
        self.fields["occasions"].queryset = Occasion.objects.visible_to(user)
        if not self.instance.cutout:
            del self.fields["show_original"]  # There is nothing to choose yet

    def clean_image(self):
        if "image" not in self.changed_data:
            return self.cleaned_data["image"]
        uploaded_image = self.cleaned_data["image"]
        try:
            # Open the image and convert it to RGB
            with Image.open(uploaded_image) as original:
                image = ImageOps.exif_transpose(original).convert(
                    "RGB"
                )  # Correct orientation based on EXIF data

        except (OSError, ValueError) as e:
            raise forms.ValidationError(_("Invalid image file.")) from e

        image.thumbnail(MAX_IMAGE_SIZE)
        buffer = BytesIO()
        image.save(buffer, format="JPEG", quality=85)
        return ContentFile(buffer.getvalue(), name=uploaded_image.name)


class OccasionForm(forms.ModelForm):
    class Meta:
        model = Occasion
        fields = ["name"]

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_name(self):
        name = self.cleaned_data["name"]

        for occassion in Occasion.objects.visible_to(self.user):
            if name.casefold() in (occassion.name.casefold(), str(occassion).casefold()):
                raise forms.ValidationError(_("You already have this occasion."))

        return name


class OutfitForm(forms.ModelForm):
    class Meta:
        model = Outfit
        fields = ["name", "items"]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": _("Optional")}),
            "items": forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["items"].queryset = Item.objects.in_closet_of(user).order_by("-updated_at")
        if self.instance.pk and self.instance.wears.exists():
            del self.fields["items"]  # Other items would change what was worn in the past

    def clean_items(self):
        items = self.cleaned_data["items"]
        others = Outfit.objects.filter(owner=self.user).exclude(pk=self.instance.pk)

        # Repeated outfits would split their history
        if any(
            set(outfit.items.all()) == set(items) for outfit in others.prefetch_related("items")
        ):
            raise forms.ValidationError(_("You already have an outfit with these clothes."))

        return items
