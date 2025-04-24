import logging

import httpx
from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware

from app.api.v1.Image import router_image
from app.api.v1.auth import router_auth
from app.config import settings
from app.api.v1.post import router_post
from app.api.v1.user import router_user
from app.db.database import SessionLocal


# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)




app = FastAPI(

    debug=True,
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json"
)





app.add_middleware(
        CORSMiddleware,
        allow_origins=[ '*' ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(router_user, prefix="/api/v1")
app.include_router(router_post, prefix="/api/v1")
app.include_router(router_image )
app.include_router(router_auth, prefix="/api/v1")

@app.get("/health")
async def health_check():
    health_status = {
        "status": "healthy",
        "details": {
            "database": "unhealthy",
            "image_service": "unhealthy"
        }
    }

    # Проверка базы данных
    try:
        db = SessionLocal()
        db.execute("SELECT 1")
        health_status["details"]["database"] = "healthy"
    except Exception as e:
        logger.error(f"Database health check failed: {str(e)}")
        health_status["status"] = "unhealthy"
    finally:
        db.close()

    # Проверка сервиса изображений
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(f"{settings.IMAGE_SERVICE_URL}/health")
            if response.status_code == 200:
                health_status["details"]["image_service"] = "healthy"
            else:
                health_status["status"] = "unhealthy"
    except Exception as e:
        logger.error(f"Image service health check failed: {str(e)}")
        health_status["status"] = "unhealthy"

    return health_status



if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)