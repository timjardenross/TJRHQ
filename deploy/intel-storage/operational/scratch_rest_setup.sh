#!/bin/bash
# Scratch-only harness for the local REST rerun (5 Dec). Builds a scratch PostgreSQL (two copies of a read-only dump of the
# shadow store, intel_a and intel_b) in container tjrhq-rest-scratch-pg, scratch secrets, and runtime units under /run/systemd/system
# that run the installed code (/opt/tjrhq-local-rest) against the scratch copies. Never restarts or writes the live store.
# Paths are for the root host of this session; edit S and R for another run. Not for production.
# Scratch context for the local REST rerun (5 Dec). Two scratch copies (a, b) in one scratch cluster, scratch secrets,
# scratch runtime units in /run/systemd/system. Never touches the live store except a read-only pg_dump.
set -euo pipefail
umask 077
S=/root/work/storage/rest-scratch-g
R=/run/tjrhq-scratch-g
PG=tjrhq-rest-scratch-pg
REPO=/root/work/storage/rest-wt/deploy/intel-storage/operational
IMG=$(docker inspect -f '{{.Image}}' tjrhq-intel-ops)

[ -s "$S/intel.dump" ] || docker exec tjrhq-intel-ops pg_dump -Fc -U postgres -d intel > "$S/intel.dump"
echo "dump bytes: $(stat -c %s "$S/intel.dump")"

install -d -m 0755 "$R"
install -d -m 2770 -o 999 -g 961 "$R/sock"
install -d -m 0750 -o root -g 961 "$R/secrets"
install -d -m 0770 -o 961 -g 961 "$R/run-a" "$R/run-b"
install -d -m 0700 -o 999 -g 999 "$S/data"

PGPW=$(openssl rand -hex 24)
JWT=$(openssl rand -hex 32)
printf '%s' "$JWT" > "$R/secrets/jwt"; chown root:961 "$R/secrets/jwt"; chmod 0440 "$R/secrets/jwt"
for x in a b; do
  printf 'postgres://authenticator:%s@/intel_%s?host=/var/run/postgresql' "$PGPW" "$x" > "$R/secrets/db-uri-$x"
  chown root:961 "$R/secrets/db-uri-$x"; chmod 0440 "$R/secrets/db-uri-$x"
done
install -d -m 0700 "$S/tokens"
for role in intel_app intel_read; do
  python3 -I /opt/tjrhq-local-rest/mint_token.py "$role" "$R/secrets/jwt" 1 > "$S/tokens/$role.token"
done

docker rm -f "$PG" >/dev/null 2>&1 || true
# first start without socket arguments: the image entrypoint's own init psql uses the default socket directory
docker run -d --name "$PG" --network none \
  -e POSTGRES_HOST_AUTH_METHOD=trust \
  -v "$S/data:/var/lib/postgresql/data" -v "$R/sock:/var/run/pgsock" \
  "$IMG" >/dev/null
for i in $(seq 1 60); do
  docker exec -u postgres "$PG" pg_isready >/dev/null 2>&1 && break
  sleep 2
done
docker exec -u postgres "$PG" pg_isready
docker rm -f "$PG" >/dev/null
# then the live shape: socket in the bind directory, group 961 through setgid, mode 0660
docker run -d --name "$PG" --network none \
  -v "$S/data:/var/lib/postgresql/data" -v "$R/sock:/var/run/pgsock" \
  "$IMG" postgres -c unix_socket_directories=/var/run/pgsock -c unix_socket_permissions=0660 >/dev/null
for i in $(seq 1 60); do
  docker exec -u postgres "$PG" pg_isready -h /var/run/pgsock >/dev/null 2>&1 && break
  sleep 2
done
docker exec -u postgres "$PG" pg_isready -h /var/run/pgsock
docker exec -i -u postgres "$PG" sh -c 'cat > /var/lib/postgresql/data/pg_hba.conf' <<'HBA'
local   all   postgres                         peer
local   all   authenticator                    scram-sha-256
local   all   intel_app,intel_read,intel_anon  scram-sha-256
host    all   all   all                       reject
HBA
docker exec -u postgres "$PG" psql -h /var/run/pgsock -d postgres -qXc 'select pg_reload_conf()' >/dev/null

docker cp "$S/intel.dump" "$PG:/tmp/intel.dump"; docker exec "$PG" chmod 644 /tmp/intel.dump
for x in a b; do
  docker exec -u postgres "$PG" dropdb --if-exists -h /var/run/pgsock "intel_$x"
  docker exec -u postgres "$PG" createdb -h /var/run/pgsock "intel_$x"
  docker exec -u postgres "$PG" pg_restore -h /var/run/pgsock -d "intel_$x" --no-owner --no-privileges /tmp/intel.dump > "$S/restore-$x.log" 2>&1 || true
  echo "restore $x: errors=$(grep -c 'error' "$S/restore-$x.log" || true)"
done
docker exec "$PG" rm -f /tmp/intel.dump
docker cp "$REPO/roles.sql" "$PG:/tmp/roles.sql"; docker exec "$PG" chmod 644 /tmp/roles.sql
docker exec -u postgres "$PG" psql -h /var/run/pgsock -d intel_a -qXv ON_ERROR_STOP=1 -f /tmp/roles.sql
grep -v '^create role' "$REPO/roles.sql" > "$S/roles-b.sql"
docker cp "$S/roles-b.sql" "$PG:/tmp/roles-b.sql"; docker exec "$PG" chmod 644 /tmp/roles-b.sql
docker exec -u postgres "$PG" psql -h /var/run/pgsock -d intel_b -qXv ON_ERROR_STOP=1 -f /tmp/roles-b.sql
docker exec "$PG" rm -f /tmp/roles.sql /tmp/roles-b.sql
printf "ALTER ROLE authenticator PASSWORD '%s';\n" "$PGPW" | docker exec -i -u postgres "$PG" psql -h /var/run/pgsock -d postgres -qXv ON_ERROR_STOP=1
unset PGPW JWT

# scratch units: installed unit text with scratch paths, names and no OnFailure (no alert from scratch)
for x in a b; do
  port=18431; [ "$x" = b ] && port=18432
  sed -e "s#/var/lib/tjrhq-local-rest/UNCONFIGURED#$R/sock#g" \
      -e "s#/etc/tjrhq-local-rest/db-uri#$R/secrets/db-uri-$x#g" \
      -e "s#/etc/tjrhq-local-rest/jwt-secret#$R/secrets/jwt#g" \
      -e "s#/run/tjrhq-local-rest#$R/run-$x#g" \
      -e "s#tjrhq-local-rest#tjrhq-scratch-$x#g" -e '/^OnFailure=/d' \
      /etc/systemd/system/tjrhq-local-rest-postgrest.service > "/run/systemd/system/tjrhq-scratch-$x-postgrest.service"
  sed -e "s#/etc/tjrhq-local-rest/jwt-secret#$R/secrets/jwt#g" \
      -e "s#/run/tjrhq-local-rest#$R/run-$x#g" \
      -e "s#tjrhq-local-rest#tjrhq-scratch-$x#g" -e '/^OnFailure=/d' \
      -e "s|rest_proxy.py 18431|rest_proxy.py $port|" \
      /etc/systemd/system/tjrhq-local-rest-front.service > "/run/systemd/system/tjrhq-scratch-$x-front.service"
done
sed -e "s#/etc/tjrhq-local-rest/jwt-secret#$R/secrets/jwt#g" \
    -e "s#/run/tjrhq-local-rest#$R/run-a#g" \
    -e "s#tjrhq-local-rest-postgrest.service#tjrhq-scratch-a-postgrest.service#g" -e '/^OnFailure=/d' \
    /etc/systemd/system/tjrhq-local-router.service > /run/systemd/system/tjrhq-scratch-a-router.service
# the name substitution above must not rename the installed code path
sed -i "s#/opt/tjrhq-scratch-[ab]/#/opt/tjrhq-local-rest/#g" /run/systemd/system/tjrhq-scratch-*.service
systemctl daemon-reload
echo "setup done"
