# Pydantic модель для bbox
from pydantic import BaseModel, validator, field_validator, model_validator
from pydantic_core import PydanticCustomError
from shapely.wkt import loads


class BBox(BaseModel):
    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float

    @model_validator(mode='after')
    def check_bbox(cls, model):
        if model.max_lon <= model.min_lon:
            raise PydanticCustomError('invalid_bbox', 'max_lon must be greater than min_lon')
        return model

# Pydantic модель для полигона
class PolygonSearch(BaseModel):
    wkt: str

    @field_validator('wkt')
    def validate_wkt(cls, v, info):
        if not v.startswith('POLYGON'):
            raise PydanticCustomError('invalid_wkt', 'Invalid WKT format')
        return v