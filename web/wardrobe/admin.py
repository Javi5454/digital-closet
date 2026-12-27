from django.contrib import admin

from wardrobe.models import Item, Occasion


# Register your models here.
@admin.register(Occasion)
class OccasionAdmin(admin.ModelAdmin):
    list_display = ("name", "owner")
    search_fields = ("name", "owner__username")


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "owner", "created_at", "updated_at")
    search_fields = ("name", "owner__username")
    list_filter = ("category", "spring", "summer", "autumn", "winter")
