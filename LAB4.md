# RunRoute · Лабораторная работа №4

RunRoute хранит профили и каталог маршрутов, планирует совместные пробежки и доставляет приглашения. ЛР №4 реализует REST API и сагу с использованием Apache Kafka.

![Контейнеры RunRoute](docs/lab4-architecture.svg)

## Запуск

В PowerShell из каталога с `docker-compose.yml` при запущенном Docker Desktop:

```powershell
docker compose up -d --build --wait
docker compose ps -a
Invoke-RestMethod http://127.0.0.1:8080/health
```

| Сервис Compose | Назначение |
|---|---|
| `gateway` | Nginx и публичный API на `http://127.0.0.1:8080` |
| `profile` | Профиль и предпочтения |
| `route` | Каталог и демонстрационный предварительный маршрут |
| `group-run` | Совместные пробежки, координатор саги и outbox |
| `notification` | Приглашения и обработка событий Kafka |
| `postgres` | Четыре изолированные базы с отдельными ролями |
| `kafka` | Apache Kafka 4.1.1 в KRaft, данные в постоянном томе |
| `kafka-init` | Создаёт два топика и завершается с кодом 0 |
| `kafka-ui` | Kafbat UI v1.4.2 на `http://127.0.0.1:8081` |

Восемь долгоживущих контейнеров должны быть `healthy`. Видимые с хоста порты привязаны к loopback. Порты можно изменить через `GATEWAY_PORT` и `KAFKA_UI_PORT` в локальном `.env`. Пример параметров находится в `.env.example`.

```powershell
# Проверить отказ и восстановление Route
docker compose stop route
docker compose up -d --wait route

# Остановить всю систему с сохранением томов
docker compose stop
```

| Сервис | Остановка | Запуск с ожиданием готовности |
|---|---|---|
| Profile | `docker compose stop profile` | `docker compose up -d --wait profile` |
| Route | `docker compose stop route` | `docker compose up -d --wait route` |
| Group Run | `docker compose stop group-run` | `docker compose up -d --wait group-run` |
| Notification | `docker compose stop notification` | `docker compose up -d --wait notification` |

Для установки нового порта API измените также `baseUrl` в окружении Postman.

## Postman

Импортируйте [коллекцию v2.1](postman/RunRoute-Lab4.postman_collection.json) и [окружение](postman/RunRoute-Local.postman_environment.json), выберите **RunRoute Local**. Для сквозного успеха достаточно запустить папку **05. Successful Saga + Kafka**. Postman генерирует дату и ключ и переносит `runId` в последующие запросы. Для ручного ожидания установите `autoPoll=false` и повторяйте GET до финального статуса. Для чтения приглашения в папке 04 сначала выполните 03. После папки 07 список также проверяет отсутствие отменённой пробежки. Запросы папки 06 запускаются по одному с переключением состояния Route.

Сбой после записи черновика включается только явно. После запуска в этом режиме используйте папку **07. Failed Saga + Compensation**.

```powershell
$env:DEMO_FAILURES = '1'
docker compose up -d --wait
# После проверки верните обычную конфигурацию
Remove-Item Env:DEMO_FAILURES -ErrorAction SilentlyContinue
docker compose up -d --wait
```

## Сага и Kafka

Group Run синхронно проверяет маршрут и двух пользователей через Route и Profile, затем создаёт черновик через внутренний PUT Notification. При сбое после записи черновика он вызывает компенсирующий DELETE. Route также запрашивает профиль для предварительного расчёта. Итоговый статус пробежки и событие outbox записываются одним коммитом. Издатель ждёт подтверждения Kafka, прежде чем пометить запись отправленной.

| Топик | Назначение |
|---|---|
| `runroute.group-runs.v1` | События `group-run.confirmed` и `group-run.cancelled`. Ключ Kafka и `payload.runId` совпадают. |
| `runroute.group-runs.invalid.v1` | Карантин некорректных записей с исходными topic, partition, offset и телом. |

Notification работает в группе `runroute-notification-v1` и коммитит offset после транзакции PostgreSQL. `eventId` защищает от дублирования. `CANCELLED` у приглашения терминален, поэтому позднее подтверждение его не восстанавливает. Записи остаются в Kafka 7 дней и видны в Kafbat после обработки. Сценарии и проверки данных описаны [отдельно](docs/demo-scenarios.md).

Публичные OpenAPI-пути и форматы ошибок сохранены. Контракты реализации находятся в `api/lab4/`: [Profile](api/lab4/profile-service.yaml), [Route](api/lab4/route-service.yaml), [Group Run](api/lab4/group-run-service.yaml) и [Notification](api/lab4/notification-service.yaml). [AsyncAPI](api/lab4/asyncapi.yaml) описывает один Kafka-топик, UUID-ключ и два прежних формата событий. Предварительный расчёт использует заглушку, которая возвращает две точки и `simulated: true`. Учебная авторизация использует статические демонстрационные Bearer-токены.

## Проверки

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-test.txt
$env:DEMO_FAILURES = '1'
docker compose up -d --build --wait
$env:RUNROUTE_LIVE = '1'
.venv/Scripts/python -m pytest -q -s
npm.cmd ci
npx.cmd --no-install redocly lint api/lab4/route-service.yaml api/lab4/profile-service.yaml api/lab4/group-run-service.yaml api/lab4/notification-service.yaml api/lab4/asyncapi.yaml --config redocly.yaml
```

Интеграционные тесты создают записи, временно останавливают Route и перезапускают несколько контейнеров проекта. Без `RUNROUTE_LIVE=1` выполняются модульные тесты. Проверка отдельной папки через Newman:

```powershell
npm.cmd exec --yes --package=newman@6.2.1 -- newman run postman/RunRoute-Lab4.postman_collection.json -e postman/RunRoute-Local.postman_environment.json --folder "05. Successful Saga + Kafka" --timeout-script 30000
```

Результаты, ограничения и сопоставление проверок приведены в [техническом протоколе](docs/verification.md). [Устройство реализации](docs/EXPLAIN.md) описывает блокировки, таблицы и сценарии восстановления. Исходники находятся в `services/`, контейнерная конфигурация в `docker-compose.yml` и `infra/`, автоматизированные проверки в `tests/`.

Kafka здесь одноброкерная, аутентификация Kafka не настроена, веб-интерфейс доступен только локально и работает в режиме чтения. Долгий сбой PostgreSQL оставляет offset на последней успешной записи. Некорректное событие отправляется в карантин. Валидное подтверждение без черновика повторяется до устранения причины и в однопартиционном топике задерживает следующие записи.

Использованные руководства. [Apache Kafka Docker](https://github.com/apache/kafka/blob/trunk/docs/getting-started/docker.md) · [Kafbat UI KRaft](https://ui.docs.kafbat.io/configuration/complex-configuration-examples/kraft-mode-%2B-multiple-brokers).
