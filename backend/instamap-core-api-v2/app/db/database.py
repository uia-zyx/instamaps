from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base


from sqlalchemy.ext.asyncio import AsyncSession, async_session, create_async_engine, async_sessionmaker

from app.config import settings

engine = create_async_engine(settings.SQLALCHEMY_DATABASE_URI, echo=False)
SessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)




async def get_db():
    async with SessionLocal() as db:
        yield db