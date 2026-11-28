# PrintRelay

A local exhaust and lighting controller driven by Bambuddy MQTT telemetry. The deployed instance is in **observe mode** with no registered devices until the printer, exhaust-only plug and WLED device are confirmed.

Source: `git@github.com:benjyongzh/printrelay.git`. Deployment uses the home server's `/opt/stacks` convention. See [operations](docs/operations.md), [discovery](docs/discovery.md), [MQTT contract](docs/mqtt-contract.md), and [acceptance](docs/acceptance.md).

The dashboard is at `https://printrelay.home.arpa` and has a dedicated sign-in page and 12-hour secure session over Caddy's local TLS. The application never controls the printer or switches its mains supply. It includes mock, Tasmota HTTP, and Tasmota MQTT exhaust drivers; the MQTT driver was exercised against an isolated fake device. Unknown or stale telemetry demands exhaust ON once a real device is armed. When real devices are configured, the dashboard offers AUTO, FORCE_ON, a time limited maintenance FORCE_OFF, and cooldown configuration. It uses an authenticated WebSocket with polling fallback. The separate read-only MQTTX Web viewer is at `https://mqtt.home.arpa`.

Development: `docker build -t printrelay:local .`; `docker run --rm -u 0 -v "$PWD:/src" -w /src/backend --entrypoint sh printrelay:local -c 'pip install -q pytest==8.4.1 && pytest -q'`.
