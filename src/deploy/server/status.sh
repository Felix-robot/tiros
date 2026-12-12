#!/usr/bin/env bash
# Read-only status of the Tiros deployment on the Hong Kong server. Prints no secret values.
# Run on the server as ubuntu: bash status.sh
set -u
echo "== host"; uptime; free -m | sed -n 1,3p; df -h / | tail -1; nproc
echo "== containers"; sudo docker ps -a --format '{{.Names}}\t{{.Image}}\t{{.Status}}' | sort
echo "== stats"; sudo docker stats --no-stream --format '{{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}' | sort
echo "== /opt/tiros"; sudo ls -la /opt/tiros
echo "== env names"; sudo sed -n 's/^\([A-Z_][A-Z0-9_]*\)=.*/\1/p' /opt/tiros/tiros.env | sort | tr '\n' ' '; echo
echo "== effective (api)"
sudo docker exec tiros-api-1 sh -c 'for k in ENVIRONMENT FASTAPI_ENV TASK_QUEUE_MODE MEDIA_ROOT TRUST_PROXY_HEADERS FRONTEND_HOST BACKEND_CORS_ORIGINS LLM_PROVIDER LLM_BASE_URL LLM_MODEL LLM_FAST_MODEL LLM_REASONING_MODEL SEARCH_PROVIDER WEB_SEARCH_PROVIDER WEB_SEARCH_DAILY_LIMIT WORKER_MAX_JOBS TZ; do printf "%s=%s\n" "$k" "$(printenv $k)"; done; for k in SMTP_HOST EMAILS_FROM_EMAIL SENTRY_DSN LLM_API_KEY SILICONFLOW_API_KEY BOCHA_API_KEY; do [ -n "$(printenv $k)" ] && echo "$k=(set)" || echo "$k=(unset)"; done; printf "REDIS_URL=%s\n" "$(printenv REDIS_URL | sed -E "s#//[^@]*@#//***@#")"'
echo "== worker env"; sudo docker exec tiros-worker-1 sh -c 'printf "TASK_QUEUE_MODE=%s MEDIA_ROOT=%s WORKER_MAX_JOBS=%s\n" "$(printenv TASK_QUEUE_MODE)" "$(printenv MEDIA_ROOT)" "$(printenv WORKER_MAX_JOBS)"'
echo "== mounts api"; sudo docker inspect -f '{{range .Mounts}}{{.Name}}:{{.Destination}} {{end}}' tiros-api-1 tiros-worker-1
echo "== media"; sudo docker exec tiros-api-1 sh -c 'for d in /media /tmp/tiros-media; do [ -d $d ] && echo "$d $(find $d -type f | wc -l) files $(du -sh $d | cut -f1)"; done; true'
echo "== alembic"; sudo docker exec tiros-db-1 psql -U postgres -d tiros -tAc 'select version_num from alembic_version'
echo "== db size"; sudo docker exec tiros-db-1 psql -U postgres -d tiros -tAc "select pg_size_pretty(pg_database_size('tiros'))"
echo "== volumes"; sudo docker volume ls --format '{{.Name}}' | grep -E 'tiro|qidian' | tr '\n' ' '; echo
echo "== backups"; sudo ls -la /opt/tiros/backups /opt/tiro-cloud/backups 2>&1 | head -12; sudo crontab -l 2>/dev/null | grep -v '^#'; crontab -l 2>/dev/null | grep -v '^#'; systemctl list-timers --all --no-pager 2>/dev/null | grep -iE 'backup|tiro|qidian'
echo "== docker logging"; sudo cat /etc/docker/daemon.json 2>/dev/null; sudo docker inspect -f '{{.Name}} {{.HostConfig.LogConfig.Type}} {{.HostConfig.LogConfig.Config}}' tiros-api-1 tiros-worker-1; sudo du -sh /var/lib/docker/containers 2>/dev/null
echo "== caddy snippets"; ls -la /opt/shared-caddy; grep -h -E '^[a-z0-9.-]+.*\{|reverse_proxy|header' /opt/shared-caddy/*.caddy 2>/dev/null | head -20
echo "== images"; sudo docker images --format '{{.Repository}}:{{.Tag}}\t{{.Size}}\t{{.CreatedSince}}' | grep -E '^tiros|^tiro|qidian' | head
echo "== ssh"; wc -l < ~/.ssh/authorized_keys; awk '{print $1}' ~/.ssh/authorized_keys | sort | uniq -c; sudo grep -E '^(PasswordAuthentication|PermitRootLogin|PubkeyAuthentication)' /etc/ssh/sshd_config /etc/ssh/sshd_config.d/*.conf 2>/dev/null
echo "== listening"; sudo ss -tlnp | awk 'NR>1{print $4}' | sort -u | tr '\n' ' '; echo
echo "== ufw"; sudo ufw status 2>/dev/null | head -8
echo "== updates"; cat /var/run/reboot-required 2>/dev/null; ls /etc/apt/apt.conf.d/ | grep -i unattended
echo "== done"
