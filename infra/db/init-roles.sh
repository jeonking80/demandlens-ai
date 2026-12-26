#!/bin/sh
# LLM이 만든 SQL만 실행하는 읽기 전용 계정. 조회 권한은 마이그레이션이 준다.
set -eu
psql -v ON_ERROR_STOP=1 -v password="$DEMANDLENS_RO_PASSWORD" --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
CREATE ROLE demandlens_ro LOGIN PASSWORD :'password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
ALTER ROLE demandlens_ro SET default_transaction_read_only = on;
ALTER ROLE demandlens_ro SET statement_timeout = '5s';
SQL
