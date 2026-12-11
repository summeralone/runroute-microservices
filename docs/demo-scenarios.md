# Демонстрация RunRoute

Команды выполняются из корня репозитория в PowerShell. Тестовые запросы сохраняют новые пробежки в локальной базе. Для повторной демонстрации скрипт генерирует новые UUID и берёт завтрашнюю дату.

```powershell
$env:DEMO_FAILURES = '1'
docker compose up -d --build --wait
docker compose ps
.venv/Scripts/python postman/demo.py --with-failure
```

Команда установки Python-зависимостей есть в [инструкции ЛР №4](../LAB4.md). При обычном запуске пропустите установку `DEMO_FAILURES` и аргумент `--with-failure`. Событие и компенсация проверяются отдельно от HTTP-скрипта через живые тесты.

## Исходные данные

| Роль | Bearer-токен | Идентификатор |
|---|---|---|
| Организатор | `demo-organizer` | `00000000-0000-4000-8000-000000000002` |
| Получатель | `demo-invitee` | `00000000-0000-4000-8000-000000000003` |
| Администратор каталога | `demo-admin` | `00000000-0000-4000-8000-000000000008` |

Исходный маршрут имеет ID `00000000-0000-4000-8000-000000000001`. По умолчанию оба профиля активны. До первого запроса строки для новой операции отсутствуют. На повторных запусках старые строки сохраняются и различаются по `runId`.

## Успешная сага

| Шаг | Запрос или сообщение | Результат и состояние |
|---|---|---|
| 1 | Организатор отправляет `POST /api/v1/group-runs` через Nginx. Передаёт UUID в `Idempotency-Key` и JSON с `routeId`, `inviteeId`, `startsAt`. | Group Run возвращает `202` с `id` и `PENDING`. В его БД появляются пробежка, операция и сохранённый ответ. |
| 2 | Group Run отправляет `GET /internal/v1/routes/{routeId}` в Route. Дважды вызывает `GET /internal/v1/profiles/{userId}` в Profile. | Три ответа `200` с `active: true`. Каталог и профили читаются. |
| 3 | Group Run отправляет `PUT /internal/v1/invitations/{runId}` в Notification с данными будущего приглашения. | `200 DRAFT`. Notification фиксирует строку приглашения. Получатель пока не видит её. |
| 4 | Group Run фиксирует `CONFIRMED` и событие `group-run.confirmed` в одной транзакции. Фоновый издатель отправляет событие в Kafka. | Notification переводит черновик в `VISIBLE`, сохраняет `eventId` и фиксирует Kafka offset после коммита. |
| 5 | Организатор запрашивает `GET /api/v1/group-runs/{runId}`. Получатель запрашивает `GET /api/v1/invitations/{runId}`. | Оба ответа `200`, со статусами `CONFIRMED` и `VISIBLE`. |

## Сбой после фиксации черновика

| Шаг | Запрос или сообщение | Результат и состояние |
|---|---|---|
| 1 | Новый `POST /api/v1/group-runs` с новым UUID в `Idempotency-Key` и заголовком `X-Demo-Failure: after-draft`. | `202 PENDING` и новый `runId`. |
| 2 | Group Run вызывает Route и Profile, затем `PUT /internal/v1/invitations/{runId}`. | Каталог и профили проходят проверку. Notification фиксирует `DRAFT` и откладывает ответ на 2,5 секунды. Все три вызова превышают таймаут HTTPX в 2 секунды. |
| 3 | Group Run обновляет пробежку, фиксирует `group-run.cancelled` в outbox и вызывает `DELETE /internal/v1/invitations/{runId}`. | Пробежка получает `CANCELLED` и `reason: INVITATION_TIMEOUT`. DELETE фиксирует `CANCELLED` для приглашения и отвечает `204`. |
| 4 | Group Run публикует событие отмены после первой попытки DELETE. Notification обрабатывает его. | Состояние приглашения остаётся `CANCELLED`. Повторный DELETE безопасен. Если первый DELETE не удался, воркер повторяет его, а событие также может завершить отзыв. |
| 5 | Организатор читает пробежку, получатель запрашивает приглашение. | `200 CANCELLED` и `404 application/problem+json`. Повтор исходного POST возвращает первоначальный `202 PENDING` с тем же ID. Изменённое тело с тем же ключом получает `409`. |

## Проверка строк PostgreSQL и журналов

Подставьте ID, напечатанный скриптом. Журнал Notification подтверждает вызов DELETE отдельно от обработки события Kafka.

Успех проверяется папкой Postman 05, отмена папкой 07. В Kafka UI на `http://127.0.0.1:8081` откройте кластер runroute, топик `runroute.group-runs.v1` и вкладку Messages. Сопоставьте ключ Kafka, `payload.runId` и `id` из ответа POST. `eventType` различает подтверждение и отмену. Срок хранения записей составляет 7 дней.

```powershell
$runId = 'вставить UUID из вывода'
docker compose exec -T postgres psql -U postgres -d group_run -c "select id, data from group_runs where id='$runId';"
docker compose exec -T postgres psql -U postgres -d group_run -c "select id, data from saga_operations where id='$runId';"
docker compose exec -T postgres psql -U postgres -d group_run -c "select id, data from outbox_messages where data->'event'->>'correlationId'='$runId';"
docker compose exec -T postgres psql -U postgres -d notification -c "select id, data from invitations where id='$runId';"
docker compose exec -T postgres psql -U postgres -d notification -c "select id, data from processed_events where data->>'runId'='$runId';"
docker compose logs group-run notification | Select-String $runId
```

Чтобы автоматически поймать кратковременный `DRAFT` и вывести три записи до компенсации и после неё, используйте `pytest -q -s tests/test_live.py -k compensation` с включённым `RUNROUTE_LIVE=1`. Переключение обратно в обычный режим пересоздаёт только контейнеры с изменившейся конфигурацией.

```powershell
Remove-Item Env:DEMO_FAILURES -ErrorAction SilentlyContinue
docker compose up -d --wait
```
