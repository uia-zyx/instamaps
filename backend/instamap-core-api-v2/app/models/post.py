import enum

from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, JSON, Table, TypeDecorator, Boolean, Enum
from sqlalchemy.orm import relationship
from geoalchemy2 import Geometry
from app.models.base import Base, TimestampMixin

from fastapi.responses import StreamingResponse
import app.models.image


# Таблица для связи many-to-many между постами и лайками
post_likes = Table(
    'post_likes',
    Base.metadata,
    Column('post_id', Integer, ForeignKey('posts.id', ondelete='CASCADE')),
    Column('user_id', Integer, ForeignKey('users.id', ondelete='CASCADE'))
)

class PostStatus(enum.Enum):
    draft = "draft"
    published = "published"
    archived = "archived"


class Post(Base, TimestampMixin):
    __tablename__ = "posts"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    location =  Column(Geometry(geometry_type='POINT', srid=4326))
    is_edited = Column(Boolean, default=False)
    status = Column(Enum(PostStatus, native_enum=False), default=PostStatus.draft, index=True)
    # Связи
    author_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    author = relationship("User", back_populates="posts")
    likes = relationship(
        "User",
        secondary=post_likes,
        backref="liked_posts"
    )
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=True)
    category = relationship("Category", back_populates="posts")
    views = Column(Integer, default=0)

    place_name =  Column(String, nullable=True)
    images = relationship("Image", back_populates="post", cascade="all, delete-orphan")

    comments = relationship("Comment", back_populates="post", cascade="all, delete-orphan")
    tags = relationship("Tag", secondary="post_tags", back_populates="posts", cascade="save-update, merge, delete")



class Comment(Base, TimestampMixin):
    __tablename__ = "comments"
    is_edited = Column(Boolean, default=False)
    id = Column(Integer, primary_key=True, index=True)
    content = Column(Text, nullable=False)

    author_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    post_id = Column(Integer, ForeignKey("posts.id"), nullable=False)

    author = relationship("User", back_populates="comments")
    post = relationship("Post", back_populates="comments")


class Tag(Base, TimestampMixin):
    __tablename__ = "tags"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False, unique=True)
    posts = relationship("Post", secondary="post_tags", back_populates="tags")


# Таблица связи many-to-many для постов и тегов
post_tags = Table(
    "post_tags",
    Base.metadata,
    Column("post_id", Integer, ForeignKey("posts.id", ondelete="CASCADE")),
    Column("tag_id", Integer, ForeignKey("tags.id", ondelete="CASCADE"))
)