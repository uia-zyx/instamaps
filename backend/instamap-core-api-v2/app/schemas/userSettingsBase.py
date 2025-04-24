from datetime import datetime
from enum import Enum
from typing import Optional

from app.schemas.base import BaseSchema


class Theme(str, Enum):
    light = "light"
    dark = "dark"


class ProfileVisibility(str, Enum):
    public = "public"
    private = "private"
    friends = "friends"


class UserSettingsBase(BaseSchema):
    email_notifications: bool = True
    push_notifications: bool = True
    profile_visibility: ProfileVisibility = ProfileVisibility.public
    theme: Theme = Theme.light


class UserSettingsCreate(UserSettingsBase):
    user_id: int


class UserSettingsUpdate(BaseSchema):
    email_notifications: Optional[bool] = None
    push_notifications: Optional[bool] = None
    profile_visibility: Optional[ProfileVisibility] = None
    theme: Optional[Theme] = None


class UserSettings(UserSettingsBase):
    id: int
    user_id: int
    created_at: datetime
    updated_at: datetime


