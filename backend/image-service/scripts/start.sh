#!/bin/bash

# Ожидание доступности MinIO
echo "Waiting for MinIO..."
timeout=30
counter=0
while ! curl -s "http://minio:9000/minio/health/live" > /dev/null; do
    counter=$((counter + 1))
    if [ $counter -gt $timeout ]; then
        echo "Error: MinIO did not become available in time"
        exit 1
    fi
    echo -n "."
    sleep 1
done
echo "MinIO is available"

# Запуск приложения
echo "Starting Image Service..."
uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload