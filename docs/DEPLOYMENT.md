# Atelier MDM. Инструкция сетевого развёртывания

Версия системы 0.3.4. Редакция от 5 декабря 2026 г.

Контейнерная сборка и восстановление проверены на локальном Docker Desktop. Для проверки сетевой конфигурации с HTTPS, SMTP, MFA и ClamAV подготовьте отдельный стенд на Ubuntu.

## 1. Конфигурация

Сделайте отдельный checkout и отдельный `.env` через генератор. Не переносите demo DB и demo-пароли.

Измените:

```ini
DEBUG=0
REQUIRE_MFA=1
AV_REQUIRED=1
DOMAIN=atelier.example.org
CADDY_CONFIG=./infra/Caddyfile.prod
ALLOWED_HOSTS=atelier.example.org
CSRF_TRUSTED_ORIGINS=https://atelier.example.org
PUBLIC_BASE_URL=https://atelier.example.org
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=ваш.smtp.host
EMAIL_PORT=587
EMAIL_USE_TLS=1
EMAIL_HOST_USER=ваш_пользователь
EMAIL_HOST_PASSWORD=ваш_секрет
DEFAULT_FROM_EMAIL=Atelier <noreply@atelier.example.org>
DEMO_PASSWORD=
```

Секреты сгенерируйте заново; `MFA_ENCRYPTION_KEY` — отдельный Fernet-ключ. Его необходимо резервировать: потеря ключа делает TOTP-секреты нечитаемыми. Настройте DNS и откройте только 80/443. Не открывайте PostgreSQL, Redis, MinIO, ClamAV и gunicorn наружу.

В коде production запрещает отсутствие SMTP host / MFA encryption key и выключение AV / MFA. Caddy получает TLS-сертификат автоматически. Не ставьте приложение за произвольный proxy, передающий пользовательский X-Forwarded-Proto без перезаписи.

## 2. Запуск проверочного стенда

```sh
docker compose -f compose.yaml -f compose.prod.yaml --profile security build backend frontend storage storage-init
docker compose -f compose.yaml -f compose.prod.yaml --profile security up -d db redis storage storage-init clamav
docker compose -f compose.yaml -f compose.prod.yaml --profile security run --rm migrate
docker compose -f compose.yaml -f compose.prod.yaml --profile security up -d backend frontend worker beat gateway
docker compose exec backend python manage.py createsuperuser
docker compose exec backend python manage.py check --deploy
```

Проверьте активность ClamAV и обновление сигнатур; при недоступности сканера загрузка должна быть отклонена, а не пропущена. Первый запуск антивируса может занять несколько минут и требует памяти. Лимиты clamd StreamMaxLength/MaxScanSize необходимо согласовать с максимальным файлом 50 МБ; не считайте ошибку превышения лимита успешной проверкой.

У суперпользователя подтвердите email обычным flow, настройте TOTP в `/accounts/2fa/`, сохраните резервные коды вне сервера. На следующем входе используйте MFA. Принудительно назначать себе членство в tenant через staff-статус не требуется и не предусмотрено: организация создаётся по заявке.

## 3. Подтверждение почты и восстановление

После настройки SMTP зарегистрируйте тестовый аккаунт и подтвердите адрес кодом в том же браузере. Проверьте повторный вход, восстановление пароля по коду и вход с TOTP. Для существующего аккаунта, у которого нет пароля, используйте восстановление через его подтверждённый адрес. Если у аккаунта нет подтверждённой почты, до отключения прежнего способа входа согласуйте восстановление доступа с владельцем аккаунта.

## 4. Резервное копирование и восстановление

Для штатных локальных томов Compose используйте `infra/recovery.py` (Python 3.11+). Копия содержит логический архив PostgreSQL, полный остановленный том MinIO с версиями объектов и SHA-256 обоих файлов. Копирование требует окна обслуживания. Отключите сторонние записи в PostgreSQL, дождитесь завершения миграций и остановите приложение, фоновые задачи и MinIO. Нужен работающий PostgreSQL.

```sh
docker compose -p atelier-mdm -f compose.yaml -f compose.prod.yaml stop backend worker beat storage
python3 infra/recovery.py backup /mnt/recovery/atelier-2026-11-19 -p atelier-mdm -f compose.yaml -f compose.prod.yaml
python3 infra/recovery.py verify /mnt/recovery/atelier-2026-11-19
docker compose -p atelier-mdm -f compose.yaml -f compose.prod.yaml --profile security up -d backend worker beat
```

Возобновите работу приложения после попытки копирования, в том числе если она закончилась ошибкой. Используйте фактическое имя проекта и тот же набор compose-файлов, что и при запуске. Скопируйте резервную точку в закрытое зашифрованное хранилище вне основного узла. Дамп содержит рабочие данные, а архив MinIO включает внутренние метаданные. Манифест проверяет целостность, поэтому храните и передавайте его вместе с архивами через доверенный канал.

Для репетиции возьмите те же версии PostgreSQL и MinIO, отдельный проект и свежие тома. Сохраните в отдельном зашифрованном комплекте конфигурацию, ключ MFA и учётные данные S3 и MinIO. Они требуются для чтения восстановленных данных. Подставьте конфигурацию через локальный защищённый `.env`. Поднимите только PostgreSQL, затем восстановите оба хранилища:

```sh
docker compose -p atelier-restore up -d --wait db
python3 infra/recovery.py restore /mnt/recovery/atelier-2026-11-19 -p atelier-restore
docker compose -p atelier-restore up -d storage redis
docker compose -p atelier-restore run --rm --no-deps backend python manage.py check
```

Восстановление отклоняет исходный проект, непустую БД и непустой том. PostgreSQL восстанавливается одной транзакцией. Если восстановление прервалось после заполнения MinIO, для повторной попытки создайте новый пустой проект. Перед подключением пользователей проверьте вход MFA, права, публикации и контрольные суммы файлов. Команда рассчитана на доверенные архивы штатной установки с одним томом MinIO. Для внешнего S3 или распределённого MinIO используйте резервирование на стороне провайдера.

Репетиция 19.11.2026 восстановила отдельный PostgreSQL и MinIO без опубликованных портов. Совпали 5 мастер-записей, 3 экземпляра, 2 публикации, 2 заявки и 12 записей аудита. Все 3 файла открылись через хранилище приложения и совпали с SHA-256 в базе. Расписание, хранение вне узла и целевые RPO/RTO требуют отдельной настройки и замеров на реальном объёме.

## 5. Контроль работоспособности перед предоставлением доступа

- `pytest` на PostgreSQL 17; отдельный конкурентный тест двух выдач и пересекающихся резервов.
- Проверка запуска всех контейнеров и доступности внешних маршрутов. Сверка опубликованных портов.
- Негативные проверки tenant/collection/clearance, публикации/отзыва и прямых файловых URL.
- SMTP и все подключённые OAuth-провайдеры; TOTP, recovery и отзыв сеансов.
- ClamAV на EICAR и ошибке подключения; не сканируйте вредоносные файлы на публичной витрине.
- Проверка восстановления и доступности. Настройка контроля ошибок 5xx, времени ответа, свободного места и уведомлений.
- Выделенные роли БД для миграций и runtime без DDL/superuser; внешняя защита аудита. Сейчас Compose использует одну роль БД для простоты стенда.
- Пентест, нагрузочное тестирование, resource quotas организаций и хранилища, стоимость эксплуатации.

Для публичного доступа настройте внешнее ограничение частоты запросов и квоты. До публикации проверьте образы, выполните их сканирование и закрепите проверенные версии по дайджестам.
