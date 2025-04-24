from datetime import datetime
from typing import Optional

from app.schemas.base import BaseSchema
from app.schemas.user import User


class CommentBase(BaseSchema):
    content: str


class CommentCreate(CommentBase):
    post_id: int
    author_id: int


class CommentUpdate(BaseSchema):
    content: Optional[str] = None
    is_edited: Optional[bool] = None


class Comment(CommentBase):
    id: int
    is_edited: bool
    created_at: datetime
    updated_at: datetime
    author: User

