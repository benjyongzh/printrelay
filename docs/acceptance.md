# Acceptance status

- [x] Existing VM stack layout discovered and preserved.
- [x] Requested PrintRelay Git remote cloned into the ordinary user's home.
- [x] Independent authenticated Mosquitto, Bambuddy and observe-only PrintRelay containers deployed under `/opt/stacks`. Wrong and anonymous MQTT logins and unauthorized publish were denied; retained test survived broker restart and was cleared.
- [x] Caddy, Homepage `3d-printing` group, and AdGuard names configured and queried live. PrintRelay sign-in and protected HTTPS API were verified; unauthenticated access returned 401 and foreign Origin returned 403.
- [x] Synthetic lifecycle tests: 13 pytest cases passed; FORCE_ON persisted across restart, maintenance FORCE_OFF cancelled on restart, and a cooldown setting persisted across restart and was restored to 1800 seconds. All controls were exercised in observe mode. An authenticated WebSocket delivered a live snapshot through Caddy; a foreign Origin was denied, with UI polling fallback. A synthetic Tasmota client passed MQTT query, explicit ON/OFF and readback against an isolated broker.
- [x] MQTTX Web at `mqtt.home.arpa`: unauthenticated page 401, authenticated page 200, WSS subscription succeeded, broker-wide viewer publish denied by ACL.
- [ ] Real printer and Bambuddy MQTT payloads observed: printer credentials and serial unavailable.
- [ ] Physical exhaust plug and WLED tested: the user confirmed neither device is installed yet.
- [ ] Automatic armed mode and short-print lifecycle: blocked by physical validation.
- [ ] Reboot recovery: shared VM was not rebooted.
