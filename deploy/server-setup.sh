#!/bin/bash
# Runs once on the new server, as root, from a copy of this repository. Safe to run again.
#   deploy/server-setup.sh <domain> <bucket> <region of the bucket>
# Starts everything except the web container, so nothing is public until the accounts exist.
set -euo pipefail
cd "$(dirname "$0")/.."

# A forgotten server uses about $3 of credits a day. A power-off from inside only stops it:
# the disk and its data stay.
cat > /etc/systemd/system/nightly-stop.service <<'EOF'
[Unit]
Description=Stop the server for the night
[Service]
Type=oneshot
ExecStart=/usr/bin/systemctl poweroff
EOF
cat > /etc/systemd/system/nightly-stop.timer <<'EOF'
[Unit]
Description=Every night at 1:00 in India
[Timer]
OnCalendar=*-*-* 01:00:00 Asia/Kolkata
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now nightly-stop.timer

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -yq docker.io docker-compose-v2 docker-buildx

# The secrets are made here and never leave the server. There are no AWS keys: the AWS library
# gets temporary ones from the server's IAM role.
if [ ! -f .env ]; then
  umask 077
  cat > .env <<EOF
COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml
SITE_ADDRESS=$1
S3_BUCKET=$2
S3_REGION=$3
POSTGRES_PASSWORD=$(openssl rand -hex 32)
APP_DB_PASSWORD=$(openssl rand -hex 32)
JWT_SECRET=$(openssl rand -hex 32)
ALLOW_SIGNUP=false
LLM=nova
DAILY_MODEL_CALLS=200
EOF
fi

docker compose build
docker compose up -d api worker
echo "server-setup finished"
