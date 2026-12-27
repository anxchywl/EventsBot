import asyncio
import io
import threading

import pytest
from PIL import ExifTags, Image

from app.services.catalog.image_processing import (
    MAX_PIXELS,
    process_image,
    run_image_work,
)


def _encoded(image: Image.Image, image_format: str, **options) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, image_format, **options)
    return buffer.getvalue()


def _opened(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


def test_a_sideways_photo_is_turned_and_loses_its_metadata():
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = 6
    exif[ExifTags.Base.Make] = "private"
    source = Image.new("RGB", (400, 200), "blue")
    data = _encoded(source, "JPEG", exif=exif, comment="private")
    for output_format in ("JPEG", "WEBP"):
        result = _opened(process_image(data, 100, output_format=output_format))
        assert result.size == (50, 100)
        assert not result.getexif()
        assert "comment" not in result.info


@pytest.mark.parametrize("mode", ["RGBA", "LA", "P", "L", "I;16"])
def test_every_colour_mode_becomes_a_plain_picture(mode):
    data = _encoded(Image.new(mode, (300, 150)), "PNG", icc_profile=b"private")
    result = _opened(process_image(data, 100, output_format="WEBP"))
    assert (result.mode, result.size) == ("RGB", (100, 50))
    assert "icc_profile" not in result.info


def test_what_is_clear_becomes_white():
    data = _encoded(Image.new("RGBA", (50, 50), (255, 0, 0, 0)), "PNG")
    assert min(_opened(process_image(data, 100)).getpixel((25, 25))) > 250


def test_a_small_picture_is_not_enlarged():
    data = _encoded(Image.new("RGB", (40, 20)), "PNG")
    assert _opened(process_image(data, 100)).size == (40, 20)


def test_too_many_pixels_are_refused():
    side = int(MAX_PIXELS**0.5) + 1
    data = _encoded(Image.new("1", (side, side)), "PNG")
    with pytest.raises(ValueError, match="pixel limit"):
        process_image(data, 100)


def test_pictures_wait_their_turn_beside_the_event_loop():
    running = 0
    most = 0
    lock = threading.Lock()
    release = threading.Event()

    def work():
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        release.wait(5)
        with lock:
            running -= 1

    async def run():
        jobs = [asyncio.create_task(run_image_work(work)) for _ in range(3)]
        # the loop stays free while a picture is worked on
        await asyncio.sleep(0.05)
        release.set()
        await asyncio.gather(*jobs)

    asyncio.run(run())
    assert most == 1
