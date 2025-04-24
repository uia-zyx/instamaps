from sqlalchemy import UniqueConstraint, Integer, Column, ForeignKey
from sqlalchemy.orm import relationship

from app.models.base import Base, TimestampMixin


class Follow(Base, TimestampMixin):
    __tablename__ = "follows"

    id = Column(Integer, primary_key=True)
    follower_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    following_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)

    follower = relationship(
        "User",
        foreign_keys=[follower_id],
        back_populates="following"
    )
    following = relationship(
        "User",
        foreign_keys=[following_id],
        back_populates="followers"
    )
