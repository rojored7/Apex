SET log_min_error_statement = panic;
SET log_statement = 'none';
SET log_min_duration_statement = -1;
SET log_duration = off;
-- Roles de aplicacion de APEX (S4B-W0-3; S4B-D7, D56, D72). Se ejecuta con psql como el
-- propietario de la base, desde infra/db/apply.sh (servicio dbsetup) o a mano con el mismo entorno.
-- Cada contrasena entra por su variable de entorno (\getenv): nunca por -v ni por la linea de
-- comandos. Los dos SET de arriba evitan que el servidor registre la sentencia con la contrasena.
-- Idempotente: crea el rol si no existe y SIEMPRE vuelve a fijar atributos, limites y contrasena.
-- Los privilegios por tabla viven en grants.sql; deshacer todo es revoke.sql.
-- `apex_owner` (S5-D89) NO se crea aqui: lo crea infra/db/initdb/10-apex-owner.sh al inicializar un
-- volumen vacio. Este archivo lo conoce solo como propietario posible de los esquemas; si el rol
-- no existe (servidor existente, MIGRATE_DB_USER=apex) no pasa nada.
\set ON_ERROR_STOP on
\getenv api_pw APEX_API_DB_PASSWORD
\getenv worker_pw APEX_WORKER_DB_PASSWORD
\getenv backup_pw APEX_BACKUP_DB_PASSWORD

SELECT format('CREATE ROLE %I LOGIN', r.nombre)
FROM (VALUES ('apex_api'), ('apex_worker'), ('apex_backup')) AS r (nombre)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r.nombre)
\gexec

-- Sin superusuario, sin crear bases ni roles, sin herencia automatica, sin saltar RLS ni replicar.
-- CONNECTION LIMIT: api 20 (pool del engine), worker 8, backup 2.
SELECT format('ALTER ROLE apex_api WITH NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS NOREPLICATION LOGIN CONNECTION LIMIT 20 PASSWORD %L', :'api_pw')
\gexec
SELECT format('ALTER ROLE apex_worker WITH NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS NOREPLICATION LOGIN CONNECTION LIMIT 8 PASSWORD %L', :'worker_pw')
\gexec
SELECT format('ALTER ROLE apex_backup WITH NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS NOREPLICATION LOGIN CONNECTION LIMIT 2 PASSWORD %L', :'backup_pw')
\gexec

-- Cuentas del worker (V7, DB-M2, S10-D106): `notify` usa 2 conexiones por aviso a la vez (S9-D45: la
-- del candado de aviso en vuelo, abierta durante todo el envio, y la de las fases de datos); el tic
-- de push (S10-D7) retiene UNA mas, la del candado de pasada, inactiva en su transaccion mientras
-- dura la pasada; y el CLI `notify` o `--run-once` comparten el limite. Con 8 caben el tic (1), dos
-- avisos en paralelo (4) y un CLI (2) con una de margen. Con 5 un tic mas dos avisos dejaban al CLI
-- sin cupo.

-- Mismos valores por defecto que Settings (DB_STATEMENT_TIMEOUT_MS y DB_IDLE_IN_TX_TIMEOUT_MS).
ALTER ROLE apex_api SET statement_timeout = 30000;
ALTER ROLE apex_api SET idle_in_transaction_session_timeout = 60000;
ALTER ROLE apex_worker SET statement_timeout = 30000;
ALTER ROLE apex_worker SET idle_in_transaction_session_timeout = 60000;
ALTER ROLE apex_backup SET statement_timeout = 30000;
ALTER ROLE apex_backup SET idle_in_transaction_session_timeout = 60000;
