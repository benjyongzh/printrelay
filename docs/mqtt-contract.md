# Bambuddy MQTT contract

Installed image: `ghcr.io/maziggy/bambuddy:0.2.2.2` at digest `sha256:6f1ce7b7947ac6ead3c11cc03edea754a66c9912ea8656ee67cbbf7d39c40837`.
The installed publisher source at `/app/backend/app/services/mqtt_relay.py` publishes retained `bambuddy/printers/{serial}/status` and `bambuddy/status`, with UTC offset timestamps from `datetime.now(timezone.utc).isoformat()`. The status payload includes `printer_serial`, `connected`, `state`, `progress`, and stage/temperature fields. Raw states include `RUNNING`, `PAUSE`, `FINISH`, `FAILED`, and `IDLE`. The app currently consumes the status topic only and conservatively treats unknown states as ON demand.

No real printer has been enrolled, so no real status payload or publish cadence has been measured. Fixtures are synthetic; the 120-second stale threshold and state mapping require physical validation. Retained status is display-only and cannot authorize OFF.
