from typing import Optional, Dict, List
from datetime import datetime
from pydantic import BaseModel, ConfigDict

class Location(BaseModel):
    lat: float
    lng: float

class ImagePaths(BaseModel):
    thumb: str
    preview: str
    full: str

class ImageUrls(BaseModel):
    thumb: str
    preview: str
    full: str

class CommentBase(BaseModel):
    content: str

class CommentCreate(CommentBase):
    pass

class Comment(CommentBase):
    id: int
    author_id: int
    post_id: int
    created_at: datetime
    updated_at: datetime
    
    model_config = ConfigDict(from_attributes=True)

class TagBase(BaseModel):
    name: str

class TagCreate(TagBase):
    pass

class Tag(TagBase):
    id: int
    
    model_config = ConfigDict(from_attributes=True)

class PostBase(BaseModel):
    title: str
    description: Optional[str] = None
    location: Location

class PostCreate(PostBase):
    pass

class PostUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    location: Optional[Location] = None

class Post(PostBase):
    id: int
    author_id: int
    image_paths: Optional[Dict[str, str]] = None
    image_urls: Optional[Dict[str, str]] = None
    created_at: datetime
    updated_at: datetime
    likes_count: Optional[int] = 0
    comments: List[Comment] = []
    tags: List[Tag] = []
    
    model_config = ConfigDict(from_attributes=True)

class PostList(BaseModel):
    items: List[Post]
    total: int