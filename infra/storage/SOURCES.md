# MinIO: воспроизводимая сборка исходников

- **minio**: `RELEASE.2025-10-15T17-29-55Z`
  - commit: `9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a`
  - архив: https://codeload.github.com/minio/minio/tar.gz/9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a
  - SHA-256: `45521908307306e925c98d629e1c17d78c8b72b6ee242b1bfb1409f7d8ee5841`
- **mc**: `RELEASE.2025-08-13T08-35-41Z`
  - commit: `7394ce0dd2a80935aded936b09fa12cbb3cb8096`
  - архив: https://codeload.github.com/minio/mc/tar.gz/7394ce0dd2a80935aded936b09fa12cbb3cb8096
  - SHA-256: `95cd293c7119f16921a6dc515a1fb74a2227f19fd994b9c8b770a154e802ac44`

Исходники получены из официальных репозиториев `minio/minio` и `minio/mc`. При загрузке Docker проверяет SHA-256 архива. LICENSE и CREDITS копируются в `/licenses/` образа. MinIO и mc — сторонние компоненты под AGPL-3.0; полный текст лицензии и исходники доступны по закреплённым адресам выше. Перед распространением производных сборок учитывайте условия лицензии.

Сборка использует публичные базовые образы `golang:1.26-bookworm` и `debian:bookworm-slim`, а не недоступные `minio/minio` / `minio/mc`. Нужен доступ к Docker Hub (для базовых образов), codeload.github.com и Go module proxy. Первая сборка сервера может занять несколько минут и заметный объём диска. В build-stage ограничен параллелизм компиляции (`-p 2`). Кеш Go сохраняется BuildKit.

Это закреплённые опубликованные версии upstream, а не обещание отсутствия уязвимостей. Для production нужны отдельные проверка CVE собранных бинарников, политика обновления и приёмка. Сборка без upstream release-ldflags может показывать DEVELOPMENT в выводе `--version`; идентичность исходников определяют закреплённый commit и checksum, а не эта строка.
