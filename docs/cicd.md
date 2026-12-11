# CI/CD RunRoute

GitHub Actions запускает проверки в репозитории и публикует контейнеры в GitHub Container Registry (GHCR). Один workflow обслуживает Profile, Route, Group Run и Notification. Запуски создаются при push в main и при открытии или обновлении Pull Request в main.

| Этап | Действие |
|---|---|
| Build | Устанавливает зависимости, проверяет их совместимость и синтаксис модулей Python. |
| Test | Запускает модульные тесты Pytest. Любое падение блокирует сборку образов. |
| Package | Собирает четыре Dockerfile в параллельной матрице. Для main сохраняет собранные Docker-образы как артефакты запуска. |
| Publish | После завершения всей матрицы загружает те же образы из артефактов отправляет их в GHCR и читает манифесты опубликованных тегов из реестра. |
| Deploy | Временное окружение Docker Compose на раннере. Загружает образы коммита из GHCR, проверяет API через Nginx и успешную сагу, затем удаляет контейнеры, сети и временные тома. |

Кэш pip привязан к файлам зависимостей, кэш слоёв Docker разделён по сервисам. Публикация доступна только при push в main. Встроенный `GITHUB_TOKEN` получает право `packages: write` только в задании Publish. Тег образа имеет вид `sha-<полный SHA коммита>`.

## Тестовое развёртывание

Deploy запускается только при push в main после Publish и получает `contents: read` и `packages: read`. Файл [docker-compose.deploy.yml](../docker-compose.deploy.yml) подставляет четыре образа GHCR с тегом SHA текущего коммита и убирает конфигурацию сборки. Compose загружает образы и ждёт готовности Nginx, PostgreSQL, Kafka и четырёх сервисов. Kafbat UI включается отдельным профилем при необходимости.

Скрипт `postman/demo.py` проверяет здоровье Gateway, профиль, каталог, пробежки, приглашения и переходы `CONFIRMED` и `VISIBLE` после обработки события Kafka. При ошибке workflow выводит журналы контейнеров. Compose-проект с уникальным именем существует только в рамках задания. Очистка его контейнеров, сетей и томов выполняется и после ошибки.

## Проверка

Откройте [запуски CI/CD](https://github.com/summeralone/runroute-microservices/actions/workflows/ci-cd.yml). Выберите запуск и проверьте результаты Build, Test, четырёх заданий Package, затем Publish и Deploy. Локально выполните `python -m pip install -r requirements-test.txt`, `python -m pytest -q tests/test_unit.py` и `docker compose build`.

[Конфигурация GitHub Actions](../.github/workflows/ci-cd.yml) · [Документация GitHub о публикации Docker-образов](https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images).

## Результаты пайплайна с Deploy

- [Успешный прогон](https://github.com/summeralone/runroute-microservices/actions/runs/48901603243) завершил Build, Test, четыре задания Package, Publish и Deploy. [Журнал Deploy](https://github.com/summeralone/runroute-microservices/actions/runs/48901603243/job/150394459360) подтверждает загрузку четырёх образов с тегом `sha-371d370ec146316806a9f5a17067808ced3095a3` из GHCR и удаление временных контейнеров, сетей и обоих томов.
- [Неуспешный прогон](https://github.com/summeralone/runroute-microservices/actions/runs/48901661115) прошёл Build и остановился на Test. [Журнал теста](https://github.com/summeralone/runroute-microservices/actions/runs/48901661115/job/150394062221) показывает `1 failed, 5 passed`. Тест сравнил фактический `WALK` с намеренно указанным ожиданием `RUN`. Package, Publish и Deploy пропущены, [Pull Request](https://github.com/summeralone/runroute-microservices/pull/2) закрыт без слияния.

Подтверждённые результаты smoke-тестов:

| Запрос | Результат |
|---|---|
| `GET /health` | `200 OK` |
| `GET /api/v1/profiles/me` | `200 OK`, демонстрационный профиль |
| `GET /api/v1/routes` | `200 OK`, каталог |
| `POST /api/v1/group-runs` | `202 Accepted`, повтор вернул тот же результат, изменение тела с тем же ключом получило `409 Conflict` |
| `GET /api/v1/group-runs` | `200 OK`, созданная пробежка в статусе `CONFIRMED` |
| `GET /api/v1/invitations` | `200 OK`, приглашение в статусе `VISIBLE` |

## Первые прогоны CI/CD


- [Успешный запуск в main](https://github.com/summeralone/runroute-microservices/actions/runs/48898491062) установил зависимости, выполнил шесть модульных тестов и собрал четыре образа. [Журнал публикации](https://github.com/summeralone/runroute-microservices/actions/runs/48898491062/job/150383696386) содержит подтверждённые GHCR дайджесты.
- [Неуспешный запуск Pull Request](https://github.com/summeralone/runroute-microservices/actions/runs/48898553285) прошёл Build и остановился на Test. Тест маршрута ожидал `RUN` для профиля с предпочтением `WALK`. [Журнал Test](https://github.com/summeralone/runroute-microservices/actions/runs/48898553285/job/150383439538) зафиксировал `1 failed, 5 passed`. Задания Package и Publish пропущены, [Pull Request](https://github.com/summeralone/runroute-microservices/pull/1) закрыт без слияния.

Опубликованный тег первого успешного прогона — `sha-e351121d8ebc13cb81a37b6fc704ca5dde2e6365`.

| Сервис | GitHub Packages |
|---|---|
| Profile | [runroute-microservices-profile](https://github.com/users/summeralone/packages/container/package/runroute-microservices-profile) |
| Route | [runroute-microservices-route](https://github.com/users/summeralone/packages/container/package/runroute-microservices-route) |
| Group Run | [runroute-microservices-group-run](https://github.com/users/summeralone/packages/container/package/runroute-microservices-group-run) |
| Notification | [runroute-microservices-notification](https://github.com/users/summeralone/packages/container/package/runroute-microservices-notification) |

### Снимки первых прогонов

![Успешный запуск с публикацией образов](ci-success.jpg)

![Неуспешный запуск с ошибкой модульного теста](ci-failure.jpg)
