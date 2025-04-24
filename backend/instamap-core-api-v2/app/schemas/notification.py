from datetime import datetime
from typing import Optional

from app.schemas.base import BaseSchema
from app.schemas.user import User


class NotificationBase(BaseSchema):
    message: str
    is_read: bool = False


class NotificationCreate(NotificationBase):
    user_id: int


class NotificationUpdate(BaseSchema):
    message: Optional[str] = None
    is_read: Optional[bool] = None


class Notification(NotificationBase):
    id: int
    user_id: int
    created_at: datetime
    updated_at: datetime
    user: User


