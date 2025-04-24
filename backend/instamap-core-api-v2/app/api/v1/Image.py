from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse, FileResponse
import os

from app.utilitys.imageService import image_processor

router_image = APIRouter()


# Эндпоинт для получения изображения
@router_image.get("/post/images/{image_path:path}")
async def get_post_thumb(image_path: str):
    try:
        return StreamingResponse(
            image_processor.get_image(image_path),
            media_type="image/jpeg"
        )
    except Exception as e:
        raise HTTPException(
            status_code=404,
            detail="Image not found"
        )