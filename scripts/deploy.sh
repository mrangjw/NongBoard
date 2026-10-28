#!/bin/sh
# 서버(Lightsail)에 배포: 소스를 보내 서버에서 빌드하고 다시 띄운다.
#   DEPLOY_HOST=ubuntu@<서버 IP> DEPLOY_KEY=~/.ssh/<키>.pem sh scripts/deploy.sh
# 이미지를 맥에서 빌드해 보내지 않는 이유: 맥 → 서버 SSH 전송이 1MB 남짓에서 끊겼다(2026-10-28, 「Result too large」).
# 소스는 수백 KB 라 문제없고, 서버(1GB + 스왑 2GB)에서 빌드해도 몇 분이면 끝난다.
set -e
: "${DEPLOY_HOST:?DEPLOY_HOST=ubuntu@<서버 IP>}"
: "${DEPLOY_KEY:?DEPLOY_KEY=<키 파일>}"
cd "$(dirname "$0")/.."
TMP=$(mktemp -d)
git archive --format=tar.gz -o "$TMP/src.tar.gz" HEAD -- Dockerfile docker docker-compose.yml requirements.txt \
  requirements-deploy.txt nongboard app assets scripts .streamlit data/panel .dockerignore
SSH="ssh -i $DEPLOY_KEY -o ServerAliveInterval=20"
scp -q -i "$DEPLOY_KEY" "$TMP/src.tar.gz" .env "$DEPLOY_HOST:~/nongboard/"
$SSH "$DEPLOY_HOST" 'set -e; cd ~/nongboard && rm -rf src.new && mkdir src.new && tar xzf src.tar.gz -C src.new \
  && mv .env src.new/.env && chmod 600 src.new/.env && rm -rf src && mv src.new src && cd src \
  && sudo docker build -q -t nongboard . && sudo UI_PORT=80 docker compose up -d && sudo docker image prune -f >/dev/null'
rm -rf "$TMP"
echo "배포 완료: http://${DEPLOY_HOST#*@}/"
