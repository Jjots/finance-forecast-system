#!/usr/bin/env bash
# Пробное восстановление без Docker: поднимает временный кластер PostgreSQL, делает копию, "портит" данные,
# восстанавливает на момент времени и после аварийного останова, измеряет потери и время.
# Запуск от обычного пользователя (не root) с установленным PostgreSQL:
#   PGBIN=/usr/lib/postgresql/16/bin WORK=/opt/pgbk ARCHIVE_TIMEOUT=60 tools/backup_drill.sh
set -euo pipefail
PGBIN=${PGBIN:-/usr/lib/postgresql/16/bin}; WORK=${WORK:-/tmp/pgbk}; ARCHIVE_TIMEOUT=${ARCHIVE_TIMEOUT:-60}
HERE=$(cd "$(dirname "$0")/../infra/backup" && pwd)
export PATH=$PGBIN:$PATH PGUSER=ffs PGPASSWORD=ffs PGHOST=127.0.0.1 PGPORT=5433
export BACKUP_ROOT=$WORK/backups WAL_DIR=$WORK/wal BACKUP_KEEP=3
P=$WORK/primary; R=$WORK/replica
now() { date +%s.%N; }
ok() { echo "PASS  $*"; }; bad() { echo "FAIL  $*"; FAILED=1; }; FAILED=0
sql() { psql -X -qAt -d ffs_main -c "$1"; }
start() { # $1 dir, $2 port
  mkdir -p "$WORK/sock"; find "$WORK/sock" -type f -delete
  pg_ctl -D "$1" -w -l "$WORK/$(basename "$1").log" -o "-p $2 -c unix_socket_directories=$WORK/sock -c listen_addresses=127.0.0.1 -c wal_level=replica -c archive_mode=on \
-c 'archive_command=test ! -f $WAL_DIR/%f && cp %p $WAL_DIR/%f' -c archive_timeout=$ARCHIVE_TIMEOUT -c max_wal_senders=5 -c hot_standby=on" start >/dev/null
}
pkill -u "$(id -u)" postgres 2>/dev/null || true; sleep 1
mkdir -p "$WORK"; find "$WORK" -mindepth 1 -delete; mkdir -p "$WORK/wal" "$BACKUP_ROOT"
initdb -D "$P" -U ffs --auth-local=trust --auth-host=scram-sha-256 >/dev/null
echo "host replication ffs 127.0.0.1/32 scram-sha-256" >> "$P/pg_hba.conf"
echo "password_encryption = scram-sha-256" >> "$P/postgresql.conf"
start "$P" 5433
env PGHOST=$WORK/sock psql -X -qAt -p 5433 -d postgres -c "ALTER USER ffs PASSWORD 'ffs'" -c "CREATE DATABASE ffs_main OWNER ffs" >/dev/null
sql "CREATE TABLE obs(id serial PRIMARY KEY, at timestamptz DEFAULT clock_timestamp(), note text)"
sql "INSERT INTO obs(note) SELECT 'before-backup' FROM generate_series(1,1000)"

t=$(now); "$HERE/backup.sh" base db; echo "время базовой копии: $(printf '%.1f' "$(echo "$(now) - $t" | bc)") с"
sql "INSERT INTO obs(note) SELECT 'after-backup' FROM generate_series(1,500)"

# потоковая реплика
pg_basebackup -D "$R" -R -X stream -c fast -p 5433 >/dev/null
start "$R" 5434
sleep 2
[ "$(PGPORT=5434 sql 'SELECT count(*) FROM obs')" = 1500 ] && ok "реплика получила 1500 строк" || bad "реплика не догнала"
[ "$(PGPORT=5434 sql 'SELECT pg_is_in_recovery()')" = t ] && ok "реплика работает только на чтение" || bad "реплика не в режиме standby"

sql "SELECT pg_switch_wal()" >/dev/null; sleep 3
T1=$(psql -X -qAt -d postgres -c "SELECT to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD HH24:MI:SS')"); echo "момент до аварии (UTC): $T1"
sleep 3
sql "DELETE FROM obs" >/dev/null   # ошибочное удаление
sql "SELECT pg_switch_wal()" >/dev/null; sleep 3
[ "$(PGPORT=5434 sql 'SELECT count(*) FROM obs')" = 0 ] && ok "реплика повторила удаление (реплика не заменяет копию)" || bad "реплика не получила удаление"

# --- A. восстановление на момент до ошибочного удаления
pg_ctl -D "$R" -m immediate stop >/dev/null; pkill -9 -u "$(id -u)" -f "postgres -D $P" || true; sleep 1; pkill -9 -u "$(id -u)" postgres || true; sleep 1
rm -rf "$P"
t=$(now)
"$HERE/restore.sh" pg db "$P" "$T1" | tail -n 1
start "$P" 5433
until [ "$(sql "SELECT NOT pg_is_in_recovery()" 2>/dev/null || echo f)" = t ]; do sleep 0.5; done
RTO=$(printf '%.1f' "$(echo "$(now) - $t" | bc)")
N=$(sql "SELECT count(*) FROM obs")
[ "$N" = 1500 ] && ok "восстановление на момент $T1: $N строк, удаление отменено" || bad "ожидалось 1500 строк, получено $N"
echo "RTO (восстановление + запуск): $RTO с"

# После восстановления на момент времени начинается новая линия WAL: сразу делаем новую базовую копию.
# Без неё восстановление "на последний WAL" может пройти по старой линии и вернуть ошибочное удаление.
"$HERE/backup.sh" base db

# --- B. аварийный останов: сколько данных теряется (RPO)
sql "INSERT INTO obs(note) SELECT 'wave-1' FROM generate_series(1,300)"
sleep $((ARCHIVE_TIMEOUT + 5))   # даём archive_timeout отправить сегмент в архив
sql "INSERT INTO obs(note) SELECT 'wave-2' FROM generate_series(1,300)"
TOTAL=$(sql "SELECT count(*) FROM obs")
pkill -9 -u "$(id -u)" postgres; sleep 1
rm -rf "$P"
"$HERE/restore.sh" pg db "$P" latest | tail -n 1
start "$P" 5433
until [ "$(sql "SELECT NOT pg_is_in_recovery()" 2>/dev/null || echo f)" = t ]; do sleep 0.5; done
GOT=$(sql "SELECT count(*) FROM obs"); LOST=$((TOTAL - GOT))
echo "до аварии: $TOTAL строк, после восстановления на последний WAL: $GOT, потеряно: $LOST (archive_timeout=$ARCHIVE_TIMEOUT с)"
[ "$GOT" -ge 1800 ] && ok "всё, что успело попасть в архив WAL, восстановлено (потеряно не более $ARCHIVE_TIMEOUT с записи)" || bad "потеряны данные из архива"

# --- C. модели
mkdir -p "$WORK/models"; echo a > "$WORK/models/11111111-1111-1111-1111-111111111111.joblib"
MODELS_DIR=$WORK/models "$HERE/backup.sh" models; rm -rf "$WORK/models"
"$HERE/restore.sh" models "$WORK/models" | tail -n 1
[ -f "$WORK/models/11111111-1111-1111-1111-111111111111.joblib" ] && ok "артефакты моделей восстановлены" || bad "артефакт модели не восстановлен"

pg_ctl -D "$P" -m fast stop >/dev/null || true
[ "$FAILED" = 0 ] && echo "ИТОГ: все проверки пройдены" || { echo "ИТОГ: есть ошибки"; exit 1; }
