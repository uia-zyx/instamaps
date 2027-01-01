# Галерея интерфейса InstaMaps

Реальные снимки Chromium из [успешного Docker CI №6](https://github.com/uia-zyx/instamaps/actions/runs/53125576337), исходный коммит `0d2b9403d6e1370d1888a6a3dec8623bda945e5b`. Desktop 1440×1000, mobile 390×844. Изображения WebP без потерь, проверены на пиксельное совпадение с исходными PNG. Фотографии-иллюстрации и аккаунты синтетические; сетка карты используется только при офлайн CI, чтобы не создавать нагрузку на внешний картографический сервис.

| Экран | Компьютер | Телефон |
|---|---|---|
| Лента | [1440×1000](desktop-feed.webp) | [390×844](mobile-feed.webp) |
| Вход | [1440×1000](desktop-login.webp) | [390×844](mobile-login.webp) |
| Карта | [1440×1000](desktop-map.webp) | [390×844](mobile-map.webp) |
| Сообщения | [1440×1000](desktop-messenger.webp) | [390×844](mobile-messenger.webp) |
| Публикация | [1440×1000](desktop-post.webp) | [390×844](mobile-post.webp) |
| Профиль | [1440×1000](desktop-profile.webp) | [390×844](mobile-profile.webp) |
| Новая публикация | [1440×1000](desktop-publish.webp) | [390×844](mobile-publish.webp) |
| Поиск | [1440×1000](desktop-search.webp) | [390×844](mobile-search.webp) |

[Созданная через интерфейс публикация](desktop-published-from-ui.webp)

## Нативный 3D WebGL

Снимки из реальной браузерной проверки [CI №11](https://github.com/uia-zyx/instamaps/actions/runs/53128772320), коммит `308d2e7a612e0a406936bff9d0dd130bf74d8d11`. Данные получены из фактической тестовой базы через Rust API; локальная растровая сетка в тесте заменяет публичные запросы тайлов. Оба изображения — настоящий рендер MapLibre, не макет. Стадия проверки глобуса прошла; отдельная стадия трассировки в том запуске не прошла.

- [Обзор 3D-глобуса с фотоотметками](desktop-3d-globe-local-tile-fixture.webp)
- [Выбранное место, наклон и поворот 3D-камеры](desktop-3d-photo-location-local-tile-fixture.webp)

[Вернуться к проекту](../../README.md)
