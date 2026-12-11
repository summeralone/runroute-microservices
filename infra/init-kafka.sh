#!/bin/sh
set -eu

for topic in runroute.group-runs.v1 runroute.group-runs.invalid.v1; do
  /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --create --if-not-exists \
    --topic "$topic" --partitions 1 --replication-factor 1 --config retention.ms=604800000
done
