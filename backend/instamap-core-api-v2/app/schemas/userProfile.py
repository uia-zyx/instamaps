from datetime import datetime
from typing import Optional

from app.schemas.post import PostRead
from app.schemas.user import UserBase


class UserProfile(UserBase):
    posts: Optional[list[PostRead]] = None
    created_at: datetime