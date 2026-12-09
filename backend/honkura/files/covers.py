"""Save cover images as reasonably sized JPEG files."""

import io
from pathlib import Path

from PIL import Image, ImageOps

MAX_SIZE = (800, 1200)
Image.MAX_IMAGE_PIXELS = 200_000_000  # refuse absurd images instead of using all memory


def save_cover(data: bytes, target: Path) -> bool:
    """Write a JPEG cover to target. Returns False if the image can't be read."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail(MAX_SIZE)
            if img.mode not in ("RGB", "L"):
                background = Image.new("RGB", img.size, "white")
                rgba = img.convert("RGBA")
                background.paste(rgba, mask=rgba.split()[-1])
                img = background
            tmp = target.with_name(target.name + ".part")
            img.save(tmp, "JPEG", quality=85, optimize=True)
            tmp.replace(target)
            return True
    except (OSError, ValueError, Image.DecompressionBombError):
        return False
