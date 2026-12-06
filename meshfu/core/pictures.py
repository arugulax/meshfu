"""Pictures people attach to nodes and to the home base: a headshot, a vehicle, a site photo.

Whatever is uploaded (JPEG, PNG, TIFF, BMP, GIF, WebP) is opened with the Pillow library, turned the right way up,
shrunk to fit 640 pixels and saved again as a JPEG. Only that new file is kept and served, so nothing hidden in the
original (position tags, odd formats) is passed on.
"""
import hashlib, io, os, re

MAX_UPLOAD = 20 * 1024 * 1024
NAME = re.compile(r"^[a-f0-9]{24}\.jpg$")


class PictureError(Exception):
    pass


def save(data_dir, data):
    """Returns the file name of the stored picture."""
    if not data:
        raise PictureError("The file is empty.")
    if len(data) > MAX_UPLOAD:
        raise PictureError("A picture can be at most 20 MB.")
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise PictureError("The picture library (Pillow) is not installed on this server.")
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
        img = ImageOps.exif_transpose(img)
        if img.mode not in ("RGB", "L"):
            flat = Image.new("RGB", img.size, (255, 255, 255))               # see-through parts become white
            rgba = img.convert("RGBA")
            flat.paste(rgba, mask=rgba.split()[3])
            img = flat
        img = img.convert("RGB")
        img.thumbnail((640, 640))
    except PictureError:
        raise
    except Exception:
        raise PictureError("That file is not a picture this server can read. Use JPEG, PNG, TIFF, BMP, GIF or WebP.")
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85)
    name = hashlib.sha256(out.getvalue()).hexdigest()[:24] + ".jpg"
    folder = os.path.join(data_dir, "pictures")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "wb") as fh:
        fh.write(out.getvalue())
    return name


def path(data_dir, name):
    if not NAME.match(name or ""):
        return None
    p = os.path.join(data_dir, "pictures", name)
    return p if os.path.isfile(p) else None
