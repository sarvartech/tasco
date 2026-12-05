#!/bin/sh
# Har kuni PostgreSQL zaxira nusxasini oladi va 14 kundan eski nusxalarni tozalaydi.
while true; do
  pg_dump -Fc > "/backups/taskco-$(date +%F).dump" && echo "Zaxira olindi: $(date)"
  find /backups -name 'taskco-*.dump' -mtime +14 -delete
  sleep 86400
done
