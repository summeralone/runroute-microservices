import json
import os

from confluent_kafka import Consumer, Producer

TOPIC = "runroute.group-runs.v1"
DEAD_LETTER_TOPIC = "runroute.group-runs.invalid.v1"
GROUP = "runroute-notification-v1"
CONFIRMED = "group-run.confirmed"
CANCELLED = "group-run.cancelled"


def producer():
    return Producer({
        "bootstrap.servers": os.environ["KAFKA_BOOTSTRAP_SERVERS"],
        "enable.idempotence": True,
        "acks": "all",
        "message.timeout.ms": 5000,
    })


def consumer():
    return Consumer({
        "bootstrap.servers": os.environ["KAFKA_BOOTSTRAP_SERVERS"],
        "group.id": GROUP,
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
        "enable.auto.offset.store": False,
    })


def send(client, topic, key, value):
    deliveries = []
    client.produce(topic, key=key, value=json.dumps(value),
                   on_delivery=lambda error, message: deliveries.append((error, message)))
    if client.flush(6) or not deliveries:
        raise TimeoutError(f"Delivery to {topic} was not confirmed")
    error, message = deliveries[0]
    if error is not None:
        raise RuntimeError(f"Kafka delivery to {topic} failed: {error}")
    return message.partition(), message.offset()


def publish(client, event):
    return send(client, TOPIC, event["payload"]["runId"], event)


def quarantine(client, message):
    return send(client, DEAD_LETTER_TOPIC, message.key(), {
        "topic": message.topic(),
        "partition": message.partition(),
        "offset": message.offset(),
        "value": message.value().decode("utf-8", errors="replace") if message.value() else None,
    })
