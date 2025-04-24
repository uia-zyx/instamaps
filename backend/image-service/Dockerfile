FROM python:3.11-slim

WORKDIR /app

# Установка системных зависимостей
RUN apt-get update && apt-get install -y \
    gcc \
    curl \
    libmagic1 \
    libjpeg-dev \
    libpng-dev \
    libwebp-dev \
    && rm -rf /var/lib/apt/lists/*

# Очистка кеша pip и __pycache__
RUN find / -type d -name __pycache__ -exec rm -r {} + 2>/dev/null || true && \
    find / -type f -name "*.pyc" -delete

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Делаем скрипты исполняемыми
RUN chmod +x /app/scripts/start.sh

# Создаем директорию для временных файлов
RUN mkdir -p /app/tmp && \
    chmod 777 /app/tmp

ENV PYTHONPATH=/app \
    PYTHONUNBUFFERED=1 \
    TMPDIR=/app/tmp

CMD ["/app/scripts/start.sh"]