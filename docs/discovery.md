# VM discovery (28 November 2026)

- Ordinary user: benj_yongzh, Ubuntu x86_64, NTP synchronized, Asia/Singapore.
- Docker Engine 29.6.1 and Compose v5.3.1. Root filesystem had about 16 GiB free before image pulls.
- `/opt` is the existing home-server Git checkout on `main`, remote `git@github.com:benjyongzh/home-server.git`. A separate untracked Nextcloud Redis backup already existed and was left alone.
- Existing stacks use `/opt/stacks/<name>` and `/opt/shared/compose.sh`; Caddy and Homepage share the external `home-server` bridge. AdGuard has an existing API and local rewrites.
- Caddy LAN address: 192.168.0.240. New web services are reached through Caddy. The broker has no published port.
- No existing Bambuddy, Mosquitto or PrintRelay containers or stack directories were found before deployment.
- Printer serial/LAN access remain unconfirmed. The user confirmed that neither the exhaust smart plug nor WLED controller is installed yet. The application remains in observe mode with mock device mappings.
