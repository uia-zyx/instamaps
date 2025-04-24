import os.path
from typing import Optional, Dict, Any, List, Union
from pydantic_settings import BaseSettings
from pydantic import Field, AnyHttpUrl, validator, field_validator


CURRENT_FILE = __file__

class Settings(BaseSettings):
    API_V1_STR: str = "/api/v1"
    PROJECT_NAME: str = "InstaMap"


    # База данных
    POSTGRES_SERVER: str
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_DB: str
    SQLALCHEMY_DATABASE_URI: Optional[str] = None

    @validator("SQLALCHEMY_DATABASE_URI", pre=True)
    @classmethod
    def decode_assemble_db_connection_asyncpg(cls, v: Optional[str], values: Dict[str, Any]) -> Any:
        if isinstance(v, str):
            return v
        return f"postgresql+asyncpg://{values.get('POSTGRES_USER')}:{values.get('POSTGRES_PASSWORD')}@{values.get('POSTGRES_SERVER')}/{values.get('POSTGRES_DB')}"


    SQLALCHEMY_DATABASE_URI_ALEMBIC: Optional[str] = None
    @validator("SQLALCHEMY_DATABASE_URI_ALEMBIC", pre=True)
    @classmethod
    def decode_assemble_db_connection(cls, v: Optional[str], values: Dict[str, Any]) -> Any:
        if isinstance(v, str):
            return v
        return f"postgresql://{values.get('POSTGRES_USER')}:{values.get('POSTGRES_PASSWORD')}@{values.get('POSTGRES_SERVER')}/{values.get('POSTGRES_DB')}"


    # JWT настройки
    SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 дней

    # Сервис изображений
    NOMINATIM_API: str =Field( default="https://nominatim.openstreetmap.org", env="NOMINATIM_API" )

    # MinIO настройки
    MINIO_HOST: str = Field(default="localhost", env="MINIO_HOST")
    MINIO_PORT: int = Field(default=9000, env="MINIO_PORT")
    MINIO_ACCESS_KEY: str = Field(default="minioadmin", env="MINIO_ACCESS_KEY")
    MINIO_SECRET_KEY: str = Field(default="minioadmin", env="MINIO_SECRET_KEY")
    MINIO_BUCKET_NAME: str = Field(default="images", env="MINIO_BUCKET_NAME")

    # Настройки обработки изображений
    THUMBNAIL_SIZE: tuple = (250, 250)
    PREVIEW_SIZE: tuple = (600, 600)
    MAX_SIZE: tuple = (1200, 1200)

    # Качество JPEG
    THUMBNAIL_QUALITY: int = 80
    PREVIEW_QUALITY: int = 75
    FULL_QUALITY: int = 70

    # Допустимые форматы изображений
    ALLOWED_EXTENSIONS: set = {".jpg", ".jpeg", ".png", ".gif", ".webp"}

    class Config:
        case_sensitive = True
        env_file =   os.path.join(os.path.dirname(os.path.abspath(CURRENT_FILE)) ,".env")


settings = Settings()