"""FastAPI app: serves the web client and one WebSocket endpoint."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, rooms
from .rooms import Hub, Player, Room, RoomError

log = logging.getLogger("ludo")
STATIC = Path(__file__).resolve().parent.parent / "static"
IDLE_TIMEOUT = 150          # seconds without any message (clients ping every 25s)
RATE_LIMIT = 40             # messages per 5 seconds, per connection

background: set[asyncio.Task] = set()
app = FastAPI(title="Ludo Online", docs_url=None, redoc_url=None, openapi_url=None)
hub = Hub()


@app.middleware("http")
async def no_stale_assets(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/healthz")
def health():
    return {"ok": True, "version": __version__, "rooms": len(hub.rooms)}


app.mount("/static", StaticFiles(directory=STATIC), name="static")


class Connection:
    """One browser tab. A queue keeps a slow client from stalling the room."""

    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        self.room: Room | None = None
        self.player: Player | None = None
        self.closed = False
        self.writer = asyncio.create_task(self._write())

    async def _write(self):
        try:
            while True:
                message = await self.queue.get()
                if message is None:
                    break
                await self.ws.send_json(message)
        except Exception:
            pass
        finally:
            try:
                await self.ws.close()
            except Exception:
                pass

    def send(self, message):
        if self.closed:
            return
        try:
            self.queue.put_nowait(message)
        except asyncio.QueueFull:
            self.close()

    def close(self):
        if not self.closed:
            self.closed = True
            while self.queue.full():
                self.queue.get_nowait()
            self.queue.put_nowait(None)

    def attach(self, room: Room, player: Player):
        old = player.conn
        if old and old is not self:
            old.send({"type": "replaced"})
            old.room = old.player = None
            old.close()
        self.room, self.player = room, player
        player.conn = self
        player.left = False
        player.disconnected_at = None
        if room.host_id is None:
            room.host_id = player.id
        host = room.player(room.host_id)
        if host and host is not player and not host.connected and (
                host.left or time.monotonic() - (host.disconnected_at or 0) > rooms.DISCONNECT_GRACE):
            room.host_id = player.id
        self.send({"type": "welcome", "code": room.code, "playerId": player.id,
                   "token": player.token, "chat": room.chat_info()})

    def detach(self, leaving: bool):
        """Drop this connection from its seat (leaving=True gives the seat up)."""
        room, player = self.room, self.player
        self.room = self.player = None
        if not room or not player or player.conn is not self:
            return
        player.conn = None
        player.disconnected_at = time.monotonic()
        if leaving:
            room.remove(player)
        elif room.host_id == player.id:
            # A short drop (e.g. switching apps to share the link) keeps the role.
            task = asyncio.create_task(hand_over_host(room, player))
            background.add(task)
            task.add_done_callback(background.discard)
        hub.publish(room)


async def hand_over_host(room: Room, player: Player) -> None:
    since = player.disconnected_at
    await asyncio.sleep(rooms.DISCONNECT_GRACE)
    still_away = player.disconnected_at == since and not player.connected
    if still_away and room.host_id == player.id and any(p.connected for p in room.players):
        room.pass_host(exclude=player)
        hub.publish(room)


def deliver(room: Room, message: dict) -> None:
    for p in room.players:
        if p.conn:
            p.conn.send(message)


def handle(conn: Connection, msg: dict) -> None:
    kind = msg.get("type")
    if kind == "ping":
        conn.send({"type": "pong"})
        return

    if kind in ("create", "join"):
        conn.detach(leaving=True)
        if kind == "create":
            room = hub.create(str(msg.get("mode", "4")))
            try:
                player = room.add_player(msg.get("name"))
                room.og = msg.get("og") is True
            except RoomError:
                del hub.rooms[room.code]
                raise
        else:
            room = hub.get(msg.get("code"))
            player = room.add_player(msg.get("name"))
        conn.attach(room, player)
        hub.publish(room)
        return

    if kind == "rejoin":
        room = hub.get(msg.get("code"))
        player = room.by_token(msg.get("token"))
        if not player:
            raise RoomError("Your seat in this room is no longer available.", "bad_token")
        if msg.get("soft") and player.connected and player.conn is not conn:
            raise RoomError("That seat is open in another tab.", "seat_in_use")
        if conn.player is not player:
            conn.detach(leaving=False)
        conn.attach(room, player)
        hub.publish(room)
        return

    room, player = conn.room, conn.player
    if not room or not player:
        raise RoomError("Join a room first.", "no_room")

    if kind == "chat":            # sent on its own: no game state changes
        deliver(room, room.chat(player, msg.get("kind"), msg.get("value"), msg.get("replyTo")))
        return

    events: list[dict] = []
    if kind == "roll":
        events = room.roll(player)
    elif kind == "move":
        events = room.move(player, msg.get("token"), msg.get("pair"))
    elif kind == "ready":
        room.require_lobby()
        player.ready = bool(msg.get("ready"))
    elif kind == "color":
        room.set_color(player, msg.get("color"))
    elif kind == "settings":
        room.set_settings(player, msg)
    elif kind == "start":
        events = room.start(player)
    elif kind == "nudge":
        events = room.nudge(player)
    elif kind == "rematch":
        events = room.rematch(player)
    elif kind == "lobby":
        room.to_lobby(player)
    elif kind == "kick":
        room.require_host(player)
        room.require_lobby()
        target = room.player(str(msg.get("playerId")))
        if not target or target is player:
            raise RoomError("Cannot remove that player.")
        if target.conn:
            target.conn.send({"type": "kicked"})
            target.conn.room = target.conn.player = None
        room.remove(target)
    elif kind == "leave":
        conn.detach(leaving=True)
        conn.send({"type": "left"})
        return
    else:
        raise RoomError("Unknown request.")
    hub.publish(room, events)


def seat_for(code: str, request: Request) -> tuple[Room, Player]:
    """Voice requests carry the same secret seat token as reconnection."""
    try:
        room = hub.get(code)
    except RoomError as exc:
        raise HTTPException(404, str(exc)) from exc
    player = room.by_token(request.headers.get("x-seat-token", ""))
    if not player or player.left:
        raise HTTPException(403, "You are not in this room.")
    return room, player


def number(text: str | None) -> int:
    return int(text) if text and text.isdigit() and len(text) < 10 else 0


@app.post("/voice/{code}")
async def upload_voice(code: str, request: Request):
    room, player = seat_for(code, request)          # checked before reading the body
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > rooms.VOICE_MAX_BYTES:
            raise HTTPException(413, "That recording is too long.")
    mime = request.headers.get("content-type", "").split(";")[0].strip().lower()
    try:
        message = room.voice_message(
            player, mime, bytes(data), number(request.headers.get("x-duration")),
            number(request.headers.get("x-reply-to")))
    except RoomError as exc:
        raise HTTPException(400, str(exc)) from exc
    hub.trim_voice()
    deliver(room, message)
    return {"ok": True}


@app.get("/voice/{code}/{clip}")
def download_voice(code: str, clip: int, request: Request):
    room, _ = seat_for(code, request)
    if clip not in room.voice:
        raise HTTPException(404, "That voice message is no longer available.")
    mime, data = room.voice[clip]
    return Response(data, media_type=mime)


@app.websocket("/ws")
async def websocket(ws: WebSocket):
    await ws.accept()
    conn = Connection(ws)
    window, count = time.monotonic(), 0
    try:
        while not conn.closed:
            raw = await asyncio.wait_for(ws.receive_text(), IDLE_TIMEOUT)
            now = time.monotonic()
            if now - window > 5:
                window, count = now, 0
            count += 1
            if count > RATE_LIMIT or len(raw) > 2000:
                break
            try:
                msg = json.loads(raw)
                if not isinstance(msg, dict):
                    raise ValueError
                handle(conn, msg)
            except RoomError as exc:
                conn.send({"type": "error", "code": exc.code, "message": str(exc)})
            except (ValueError, TypeError, RecursionError):
                conn.send({"type": "error", "code": "bad", "message": "Bad request."})
    except (WebSocketDisconnect, asyncio.TimeoutError, RuntimeError, KeyError):
        pass
    finally:
        conn.detach(leaving=False)
        conn.close()
