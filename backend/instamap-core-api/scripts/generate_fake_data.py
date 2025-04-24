import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from faker import Faker
from app.db.session import SessionLocal
from app.models.user import User
from app.models.post import Post, Tag
from app.core.security import get_password_hash
import random
from datetime import datetime, timedelta
import httpx
import asyncio
from typing import List
import json

fake = Faker('ru_RU')

# Списки для генерации более реалистичных данных
LOCATIONS = [
    {"lat": 55.7558, "lon": 37.6173, "city": "Москва"},
    {"lat": 59.9343, "lon": 30.3351, "city": "Санкт-Петербург"},
    {"lat": 56.8389, "lon": 60.6057, "city": "Екатеринбург"},
    {"lat": 43.5992, "lon": 39.7257, "city": "Сочи"},
    {"lat": 55.7879, "lon": 49.1233, "city": "Казань"}
]

TAGS = [
    "природа", "город", "архитектура", "еда", "путешествия", 
    "спорт", "искусство", "музыка", "технологии", "животные"
]

async def download_random_image() -> bytes:
    """Загружает случайное изображение с Unsplash."""
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"https://source.unsplash.com/random/800x600",
            follow_redirects=True
        )
        return response.content

async def create_fake_users(db: SessionLocal, count: int = 10) -> List[User]:
    """Создает фейковых пользователей."""
    users = []
    for _ in range(count):
        user = User(
            email=fake.email(),
            hashed_password=get_password_hash("password123"),
            full_name=fake.name(),
            is_active=True
        )
        db.add(user)
        users.append(user)
    
    db.commit()
    for user in users:
        db.refresh(user)
    return users

async def create_fake_posts(db: SessionLocal, users: List[User], count: int = 50):
    """Создает фейковые посты."""
    image_service_url = "http://image-service:8001/upload/"
    
    # Создаем теги
    tags = []
    for tag_name in TAGS:
        tag = Tag(name=tag_name)
        db.add(tag)
        tags.append(tag)
    db.commit()

    # Создаем посты
    async with httpx.AsyncClient() as client:
        for _ in range(count):
            # Загружаем случайное изображение
            image_data = await download_random_image()
            
            # Загружаем изображение в сервис обработки изображений
            files = {'file': ('image.jpg', image_data, 'image/jpeg')}
            response = await client.post(image_service_url, files=files)
            image_paths = response.json()['paths']
            
            # Создаем пост
            location = random.choice(LOCATIONS)
            post = Post(
                title=fake.sentence(),
                description=fake.text(),
                author_id=random.choice(users).id,
                image_thumb=image_paths['thumb'],
                image_preview=image_paths['preview'],
                image_full=image_paths['full'],
                location=f"POINT({location['lon']} {location['lat']})"
            )
            
            # Добавляем случайные теги
            post_tags = random.sample(tags, random.randint(1, 3))
            post.tags.extend(post_tags)
            
            db.add(post)
            
            # Добавляем задержку, чтобы не перегружать сервис
            await asyncio.sleep(0.5)
    
    db.commit()

async def main():
    db = SessionLocal()
    try:
        print("Создание фейковых пользователей...")
        users = await create_fake_users(db)
        
        print("Создание фейковых постов...")
        await create_fake_posts(db, users)
        
        print("Готово!")
    finally:
        db.close()

if __name__ == "__main__":
    asyncio.run(main())