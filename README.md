<p align="center">
  <img src="docs/brand/hero.svg" width="100%" alt="InstaMaps — у каждого места есть история"/>
</p>

<h1 align="center">InstaMaps</h1>
<p align="center"><strong>Фотографии, места и истории на одной карте.</strong></p>
<p align="center">
  A photo-first social platform with an interactive map, real-time messaging and personal galleries.
</p>

<p align="center">
  <img alt="Rust" src="https://img.shields.io/badge/Rust-Axum-CE422B?logo=rust&logoColor=white"/>
  <img alt="Vue 3" src="https://img.shields.io/badge/Vue_3-TypeScript-42b883?logo=vuedotjs&logoColor=white"/>
  <img alt="PostGIS" src="https://img.shields.io/badge/PostgreSQL-PostGIS-336791?logo=postgresql&logoColor=white"/>
  <img alt="Kafka" src="https://img.shields.io/badge/Kafka-events-252525?logo=apachekafka"/>
  <img alt="Docker" src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white"/>
  <img alt="Kubernetes" src="https://img.shields.io/badge/Kubernetes-Helm-326CE5?logo=kubernetes&logoColor=white"/>
</p>

<p align="center">
  <a href="#быстрый-запуск">Быстрый запуск</a> ·
  <a href="#интерфейс">Интерфейс</a> ·
  <a href="#архитектура">Архитектура</a> ·
  <a href="docs/screenshots/README.md">Галерея</a> ·
  <a href="mobile/README.md">Android / iOS</a> ·
  <a href="https://github.com/uia-zyx/instamaps/actions">CI</a>
</p>

## Интерфейс

Фотографии на первом плане, карта с превью мест, адаптивная лента и полноценные личные беседы. Единая визуальная система с элементами Liquid Glass.

<p align="center">
  <img src="docs/screenshots/desktop-feed.webp" alt="Лента InstaMaps на компьютере" width="72%"/>
  <img src="docs/screenshots/mobile-feed.webp" alt="Лента InstaMaps на телефоне" width="23%"/>
</p>

| Карта мест | Профиль и галерея |
| :---: | :---: |
| <img src="docs/screenshots/desktop-map.webp" alt="Карта фотографий" width="100%"/> | <img src="docs/screenshots/desktop-profile.webp" alt="Профиль с картой и галереей" width="100%"/> |

<p align="center">
  <img src="docs/screenshots/desktop-messenger.webp" alt="Мессенджер InstaMaps" width="72%"/>
  <img src="docs/screenshots/mobile-messenger.webp" alt="Мобильные сообщения" width="23%"/>
</p>

| Глобус с фотоотметками | Карта с наклоном и выбранным местом |
| :---: | :---: |
| <img src="docs/screenshots/desktop-3d-globe-local-tile-fixture.webp" alt="Нативный глобус MapLibre с фотоотметкой" width="100%"/> | <img src="docs/screenshots/desktop-3d-photo-location-local-tile-fixture.webp" alt="Нативная 3D камера MapLibre и фотографии" width="100%"/> |

<p align="center">
  <a href="docs/screenshots/README.md"><strong>Все экраны: лента, карта, 3D, профиль, поиск, публикации и чат →</strong></a>
</p>

Скриншоты реального приложения из [Docker/Chromium CI](https://github.com/uia-zyx/instamaps/actions/runs/53125576337) и [проверки нативного 3D](https://github.com/uia-zyx/instamaps/actions/runs/53128772320). Предыдущая версия UI, API и трассировки полностью прошла [CI](https://github.com/uia-zyx/instamaps/actions/runs/53130215470); состояние новых проверок смотрите в [Actions](https://github.com/uia-zyx/instamaps/actions). Данные и фотографии-иллюстрации тестовые; сетка карты используется в офлайн-проверке без внешних картографических запросов.

## Возможности

Фотоцентричная тёмная тема Photo Map с элементами Liquid Glass, светлая тема, адаптивная навигация, обложка профиля, карта фотографий и галерея. Полноэкранный просмотр фотографий с клавиатурой, увеличением и поддержкой телефона, а также нативный видеоплеер.

- Фото и видео в одной публикации: до 10 файлов, перетаскивание, предпросмотр, изменение порядка, реальный прогресс загрузки, отмена и повтор отдельных файлов. JPEG/PNG/WebP до 16 МиБ, MP4/WebM до 64 МиБ и 2 минут. Загрузка отдаёт статус фоновой задачи: Kafka/Celery обрабатывают JPEG/MP4 и превью вне HTTP-запроса, поддерживается повтор и продолжение опроса. [Контракт фоновой обработки и лимиты](docs/async-media.md). [Сравнение кодеков JPEG/WebP/AVIF и H.264/VP9/AV1](docs/performance/media-codec/report.md). Геометка обязательна для публикации; черновики можно сохранять без неё.
- Личные и открытые альбомы: группировка публикаций по местам и темам, добавление из редактора и галереи, управление видимостью без удаления фотографий и видео.
- Многоязычный поиск публикаций, людей и открытых альбомов: русский/английский полнотекстовый поиск, ранжирование, поддержка опечаток и фильтры по типу медиа, тегам, датам, категории и координатам. Поисковый текст передаётся в теле запроса и не сохраняется в истории URL. Это лексический поиск, не нейросеть распознавания изображений.
- Хранение медиа через приватный шлюз: локальный volume по умолчанию, опционально несколько S3-совместимых хранилищ с устойчивыми идентификаторами; старые объекты продолжают читаться из исходного места.
- Панорамы 360°: явно выбранные автором геопривязанные equirectangular-изображения 2:1, до 8192×4096, быстрое плоское превью и интерактивный WebGL-просмотр с жестами, масштабированием и клавиатурой.
- Интерактивная карта MapLibre с режимами 2D и 3D-глобус, фотоотметками и пространственной фильтрацией PostGIS. Опциональный нативный рельеф из настроенного DEM.
- Профиль, регистрация, вход, комментарии, лайки и шесть эмодзи-реакций в ленте, публикации и прямо на карте; агрегаты публичны, персональные реакции доступны только самому пользователю.
- Подписки, персональная лента подписок, приватные закладки, редактирование и удаление собственных комментариев. Центр уведомлений о подписках, лайках и комментариях с непрочитанным счётчиком.
- Личные беседы: история, ответы, редактирование, удаление, отметки прочтения, поиск внутри диалога с переходом к контексту, настоящие синхронизируемые реакции и WebSocket-уведомления с восстановлением истории. Круглые видеосообщения с записью камеры и микрофона, предпросмотром и приватной отдачей только участникам (до 60 секунд и 32 МиБ).
- Redis-кэш публичной ленты с транзакционной инвалидацией; личные сообщения, черновики и персонализация не кэшируются.
- Отдельная обработка событий и фоновых задач; 37 панелей Grafana для API, WebSocket, Redis, PostgreSQL, Kafka/Celery и health, отдельные 12 панелей Kubernetes при наличии kube-state-metrics, опциональная трассировка OpenTelemetry → Tempo.
- [Android и iOS](mobile/README.md): общая Vue SPA упакована в Capacitor с локальными ассетами, нативной навигацией, HTTPS API и разрешениями камеры/микрофона. Android debug APK собирается CI; iOS unsigned simulator проверяется на стандартном macOS runner при push в main публичного репозитория; для приватного репозитория доступен только явный ручной запуск. Никаких публикаций в App Store или Google Play без подписи и отдельного процесса.
- Docker Compose для локального запуска, Helm для Kubernetes: профиль нескольких реплик, RWX-хранилище, CPU HPA, PodDisruptionBudget, распределение по узлам и расчёт бюджета соединений с PostgreSQL. [Настройка и условия нагрузки](deploy/helm/instamaps/README.md#multi-replica-rollout-and-acceptance). Реальные пределы производительности зависят от кластера.
- Пустые состояния ленты, поиска, профиля, карты, альбомов и чата объясняют следующий шаг; ошибки не подменяют данные.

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

### Хранилище фото и видео

Обычный запуск сохраняет медиа в локальном volume и не требует дополнительных серверов. Чтобы направлять новые загрузки в отдельное приватное S3-совместимое хранилище, задайте `MEDIA_STORES_JSON` и `MEDIA_DEFAULT_STORE` в локальном `.env`, а секреты держите в отдельном игнорируемом файле `.env.media`. Каждый объект запоминает своё хранилище; смена значения по умолчанию не переносит существующие файлы. Автоматического распределения, репликации или failover между бакетами пока нет. [Настройка и ограничения](docs/media-storage.md).

### Метрики

```bash
docker compose --profile monitoring up -d --build --wait
```

- Grafana: http://127.0.0.1:3000 (локальные данные входа задаются `.env`).
- Prometheus: http://127.0.0.1:9090.
- Проверка сервиса: `curl http://127.0.0.1:8080/health/ready`.

Укажите `VITE_MAP_STYLE_URL` в `.env` и пересоберите frontend, чтобы использовать свой MapLibre Style JSON. Это клиентская настройка, не храните в ней закрытые API-ключи.

### 3D-карта и рельеф

На основной карте доступны плоская карта и настоящий глобус MapLibre GL с фотоотметками. Угол наклона и поворот регулируются; при возврате в 2D восстанавливается предыдущая камера. При отсутствии WebGL остаётся резервная координатная сетка. Для рельефа нужен собственный публичный CORS-совместимый источник raster-dem. Он используется отдельно от глобуса в наклонной проекции Mercator (ограничение версии MapLibre).

| Параметр сборки frontend | Значение |
|---|---|
| `VITE_MAP_TERRAIN_URL` | URL TileJSON или шаблон тайлов `{z}/{x}/{y}` |
| `VITE_MAP_TERRAIN_ATTRIBUTION` | Обязательное указание источника DEM |
| `VITE_MAP_TERRAIN_ENCODING` | `mapbox` (по умолчанию) или `terrarium` |
| `VITE_MAP_TERRAIN_MAXZOOM` | Максимальный зум источника, по умолчанию 14 |
| `VITE_MAP_TERRAIN_TILE_SIZE` | 256 (по умолчанию) или 512 |

Укажите параметры в `.env`, затем выполните `docker compose up -d --build frontend`. Без URL рельефа приложение не загружает никакой сторонний DEM. Координаты фото берутся из настоящих геометок; рельеф не генерирует фиктивные здания. Параметры публичны в браузере — не вставляйте секреты, используйте источник с подходящей лицензией.


Внутренние сервисы базы, брокеров и worker не публикуются наружу. Настройки `.env` не коммитятся. Профиль предназначен для разработки; перед публикацией в интернете настройте HTTPS, секреты, ограничения доступа и резервные копии.

## Архитектура

```mermaid
flowchart LR
  U["Браузер · Vue / MapLibre"] --> N["Nginx · gateway"]
  N -->|"REST / WebSocket"| A["Rust · Axum"]
  A --> P[("PostgreSQL / PostGIS")]
  A --> M[("Media storage")]
  A --> RC[("Redis · feed cache")]
  P --> O["Transactional outbox"]
  O --> PUB["Publisher"]
  PUB --> K["Kafka"]
  K --> D["Dispatcher"]
  D --> RB[("Redis · task broker")]
  RB --> C["Celery"]
  C --> P
  C --> M
  A -. metrics .-> S["Prometheus"]
  C -. metrics .-> S
  A -. OTLP .-> T["OTel Collector"]
  PUB -. OTLP .-> T
  D -. OTLP .-> T
  C -. OTLP .-> T
  T --> TT["Tempo"]
  S --> G["Grafana"]
  TT --> G
```

[Подробная архитектура](docs/architecture.md) · [Социальная платформа](docs/modern-platform.md) · [Медиа](docs/media-video.md) · [Хранилища](docs/media-storage.md) · [Поиск](docs/intelligent-search.md) · [Кэш](docs/cache.md) · [Миграция старой версии](docs/legacy-migration.md) · [Helm chart](deploy/helm/instamaps)

| Компонент | Назначение |
| --- | --- |
| Rust / Axum / SQLx | REST API, авторизация, геопоиск, права доступа, медиа |
| Vue 3 / MapLibre GL JS | Интерфейс, лента, фото/видео, альбомы, поиск, карта, профиль |
| S3-совместимый API / локальное хранилище | Приватные файлы и превью; доступ только через API |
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
python3 tests/intelligent_search_smoke.py
# Только на отдельном disposable экземпляре, тест перезапускает API/worker:
INSTAMAPS_STORAGE_SMOKE=1 python3 tests/media_storage_smoke.py
```

GitHub Actions проверяет Helm lint/template и строит Docker-образы и поднимает реальный стек, проверяет API/права доступа/медиа/PostGIS, выполнение фоновых задач и браузерные сценарии. Нагрузочный smoke фиксирует измеренные времена ответа, не обещает максимальную производительность production. [Диагностика SQL-планов](docs/performance/feed-sql-benchmark.md) использует отдельный PostGIS с синтетическими данными; [измеренные результаты](docs/performance/feed-sql-results-20270101.md).

## Совместимость и ограничения

Старая Python-архитектура, исходные миграции и макеты сохранены в ветке [archive/legacy-python-20270101](https://github.com/uia-zyx/instamaps/tree/archive/legacy-python-20270101) и удалены из активного дерева; в новом Compose они не запускаются. Новый экземпляр не удаляет старые volumes и не переносит автоматически личные фотографии. См. инструкцию миграции выше. Поиск использует реальные поля публикаций, профилей и альбомов; не использует внешние ИИ-модели или распознавание изображений. Распределённое хранение требует собственного операционного контроля бакетов, резервных копий и доступности. Карта зависит от настроенного источника картографической подложки и его условий использования; внешний источник не обязателен для текстовой ленты.
