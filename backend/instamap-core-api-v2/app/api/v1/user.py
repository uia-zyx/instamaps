from fastapi import APIRouter

from app.crud.user import crud_user

router_user = APIRouter()
router_user.include_router(crud_user)

