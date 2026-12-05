#!/bin/sh
set -eu

lookup() {
    psql -X -h "$1" -U ffs -d ffs_dwh -At -v ON_ERROR_STOP=1 \
        -c "SELECT to_regclass('public.dated_observations') IS NOT NULL"
}

if [ "$(lookup dwh)" = t ] || [ "$(lookup db)" = f ]; then
    exit 0
fi

archive=$(mktemp)
restore_list=$(mktemp)
trap 'rm -f "$archive" "$restore_list"' EXIT
pg_dump -h db -U ffs -d ffs_dwh --schema=public --format=custom --no-owner --no-acl --file="$archive"
# The target already has a public schema, which contains the TimescaleDB functions.
pg_restore --list "$archive" > "$restore_list"
sed -i '/ SCHEMA - public /d' "$restore_list"
pg_restore -h dwh -U ffs -d ffs_dwh --single-transaction --no-owner --no-acl \
    --use-list="$restore_list" "$archive"
