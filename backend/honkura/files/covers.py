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


def pdf_cover(path: Path) -> bytes | None:
    """Draw the first page of a PDF as a JPEG, for use as its cover. None if that fails."""
    try:
        import pypdfium2 as pdfium
    except ImportError:  # pragma: no cover
        return None
    try:
        pdf = pdfium.PdfDocument(str(path))
        try:
            if len(pdf) == 0:
                return None
            page = pdf[0]
            width, height = page.get_size()
            if width <= 0 or height <= 0:
                return None
            # Big enough for MAX_SIZE, but never a huge bitmap for odd page sizes.
            scale = min(MAX_SIZE[0] / width, MAX_SIZE[1] / height, 4.0)
            img = page.render(scale=max(scale, 0.1)).to_pil()
            buf = io.BytesIO()
            img.convert("RGB").save(buf, "JPEG", quality=90)
            return buf.getvalue()
        finally:
            pdf.close()
    except Exception:  # a broken PDF should not stop the upload
        return None
