from django.contrib import admin

from wardrobe.models import Item, Occasion, Outfit, Wear


# Register your models here.
@admin.register(Occasion)
class OccasionAdmin(admin.ModelAdmin):
    list_display = ("name", "owner")
    search_fields = ("name", "owner__username")


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "owner", "archived", "created_at", "updated_at")
    search_fields = ("name", "owner__username")
    list_filter = ("archived", "category", "spring", "summer", "autumn", "winter")


@admin.register(Outfit)
class OutfitAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "owner", "rating", "created_at")
    search_fields = ("name", "owner__username", "items__name")
    list_filter = ("rating",)


@admin.register(Wear)
class WearAdmin(admin.ModelAdmin):
    list_display = ("outfit", "date", "temp_max", "temp_min", "rain_chance")
    search_fields = ("outfit__owner__username", "outfit__items__name")
    list_filter = ("date",)
