"""Private rooms: lobby, seats, turn handling, reconnection. The server owns all state."""
from __future__ import annotations

import asyncio
import os
import secrets
import time

from . import __version__
from .engine import COLORS, PARTNER, Game, IllegalMove

MODES = {"2": 2, "3": 3, "4": 4, "team": 4}
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I/L
JOIN_ORDER = ("red", "yellow", "green", "blue")      # 2 players sit opposite
MAX_ROOMS = 500

# Timings in seconds (environment overrides are used by the tests)
DISCONNECT_GRACE = float(os.getenv("LUDO_DISCONNECT_GRACE", "45"))
AUTO_STEP = float(os.getenv("LUDO_AUTO_STEP", "2.0"))
NUDGE_AFTER = float(os.getenv("LUDO_NUDGE_AFTER", "30"))
ROOM_TTL = 2 * 60 * 60                               # empty rooms are dropped

STICKERS = {"laugh": "😂", "cool": "😎", "cry": "😭", "angry": "😡",
            "party": "🎉", "clap": "👏", "fire": "🔥", "shock": "🤯"}
QUICK_TEXTS = ("Good luck!", "Nice move!", "Well played", "So close!",
               "Oops!", "Hurry up 😄", "Revenge time!", "Good game")
CHAT_MAX = 120            # characters in a typed message
CHAT_HISTORY = 30
CHAT_BURST, CHAT_WINDOW = 5, 8.0      # messages per player per seconds
VOICE_TYPES = ("audio/webm", "audio/mp4", "audio/ogg", "audio/aac", "audio/mpeg")
VOICE_MAX_BYTES = 400_000            # per clip (about 15 seconds)
VOICE_MAX_SECONDS = 15
VOICE_PER_ROOM = 10                   # older clips are dropped
VOICE_TOTAL_BYTES = 40_000_000        # across all rooms, to protect server memory


class RoomError(Exception):
    def __init__(self, message: str, code: str = "error"):
        super().__init__(message)
        self.code = code


def clean_name(raw) -> str:
    name = "".join(ch for ch in str(raw or "") if ch.isprintable())
    name = " ".join(name.split())[:16]
    if not name:
        raise RoomError("Please enter a name.", "name")
    return name


class Player:
    def __init__(self, name: str, color: str):
        self.id = secrets.token_hex(4)
        self.token = secrets.token_urlsafe(24)       # secret used to reconnect
        self.name = name
        self.color = color
        self.ready = False
        self.conn = None
        self.left = False
        self.disconnected_at: float | None = None
        self.chat_times: list[float] = []

    @property
    def connected(self) -> bool:
        return self.conn is not None


class Room:
    def __init__(self, code: str, mode: str):
        self.code = code
        self.mode = mode
        self.og = False                  # OG Mode rule set
        self.bonus_rolls = True
        self.players: list[Player] = []
        self.messages: list[dict] = []
        self.message_id = 0
        self.voice: dict[int, tuple[str, bytes]] = {}
        self.host_id: str | None = None
        self.game: Game | None = None
        self.version = 0
        self.empty_since: float | None = None
        self.last_action = time.monotonic()
        self.timer: asyncio.Task | None = None
        self.auto_at: float | None = None

    # ---------- lookup ----------
    def player(self, pid: str) -> Player | None:
        return next((p for p in self.players if p.id == pid), None)

    def by_color(self, color: str) -> Player | None:
        return next((p for p in self.players if p.color == color), None)

    def by_token(self, token: str) -> Player | None:
        return next(
            (p for p in self.players if secrets.compare_digest(p.token.encode(), str(token).encode())),
            None,
        )

    def free_colors(self) -> list[str]:
        used = {p.color for p in self.players}
        return [c for c in JOIN_ORDER if c not in used]

    # ---------- lobby ----------
    def add_player(self, name: str) -> Player:
        if self.game:
            raise RoomError("That game has already started.", "started")
        if len(self.players) >= MODES[self.mode]:
            raise RoomError("That room is full.", "full")
        name = clean_name(name)
        taken = {p.name.casefold() for p in self.players}
        base, n = name, 2
        while name.casefold() in taken:
            name = f"{base[:13]} {n}"
            n += 1
        player = Player(name, self.free_colors()[0])
        self.players.append(player)
        if self.host_id is None:
            self.host_id = player.id
        return player

    def require_host(self, player: Player) -> None:
        if player.id != self.host_id:
            raise RoomError("Only the host can do that.")

    def require_lobby(self) -> None:
        if self.game:
            raise RoomError("The game is already running.")

    def set_color(self, player: Player, color: str) -> None:
        self.require_lobby()
        if color not in COLORS:
            raise RoomError("Unknown colour.")
        if color != player.color and self.by_color(color):
            raise RoomError("That colour is taken.")
        player.color = color

    def set_settings(self, player: Player, msg: dict) -> None:
        self.require_host(player)
        self.require_lobby()
        mode = msg.get("mode", self.mode)
        if mode not in MODES:
            raise RoomError("Unknown game mode.")
        if len(self.players) > MODES[mode]:
            raise RoomError("Too many players in the room for that mode.")
        self.mode = mode
        self.og = bool(msg.get("og", self.og))
        self.bonus_rolls = bool(msg.get("bonusRolls", self.bonus_rolls))
        for p in self.players:
            p.ready = False

    def start_problem(self) -> str | None:
        need = MODES[self.mode]
        if len(self.players) < need:
            missing = need - len(self.players)
            return f"Waiting for {missing} more player{'s' if missing > 1 else ''}"
        if any(not p.connected for p in self.players):
            return "A player is disconnected"
        if any(not p.ready and p.id != self.host_id for p in self.players):
            return "Waiting for everyone to be ready"
        return None

    def start(self, player: Player) -> list[dict]:
        self.require_host(player)
        self.require_lobby()
        problem = self.start_problem()
        if problem:
            raise RoomError(problem + ".")
        return self._new_game()

    def _new_game(self) -> list[dict]:
        self.game = Game(
            [p.color for p in self.players], team_mode=self.mode == "team",
            bonus_rolls=self.bonus_rolls, og=self.og,
        )
        self.last_action = time.monotonic()
        return [{"type": "start"}]

    def rematch(self, player: Player) -> list[dict]:
        self.require_host(player)
        if not self.game or not self.game.winners:
            raise RoomError("The game is not finished yet.")
        if any(p.left for p in self.players):
            raise RoomError("Someone has left. Go back to the lobby instead.")
        return self._new_game()

    def to_lobby(self, player: Player) -> None:
        self.require_host(player)
        if not self.game or not self.game.winners:
            raise RoomError("The game is not finished yet.")
        self.game = None
        self.players = [p for p in self.players if not p.left]
        for p in self.players:
            p.ready = False

    def remove(self, player: Player) -> None:
        """Leave: free the seat in the lobby; during a game the server plays for them."""
        if self.game:
            player.left = True
            player.conn = None
        else:
            self.players.remove(player)
        if self.host_id == player.id:
            self.pass_host(exclude=player)

    def pass_host(self, exclude: Player | None = None) -> None:
        others = [p for p in self.players if p is not exclude and not p.left]
        best = next((p for p in others if p.connected), others[0] if others else None)
        self.host_id = best.id if best else None

    # ---------- play ----------
    def current_player(self) -> Player | None:
        if not self.game or self.game.phase == "over":
            return None
        return self.by_color(self.game.turn)

    def roll(self, player: Player) -> list[dict]:
        self._require_turn(player)
        return self.do_roll()

    def move(self, player: Player, token, pair=False) -> list[dict]:
        self._require_turn(player)
        if type(token) is not int:
            raise RoomError("Invalid token.")
        try:
            events = self.game.move(token, pair is True)
        except IllegalMove as exc:
            raise RoomError(str(exc)) from exc
        self.last_action = time.monotonic()
        return events

    def _require_turn(self, player: Player) -> None:
        if not self.game or self.game.phase == "over":
            raise RoomError("There is no game in progress.")
        if player.color != self.game.turn:
            raise RoomError("It is not your turn.")

    def do_roll(self) -> list[dict]:
        try:
            events = self.game.roll(secrets.randbelow(6) + 1)
        except IllegalMove as exc:
            raise RoomError(str(exc)) from exc
        self.last_action = time.monotonic()
        # If every legal choice is equivalent (e.g. four tokens in the yard), play it.
        options = self.game.options()
        if options:
            tokens = self.game.tokens[self.game.mover()]
            if len({(tokens[i], pair) for i, pair in options}) == 1:
                events += self.game.move(*options[0])
        return events

    def auto_step(self) -> list[dict]:
        """One server-played action for an absent or idle player."""
        game = self.game
        if not game or game.phase == "over":
            return []
        if game.phase == "roll":
            return self.do_roll()
        color = game.mover()

        def score(option):
            trial = Game(game.colors, game.team_mode, game.bonus_rolls, game.og)
            trial.tokens = {c: list(t) for c, t in game.tokens.items()}
            trial.turn, trial.phase, trial.dice = game.turn, "move", game.dice
            kinds = {e["type"] for e in trial.move(*option)}
            return ("home" in kinds, "capture" in kinds, game.tokens[color][option[0]])

        self.last_action = time.monotonic()
        return game.move(*max(game.options(), key=score))

    def nudge(self, player: Player) -> list[dict]:
        self.require_host(player)
        if not self.current_player():
            raise RoomError("There is no turn to play.")
        if time.monotonic() - self.last_action < NUDGE_AFTER:
            raise RoomError("Give them a little longer.")
        return self.auto_step()

    # ---------- chat ----------
    def _check_chat(self, player: Player) -> None:
        if not self.game:
            raise RoomError("Chat opens when the match starts.", "chat")
        now = time.monotonic()
        player.chat_times = [t for t in player.chat_times if now - t < CHAT_WINDOW]
        if len(player.chat_times) >= CHAT_BURST:
            raise RoomError("Slow down a little.", "chat")

    def _post(self, player: Player, kind: str, value, reply_to=None, **extra) -> dict:
        player.chat_times.append(time.monotonic())
        self.message_id += 1
        message = {"type": "chat", "id": self.message_id, "playerId": player.id,
                   "name": player.name, "color": player.color, "kind": kind,
                   "value": value, **extra}
        if kind != "sticker":          # emoji pop up on the board; they are not chat history
            # The quote is built here, so nobody can fake what another player said.
            quoted = next((m for m in self.messages if m["id"] == reply_to), None)
            if quoted:
                text = "🎤 Voice message" if quoted["kind"] == "voice" else quoted["value"][:60]
                message["reply"] = {"id": quoted["id"], "playerId": quoted["playerId"],
                                    "name": quoted["name"], "color": quoted["color"], "text": text}
            self.messages = (self.messages + [message])[-CHAT_HISTORY:]
        return message

    def chat(self, player: Player, kind, value, reply_to=None) -> dict:
        self._check_chat(player)
        if not isinstance(value, str):
            raise RoomError("Invalid message.", "chat")
        if kind == "text":
            # keep the zero-width joiner, which some emoji are built from
            value = "".join(" " if c.isspace() else c for c in value
                            if c.isspace() or c.isprintable() or c == "\u200d")
            value = " ".join(value.split())[:CHAT_MAX]
            if not value:
                raise RoomError("The message is empty.", "chat")
        elif not (kind == "quick" and value in QUICK_TEXTS or kind == "sticker" and value in STICKERS):
            raise RoomError("Invalid message.", "chat")
        return self._post(player, kind, value, reply_to)

    def voice_message(self, player: Player, mime: str, data: bytes, seconds: int,
                      reply_to=None) -> dict:
        self._check_chat(player)
        if mime not in VOICE_TYPES or not 0 < len(data) <= VOICE_MAX_BYTES:
            raise RoomError("That recording can't be sent.", "chat")
        clip = self.message_id + 1
        self.voice[clip] = (mime, data)
        while len(self.voice) > VOICE_PER_ROOM:
            del self.voice[min(self.voice)]
        return self._post(player, "voice", clip, reply_to,
                          seconds=max(1, min(VOICE_MAX_SECONDS, seconds)))

    def chat_info(self) -> dict:
        return {"stickers": STICKERS, "quick": QUICK_TEXTS, "history": self.messages}

    # ---------- serialisation ----------
    def snapshot(self, viewer: Player, events: list[dict]) -> dict:
        now = time.monotonic()
        current = self.current_player()
        return {
            "type": "state",
            "app": __version__,
            "version": self.version,
            "events": events,
            "you": viewer.id,
            "room": {
                "code": self.code,
                "mode": self.mode,
                "og": self.og,
                "size": MODES[self.mode],
                "bonusRolls": self.bonus_rolls,
                "hostId": self.host_id,
                "startProblem": None if self.game else self.start_problem(),
                "players": [
                    {
                        "id": p.id, "name": p.name, "color": p.color, "ready": p.ready,
                        "connected": p.connected, "left": p.left,
                        "partner": PARTNER[p.color] if self.mode == "team" else None,
                    }
                    for p in self.players
                ],
                "game": self.game.to_dict() if self.game else None,
                "autoIn": None if self.auto_at is None or not current
                          else round(max(0.0, self.auto_at - now), 1),
                "idleFor": round(now - self.last_action, 1) if current else 0,
                "nudgeAfter": NUDGE_AFTER,
            },
        }


class Hub:
    def __init__(self):
        self.rooms: dict[str, Room] = {}

    def create(self, mode: str) -> Room:
        if mode not in MODES:
            raise RoomError("Unknown game mode.")
        self.sweep()
        if len(self.rooms) >= MAX_ROOMS:
            raise RoomError("The server is busy. Please try again later.")
        while True:
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
            if code not in self.rooms:
                break
        room = self.rooms[code] = Room(code, mode)
        return room

    def get(self, code) -> Room:
        room = self.rooms.get(str(code or "").strip().upper())
        if not room:
            raise RoomError("Room not found. It may have expired or the server restarted.", "no_room")
        return room

    def sweep(self) -> None:
        now = time.monotonic()
        for code, room in list(self.rooms.items()):
            if not room.players or (room.empty_since and now - room.empty_since > ROOM_TTL):
                if room.timer:
                    room.timer.cancel()
                del self.rooms[code]

    def trim_voice(self) -> None:
        """Keep all stored clips under the memory budget, oldest rooms first."""
        total = sum(len(d) for r in self.rooms.values() for _, d in r.voice.values())
        for room in list(self.rooms.values()):
            while room.voice and total > VOICE_TOTAL_BYTES:
                total -= len(room.voice.pop(min(room.voice))[1])

    # ---------- broadcasting and timers ----------
    def publish(self, room: Room, events: list[dict] | None = None) -> None:
        """Re-arm the absent-player timer, then send everyone the new state."""
        self._arm(room)
        room.version += 1
        room.empty_since = None if any(p.connected for p in room.players) else (
            room.empty_since or time.monotonic())
        for p in room.players:
            if p.conn:
                p.conn.send(room.snapshot(p, events or []))

    def _arm(self, room: Room) -> None:
        if room.timer and room.timer is not asyncio.current_task():
            room.timer.cancel()
        room.timer = room.auto_at = None
        current = room.current_player()
        # Nothing is auto-played while nobody is watching.
        if not current or current.connected or not any(p.connected for p in room.players):
            return
        now = time.monotonic()
        delay = AUTO_STEP
        if not current.left and current.disconnected_at is not None:
            delay = max(AUTO_STEP, current.disconnected_at + DISCONNECT_GRACE - now)
        room.auto_at = now + delay
        room.timer = asyncio.create_task(self._auto(room, delay))

    async def _auto(self, room: Room, delay: float) -> None:
        await asyncio.sleep(delay)
        self.publish(room, room.auto_step())
