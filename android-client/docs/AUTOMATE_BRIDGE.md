# Virda ↔ Automate local command bridge

This is the on-device execution adapter. It lets an Automate flow poll Virda on the same Android device and report results. It does **not** by itself expose the phone to ChatGPT or the public internet. Remote ChatGPT control requires a separate authenticated TLS relay and an explicitly connected tool.

## Security rules

- Keep Uvicorn bound to `127.0.0.1`; never expose port 8000 publicly.
- Set a random `VIRDA_BRIDGE_TOKEN` of at least 32 characters in the Termux `.env`.
- Use the exact same token in Automate's HTTP Authorization header: `Bearer <token>`.
- Never paste the token into chat, screenshots, GitHub, or logs. If it was exposed, rotate it.
- Only implement the four actions below. Do not add arbitrary shell execution, file deletion, unrestricted taps, or arbitrary intent launching.
- For `launch_app`, Automate must check the package against a manually maintained allowlist before launching it. For `open_url`, optionally enforce an approved-domain allowlist.

## API

Every endpoint requires `Authorization: Bearer <VIRDA_BRIDGE_TOKEN>`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/bridge/status` | Queue counters and bridge health |
| POST | `/api/bridge/commands` | Queue a permitted command |
| GET | `/api/bridge/next` | Claim one command for Automate |
| POST | `/api/bridge/commands/{id}/result` | Return completed/failed result |
| GET | `/api/bridge/commands/{id}` | Read command status |

Examples:

```http
POST /api/bridge/commands
Authorization: Bearer <token>
Content-Type: application/json

{"action":"notify","payload":{"title":"Virda","text":"Готово"}}
```

```json
{"command":{"id":"<uuid>","action":"notify","payload":{"title":"Virda","text":"Готово"},"attempt":1}}
```

Return the result:

```http
POST /api/bridge/commands/<uuid>/result
Authorization: Bearer <token>
Content-Type: application/json

{"status":"completed","result":"Уведомление показано"}
```

Supported actions:
- `notify`: payload requires string `title` and `text`.
- `open_url`: payload requires an HTTP(S) `url`.
- `launch_app`: payload requires an Android package name; Automate must enforce its package allowlist.
- `device_info`: empty payload; return only non-sensitive status.

## Automate flow

1. Start the Virda server in Termux on loopback.
2. In Automate, create a flow with an HTTP request GET to `http://127.0.0.1:8000/api/bridge/next`; set header `Authorization: Bearer <token>`.
3. Parse the JSON response. If `command` is null, wait 3–5 seconds and repeat.
4. Switch on `command.action`. Execute only the supported action, applying the package/domain allowlists described above.
5. POST a JSON result to `http://127.0.0.1:8000/api/bridge/commands/{command.id}/result`, using the same Authorization header.
6. Continue polling. The server leases a claimed command for 120 seconds; if Automate stops unexpectedly, an unfinished command becomes available again after the lease expires.
7. For failed actions, POST `{"status":"failed","result":"краткая причина"}`.

Automate block names and variable syntax vary by version. Do not use a Shell/Command block to execute arbitrary content received from the network.

## Important connectivity boundary

`127.0.0.1` is reachable only from apps on the same Android device. ChatGPT's GitHub connection can edit the repository but cannot call this local address. To originate commands from ChatGPT, deploy a separate relay over HTTPS (for example, a small authenticated service) and connect that relay as a tool. Do not solve this by opening the phone's port 8000 to the internet.
