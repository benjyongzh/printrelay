# Acceptance status

- [x] Existing VM stack layout discovered and preserved.
- [x] Requested PrintRelay Git remote cloned into the ordinary user's home.
- [x] Independent authenticated Mosquitto, Bambuddy and observe-only PrintRelay containers deployed under `/opt/stacks`. Wrong and anonymous MQTT logins and unauthorized publish were denied; retained test survived broker restart and was cleared.
- [x] Caddy, Homepage `3d-printing` group, and AdGuard names configured and queried live. PrintRelay HTTPS API returned 200 with credentials and 401 without; foreign Origin returned 403.
- [x] Synthetic lifecycle tests: 11 pytest cases passed; FORCE_ON persisted across restart, maintenance FORCE_OFF cancelled on restart, and a cooldown setting persisted across restart and was restored to 1800 seconds. All controls were exercised in observe mode. An authenticated WebSocket delivered a live snapshot through Caddy; a foreign Origin was denied, with UI polling fallback. A synthetic Tasmota client passed MQTT query, explicit ON/OFF and readback against an isolated broker.
- [ ] Real printer and Bambuddy MQTT payloads observed: printer credentials and serial unavailable.
- [ ] Physical exhaust plug and WLED tested: the user confirmed neither device is installed yet.
- [ ] Automatic armed mode and short-print lifecycle: blocked by physical validation.
- [ ] Reboot recovery: shared VM was not rebooted.
