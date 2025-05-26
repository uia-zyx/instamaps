from typing import Optional, Dict, Any, List, Union
from pydantic_settings import BaseSettings
 
from pydantic import Field, AnyHttpUrl, validator
 
 

class Settings(BaseSettings):
    API_V1_STR: str = "/api/v1"
    PROJECT_NAME: str = "InstaMap"
    
 
    # CORS настройки
    # BACKEND_CORS_ORIGINS: List[AnyHttpUrl] = []
    
    # @validator("BACKEND_CORS_ORIGINS", pre=True)
    # def assemble_cors_origins(cls, v: Union[str, List[str]]) -> Union[List[str], str]:
    #     if isinstance(v, str) and not v.startswith("["):
    #         return [i.strip() for i in v.split(",")]
    #     elif isinstance(v, (list, str)):
    #         return v
    #     raise ValueError(v)
    
    # База данных
    POSTGRES_SERVER: str
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_DB: str
    SQLALCHEMY_DATABASE_URI: Optional[str] = None

    @validator("SQLALCHEMY_DATABASE_URI", pre=True)
    def assemble_db_connection(cls, v: Optional[str], values: Dict[str, Any]) -> Any:
        if isinstance(v, str):
            return v
        return f"postgresql://{values.get('POSTGRES_USER')}:{values.get('POSTGRES_PASSWORD')}@{values.get('POSTGRES_SERVER')}/{values.get('POSTGRES_DB')}"
    
    # JWT настройки
    SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 дней
    
    # Сервис изображений
    IMAGE_SERVICE_URL: str = "http://image-service:8001"
    MINIO_URL: str = "http://myminio:9000"  # Обновленный URL
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_BUCKET_NAME: str = "images"
 
    # Database
    POSTGRES_SERVER: str = "postgres"
    POSTGRES_USER: str = "instamaps"
    POSTGRES_PASSWORD: str = "instamaps"
    POSTGRES_DB: str = "instamaps"
    SQLALCHEMY_DATABASE_URI: str = Field(default="")

    @validator("SQLALCHEMY_DATABASE_URI", pre=True)
    def assemble_db_connection(cls, v: str | None, values: dict) -> str:
        if isinstance(v, str) and v != "":
            return v
        return (
            f"postgresql://{values.get('POSTGRES_USER')}:{values.get('POSTGRES_PASSWORD')}"
            f"@{values.get('POSTGRES_SERVER')}/{values.get('POSTGRES_DB')}"
        )
 

    class Config:
        case_sensitive = True
        env_file = ".env"

settings = Settings()