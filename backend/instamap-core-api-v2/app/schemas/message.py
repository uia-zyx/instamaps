from datetime import datetime
from typing import Optional

from pydantic.v1 import BaseModel
from app.schemas.user import User



class MessageBase(BaseModel):
    content: str
    is_read: bool = False


class MessageCreate(MessageBase):
    sender_id: int
    recipient_id: int


class MessageUpdate(BaseModel):
    content: Optional[str] = None
    is_read: Optional[bool] = None


class Message(MessageBase):
    id: int
    sender_id: int
    recipient_id: int
    created_at: datetime
    updated_at: datetime
    sender: User
    recipient: User


