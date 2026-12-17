#!/bin/sh
# Резервная копия PostgreSQL/TimescaleDB: полная физическая копия + архив WAL для восстановления на момент времени.
#   backup.sh base <db|dwh>   базовая копия сервера PGHOST (pg_basebackup -X stream), проверка, ротация
#   backup.sh models          докопирование артефактов моделей (файлы неизменяемы, имя = UUID)
# Переменные: PGHOST PGPORT PGUSER PGPASSWORD, BACKUP_ROOT (/backups), WAL_DIR (/wal-<имя>), BACKUP_KEEP (7), MODELS_DIR (/models)
set -eu
BACKUP_ROOT=${BACKUP_ROOT:-/backups}
BACKUP_KEEP=${BACKUP_KEEP:-7}

base() {
    name=$1
    wal_dir=${WAL_DIR:-/wal-$name}
    root=$BACKUP_ROOT/$name/base
    stamp=$(date -u +%Y%m%dT%H%M%SZ)
    mkdir -p "$root"
    pg_basebackup -D "$root/$stamp.partial" -Fp -X stream -c fast -l "ffs-$name-$stamp" --no-password
    pg_verifybackup -q "$root/$stamp.partial"
    mv "$root/$stamp.partial" "$root/$stamp"
    echo "$(date -u +%FT%TZ) base backup $name: $stamp ok"
    # ротация: оставляем BACKUP_KEEP последних копий, WAL старше самой старой оставшейся удаляем
    kept=$(ls -1 "$root" | grep -E '^[0-9]{8}T[0-9]{6}Z$' | sort | tail -n "$BACKUP_KEEP")
    for d in $(ls -1 "$root" | grep -E '^[0-9]{8}T[0-9]{6}Z$'); do
        echo "$kept" | grep -qx "$d" || { rm -rf "$root/$d"; echo "removed old backup $d"; }
    done
    oldest=$(echo "$kept" | head -n 1)
    first_wal=$(sed -n 's/^START WAL LOCATION: .*(file \(.*\))$/\1/p' "$root/$oldest/backup_label")
    [ -n "$first_wal" ] && pg_archivecleanup "$wal_dir" "$first_wal"
}

models() {
    src=${MODELS_DIR:-/models}
    mkdir -p "$BACKUP_ROOT/models"
    cp -an "$src"/. "$BACKUP_ROOT/models"/ 2>/dev/null || true
}

case "${1:-}" in
    base) base "${2:?укажите db или dwh}" ;;
    models) models ;;
    *) echo "usage: backup.sh base <db|dwh> | models" >&2; exit 2 ;;
esac
