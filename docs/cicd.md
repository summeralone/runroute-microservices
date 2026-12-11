# CI/CD RunRoute

GitHub Actions запускает проверки в репозитории и публикует контейнеры в GitHub Container Registry (GHCR). Один workflow обслуживает Profile, Route, Group Run и Notification. Запуски создаются при push в main и при открытии или обновлении Pull Request в main.

| Этап | Действие |
|---|---|
| Build | Устанавливает зависимости, проверяет их совместимость и синтаксис модулей Python. |
| Test | Запускает модульные тесты Pytest. Любое падение блокирует сборку образов. |
| Package | Собирает четыре Dockerfile в параллельной матрице. Для main сохраняет собранные Docker-образы как артефакты запуска. |
| Publish | После завершения всей матрицы загружает те же образы из артефактов и отправляет их в GHCR. |

Кэш pip привязан к файлам зависимостей, кэш слоёв Docker разделён по сервисам. Публикация доступна только при push в main. Встроенный `GITHUB_TOKEN` получает право `packages: write` только в задании Publish. Тег образа имеет вид `sha-<полный SHA коммита>`.

## Проверка

Откройте [запуски CI/CD](https://github.com/summeralone/runroute-microservices/actions/workflows/ci-cd.yml). Выберите запуск и проверьте результаты Build, Test, четырёх заданий Package и Publish. Локально выполните `python -m pip install -r requirements-test.txt`, `python -m pytest -q tests/test_unit.py` и `docker compose build`.

[Конфигурация GitHub Actions](../.github/workflows/ci-cd.yml) · [Документация GitHub о публикации Docker-образов](https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images).
