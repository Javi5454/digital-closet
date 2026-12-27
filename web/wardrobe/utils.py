# Helper functions for the wardrobe app
import uuid


# Function to generate the upload path, with random name.jpg
def get_item_image_upload_path(instance, filename):
    """Generate a unique file path for the uploaded item image."""
    return f"item_images/{instance.owner_id}/{uuid.uuid4().hex}.jpg"
