#!/bin/bash

echo "Cleaning Python cache files from all services..."

# Функция для очистки Python кеша
clean_python_cache() {
    local service_path=$1
    echo "Cleaning cache in $service_path"
    
    # Удаление всех __pycache__ директорий
    find "$service_path" -type d -name "__pycache__" -exec rm -rf {} +
    
    # Удаление .pyc файлов
    find "$service_path" -type f -name "*.pyc" -delete
    
    # Удаление .pyo файлов
    find "$service_path" -type f -name "*.pyo" -delete
    
    # Удаление .pyd файлов
    find "$service_path" -type f -name "*.pyd" -delete
}

# Очистка кеша в основном API
clean_python_cache "./backend/instamap-core-api"

# Очистка кеша в сервисе изображений
clean_python_cache "./backend/image-service"

echo "Cache files cleaned successfully!"