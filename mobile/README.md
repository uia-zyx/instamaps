# InstaMaps Android и iOS

Одно приложение на Vue/TypeScript, встроенное в настоящие нативные проекты
Android и iOS через Capacitor 8.7.2. WebView загружает локальный собранный SPA,
а не внешний сайт. Сервер, Rust API, Kafka, PostgreSQL и обработка медиа
остаются общими. Это не отдельная переписанная реализация на Kotlin/Swift.

## Подготовка

- Node.js ≥22 (рекомендуется 24) и npm.
- Android Studio 2025.2.1+, JDK 21, Android SDK 36. Поддержка Android 7.0/API 24+.
- iOS: macOS, Xcode 26+, iOS 15+. Swift Package Manager, CocoaPods не нужен.
- Работающий HTTPS-шлюз InstaMaps с доверенным TLS-сертификатом, доступный
  телефону. В серверном окружении задать `INSTAMAPS_NATIVE_CLIENTS=1`.
  Шлюз должен пропускать API, WebSocket и авторизованное медиа.
  CORS разрешает только точные native origins `https://localhost`
  (Android) и `capacitor://localhost` (iOS). Bearer-запросы без cookies.
  Не отключайте TLS/ATS или проверку сертификатов ради отладки.

Из корня репозитория:

```sh
npm ci --prefix frontend
npm ci --prefix mobile
cd mobile
export VITE_API_URL=https://maps.example.org
npm run check
npm run sync:android
npm run open:android
```

В Windows вместо `export`:

```powershell
$env:VITE_API_URL = "https://maps.example.org"
npm run sync:android
npm run open:android
```

Замените примеры адресов реальным HTTPS origin без пути/запроса; localhost
и HTTP отвергаются. HTTPS API-конфигурация попадает в сборку клиента и не
является секретом. Никаких ключей доступа в Vite env.

Android APK (отладочный):

```sh
cd android
./gradlew :app:assembleDebug
```

В Windows `.\gradlew.bat :app:assembleDebug`.
Артефакт: `android/app/build/outputs/apk/debug/app-debug.apk`.
Подписанный AAB создаётся через Android Studio с собственным защищённым ключом.

На Mac, из `mobile`:

```sh
npm run sync:ios
npm run open:ios
```

В Xcode выберите устройство, свою команду и подпись. Для проверки сборки
без подписи и без Apple Developer:

```sh
xcodebuild -project ios/App/App.xcodeproj -scheme App -configuration Debug \
  -sdk iphonesimulator -destination 'generic/platform=iOS Simulator' \
  CODE_SIGNING_ALLOWED=NO build
```

## Медиа и безопасность

Камера и микрофон запрашиваются через системные разрешения при использовании
соответствующей функции. Android не запрашивает доступ ко всему хранилищу;
iOS может открыть системный выбор фото. Запись видео зависит от поддержки
WebView, устройства и разрешений, предусмотрен выбор файла. Токены используют
текущий механизм SPA: это не Secure Enclave/Keychain; отдельное защищённое
хранилище не заявляется. Нет фоновой записи, push-уведомлений или обхода TLS.

Веб-сборка не меняет обычный `frontend/dist`; native сборка использует
`mobile/www`, а `cap sync` переносит её в платформенные проекты.
Проекты и Gradle wrapper включены в Git; зависимости, сгенерированный
бандл, подписи и секреты исключены. Иконки и экран запуска используют
существующий SVG-логотип InstaMaps. При необходимости их можно обновить
скриптом `scripts/generate-icons.py` (Inkscape и Pillow).

## CI

Workflow **Native mobile builds** проверяет реальные Android debug сборки
при изменениях SPA/native исходников. По умолчанию тестовый адрес
`instamaps.invalid` заведомо не подключается к серверу: такой APK проверяет
сборку, не представляет работающий production-клиент. Для своего сервера
запустите workflow вручную с HTTPS origin или соберите локально. iOS simulator проверяется автоматически при push в main публичного репозитория
на стандартном macOS runner. Для приватного репозитория запуск только вручную
с опцией `build_ios` (учитывайте условия тарификации GitHub). Подпись, магазины приложений и тесты на физическом
телефоне требуют соответствующих устройств/аккаунтов; CI их не имитирует.
