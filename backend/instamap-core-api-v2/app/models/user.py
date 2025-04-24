from sqlalchemy import Column, String, Boolean, Integer, ForeignKey
from sqlalchemy.orm import relationship
from app.models.base import Base, TimestampMixin
import app.models.follow
import app.models.category


class User(Base,TimestampMixin):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    username = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    is_active = Column(Boolean(), default=True)
    bio = Column(String, nullable=True)
    avatar_url = Column(String, nullable=True)

    #Отношения
    posts = relationship("Post", back_populates="author")
    comments = relationship("Comment", back_populates="author")

    role = Column(String, default="user")  # admin, user и т.п.
    followers = relationship(
        "Follow",
        foreign_keys="Follow.following_id",
        back_populates="following"
    )
    following = relationship(
        "Follow",
        foreign_keys="Follow.follower_id",
        back_populates="follower"
    )



