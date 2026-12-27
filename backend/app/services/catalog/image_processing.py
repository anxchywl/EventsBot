from __future__ import annotations

import asyncio
import io
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageOps, UnidentifiedImageError
from PIL.Image import DecompressionBombError, DecompressionBombWarning

_ALLOWED_FORMATS = frozenset({"jpeg", "png", "webp"})
MAX_PIXELS = 24_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS

# one at a time, several large ones at once would not fit in the memory
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="images")


def process_image(
    data: bytes,
    max_px: int,
    max_size_bytes: int = 5_000_000,
    output_format: str = "WEBP",
) -> bytes:
    if len(data) > max_size_bytes:
        raise ValueError(f"Image exceeds {max_size_bytes} bytes")

    image_format = _detect_image_format(data)
    if image_format not in _ALLOWED_FORMATS:
        raise ValueError("Unsupported image type")

    output_format = output_format.upper()
    if output_format not in {"WEBP", "JPEG"}:
        raise ValueError("Unsupported output format")

    try:
        with Image.open(io.BytesIO(data), formats=(image_format,)) as source:
            if source.width * source.height > MAX_PIXELS:
                raise DecompressionBombError
            # shrunk before anything copies it, a full photo takes a hundred megabytes
            img = _flatten(ImageOps.exif_transpose(_shrink(source, max_px)))

        # exif, gps, xmp, profiles and comments end here
        img.info.clear()
        out = io.BytesIO()
        if output_format == "WEBP":
            img.save(out, format="WEBP", quality=88, method=4)
        else:
            # method is a webp-only encoder arg so it is omitted for jpeg
            img.save(out, format="JPEG", quality=88, optimize=True)
        return out.getvalue()

    except (DecompressionBombWarning, DecompressionBombError):
        raise ValueError("Image exceeds maximum pixel limit")
    except (UnidentifiedImageError, Exception):
        raise ValueError("Invalid or corrupt image")


# off the event loop, the others wait their turn
async def process_image_queued(
    data: bytes,
    max_px: int,
    max_size_bytes: int = 5_000_000,
    output_format: str = "WEBP",
) -> bytes:
    return await run_image_work(
        process_image, data, max_px, max_size_bytes, output_format
    )


async def run_image_work[T](work: Callable[..., T], *args: object) -> T:
    return await asyncio.get_running_loop().run_in_executor(_worker, work, *args)


def _shrink(source: Image.Image, max_px: int) -> Image.Image:
    # the resampling filter needs whole colours
    img = source
    if source.mode not in ("RGB", "RGBA", "L", "CMYK"):
        img = source.convert("RGBA")
    img.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
    return img


def _flatten(img: Image.Image) -> Image.Image:
    if img.mode != "RGBA":
        return img.convert("RGB")
    background = Image.new("RGB", img.size, (255, 255, 255))
    background.paste(img, mask=img.getchannel("A"))
    return background


def _detect_image_format(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None
