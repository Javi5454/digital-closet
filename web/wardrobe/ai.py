from functools import cache

from PIL import Image
from rembg import new_session, remove


@cache
def get_session():
    """Get a cached rembg session."""
    return new_session("u2net")


def remove_background(photo):
    """Return the garment on a white background."""
    rgba = remove(photo, session=get_session())
    result = Image.new("RGB", rgba.size, "white")
    result.paste(rgba, mask=rgba.getchannel("A"))
    return result
