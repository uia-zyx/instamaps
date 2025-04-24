from datetime import datetime
from typing import Optional


from app.models.report import ReportStatus
from app.schemas.base import BaseSchema
from app.schemas.post import Post, Comment
from app.schemas.user import User




class ReportBase(BaseSchema):
    reason: str
    status: ReportStatus = ReportStatus.pending


class ReportCreate(ReportBase):
    reporter_id: int
    post_id: Optional[int] = None
    comment_id: Optional[int] = None




class Report(ReportBase):
    id: int
    reporter_id: int
    post_id: Optional[int] = None
    comment_id: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    reporter: User
    post: Optional[Post] = None
    comment: Optional[Comment] = None

