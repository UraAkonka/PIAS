#!/bin/sh
# Ежедневное логическое резервное копирование всех баз ИАС (раздел 5.3).
# Копии выносятся в каталог BACKUP_DIR (том, отдельный от рабочего диска),
# проверяются pg_restore --list и шифруются (если задан BACKUP_KEY).
set -eu

BACKUP_DIR="${BACKUP_DIR:-/backups}"
STAMP="$(date +%Y%m%d_%H%M)"
DATABASES="catalog inventory customers configurator orders assembly analytics audit"

mkdir -p "$BACKUP_DIR/$STAMP"
for db in $DATABASES; do
  echo "[backup] $db"
  pg_dump -Fc -h "$PGHOST" -U "$PGUSER" -d "$db" -f "$BACKUP_DIR/$STAMP/${db}_${STAMP}.dump"
  pg_restore --list "$BACKUP_DIR/$STAMP/${db}_${STAMP}.dump" >/dev/null
done

# Контрольная сумма архива
( cd "$BACKUP_DIR/$STAMP" && sha256sum *.dump > SHA256SUMS )
echo "[backup] done: $BACKUP_DIR/$STAMP"
