import os
import shutil
from math import ceil
from typing import List, Optional

from fastapi import APIRouter, Form, Depends, status, HTTPException, UploadFile, File, Query
from geoalchemy2.functions import ST_Within, ST_GeomFromText

from shapely import wkt
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from fastapi.responses import JSONResponse
from app.api.deps import get_current_active_user
from app.config import settings
from app.db.database import   get_db
from app.models.image import Image
from app.models.post import Post as PostModel, Post, PostStatus, Tag
from app.schemas.geo import BBox, PolygonSearch

from app.schemas.post import PostCreate, PostUpdate, PostRead, GeoJSONPoint, PostFilters, PostResponse
from app.schemas.tag import TagCreate
from app.schemas.user import User as UserSchemas
from app.utilitys.imageService import   image_processor
from app.utilitys.nominatim import get_place_info_from_coordinates

router_post = APIRouter()

router_post = APIRouter(prefix="/posts", tags=["posts"])


async def save_upload_file(upload_file: UploadFile, directory: str) -> str:
    """Сохраняет загруженный файл и возвращает путь к нему."""
    os.makedirs(directory, exist_ok=True)
    file_path = os.path.join(directory, upload_file.filename)

    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(upload_file.file, buffer)

    return file_path

@router_post.post("/", response_model=PostRead, status_code=status.HTTP_201_CREATED)
async def create_post(
        title: str = Form(... ),
        description: str | None = Form(default=''),
        tags: List[str] =  Form(default=[] ),
        images: List[UploadFile] = File(default=[]),
        session: AsyncSession = Depends(get_db),
        current_user: UserSchemas = Depends(get_current_active_user),
):
    try:
        # Сохраняем файлы (если они есть)
        tag_models = []
        for tag in tags:
            tag_models.append(Tag(name=tag))

        coordinate =None
        images_models =[]
        for image in images:
            image_path = await save_upload_file(image, "image_full") if image else None
            if image_path:
                with open(image_path, "rb") as f:
                    content = f.read()

                result = image_processor.upload_image(
                    file_content=content,
                    file_extension=".jpg",
                    allowed_extensions=[".jpg", ".jpeg", ".png"],
                    thumbnail_size=settings.THUMBNAIL_SIZE,
                    thumbnail_quality=settings.THUMBNAIL_QUALITY,
                    preview_size=settings.PREVIEW_SIZE,
                    preview_quality=settings.PREVIEW_QUALITY,
                    full_size=settings.MAX_SIZE,
                    full_quality=settings.FULL_QUALITY
                )
                _coordinate = image_processor.get_image_gps_as_wkt(image_path)

                if _coordinate:
                    coordinate = _coordinate

                if result.get('status', '') == "success":
                    images = result.get("paths")

                    images_models.append(Image(
                        thumb=images.get("thumb"),
                        preview=images.get("preview"),
                        full=images.get("full"),
                    ))

                if os.path.isfile(image_path):
                    os.remove(image_path)

        place_name = None
        if coordinate:
            place_name = await get_place_info_from_coordinates(coordinate) if coordinate else None

        status_post = PostStatus.published if coordinate else PostStatus.draft

        # Создаем запись в БД
        db_post = PostModel(
            title=title.strip(),
            description=description.strip(),
            location=coordinate,
            author_id=current_user.id,
            images=images_models,
            tags=tag_models,
            comments=[],
            status=status_post,
            place_name=place_name
        )
        session.add(db_post)
        await session.commit()
        await session.refresh(db_post)
        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content={"status": "success", "post_id": db_post.id}
        )

    except HTTPException as he:
        raise he
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error creating post: {str(e)}")


@router_post.get("/", response_model=PostResponse)
async def get_posts(
        title: Optional[str] = Query(None, description="Filter by post title (partial match)"),
        category_id: Optional[int] = Query(None, description="Filter by category ID"),
        tag_ids: Optional[List[int]] = Query(None, description="Filter by list of tag IDs"),
        bbox: Optional[str] = Query(None, description="Bounding box coordinates as 'min_lon,min_lat,max_lon,max_lat'", example="30.0,50.0,31.0,51.0"),
        polygon_wkt: Optional[str] = Query(None, description="WKT string for polygon filter"),
        offset: int = Query(0, ge=0, description="Offset for pagination"),
        limit: int = Query(20, ge=1, le=200, description="Limit for pagination"),
        session: AsyncSession = Depends(get_db)
):
    # Базовый запрос с загрузкой связанных данных
    query = select(Post).options(
        selectinload(Post.images),
        selectinload(Post.tags),
        selectinload(Post.author),
        selectinload(Post.comments),
        selectinload(Post.category)
    )

    if title:
        query = query.filter(Post.title.ilike(f"%{title}%"))


    if category_id:
        query = query.filter(Post.category_id == category_id)

    if tag_ids:
        query = query.join(Post.tags).filter(Post.tags.any(Tag.id.in_(tag_ids)))

    # Фильтрация по bbox
    if bbox:
        try:
            # Парсинг строки bbox
            coords = [float(x) for x in bbox.split(",")]
            if len(coords) != 4:
                raise ValueError("bbox must contain exactly 4 coordinates: min_lon,min_lat,max_lon,max_lat")
            bbox_model = BBox(min_lon=coords[0], min_lat=coords[1], max_lon=coords[2], max_lat=coords[3])
        except ValueError as e:
            raise HTTPException(status_code=400, detail=f"Invalid bbox format: {str(e)}")

        query = query.filter(
            ST_Within(
                Post.location,
                ST_GeomFromText(
                    f"""POLYGON((
                        {bbox_model.min_lon} {bbox_model.min_lat},
                        {bbox_model.max_lon} {bbox_model.min_lat},
                        {bbox_model.max_lon} {bbox_model.max_lat},
                        {bbox_model.min_lon} {bbox_model.max_lat},
                        {bbox_model.min_lon} {bbox_model.min_lat}
                    ))""" ,
                    4326
                )
            )
        )

        # Фильтрация по полигону
    if polygon_wkt:
        try:
            polygon = PolygonSearch(wkt=polygon_wkt)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        query = query.filter(
            ST_Within(
                Post.location,
                ST_GeomFromText(polygon.wkt, 4326)
            )
        )

    # Подсчет общего количества записей
    count_query = select(func.count()).select_from(query.subquery())
    total_count = (await session.execute(count_query)).scalar()

    # Применение пагинации
    query = query.offset(offset).limit(limit)

    # Выполнение запроса
    result = await session.execute(query)
    db_posts = result.scalars().all()
    pydantic_posts = [PostRead.model_validate(post.__dict__) for post in db_posts]
    # Вычисление общего количества страниц
    total_pages = ceil(total_count / limit) if limit > 0 else 0

    return PostResponse(
        posts=pydantic_posts,
        total_count=total_count,
        total_pages=total_pages
    )

@router_post.get("/{post_id}", response_model=PostRead)
async def get_post_id(post_id: int, session: AsyncSession =   Depends(get_db) ):
    result = await session.execute(select(PostModel)
                                   .options(
        selectinload(Post.images),
        selectinload(Post.tags),
        selectinload(Post.author),
        selectinload(Post.comments),
        selectinload(Post.category)
    )
    .filter(PostModel.id == post_id))
    db_post = result.scalars().first()
    if not db_post:
        raise HTTPException(status_code=404, detail="Post not found")
    return db_post


@router_post.put("/{post_id}", response_model=PostRead)
async def update_post(post_id: int, post: PostUpdate, session: AsyncSession = Depends(get_db)):
    """
    Update a post by ID with the provided data.

    Args:
        post_id: ID of the post to update.
        post: Pydantic model containing updated post data.
        session: Async SQLAlchemy session.

    Returns:
        Updated post object.

    Raises:
        HTTPException: If the post is not found (404), if the location format is invalid (400),
                       or if a database error occurs (400).
    """
    # Query post with related fields
    result = await session.execute(
        select(PostModel)
        .options(selectinload(PostModel.tags))
        .options(selectinload(PostModel.comments))
        .options(selectinload(PostModel.author))
        .options(selectinload(PostModel.images))  # Add this line
        .filter(PostModel.id == post_id)
    )
    db_post = result.scalars().first()
    if not db_post:
        raise HTTPException(status_code=404, detail="Post not found")


    update_data = post.dict(exclude_unset=True)


    if "location" in update_data:
        try:
            # Валидация входных данных с помощью модели GeoJSONPoint
            geojson_point = GeoJSONPoint(**update_data['location'])

            # Извлечение координат
            lng, lat = geojson_point.coordinates

            # Создание строки WKT: POINT(lng lat)
            wkt_string = f"POINT({lng} {lat})"
            place_name = await get_place_info_from_coordinates(wkt_string) if wkt_string else None

            update_data["location"] = wkt_string
            update_data["status"] = "published"
            update_data["place_name"] = place_name
        except (ValueError, KeyError) as e:
            raise HTTPException(status_code=400, detail=f"Invalid location format: {str(e)}")

    # Validate fields
    for key in update_data:
        if not hasattr(db_post, key):
            raise HTTPException(status_code=400, detail=f"Invalid field: {key}")


    for key, value in update_data.items():
        setattr(db_post, key, value)


    try:
        await session.commit()
        await session.refresh(db_post   )
    except IntegrityError as e:
        await session.rollback()
        raise HTTPException(status_code=400, detail=f"Database error: {str(e)}")

    return db_post


