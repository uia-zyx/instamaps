
from enum import Enum
from typing import Optional,  List, Union, Literal
from datetime import datetime
from geoalchemy2 import WKBElement
from geoalchemy2.shape import to_shape
from pydantic import BaseModel, Field, validator
from shapely.wkt import loads

from app.schemas.category import Category
from app.schemas.comment import Comment
from app.schemas.geo import BBox, PolygonSearch
from app.schemas.image import Image
from app.schemas.tag import Tag
from app.schemas.user import  AuthorPost



class GeoJSONPoint(BaseModel):
    type: Literal["Point"]
    coordinates: List[float] = Field(..., min_items=2, max_items=2)


class PostStatus(str, Enum):
    draft = "draft"
    published = "published"
    archived = "archived"


class PostBase(BaseModel):
    title: str
    description: Optional[str] = None
    category_id: Optional[int] = None



class PostCreate(PostBase):
    pass


class PostUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    location: Optional[dict] = None
    status: Optional[PostStatus] = None
    is_edited: Optional[bool] = None
    category_id: Optional[int] = None
    tags: Optional[List[str]] = None


class PostRead(PostBase):
    id: int
    author_id: int
    is_edited: bool = False
    views: Optional[int] = 0
    created_at: datetime
    updated_at: datetime
    category: Optional[Category] = None
    images: List[Image] = []
    comments: Optional[List[Comment]] =  []
    likes_count: Optional[int] = 0
    tags: Optional[List[Tag]] =  []
    status: PostStatus = PostStatus.draft
    location: Optional[Union[WKBElement,GeoJSONPoint]] = None
    author:Optional[AuthorPost]
    place_name:Optional[str]=None
    class Config:
        arbitrary_types_allowed = True,
        json_encoders = {
            WKBElement: lambda v: {"type": "Point", "coordinates": [to_shape(v).x, to_shape(v).y]}
        }



class PostFilters(BaseModel):
    title: Optional[str] = None
    category_id: Optional[int] = None
    tag_ids: Optional[List[int]] = None
    bbox: Optional[BBox] = None
    polygon: Optional[PolygonSearch] = None


# Pydantic модель для ответа
class PostResponse(BaseModel):
    posts: List[PostRead]
    total_count: int
    total_pages: int