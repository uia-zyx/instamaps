from PIL.ExifTags import TAGS, GPSTAGS
from minio import Minio
from PIL import Image
import io
from pathlib import Path
import hashlib
from datetime import datetime
import logging
from shapely.wkt import loads as wkt_loads

from app.config import settings

logger = logging.getLogger(__name__)


class ImageProcessor:
    def __init__(
            self,
            minio_host: str,
            minio_port: str,
            minio_access_key: str,
            minio_secret_key: str,
            minio_bucket_name: str,
            secure_connection: bool = False
    ):
        self.minio_client = Minio(
            f"{minio_host}:{minio_port}",
            access_key=minio_access_key,
            secret_key=minio_secret_key,
            secure=secure_connection
        )
        self.bucket_name = minio_bucket_name

        if not  self.minio_client.bucket_exists( self.bucket_name):
            self.minio_client.make_bucket( self.bucket_name)



    def get_image(self,path):
        data = self.minio_client.get_object(
            self.bucket_name,
            path
        )
        return  data

    @staticmethod
    def process_image(
            image: bytes,
            size: tuple,
            quality: int,
            output_format: str = 'JPEG'
    ) -> bytes:
        """Обработка изображения с изменением размера и оптимизацией."""
        with Image.open(io.BytesIO(image)) as img:
            # Конвертация в RGB если нужно
            if img.mode in ('RGBA', 'LA'):
                background = Image.new('RGB', img.size, (255, 255, 255))
                background.paste(img, mask=img.split()[-1])
                img = background
            elif img.mode != 'RGB':
                img = img.convert('RGB')

            img.thumbnail(size)
            output = io.BytesIO()
            img.save(output, format=output_format, quality=quality, optimize=True)
            return output.getvalue()

    def get_image_gps_as_wkt(self,image_path: str):
        """
        Извлекает GPS-координаты из изображения и возвращает в формате WKT POINT.

        Args:
            image_path: Путь к файлу изображения

        Returns:
            Объект shapely.geometry.Point или None, если координаты не найдены

        Raises:
            ValueError: Если файл не является изображением или поврежден
        """
        try:
            with Image.open(image_path) as img:
                exif_data = img._getexif()

                if not exif_data:
                    return None

                # Получаем GPS теги
                gps_info = {}
                for tag_id, value in exif_data.items():
                    tag_name = TAGS.get(tag_id, tag_id)
                    if tag_name == "GPSInfo":
                        for gps_tag_id in value:
                            gps_tag_name = GPSTAGS.get(gps_tag_id, gps_tag_id)
                            gps_info[gps_tag_name] = value[gps_tag_id]

                if not gps_info:
                    return None

                # Извлекаем координаты
                lat = self._convert_to_degrees(gps_info.get('GPSLatitude'))
                lon = self._convert_to_degrees(gps_info.get('GPSLongitude'))

                if lat is None or lon is None:
                    return None

                # Учитываем полушарие
                if gps_info.get('GPSLatitudeRef') == 'S':
                    lat = -lat
                if gps_info.get('GPSLongitudeRef') == 'W':
                    lon = -lon

                # Создаем WKT POINT
                return wkt_loads(f"POINT ({lon} {lat})")

        except Exception as e:
            return  None

    @staticmethod
    def _convert_to_degrees(value):
        """Конвертирует GPS координаты в формате градусы/минуты/секунды в десятичные градусы."""
        if not value or not isinstance(value, tuple):
            return None

        degrees, minutes, seconds = value[0], value[1], value[2]
        return degrees + (minutes / 60.0) + (seconds / 3600.0)


    def upload_image(
            self,
            file_content: bytes,
            file_extension: str,
            allowed_extensions: list,
            thumbnail_size: tuple,
            thumbnail_quality: int,
            preview_size: tuple,
            preview_quality: int,
            full_size: tuple,
            full_quality: int
    ) -> dict:
        """Загрузка и обработка изображения."""
        try:
            # Проверка расширения файла
            if file_extension.lower() not in allowed_extensions:
                raise ValueError(
                    f"Unsupported file type. Allowed types: {allowed_extensions}"
                )

            # Создаем хеш имени файла
            file_hash = hashlib.sha256(file_content).hexdigest()
            date_prefix = datetime.now().strftime("%Y/%m")

            # Обрабатываем разные версии изображения
            versions = {
                'thumb': {
                    'size': thumbnail_size,
                    'quality': thumbnail_quality
                },
                'preview': {
                    'size': preview_size,
                    'quality': preview_quality
                },
                'full': {
                    'size': full_size,
                    'quality': full_quality
                }
            }

            paths = {}
            for version, params in versions.items():
                processed_image = self.process_image(
                    file_content,
                    params['size'],
                    params['quality']
                )

                path = f"{date_prefix}/{version}_{file_hash}.jpg"
                paths[version] = path

                self.minio_client.put_object(
                    self.bucket_name,
                    path,
                    io.BytesIO(processed_image),
                    len(processed_image),
                    content_type="image/jpeg"
                )

            return {
                "status": "success",
                "paths": paths
            }

        except Exception as e:
            logger.error(f"Upload failed: {str(e)}")
            raise


image_processor = ImageProcessor(
    minio_host= settings.MINIO_HOST ,
    minio_port=settings.MINIO_PORT,
    minio_access_key=settings.MINIO_ACCESS_KEY,
    minio_secret_key=settings.MINIO_SECRET_KEY,
    minio_bucket_name=settings.MINIO_BUCKET_NAME
)