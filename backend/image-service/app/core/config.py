from pydantic_settings import BaseSettings
from pydantic import Field

class Settings(BaseSettings):
    # Основные настройки
    PROJECT_NAME: str = "Image Processing Service"
    
    # MinIO настройки
    MINIO_HOST: str = Field(default="minio", env="MINIO_HOST")
    MINIO_PORT: int = Field(default=9000, env="MINIO_PORT")
    MINIO_ACCESS_KEY: str = Field(default="minioadmin", env="MINIO_ACCESS_KEY")
    MINIO_SECRET_KEY: str = Field(default="minioadmin", env="MINIO_SECRET_KEY")
    MINIO_BUCKET_NAME: str = Field(default="images", env="MINIO_BUCKET_NAME")
    
    # Настройки обработки изображений
    THUMBNAIL_SIZE: tuple = (300, 300)
    PREVIEW_SIZE: tuple = (800, 800)
    MAX_SIZE: tuple = (2048, 2048)
    
    # Качество JPEG
    THUMBNAIL_QUALITY: int = 80
    PREVIEW_QUALITY: int = 85
    FULL_QUALITY: int = 90
    
    # Допустимые форматы изображений
    ALLOWED_EXTENSIONS: set = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
    
    class Config:
        case_sensitive = True
        env_file = ".env"

settings = Settings()