# Runbook: install the repo command-bus.service unit (operator, after merge)

auto-deploy restarts command-bus.service (code only) but never copies unit files.
The live unit still says `After=... starfleet-backend.service`; the repo says
`command-centre.service`. Ordering only matters at boot, so this is low urgency, but
do it once after the PR merges. The drop-ins in `command-bus.service.d/` stay as they are.

```bash
sudo diff /etc/systemd/system/command-bus.service /opt/starship-endeavour/deploy/command-bus.service
sudo install -m 0644 /opt/starship-endeavour/deploy/command-bus.service /etc/systemd/system/command-bus.service
sudo systemctl daemon-reload
sudo systemctl restart command-bus.service   # skip if auto-deploy restarted it already this window
systemctl show -p ActiveEnterTimestamp,After command-bus.service
```

Code reaches the running process only via restart: auto-deploy.sh restarts it in the
next 09:30 or 14:30 Melbourne window after the merged commit lands in `/opt/starship-endeavour`
(or sooner with the urgent-restart flag). Rollback: reinstall the previous unit file, daemon-reload, restart.
