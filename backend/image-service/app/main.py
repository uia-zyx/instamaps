from fastapi import FastAPI, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import aiofiles
import os
from datetime import datetime
from PIL import Image
import io
import hashlib
from minio import Minio
from minio.error import S3Error
import logging
from pathlib import Path
from app.core.config import settings

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title=settings.PROJECT_NAME)

# Настройки CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Инициализация MinIO клиента
minio_client = Minio(
    f"{settings.MINIO_HOST}:{settings.MINIO_PORT}",
    access_key=settings.MINIO_ACCESS_KEY,
    secret_key=settings.MINIO_SECRET_KEY,
    secure=False
)

@app.on_event("startup")
async def startup_event():
    """Инициализация при запуске."""
    try:
        # Создаем бакет если он не существует
        if not minio_client.bucket_exists(settings.MINIO_BUCKET_NAME):
            minio_client.make_bucket(settings.MINIO_BUCKET_NAME)
            logger.info(f"Created bucket: {settings.MINIO_BUCKET_NAME}")
    except S3Error as err:
        logger.error(f"Error during MinIO initialization: {err}")

async def process_image(image: bytes, size: tuple, quality: int) -> bytes:
    """Обработка изображения с изменением размера и оптимизацией."""
    with Image.open(io.BytesIO(image)) as img:
        if img.mode in ('RGBA', 'LA'):
            background = Image.new('RGB', img.size, (255, 255, 255))
            background.paste(img, mask=img.split()[-1])
            img = background
        elif img.mode != 'RGB':
            img = img.convert('RGB')
        
        img.thumbnail(size)
        output = io.BytesIO()
        img.save(output, format='JPEG', quality=quality, optimize=True)
        return output.getvalue()

@app.get("/health")
async def health_check():
    """Проверка работоспособности сервиса."""
    try:
        # Проверяем подключение к MinIO
        minio_client.list_buckets()
        return {
            "status": "healthy",
            "details": {
                "minio": "connected",
                "service": "running"
            }
        }
    except Exception as e:
        logger.error(f"Health check failed: {str(e)}")
        raise HTTPException(
            status_code=503,
            detail=f"Service unhealthy: {str(e)}"
        )

@app.post("/upload/")
async def upload_image(file: UploadFile):
    """Загрузка и обработка изображения."""
    try:
        content = await file.read()
        file_ext = Path(file.filename).suffix.lower()
        
        if file_ext not in settings.ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file type. Allowed types: {settings.ALLOWED_EXTENSIONS}"
            )

        # Создаем хеш имени файла
        file_hash = hashlib.sha256(content).hexdigest()
        date_prefix = datetime.now().strftime("%Y/%m")
        
        # Обрабатываем разные версии изображения
        thumb_data = await process_image(
            content,
            settings.THUMBNAIL_SIZE,
            settings.THUMBNAIL_QUALITY
        )
        preview_data = await process_image(
            content,
            settings.PREVIEW_SIZE,
            settings.PREVIEW_QUALITY
        )
        full_data = await process_image(
            content,
            settings.MAX_SIZE,
            settings.FULL_QUALITY
        )

        # Пути для сохранения
        paths = {
            'thumb': f"{date_prefix}/thumb_{file_hash}.jpg",
            'preview': f"{date_prefix}/preview_{file_hash}.jpg",
            'full': f"{date_prefix}/full_{file_hash}.jpg"
        }

        # Сохраняем все версии в MinIO
        for version, data in [
            ('thumb', thumb_data),
            ('preview', preview_data),
            ('full', full_data)
        ]:
            minio_client.put_object(
                settings.MINIO_BUCKET_NAME,
                paths[version],
                io.BytesIO(data),
                len(data),
                content_type="image/jpeg"
            )

        return {
            "status": "success",
            "paths": paths
        }

    except Exception as e:
        logger.error(f"Upload failed: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to process image: {str(e)}"
        )

@app.get("/image/{path:path}")
async def get_image(path: str):
    """Получение изображения по пути."""
    try:
        data = minio_client.get_object(
            settings.MINIO_BUCKET_NAME,
            path
        )
        return StreamingResponse(
            data,
            media_type="image/jpeg"
        )
    except Exception as e:
        logger.error(f"Failed to get image {path}: {str(e)}")
        raise HTTPException(
            status_code=404,
            detail="Image not found"
        )