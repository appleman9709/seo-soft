#!/bin/sh
# Compose file secrets retain host ownership on Linux. Copy only into private
# container memory, then let the official entrypoint drop to the redis user.
set -eu
umask 077
mkdir -p /run/seo-redis
cp /run/secrets/redis_acl /run/seo-redis/users.acl
chown redis:redis /run/seo-redis /run/seo-redis/users.acl
chmod 0700 /run/seo-redis
chmod 0600 /run/seo-redis/users.acl
exec /usr/local/bin/docker-entrypoint.sh "$@"
