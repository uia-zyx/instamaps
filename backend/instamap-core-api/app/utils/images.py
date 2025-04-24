from app.core.config import settings

def get_image_url(image_path: str) -> str:
    """
    Генерирует полный URL для изображения из MinIO.
    """
    if not image_path:
        return None
    return f"{settings.MINIO_URL}/images/{image_path}"