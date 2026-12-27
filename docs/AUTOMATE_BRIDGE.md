# Virda ↔ Automate local command bridge

This bridge lets an Automate flow poll Virda on the same Android device and report command results. It does **not** give ChatGPT direct access to the phone by itself. A separate authenticated, encrypted relay/tool integration is required for commands originating outside the device.

## Security

- The server binds to `127.0.0.1` by default; keep it that way.
- Set a random `VIRDA_BRIDGE_TOKEN` (at least 32 characters) in the project `.env`.
- Never paste the token into chat or expose port 8000 to the public internet.
- The bridge only accepts `notify`, `open_url`, `launch_app`, and `device_info`. Automate should use an explicit allowlist of package names and URL domains. Do not implement arbitrary shell execution, file deletion, or unrestricted taps.

## API

All requests require `Authorization: Bearer <VIRDA_BRIDGE_TOKEN>`.

- `POST /api/bridge/commands` JSON `{"action":"notify","payload":{"title":"Virda","text":"Готово"}}`
- `GET /api/bridge/next` returns one queued command, or `{"command":null}`.
- `POST /api/bridge/commands/{id}/result` JSON `{"status":"completed","result":"..."}`
- `GET /api/bridge/commands/{id}` checks status.

## Automate flow outline

1. Flow beginning → HTTP request (GET `http://127.0.0.1:8000/api/bridge/next`). Add header `Authorization: Bearer <token>`.
2. If response has `command:null`, wait 3–5 seconds and poll again.
3. Switch on `command.action`. For `notify`, call Android notification action. For `open_url`, open only approved HTTP(S) links. For `launch_app`, check `payload.package` against a manually maintained allowlist before launching. `device_info` returns only non-sensitive device status.
4. POST result to `/api/bridge/commands/{id}/result` with the same header.
5. Keep the flow running; do not enable arbitrary shell command execution.

Automate block names and output variable names differ by app version, so configure those blocks in the installed app using the outline above. The bridge endpoints can be tested locally before enabling the flow.
