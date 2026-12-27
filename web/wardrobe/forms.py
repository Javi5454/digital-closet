from io import BytesIO

from django import forms
from django.core.files.base import ContentFile
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from PIL import Image, ImageOps

from wardrobe.models import Item, Occasion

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
        ]
        widgets = {"image": forms.FileInput, "occasions": forms.CheckboxSelectMultiple}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["occasions"].queryset = Occasion.objects.filter(
            Q(owner__isnull=True) | Q(owner=user)
        )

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
