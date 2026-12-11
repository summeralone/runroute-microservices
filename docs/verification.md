# Технический протокол проверки RunRoute

| Требование | Как проверить |
|---|---|
| Четыре бизнес-сервиса и отдельные базы | `docker compose ps -a`, папка Postman 00, тест отказа доступа Profile к БД Route |
| Три синхронных межсервисных взаимодействия | Group Run проверяет Route и Profile, создаёт и отзывает приглашение через Notification |
| Два асинхронных события | Подтверждение и отмена в `runroute.group-runs.v1`, потребление Notification |
| Работающий брокер и веб-интерфейс | Kafka healthcheck, `http://127.0.0.1:8081`, `runroute → Topics → runroute.group-runs.v1 → Messages` |
| Сага с компенсацией | HTTP и SQL-состояния в [сценариях](demo-scenarios.md), папки 05 и 07 |
| Idempotency-Key | Папка 03, повтор исходного запроса и конфликт с другим телом, конкурентные вызовы в Pytest |
| Недоступность и восстановление | Папка 06, ответы 200 → 503 Problem Details → 200 при остановке и запуске Route |
| Воспроизводимый запуск | Docker Compose, топики инициализирует `kafka-init`, фикстуры создают начальные данные |
| Контракты и тесты | OpenAPI, AsyncAPI, Redocly, Pytest, Newman |

## Наблюдавшиеся сообщения Kafka

11 декабря 2026 года интеграционная проверка прочитала следующие записи из топика и сопоставила их с HTTP-ответом, outbox и `processed_events` в PostgreSQL. Здесь показаны основные поля.

| Тип события | Kafka key и `payload.runId` | `eventId` | Результат |
|---|---|---|---|
| `group-run.confirmed` | `d6e904b2-fb89-480c-bb49-5e8fb8164134` | `643bb00d-894d-4d93-9657-2832f85cac81` | `CONFIRMED`, приглашение `VISIBLE` |
| `group-run.cancelled` | `ea9bee4d-01ef-4c89-b4f6-4c16d16a2f3c` | `c7a9f7a1-76d0-4cf9-a29c-ea98bd6a07d6` | `CANCELLED / INVITATION_TIMEOUT`, приглашение `CANCELLED` |

Полный JSON также содержит `correlationId`, `occurredAt`, `schemaVersion`, `payload.routeId`, `payload.inviteeId`, `payload.organizerId` и `payload.startsAt`. У отмены есть `payload.reason`. Эти записи видны в Kafbat в течение срока хранения. При повторном прогоне идентификаторы будут другими.

## Проверки 11 декабря 2026 года

`docker compose up -d --build --wait` завершился успешно. Pytest показал **10 passed**. Подтверждены открытие API Kafbat и доступность обоих топиков, совпадение Kafka key и идентификатора пробежки в HTTP и PostgreSQL, повторная публикация с тем же `eventId`, защита отменённого приглашения от позднего подтверждения сохранение данных после перезапуска и отправка сохранённой записи outbox после недоступности Kafka. Redocly валидировал четыре OpenAPI и AsyncAPI с предупреждениями об объявлении безопасности для локального Kafka и неиспользуемом унаследованном правиле.

Newman 6.2.1 выполнил 41 HTTP-запрос и 53 проверки без ошибок в семи папках. Три запроса папки 06 прошли отдельным прогоном и подтвердили 200 → 503 → 200 при реальной остановке и запуске Route. API вкладки Messages вернул сообщения обеих саг из этого прогона, включая `f9e4cd99-da4a-42b3-9852-97feff88902c` и `e1d4d187-fd27-45b4-bd2c-ba326f18fc7a`. Отдельная проверка папки Notification подтвердила отсутствие отменённой пробежки в списке.

## Изменённые и добавленные файлы

| Область | Файлы |
|---|---|
| Kafka | `docker-compose.yml`, `.env.example`, `requirements.txt`, `infra/init-kafka.sh`, `services/common/broker.py` |
| Сага и consumer | `services/group_run/saga.py`, `services/notification/app.py`, `api/lab4/asyncapi.yaml` |
| HTTP и проверки | `infra/nginx.conf`, `tests/test_live.py`, два файла `postman/RunRoute-*.json` |
| Документация | `LAB4.md`, `docs/verification.md`, `docs/EXPLAIN.md`, `docs/demo-scenarios.md` |
| Диаграммы и материалы ЛР №3 | `docs/lab4-*.drawio`, `docs/lab4-*.svg`, исходные диаграммы ЛР №3 сохранены |
| Исключения локальных файлов | `.gitignore`, `.dockerignore` |
