from datetime import datetime

from app.schemas.base import BaseSchema
from app.schemas.user import User


class FollowBase(BaseSchema):
    follower_id: int
    following_id: int


class FollowCreate(FollowBase):
    pass


class Follow(FollowBase):
    id: int
    created_at: datetime
    updated_at: datetime
    follower: User
    following: User


