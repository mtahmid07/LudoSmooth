# Architecture

    Browser (static/) <-- WebSocket /ws --> app/main.py --> app/rooms.py --> app/engine.py
                                            protocol        rooms, seats      rules

| Path | Responsibility |
|---|---|
| `app/engine.py` | Pure rules: no networking; dice values are passed in |
| `app/rooms.py` | Lobby, seats, dice generation, reconnection, auto-play |
| `app/main.py` | HTTP, WebSocket, message limits, host handover |
| `static/app.js` | Screens, connection, animation |
| `static/board.js` | SVG board drawing |
| `static/chat.js` | In-match chat |
| `static/fx.js` | Celebration effects |
| `static/sound.js` | Sound effects and vibration |

## Principles
- The server is authoritative. The browser sends requests and draws the result.
- Every change sends each player a full `state` snapshot plus `events` for animation.
- Rooms are held in memory, so run exactly **one** instance and worker.

## Protocol (JSON)
Client to server, by `type`:

| Type | Fields |
|---|---|
| `create` | `name`, `mode` (`2`, `3`, `4`, `team`), `og` |
| `join` | `name`, `code` |
| `rejoin` | `code`, `token`, `soft` |
| `ready` / `color` | `ready` / `color` |
| `settings` | `mode`, `og`, `bonusRolls` (host) |
| `start`, `rematch`, `lobby`, `nudge` | host only |
| `kick` | `playerId` (host) |
| `roll` | none |
| `move` | `token` (0-3), `pair` (OG Mode: move both stacked tokens) |
| `chat` | `kind` (`text`, `quick`, `sticker`), `value`, `replyTo` |
| `leave`, `ping` | none |

Voice clips go over HTTP, authenticated by the `X-Seat-Token` header: `POST /voice/{code}` (raw audio, at most 400 KB) and `GET /voice/{code}/{clip}`. They are held in memory only, at most 10 per room, and vanish on restart.

Server to client: `welcome`, `chat`, `state`, `error`, `pong`, `left`, `kicked`, `replaced`.

The `token` in `welcome` is the player's private key for rejoining. It is never sent to other players.
