from datetime import datetime

from app.schemas.base import BaseSchema


class ImageBase(BaseSchema):
    thumb: str
    preview: str
    full: str



class Image(ImageBase):
    id: int
    created_at: datetime
    updated_at: datetime
    thumb_url: str
    preview_url: str
    full_url: str


