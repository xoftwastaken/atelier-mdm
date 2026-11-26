# Обновление на 0.2.0

Подробная инструкция, назначение администраторов и ограничения: `docs/ITERATION-02.md`.

1. Сделайте резервную копию БД и файлов.
2. Сохраните свой `.env`. Замените исходники. Не запускайте `init_env.py` заново; не удаляйте Docker volumes.
3. Из корня:

```sh
docker compose stop backend frontend worker beat
docker compose build backend frontend
docker compose run --rm migrate
docker compose up -d backend frontend worker beat gateway
```

4. Назначьте существующему сотруднику платформы права (замените email):

```sh
docker compose exec backend python manage.py platform_role admin@example.org administrator
```

После входа с MFA при включённом REQUIRE_MFA откройте `/platform` либо «Управление сайтом» в левой панели. Роли организации не дают этих прав автоматически. Для локального демо можно повторить `seed_demo`: owner получит права платформы без сброса пароля.

**Новый интерфейс и базовая модерация — не завершение production gate.** Проверки целевого PostgreSQL, полного стека, внешних сервисов, нагрузки, восстановления и безопасности ещё обязательны.
