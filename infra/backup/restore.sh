#!/bin/sh
# Восстановление сервера из базовой копии и архива WAL.
#   restore.sh pg <db|dwh> <каталог_данных> [latest | 'YYYY-MM-DD HH:MM:SS' (UTC)]
#   restore.sh models <каталог_моделей>
# Каталог данных должен быть пустым (или задайте FORCE=1: содержимое будет удалено).
# После выполнения запустите PostgreSQL на этом каталоге: он сам доиграет WAL и перейдёт в обычный режим.
set -eu
BACKUP_ROOT=${BACKUP_ROOT:-/backups}

pg() {
    name=$1; target=$2; when=${3:-latest}
    wal_dir=${WAL_DIR:-/wal-$name}
    root=$BACKUP_ROOT/$name/base
    if [ -n "$(ls -A "$target" 2>/dev/null)" ]; then
        [ "${FORCE:-0}" = 1 ] || { echo "Каталог $target не пуст. Остановите сервер и задайте FORCE=1." >&2; exit 1; }
        find "$target" -mindepth 1 -delete
    fi
    if [ "$when" = latest ]; then
        pick=$(ls -1 "$root" | grep -E '^[0-9]{8}T[0-9]{6}Z$' | sort | tail -n 1)
    else
        limit=$(echo "$when" | tr -dc '0-9' | cut -c1-14)
        pick=$(ls -1 "$root" | grep -E '^[0-9]{8}T[0-9]{6}Z$' | sort | while read -r d; do
            [ "$(echo "$d" | tr -dc '0-9' | cut -c1-14)" -le "$limit" ] && echo "$d"; done | tail -n 1)
    fi
    [ -n "$pick" ] || { echo "Нет базовой копии, подходящей к моменту $when" >&2; exit 1; }
    echo "Базовая копия: $pick"
    cp -a "$root/$pick/." "$target/"
    chmod 700 "$target"
    # копия, снятая с ранее восстановленного сервера, несёт старые параметры восстановления: убираем их
    touch "$target/postgresql.auto.conf"
    sed -i -E '/^(restore_command|recovery_target[a-z_]*)[[:space:]]*=/d' "$target/postgresql.auto.conf"
    {
        echo "restore_command = 'cp $wal_dir/%f \"%p\"'"
        [ "$when" = latest ] || echo "recovery_target_time = '$when+00'"
        echo "recovery_target_action = 'promote'"
    } >> "$target/postgresql.auto.conf"
    touch "$target/recovery.signal"
    echo "Готово. Запустите PostgreSQL на $target."
}

models() {
    mkdir -p "$1"
    cp -a "$BACKUP_ROOT/models"/. "$1"/
    echo "Артефакты моделей восстановлены: $(ls "$1" | wc -l) файлов"
}

case "${1:-}" in
    pg) pg "${2:?db или dwh}" "${3:?каталог данных}" "${4:-latest}" ;;
    models) models "${2:?каталог моделей}" ;;
    *) echo "usage: restore.sh pg <db|dwh> <dir> [latest|'YYYY-MM-DD HH:MM:SS'] | models <dir>" >&2; exit 2 ;;
esac
