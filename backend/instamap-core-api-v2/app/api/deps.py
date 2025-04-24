from typing import Generator, Annotated

from fastapi import Depends, HTTPException,status
from fastapi.security import OAuth2PasswordBearer
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, selectinload
from app.config import settings
from app.core import security

from app.db.database import  get_db
from jose import jwt
from sqlalchemy.future import select

from app.models.user import User
from app.schemas.token import TokenPayload
from app.schemas.user import User as UserSchemas, UserLogin

reusable_oauth2 = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/auth/login"
)





async def get_current_user(
    db: Annotated[AsyncSession, Depends(get_db)],
    token: Annotated[str, Depends(reusable_oauth2)]
) -> UserSchemas:
    try:
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[security.ALGORITHM]
        )
        token_data = TokenPayload(**payload)
    except (jwt.JWTError, ValidationError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Не удалось подтвердить учетные данные",
        )

    # Corrected where clause using column comparison
    result = await db.execute(select(User).where(User.id == token_data.sub))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    return user

def get_current_active_user(
    current_user: Annotated[UserLogin, Depends(get_current_user)],
) -> UserSchemas:
    if not current_user.is_active:
        raise HTTPException(status_code=400, detail="Неактивный пользователь")
    return current_user