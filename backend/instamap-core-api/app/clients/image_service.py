from typing import Dict, Optional
import httpx
from fastapi import UploadFile
from app.core.config import settings

class ImageServiceClient:
    def __init__(self):
        self.base_url = settings.IMAGE_SERVICE_URL
        self.client = httpx.AsyncClient(timeout=30.0)
    
    async def upload_image(self, file: UploadFile) -> Dict[str, str]:
        """
        Загружает изображение в сервис и возвращает пути к разным версиям
        Returns:
            Dict[str, str]: {
                'thumb': 'path/to/thumb.jpg',
                'preview': 'path/to/preview.jpg',
                'full': 'path/to/full.jpg'
            }
        """
        file_content = await file.read()
        files = {
            'file': (file.filename, file_content, file.content_type)
        }
        
        response = await self.client.post(
            f"{self.base_url}/upload/",
            files=files
        )
        response.raise_for_status()
        return response.json()
    
    async def delete_image(self, image_paths: Dict[str, str]) -> None:
        """Удаляет все версии изображения"""
        for path in image_paths.values():
            response = await self.client.delete(
                f"{self.base_url}/images/{path}"
            )
            response.raise_for_status()
    
    async def get_image_urls(self, image_paths: Dict[str, str]) -> Dict[str, str]:
        """
        Получает публичные URL для всех версий изображения
        Returns:
            Dict[str, str]: {
                'thumb': 'http://host/path/to/thumb.jpg',
                'preview': 'http://host/path/to/preview.jpg',
                'full': 'http://host/path/to/full.jpg'
            }
        """
        response = await self.client.post(
            f"{self.base_url}/images/urls",
            json={"paths": list(image_paths.values())}
        )
        response.raise_for_status()
        urls = response.json()
        
        return {
            size: urls[path]
            for size, path in image_paths.items()
        }
    
    async def close(self):
        """Закрывает HTTP клиент"""
        await self.client.aclose()

# Создаем глобальный экземпляр клиента
image_service = ImageServiceClient()