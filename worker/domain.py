"""Pure, bounded validation for internal event payloads and private media analysis."""
from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID
import re
from media_storage import materialize_media

MAX_EVENT_BYTES = 16_384
MAX_PIXELS = 40_000_000
EVENT_TYPES = frozenset({"media.uploaded", "media.process_requested", "post.created", "post.updated", "post.deleted"})


def parse_event(raw: bytes) -> dict:
    if not raw or len(raw) > MAX_EVENT_BYTES:
        raise ValueError("Invalid event size")
    obj = json.loads(raw)
    if not isinstance(obj, dict) or obj.get("type") not in EVENT_TYPES:
        raise ValueError("Unknown event type")
    event_id = str(UUID(str(obj["event_id"])))
    if obj["type"] == "media.process_requested":
        return {"event_id":event_id,"type":obj["type"],"job_id":str(UUID(str(obj["job_id"])))}
    if obj["type"] == "media.uploaded":
        media_id = str(UUID(str(obj["media_id"])))
        kind = obj.get("kind", "image")
        if kind not in ("image", "video"):
            raise ValueError("Invalid media kind")
        key = f"{media_id}.{'mp4' if kind == 'video' else 'jpg'}"
        if obj.get("relative_path") != key:
            raise ValueError("Unexpected media path")
        result = {"event_id": event_id, "type": obj["type"], "media_id": media_id, "relative_path": key}
        if "kind" in obj:
            result["kind"] = kind
        if "storage_id" in obj:
            store = obj["storage_id"]
            if not isinstance(store,str) or not re.fullmatch(r"[a-z0-9_-]{1,32}",store,re.ASCII):
                raise ValueError("Invalid store identifier")
            result["storage_id"] = store
        return result
    post_id = obj.get("post_id")
    if type(post_id) is not int or not 1 <= post_id <= 2**63 - 1:
        raise ValueError("Invalid post identifier")
    return {"event_id": event_id, "type": obj["type"], "post_id": post_id}


def analyze_media(directory: Path, payload: dict, *, store_id: str = "local", kind: str = "image") -> dict:
    from PIL import Image, ImageStat
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    if kind not in ("image", "video"):
        raise ValueError("Invalid media kind")
    # The DB record determines storage and kind. Video analysis samples its sanitized poster,
    # never claiming to analyze every frame or report full clip dimensions/bytes.
    key = f"{payload['media_id']}-preview.jpg" if kind == "video" else f"{payload['media_id']}.jpg"
    with materialize_media(store_id,key,local_dir=directory) as path:
        with Image.open(path) as image:
            if image.format != "JPEG" or image.width * image.height > MAX_PIXELS:
                raise ValueError("Unexpected image format or dimensions")
            width,height=image.size
            image.draft("RGB", (64, 64))
            sample=image.convert("RGB")
            sample.thumbnail((64,64))
            mean=[round(x) for x in ImageStat.Stat(sample).mean]
            result={"width":width,"height":height,"mean_rgb":mean,"bytes":path.stat().st_size}
            if kind=="video":
                result["analysis_source"]="video_poster"
            return result
