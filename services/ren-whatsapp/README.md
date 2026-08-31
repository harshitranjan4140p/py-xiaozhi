# Ren WhatsApp sidecar

This loopback-only Docker sidecar uses `@whiskeysockets/baileys` 7.0.0-rc14 to link a WhatsApp
account through the WhatsApp Web QR flow. The library is open source but
is not an official or supported Meta API. Account restriction remains possible.

Run `start.ps1`, copy the printed connector token into Ren's WhatsApp integration
configuration, and open <http://127.0.0.1:8771/pair>. On the phone, use WhatsApp
**Linked devices → Link a device** and scan the QR code.

The container has a read-only root filesystem, drops Linux capabilities, applies
memory/PID limits, exposes only loopback port 8771, and persists only the linked
session in its named Docker volume. It receives text notifications and permits
explicit one-to-one sends. It has no auto-reply and group sending is disabled.
