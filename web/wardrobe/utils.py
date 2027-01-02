# Helper functions for the wardrobe app
import unicodedata
import uuid


# Function to generate the upload path, with random name.jpg
def get_item_image_upload_path(instance, filename):
    """Generate a unique file path for the uploaded item image."""
    return f"item_images/{instance.owner_id}/{uuid.uuid4().hex}.jpg"


def normalize_text(text):
    """Remove accents and capital letters, so "pantalon" finds "Pantalón"."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def matches_search(search, *texts):
    """Check that every word of the search is in the texts.

    This is done in Python because SQLite does not ignore accents.
    """
    content = normalize_text(" ".join(texts))
    return all(word in content for word in normalize_text(search).split())
