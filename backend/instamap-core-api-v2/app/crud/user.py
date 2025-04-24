from fastcrud import crud_router

from app.db.database import get_db
from app.models.user import User
from app.schemas.user import UserCreate, UserUpdate

crud_user = crud_router(
    session=get_db,
    model=User,
    create_schema=UserCreate,
    update_schema=UserUpdate,
    path="/api/v1/user",
    tags=["user"],

)
