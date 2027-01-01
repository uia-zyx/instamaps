# InstaMaps

**Фотографии, места и истории на одной карте.**

InstaMaps — фотосообщество с геопривязкой: публикуйте фотографии, исследуйте ленту и карту, находите публикации по тексту и тегам, общайтесь и управляйте профилем.

![Rust](https://img.shields.io/badge/backend-Rust-CE422B?logo=rust&logoColor=white) ![Vue](https://img.shields.io/badge/frontend-Vue_3-42b883?logo=vuedotjs&logoColor=white) ![PostGIS](https://img.shields.io/badge/data-PostGIS-336791?logo=postgresql&logoColor=white) ![Kafka](https://img.shields.io/badge/events-Kafka-222?logo=apachekafka) ![Celery](https://img.shields.io/badge/tasks-Celery-37814a?logo=celery&logoColor=white)

## Интерфейс

<p align="center">
  <img src="docs/screenshots/desktop-feed.webp" alt="Лента InstaMaps на компьютере" width="72%"/>
  <img src="docs/screenshots/mobile-feed.webp" alt="Лента InstaMaps на телефоне" width="23%"/>
</p>

<p align="center">
  <img src="docs/screenshots/desktop-messenger.webp" alt="Реальный мессенджер InstaMaps" width="72%"/>
  <img src="docs/screenshots/mobile-messenger.webp" alt="Мобильные сообщения" width="23%"/>
</p>

[Галерея всех 17 экранов](docs/screenshots/README.md) · Снимки реального интерфейса из зелёного CI, с синтетическими тестовыми данными.

## Возможности

Фотоцентричная тёмная тема Photo Map с элементами Liquid Glass, светлая тема, адаптивная навигация, обложка профиля, карта фотографий и галерея.

- Лента фотографий, создание и редактирование публикаций, черновики, поиск и теги.
- Интерактивная карта MapLibre и пространственная фильтрация PostGIS.
- Профиль, регистрация, вход, комментарии и лайки; права доступа проверяются сервером.
- Подписки и приватные закладки, редактирование и удаление собственных комментариев.
- Личные беседы: история, ответы, редактирование, удаление, отметки прочтения и WebSocket-уведомления с восстановлением истории.
- Redis-кэш публичной ленты с транзакционной инвалидацией; личные сообщения, черновики и персонализация не кэшируются.
- Отдельная обработка событий и фоновых задач, мониторинг API и инфраструктуры, опциональная распределённая трассировка OpenTelemetry → Tempo.
- Docker Compose для локального запуска, Helm для Kubernetes, адаптивный интерфейс для компьютера и телефона.

## Быстрый запуск

Нужны Docker Engine / Docker Desktop с Compose v2 и Python 3 для генерации локальной конфигурации.

```bash
git clone https://github.com/uia-zyx/instamaps.git
cd instamaps
python3 infra/setup-env.py
docker compose up -d --build --wait
```

Windows PowerShell: если команда `python3` отсутствует, используйте `py -3 infra/setup-env.py`.

Откройте **http://127.0.0.1:8080**. Зарегистрируйте локальный аккаунт и создайте первую публикацию. Docker запускает постоянные volumes, поэтому повторное выполнение `up` сохраняет новые данные.

### Метрики

```bash
docker compose --profile monitoring up -d --build --wait
```

- Grafana: http://127.0.0.1:3000 (локальные данные входа задаются `.env`).
- Prometheus: http://127.0.0.1:9090.
- Проверка сервиса: `curl http://127.0.0.1:8080/health/ready`.

Укажите `VITE_MAP_STYLE_URL` в `.env` и пересоберите frontend, чтобы использовать свой MapLibre Style JSON. Это клиентская настройка, не храните в ней закрытые API-ключи.

Внутренние сервисы базы, брокеров и worker не публикуются наружу. Настройки `.env` не коммитятся. Профиль предназначен для разработки; перед публикацией в интернете настройте HTTPS, секреты, ограничения доступа и резервные копии.

## Архитектура

```mermaid
flowchart LR
  V[Vue / MapLibre] --> N[Nginx]
  N --> A[Rust API / Axum]
  A --> P[(PostGIS)]
  A --> M[(Media)]
  P --> O[Outbox]
  O --> K[Kafka]
  K --> D[Dispatcher]
  D --> R[(Redis)]
  R --> C[Celery]
  C --> P
  C --> M
  A -. metrics .-> S[Prometheus / Grafana]
  C -. metrics .-> S
```

[Подробная архитектура](docs/architecture.md) · [Социальная платформа](docs/modern-platform.md) · [Кэш](docs/cache.md) · [Миграция старой версии](docs/legacy-migration.md) · [Helm chart](deploy/helm/instamaps)

| Компонент | Назначение |
| --- | --- |
| Rust / Axum / SQLx | REST API, авторизация, геопоиск, права доступа, медиа |
| Vue 3 / MapLibre GL JS | Интерфейс, лента, поиск, карта, профиль |
| PostgreSQL / PostGIS | Данные пользователей и публикаций, пространственные индексы |
| Kafka / outbox | Надёжная асинхронная доставка событий |
| Celery / Redis | Фоновая обработка, повторные попытки, отдельный Redis-кэш |
| WebSocket / PostgreSQL LISTEN | Уведомления о сообщениях и синхронизация истории |
| Helm / Kubernetes | Манифесты развёртывания, реплики, probes, политики |
| Prometheus / Grafana | Метрики, состояние и диагностика сервисов |
| OpenTelemetry / Tempo | Опциональные трассы HTTP → outbox → Kafka → Celery, без содержимого сообщений |

## Мониторинг и распределённые трассы

По умолчанию экспорт трасс отключён. Для локальной диагностики:

```bash
OTEL_TRACES_ENABLED=1 docker compose --profile monitoring up -d --build --wait
```

Grafana: <http://127.0.0.1:3000>. Tempo: <http://127.0.0.1:3200>. Порты сбора данных не публикуются наружу. [Настройка, безопасность и ограничения](infra/README.md#distributed-traces-opt-in-local-monitoring-profile).

## Проверки

```bash
# На отдельном локальном тестовом экземпляре!
python3 tests/integration_smoke.py
python3 tests/load_smoke.py
python3 tests/social_smoke.py
python3 tests/engagement_smoke.py
python3 tests/cache_smoke.py
```

GitHub Actions проверяет Helm lint/template и строит Docker-образы и поднимает реальный стек, проверяет API/права доступа/медиа/PostGIS, выполнение фоновых задач и браузерные сценарии. Нагрузочный smoke фиксирует измеренные времена ответа, не обещает максимальную производительность production.

## Совместимость и ограничения

Старая Python-архитектура, исходные миграции и макеты сохранены в ветке [archive/legacy-python-20270101](https://github.com/uia-zyx/instamaps/tree/archive/legacy-python-20270101) и удалены из активного дерева; в новом Compose они не запускаются. Новый экземпляр не удаляет старые volumes и не переносит автоматически личные фотографии. См. инструкцию миграции выше. Для текстового поиска используются реальные поля публикаций; это не подтверждение работы визуальной нейросети. Карта зависит от настроенного источника картографической подложки и его условий использования; внешний источник не обязателен для текстовой ленты.
