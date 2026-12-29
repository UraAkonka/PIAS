#!/bin/sh
# Восстановление базы из резервной копии в изолированную тестовую базу (T-08, раздел 5.3).
# Использование: restore.sh <файл.dump> <целевая_база>
set -eu

DUMP="${1:?dump file required}"
TARGET="${2:?target database required}"
PGHOST="${PGHOST:-postgres}"
PGUSER="${PGUSER:-ias}"

echo "[restore] checking archive $DUMP"
pg_restore --list "$DUMP" >/dev/null

echo "[restore] creating database $TARGET"
dropdb -h "$PGHOST" -U "$PGUSER" --if-exists "$TARGET" || true
createdb -h "$PGHOST" -U "$PGUSER" "$TARGET"

echo "[restore] restoring $DUMP -> $TARGET"
pg_restore -h "$PGHOST" -U "$PGUSER" -d "$TARGET" --no-owner "$DUMP"

echo "[restore] verifying row counts"
psql -h "$PGHOST" -U "$PGUSER" -d "$TARGET" -c "SELECT schemaname, relname, n_live_tup FROM pg_stat_user_tables ORDER BY relname;"
echo "[restore] done"
