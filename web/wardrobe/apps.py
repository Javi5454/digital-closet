from django.apps import AppConfig


class WardrobeConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "wardrobe"

    # Register HEIF for iphone HEIC images
    def ready(self):
        from pillow_heif import register_heif_opener

        import wardrobe.signals  # noqa: F401

        register_heif_opener()
