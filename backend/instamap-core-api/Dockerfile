FROM python:3.11-slim

WORKDIR /app

# Установка системных зависимостей
RUN apt-get update && apt-get install -y \
    gcc \
    libpq-dev \
    curl \
    netcat-traditional \
    postgresql-client \
    && rm -rf /var/lib/apt/lists/*

# Очистка кеша pip и __pycache__
RUN find / -type d -name __pycache__ -exec rm -r {} + 2>/dev/null || true && \
    find / -type f -name "*.pyc" -delete

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Делаем скрипты исполняемыми
RUN chmod +x /app/scripts/start.sh

ENV PYTHONPATH=/app \
    PYTHONUNBUFFERED=1

CMD ["/app/scripts/start.sh"]