#!/bin/sh
# Цикл резервного копирования для контейнера backup.
# BACKUP_INTERVAL_HOURS: период базовых копий (по умолчанию 24), MODELS_INTERVAL_MIN: период докопирования моделей (5).
set -u
interval=$(( ${BACKUP_INTERVAL_HOURS:-24} * 3600 ))
models_every=$(( ${MODELS_INTERVAL_MIN:-5} * 60 ))
last=0
while true; do
    now=$(date +%s)
    if [ $((now - last)) -ge "$interval" ]; then
        ok=1
        PGHOST=db PGPASSWORD=${PGPASSWORD:-ffs} PGUSER=ffs /backup/backup.sh base db || ok=0
        PGHOST=dwh PGPASSWORD=${PGPASSWORD:-ffs} PGUSER=ffs /backup/backup.sh base dwh || ok=0
        [ "$ok" = 1 ] && last=$now || echo "$(date -u +%FT%TZ) ОШИБКА резервного копирования, повтор через 5 минут" >&2
    fi
    /backup/backup.sh models || true
    sleep "$models_every"
done
