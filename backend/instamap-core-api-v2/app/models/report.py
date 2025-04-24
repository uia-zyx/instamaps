import enum
from sqlalchemy import Column, Integer, ForeignKey, String, Enum, Text
from sqlalchemy.orm import relationship
from app.models.base import Base, TimestampMixin


class ReportStatus(enum.Enum):
    pending = "pending"
    reviewed = "reviewed"
    resolved = "resolved"


class Report(Base, TimestampMixin):
    __tablename__ = "reports"

    id = Column(Integer, primary_key=True, index=True)
    reporter_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    post_id = Column(Integer, ForeignKey("posts.id"), nullable=True)
    comment_id = Column(Integer, ForeignKey("comments.id"), nullable=True)
    reason = Column(Text, nullable=False)
    status = Column(Enum(ReportStatus), default=ReportStatus.pending, index=True)

    reporter = relationship("User")
    post = relationship("Post")
    comment = relationship("Comment")