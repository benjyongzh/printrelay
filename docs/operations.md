# Operations on this VM

Source: `/home/benj_yongzh/repositories/printrelay`. Deployment: `/opt/stacks/{mosquitto,bambuddy,printrelay}`. Use `/opt/shared/compose.sh <stack> <command>` for every Compose operation.

- Inspect: `/opt/shared/compose.sh mosquitto ps` (likewise `bambuddy` and `printrelay`).
- Logs: `/opt/shared/compose.sh printrelay logs --tail 100`.
- Restart a single service: `/opt/shared/compose.sh printrelay up -d`.
- Validate: `/opt/shared/compose.sh printrelay config --quiet`.
- Build the application: `docker build -t printrelay:local /home/benj_yongzh/repositories/printrelay` then recreate only PrintRelay.
- Broker endpoint for Docker clients: `mqtt-broker:1883` on `mqtt_bus`; no LAN listener is published. `mqtt.home.arpa` maps to the VM as an inventory name only.
- Secrets: Bambuddy admin password in `/opt/stacks/bambuddy/secrets/admin_password`, Bambuddy MQTT password in `/opt/stacks/bambuddy/mqtt-password`, PrintRelay dashboard password in `/opt/stacks/printrelay/credentials/admin_password`, and PrintRelay MQTT password in `/opt/stacks/printrelay/secrets/mqtt_password`. Read locally using existing host access. Do not paste into Git or logs.
- The dashboard supports AUTO, durable FORCE_ON, and reasoned maintenance FORCE_OFF for at most 15 minutes; FORCE_OFF is cancelled on restart. Its cooldown setting is versioned in SQLite and can be changed while observing; the protected YAML remains the startup source for device mapping and mode. Existing cooldown deadlines are not shortened by a setting change. PrintRelay starts in observe mode. For a future Tasmota MQTT plug, confirm its `FullTopic`, set the exhaust driver to `tasmota_mqtt` and its single-segment `topic`, grant only that device command/status ACLs, and test the actual relay before arming. The isolated fake-device exercise is `scripts/test_tasmota_mqtt.py`; it does not use the production broker. To arm later, validate the actual printer serial, plug identity and wiring, then edit the protected `/opt/stacks/printrelay/config.yaml` and recreate only that stack. Do not arm a mock device.
- Back up SQLite consistently with `python3 scripts/backup_sqlite.py /protected/backup/path.sqlite3` while PrintRelay is running, or stop PrintRelay for a file copy. Also protect Bambuddy data, Mosquitto `config/passwd`, `config/acl`, and `data/mosquitto.db`, Caddy, Homepage, and AdGuard configuration. For the broker database, stop only Mosquitto before copying or use a verified filesystem snapshot; restart it promptly. Store credential-bearing backups encrypted.
- Roll back PrintRelay by restoring its prior image and matching SQLite backup, then redeploy only its stack. Never use `down -v`. Ensure independent fan ventilation during maintenance; stopping automation does not guarantee fan state.
- Caddy uses a local CA for the two new HTTPS names. Trust `/opt/stacks/caddy/local-root.crt` on client devices before entering credentials. Existing unrelated routes retain their prior HTTP setup.
