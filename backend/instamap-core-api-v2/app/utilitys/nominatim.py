import httpx

from app.config import settings


async def get_place_info_from_coordinates(coordinate: str) -> str | None:
    try:
        # Преобразуем WKT координаты "POINT(lon lat)" в отдельные значения
        lon_lat = coordinate.replace("POINT(", "").replace(")", "").split()
        if len(lon_lat) != 2:
            return None
        lon, lat = lon_lat

        async with httpx.AsyncClient() as client:
            response = await client.get(
                settings.NOMINATIM_API +"/reverse",
                params={
                    "format": "json",
                    "lat": lat,
                    "lon": lon,
                    "zoom": 10,
                    "addressdetails": 1
                },
                headers={"User-Agent": "YourAppName/1.0"}
            )
            if response.status_code == 200:
                data = response.json()
                print(data)
                return data.get("name")
    except Exception:
        return None