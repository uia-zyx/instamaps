from sqlalchemy import Enum, Column, Integer, ForeignKey, String
import enum

from sqlalchemy.orm import relationship
from app.models.base import Base, TimestampMixin





class Image(Base, TimestampMixin):
    __tablename__ = "images"

    id = Column(Integer, primary_key=True, index=True)

    thumb = Column(String, nullable=False)
    preview = Column(String, nullable=False)
    full = Column(String, nullable=False)

    post_id = Column(Integer, ForeignKey("posts.id", ondelete="CASCADE"), nullable=False)
    post = relationship("Post", back_populates="images")

    @property
    def thumb_url(self) -> str:
        return     f"/post/images/{self.thumb}"

    @property
    def preview_url(self) -> str:
        return f"/post/images/{self.preview}"

    @property
    def full_url(self) -> str:
        return f"/post/images/{self.full}"