#!/bin/bash
# Remove the shadow store. --delete-data also removes its data directory; the hosted database is never touched.
set -uo pipefail
for u in tjrhq-intel-ops-sync.timer tjrhq-intel-ops-monitor.timer tjrhq-intel-ops-backup.timer tjrhq-intel-ops-postgres.service; do systemctl disable --now "$u" 2>/dev/null; done
docker rm -fv tjrhq-intel-ops 2>/dev/null
rm -f /etc/systemd/system/tjrhq-intel-ops-*; systemctl daemon-reload
rm -rf /opt/tjrhq-intel-ops
[ "${1:-}" = "--delete-data" ] && rm -rf /var/lib/tjrhq-intel-ops
echo removed
