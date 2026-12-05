# Atelier MDM

Atelier MDM — система управления мастер-данными моделей одежды и учёта физических изделий модного дома.

## Локальный запуск

**Требования:** Python 3.8 или новее, Docker с Linux-контейнерами и Docker Compose 2.24.4 или новее. Для первой сборки нужен интернет.

1. Запустите Docker. [Установка Docker](https://docs.docker.com/get-docker/) · [Установка Python](https://www.python.org/downloads/)
2. Скачайте и полностью распакуйте [atelier-mdm-team.zip](https://github.com/xoftwastaken/atelier-mdm/releases/download/v0.3.4/atelier-mdm-team.zip). Если проект уже клонирован, используйте его папку.
3. **Windows** — дважды щёлкните `START-ATELIER.bat`. **macOS и Linux** — из папки проекта выполните:
   ```sh
   python3 infra/team_local.py --open
   ```
4. Дождитесь сообщения `Atelier MDM is ready`. Откроются Workspace и Mailpit. Если браузер не открыл вкладки, используйте адреса из консоли. Порты по умолчанию — 8082 для сайта и 8026 для Mailpit. При конфликте скрипт выбирает свободные порты.

### Первый вход

Войдите как `owner@atelier.test`. Пароль находится в строке `DEMO_PASSWORD` файла `.env.team`, который создаётся при первом запуске. Для просмотра витрины используйте `visitor@atelier.test`, для согласования — `reviewer@atelier.test`, для панели управления сайтом — `siteadmin@atelier.test`.

Для проверки регистрации создайте новый аккаунт и введите в форме код из Mailpit. Для демонстрации каталога найдите черновик `SHOW-001`, для складского учёта — изделие `INV-0001`. [Сценарий контрольного прогона](docs/DEMO-SCRIPT.md)

### Проверка, остановка и повторный запуск

Команды выполняются из папки проекта. В Windows используйте `py -3` вместо `python3` или `python`, если он установлен без Windows Launcher.

| Действие | Команда |
|---|---|
| Проверить Workspace, каталог и Mailpit | `python3 infra/team_local.py check` |
| Посмотреть журналы | `python3 infra/team_local.py logs` |
| Остановить сервисы с сохранением данных | `python3 infra/team_local.py stop` |
| Запустить без сети после первой сборки | Windows — `.\START-ATELIER.bat --offline`. macOS и Linux — `python3 infra/team_local.py --open --offline`. |

Порядок обновления, выбор портов вручную и действия при ошибках описаны в [руководстве администратора](docs/ADMIN-GUIDE.md). Для публичного сервера используется [инструкция сетевого развёртывания](docs/DEPLOYMENT.md).

## Возможности

- **Мастер-каталог** — коллекции, капсулы, образы, карточки моделей, справочники, импорт и экспорт CSV, история версий и объединение дублей.
- **Согласование и витрина** — проверка готовности, утверждение и публикация выбранных фотографий, 3D-моделей GLB и документов PDF.
- **Складской учёт** — инвентарные номера, QR-этикетки, заявки, бронирование, выдача, возврат и выгрузка остатков.
- **Совместная работа** — роли по организации или коллекции, допуски, приглашения, аудит и переписка с модным домом.

## Документация

- [Руководство пользователя](docs/USER-GUIDE.md) и [руководство администратора](docs/ADMIN-GUIDE.md).
- [Ведомость документов](docs/DOCUMENTATION.md) и [комплект сдачи с файлами Word](https://github.com/xoftwastaken/atelier-mdm/releases/download/v0.3.4/atelier-mdm-0.3.4-pilot-docs.zip).
- [Описание архитектуры](docs/ARCHITECTURE.md) и [справочник API](docs/API.md).

## Разработка

```sh
git clone https://github.com/xoftwastaken/atelier-mdm.git
cd atelier-mdm
```

Запустите клонированный проект по инструкции выше. Интерфейс на Next.js и TypeScript находится в `frontend/src`, серверная логика Django — в `backend/core`. Система использует PostgreSQL, MinIO, Redis, Celery и Caddy.

После правок запустите проект обычным способом, чтобы Docker пересобрал изменённые образы. Данные и настройки локальной установки сохраняются в Docker-томах и файле `.env.team`. [Автоматические проверки](https://github.com/xoftwastaken/atelier-mdm/actions)
