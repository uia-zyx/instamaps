from datetime import timedelta
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.future import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, selectinload

from app.api import deps
from app.api.deps import get_current_active_user
from app.config import settings
from app.core import security
from app.models.post import Post
from app.models.user import User

from app.schemas.token import Token
from app.schemas.user import UserCreate, User as UserSchemas, UserBase
from app.schemas.userProfile import UserProfile

router_auth =  APIRouter(prefix="/auth", tags=["auth"])


@router_auth.post("/register", response_model=Token)
async def register(
        *,
        db: AsyncSession = Depends(deps.get_db),
        user_in: UserCreate,
) -> Any:
    """
    Регистрация нового пользователя
    """
    # Проверяем существование пользователя
    result = await db.execute(select(User).where(User.email == user_in.email))
    existing_user = result.scalars().first()

    if existing_user:
        raise HTTPException(
            status_code=400,
            detail="Пользователь с таким email уже существует.",
        )

    # Хешируем пароль перед сохранением
    hashed_password = security.get_password_hash(user_in.password)
    user_data = user_in.dict()
    user_data["hashed_password"] = hashed_password
    del user_data["password"]

    # Создаем пользователя
    user = User(**user_data)
    db.add(user)
    await db.commit()
    await db.refresh(user)

    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    return {
        "access_token": security.create_access_token(user.id, expires_delta=access_token_expires),
        "token_type": "bearer",
    }


@router_auth.post("/login", response_model=Token)
async def login(
        db: AsyncSession = Depends(deps.get_db),
        form_data: OAuth2PasswordRequestForm = Depends(),
) -> Any:
    """
    OAuth2 совместимый токен для получения JWT для будущей авторизации
    """
    result = await db.execute(select(User).where(User.email == form_data.username))
    user = result.scalars().first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный email или пароль",
        )
    if not security.verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный email или пароль",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Пользователь неактивен",
        )

    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    return {
        "access_token": security.create_access_token(user.id, expires_delta=access_token_expires),
        "token_type": "bearer",
    }


@router_auth.get("/users/me", response_model=UserProfile, status_code=status.HTTP_200_OK)
async def get_me(
    db: AsyncSession = Depends(deps.get_db),
    current_user: UserSchemas = Depends(get_current_active_user),
) -> UserProfile:
    query = (
        select(User)
        .options(
            selectinload(User.posts)  .options(selectinload(Post.images),
            selectinload(Post.tags),
            selectinload(Post.author),
            selectinload(Post.comments),
            selectinload(Post.category
        )))
        .filter(User.id == current_user.id)
    )
    result = await db.execute(query)
    user = result.scalars().first()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")

    return user