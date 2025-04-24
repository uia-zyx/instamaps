from datetime import datetime
from typing import Optional, List


from app.schemas.base import BaseSchema


class CategoryBase(BaseSchema):
    name: str
    description: Optional[str] = None
    parent_id: Optional[int] = None


class CategoryCreate(CategoryBase):
    pass


class CategoryUpdate(BaseSchema):
    name: Optional[str] = None
    description: Optional[str] = None
    parent_id: Optional[int] = None

class Category(CategoryBase):
    id: int
    created_at: datetime
    updated_at: datetime
    subcategories: Optional[List["Category"]] = None


