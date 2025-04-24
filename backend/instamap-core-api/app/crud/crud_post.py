from typing import List, Optional, Dict
from sqlalchemy.orm import Session
from fastapi import UploadFile, HTTPException
from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy import func, desc
from app.crud.base import CRUDBase
from app.models.post import Post, Tag
from app.schemas.post import PostCreate, PostUpdate
from app.core.config import settings
from app.clients.image_service import ImageServiceClient
import json
class CRUDPost(CRUDBase[Post, PostCreate, PostUpdate]):
    async def create_with_image(
        self,
        db: Session,
        *,
        obj_in: PostCreate | str,
        author_id: int,
        image: Optional[UploadFile] = None
    ) -> Post:
        """Создает пост с изображением и сохраняет URL в БД"""
        if isinstance(obj_in, str):
            try:
                obj_in_data = json.loads(obj_in)
                obj_in = PostCreate(**obj_in_data)
            except json.JSONDecodeError:
                raise HTTPException(status_code=400, detail="Invalid JSON format in input data")
        else:
            obj_in_data = obj_in.model_dump()

        image_paths = None
        if image:
            image_client = ImageServiceClient()
            response_path_images = await image_client.upload_image(image)
            if response_path_images.get("paths",None):
                image_paths = response_path_images["paths"]
            

        db_obj = self.model(
            **obj_in_data,
            author_id=author_id,
            image_paths=image_paths
        )
        db.add(db_obj)
        db.commit()
        db.refresh(db_obj)
        return db_obj

    def get_multi_with_images(
        self,
        db: Session,
        *,
        skip: int = 0,
        limit: int = 100,
        current_user_id: Optional[int] = None
    ) -> Dict[str, any]:
        """Получает список постов с URL изображений"""
        query = db.query(self.model).order_by(desc(self.model.created_at))

        total = query.count()
        items = query.offset(skip).limit(limit).all()

        # Добавляем информацию о лайках для текущего пользователя
        if current_user_id:
            for post in items:
                post.is_liked = any(user.id == current_user_id for user in post.likes)


        for post in items:
            if post.image_paths:
                post.image_urls = {
                    "thumb": post.image_paths["thumb"],
                    "preview": post.image_paths["preview"],
                    "full": post.image_paths["full"]
                }

        return {
            "total": total,
            "items": items
        }

    async def update_with_image(
        self,
        db: Session,
        *,
        db_obj: Post,
        obj_in: PostUpdate,
        image: Optional[UploadFile] = None
    ) -> Post:
        """Обновляет пост с изображением"""
        update_data = obj_in.dict(exclude_unset=True)
        
        if image:
            image_client = ImageServiceClient()
            image_paths = await image_client.upload_image(image)
            update_data["image_paths"] = image_paths
            
        return super().update(db, db_obj=db_obj, obj_in=update_data)

    def toggle_like(
        self,
        db: Session,
        *,
        post_id: int,
        user_id: int
    ) -> Post:
        """Переключает лайк поста для пользователя"""
        post = db.query(self.model).filter(self.model.id == post_id).first()
        if not post:
            raise HTTPException(status_code=404, detail="Post not found")
            
        liked = False
        for like in post.likes:
            if like.id == user_id:
                post.likes.remove(like)
                liked = True
                break
                
        if not liked:
            from app.models.user import User
            user = db.query(User).filter(User.id == user_id).first()
            if user:
                post.likes.append(user)
                
        db.commit()
        db.refresh(post)
        return post

    def get_multi_by_owner(
        self, db: Session, *, owner_id: int, skip: int = 0, limit: int = 100
    ) -> List[Post]:
        return (
            db.query(self.model)
            # .filter(Post.author_id == owner_id)
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_by_location(
        self,
        db: Session,
        *,
        latitude: float,
        longitude: float,
        distance_meters: float = 1000,
        skip: int = 0,
        limit: int = 100
    ) -> List[Post]:
        """Получает посты в заданном радиусе от точки."""
        point = Point(longitude, latitude)
        point_wkb = from_shape(point, srid=4326)
        
        return (
            db.query(self.model)
            .filter(
                func.ST_DWithin(
                    self.model.location,
                    point_wkb,
                    distance_meters
                )
            )
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_by_tags(
        self, db: Session, *, tags: List[str], skip: int = 0, limit: int = 100
    ) -> List[Post]:
        """Получает посты по тегам."""
        return (
            db.query(self.model)
            .filter(self.model.tags.any(Tag.name.in_(tags)))
            .offset(skip)
            .limit(limit)
            .all()
        )
    
post = CRUDPost(Post)