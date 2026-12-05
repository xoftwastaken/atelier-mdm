# Atelier MDM. Справочник API

Версия системы 0.3.4. Редакция от 5 декабря 2026 г.

Все маршруты ниже начинаются с `/api/`, завершаются `/`. UUID обозначены `{org}`, `{id}`. Авторизация — Django session cookie; небезопасные запросы требуют `X-CSRFToken`. Сначала вызовите `GET session/`; вход и управление аккаунтом — `/accounts/` через django-allauth. Не храните пароль в JavaScript или localStorage.

Списки DRF возвращают `{count,next,previous,results}`; `?page=2`. Полные поля схемы смотрите в `backend/core/serializers.py` и моделях. Точный состав полей определяется серверными сериализаторами.

## Основные маршруты

| Маршрут | Действия |
|---|---|
| `session/` | GET: пользователь, CSRF, членства, разрешения, доступные провайдеры |
| `applications/` | GET свои / все для staff, POST заявка |
| `applications/{id}/review/` | POST решение staff, MFA |
| `orgs/{org}/collections/` | GET, POST; `{id}/` GET/PATCH |
| `orgs/{org}/capsules/`, `looks/`, `look-items/` | GET/POST, детали GET/PATCH; расширенная иерархия |
| `orgs/{org}/taxons/` | GET/POST/PATCH: category, material, location, condition |
| `orgs/{org}/fields/` | GET/POST/PATCH: string, number, boolean, date, enum |
| `orgs/{org}/items/` | GET с `q`, `state`; POST новая модель |
| `orgs/{org}/items/{id}/` | GET, PATCH с `version` |
| `orgs/{org}/items/{id}/workflow/{action}/` | POST submit / approve / reject / archive, `version`, `note` |
| `orgs/{org}/items/{id}/history/` | GET ревизии |
| `orgs/{org}/items/{id}/assets/` | GET материалы; POST multipart: kind, title, file, optional asset_id |
| `orgs/{org}/items/{id}/publish/` | POST явный снимок, выбор версий, MFA |
| `orgs/{org}/items/{id}/unpublish/` | POST снятие публикации |
| `orgs/{org}/items/duplicates/` | GET кандидаты в дубли, не автоматическое слияние |
| `orgs/{org}/items/{id}/merge/` | POST ручное слияние, MFA |
| `orgs/{org}/items/{id}/sources/` | GET/POST внешние идентификаторы source/key |
| `orgs/{org}/instances/` | GET/POST физические экземпляры |
| `orgs/{org}/instances/{id}/operations/{operation}/` | POST issue / return / move / service / retire, version, Idempotency-Key |
| `orgs/{org}/instances/{id}/reserve/` | POST интервал резерва |
| `orgs/{org}/instances/{id}/history/` | GET операции и резервы |
| `orgs/{org}/reservations/{id}/cancel/` | POST отмена резерва |
| `orgs/{org}/members/` | GET/PATCH членство |
| `orgs/{org}/invite/` | POST приглашение на подтверждённый email |
| `invitations/accept/` | POST token |
| `orgs/{org}/roles/` | GET/POST/PATCH настраиваемые роли |
| `orgs/{org}/assignments/` | POST назначение роли; `{id}/revoke/` POST отзыв |
| `orgs/{org}/assignments-list/` | GET назначения для администрирования |
| `orgs/{org}/audit/` | GET журнал, разрешение + MFA |
| `orgs/{org}/moderation/` | GET жалобы; POST решение |
| `orgs/{org}/import/` | POST CSV multipart, `collection`, `commit="true"` для записи, до 1000 строк / 2 МБ. Для повторной загрузки передайте `source` и добавьте столбец `external_id`. Ответ проверки содержит `created`, `updated`, `unchanged` и `preview`. Передайте `preview` при записи того же файла. |
| `orgs/{org}/export/` | GET CSV, разрешение + MFA |
| `files/{id}/` | GET закрытая версия файла, серверная проверка |
| `public/catalog/` | GET опубликованные снимки, поиск / страница |
| `public/catalog/{id}/` | GET карточка публикации |
| `public/catalog/{id}/like/`, `favorite/` | PUT установить / DELETE снять |
| `public/files/{id}/` | GET только опубликованная версия; `?download=1` требует разрешения автора |
| `public/comments/{id}/` | GET/POST комментарии публикации |
| `comments/{id}/` | PATCH свой / DELETE свой; POST жалоба |
| `public/follow/{id}/` | PUT/DELETE подписка на коллекцию |
| `notifications/` | GET уведомления / POST прочитано |

## Пример создания и обновления

```json
{"collection":"UUID","code":"MD-0042","title":"Жакет","category":"UUID","clearance":1,"data":{}}
```

```json
{"version":1,"data":{"description":"Описание","color":"Чёрный","custom":{"silhouette":"Прямой"}}}
```

Форма PATCH заменяет переданный объект `data`, поэтому клиент должен сохранять другие нужные атрибуты. Конфликт версии возвращает 409; клиент перечитывает запись и предлагает повторить действие, а не молча перезаписывает чужие изменения.

Фото загружается multipart отдельно. Перед `submit` заполните обязательные поля и загрузите валидное фото. `approve` должен выполнить другой пользователь с достаточными правами. Клиентские кнопки — только удобство; разрешение каждой операции проверяется сервером.

Для повторного запроса выдачи используйте **тот же** `Idempotency-Key` и тот же payload. Для другой операции — новый ключ. Не рассчитывайте на SQLite при параллельных операциях: подтверждение корректности блокировок требует PostgreSQL.

Публичные API не возвращают текущий внутренний черновик: они читают отдельный опубликованный снимок. Опубликованный GLB доступен браузеру для просмотра даже при отключённой кнопке скачивания; это не DRM.
