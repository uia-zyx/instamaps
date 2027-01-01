"""Pure, bounded validation for internal event payloads and private media analysis."""
from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

MAX_EVENT_BYTES = 16_384
MAX_PIXELS = 40_000_000
EVENT_TYPES = frozenset({"media.uploaded", "post.created", "post.updated", "post.deleted"})


def parse_event(raw: bytes) -> dict:
    if not raw or len(raw) > MAX_EVENT_BYTES:
        raise ValueError("Invalid event size")
    obj = json.loads(raw)
    if not isinstance(obj, dict) or obj.get("type") not in EVENT_TYPES:
        raise ValueError("Unknown event type")
    event_id = str(UUID(str(obj["event_id"])))
    if obj["type"] == "media.uploaded":
        media_id = str(UUID(str(obj["media_id"])))
        if obj.get("relative_path") != f"{media_id}.jpg":
            raise ValueError("Unexpected media path")
        return {"event_id": event_id, "type": obj["type"], "media_id": media_id, "relative_path": f"{media_id}.jpg"}
    post_id = obj.get("post_id")
    if type(post_id) is not int or not 1 <= post_id <= 2**63 - 1:
        raise ValueError("Invalid post identifier")
    return {"event_id": event_id, "type": obj["type"], "post_id": post_id}


def analyze_media(directory: Path, payload: dict) -> dict:
    from PIL import Image, ImageStat
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    root = directory.resolve(strict=True)
    path = root / payload["relative_path"]
    # Names are UUID.jpg after validation; do not follow a symlink outside the storage root.
    if path.is_symlink() or path.resolve(strict=True).parent != root or not path.is_file():
        raise ValueError("Unsafe media file")
    with Image.open(path) as image:
        if image.format != "JPEG" or image.width * image.height > MAX_PIXELS:
            raise ValueError("Unexpected image format or dimensions")
        width, height = image.size
        # JPEG decoder can downsample before allocating full-resolution pixels.
        image.draft("RGB", (64, 64))
        sample = image.convert("RGB")
        sample.thumbnail((64, 64))
        mean = [round(x) for x in ImageStat.Stat(sample).mean]
        # The value is descriptive, not ML-generated tagging or a dominant-color claim.
        return {"width": width, "height": height, "mean_rgb": mean, "bytes": path.stat().st_size}
