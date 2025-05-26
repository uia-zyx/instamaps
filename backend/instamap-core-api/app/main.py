import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.db.session import SessionLocal
import httpx

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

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

<<<<<<< HEAD


=======
>>>>>>> f294ea4ff24c0512420077c7d656bb0fc9f966b2
# Подключение роутеров
from app.api.api_v1.api import api_router

app.include_router(api_router, prefix=settings.API_V1_STR)

@app.on_event("startup")
async def startup_event():
    logger.info("Starting up FastAPI application...")
    logger.info(f"Database URL: {settings.SQLALCHEMY_DATABASE_URI}")
    logger.info(f"API will be available at: {settings.API_V1_STR}")

@app.get("/health")
async def health_check():
<<<<<<< HEAD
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
    uvicorn.run(app, host="0.0.0.0", port=8000 )
=======
    return {"status": "healthy"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
>>>>>>> f294ea4ff24c0512420077c7d656bb0fc9f966b2
