"""End-to-end protocol tests against a real uvicorn server over real WebSockets."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import websockets

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def url():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, LUDO_DISCONNECT_GRACE="1.0", LUDO_AUTO_STEP="0.05", LUDO_NUDGE_AFTER="0.3")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
        cwd=ROOT, env=env,
    )
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    yield f"ws://127.0.0.1:{port}/ws"
    proc.terminate()
    proc.wait(5)


class Client:
    def __init__(self, ws):
        self.ws, self.state, self.welcome, self.seen = ws, None, None, []

    async def send(self, **msg):
        await self.ws.send(json.dumps(msg))

    async def recv(self):
        msg = json.loads(await asyncio.wait_for(self.ws.recv(), 5))
        self.seen.append(msg)
        if msg["type"] == "state":
            self.state = msg
        if msg["type"] == "welcome":
            self.welcome = msg
        return msg

    async def until(self, predicate):
        if self.state and predicate(self.state["room"]):
            return self.state["room"]
        while True:
            msg = await self.recv()
            if msg["type"] == "state" and predicate(msg["room"]):
                return msg["room"]

    async def error(self):
        while True:
            msg = await self.recv()
            if msg["type"] == "error":
                return msg


async def connect(url):
    return Client(await websockets.connect(url))


async def make_room(url, mode, n):
    host = await connect(url)
    await host.send(type="create", mode=mode, name="P0")
    await host.until(lambda r: True)
    code = host.welcome["code"]
    clients = [host]
    for i in range(1, n):
        c = await connect(url)
        await c.send(type="join", code=code, name=f"P{i}")
        await c.send(type="ready", ready=True)
        await c.until(lambda r: any(p["ready"] for p in r["players"] if p["id"] == c.welcome["playerId"]))
        clients.append(c)
    return code, clients


async def start(clients):
    await clients[0].until(lambda r: r["startProblem"] is None)
    await clients[0].send(type="start")
    for c in clients:
        await c.until(lambda r: r["game"] is not None)


async def sync(clients):
    """Wait until everyone holds the newest version, then check they agree."""
    newest = max(c.state["version"] for c in clients)
    for c in clients:
        while c.state["version"] < newest:
            await c.recv()
    games = [c.state["room"]["game"] for c in clients]
    assert all(g == games[0] for g in games)
    return games[0]


async def play_turn(clients):
    """One action by whoever's turn it is; everyone must receive the same result."""
    game = clients[0].state["room"]["game"]
    actor = next(c for c in clients
                 if any(p["id"] == c.welcome["playerId"] and p["color"] == game["turn"]
                        for p in c.state["room"]["players"]))
    version = actor.state["version"]
    if game["phase"] == "roll":
        await actor.send(type="roll")
    else:
        await actor.send(type="move", token=game["legal"][-1])
    for c in clients:
        while c.state["version"] <= version:
            msg = await c.recv()
            assert msg["type"] != "error", msg
    return await sync(clients)


@pytest.mark.parametrize("mode,n", [("2", 2), ("3", 3), ("4", 4), ("team", 4)])
def test_full_game_stays_in_sync_in_every_mode(url, mode, n):
    async def run():
        _, clients = await make_room(url, mode, n)
        for c in clients[1:]:
            await c.until(lambda r: len(r["players"]) == n)
        await start(clients)
        await sync(clients)
        game = clients[0].state["room"]["game"]
        assert len(game["colors"]) == n and game["teamMode"] == (mode == "team")
        for turns in range(4000):
            if game["phase"] == "over":
                break
            game = await play_turn(clients)
            if turns % 30 == 0:
                await asyncio.sleep(0.5)          # stay under the rate limit
            else:
                await asyncio.sleep(0.13)
            if game["winners"]:
                break
        assert game["winners"], "no winner"
        assert len(game["winners"]) == (2 if mode == "team" else 1)
        await clients[0].send(type="rematch")
        for c in clients:
            room = await c.until(lambda r: r["game"] and not r["game"]["winners"])
            assert all(p == -1 for t in room["game"]["tokens"].values() for p in t)
        for c in clients:
            await c.ws.close()

    asyncio.run(run())


def test_lobby_rules_and_cheating_are_rejected(url):
    async def run():
        code, (host, guest) = await make_room(url, "2", 2)
        third = await connect(url)
        await third.send(type="join", code=code, name="Late")
        assert (await third.error())["code"] == "full"
        await third.send(type="join", code="ZZZZZZ", name="x")
        assert (await third.error())["code"] == "no_room"
        await third.send(type="rejoin", code=code, token="forged")
        assert (await third.error())["code"] == "bad_token"
        await third.send(type="roll")
        assert (await third.error())["code"] == "no_room"
        await third.ws.send("not json")
        assert (await third.error())["code"] == "bad"

        await guest.send(type="start")
        assert "host" in (await guest.error())["message"]
        await start([host, guest])
        await guest.send(type="roll")
        assert "turn" in (await guest.error())["message"]
        await host.send(type="move", token=0)
        assert (await host.error())["message"]
        await host.send(type="move", token="0")
        assert (await host.error())["message"]
        await third.send(type="join", code=code, name="Late")
        assert (await third.error())["code"] == "started"
        # nobody can push a dice value or a board at the server
        await host.send(type="roll", value=6, dice=6)
        room = await host.until(lambda r: any(e["type"] == "roll" for e in host.state["events"]))
        assert room["game"]["dice"] in range(1, 7)
        await guest.until(lambda r: r["game"] is not None)
        assert host.welcome["token"] not in json.dumps(guest.seen)

    asyncio.run(run())


def test_disconnect_reconnect_and_autoplay(url):
    async def run():
        code, (host, guest) = await make_room(url, "2", 2)
        await start([host, guest])
        await host.send(type="roll")
        await host.until(lambda r: any(e["type"] == "roll" for e in host.state["events"]))
        await sync([host, guest])
        before = host.state["room"]["game"]
        token, gid = guest.welcome["token"], guest.welcome["playerId"]

        await guest.ws.close()
        room = await host.until(lambda r: not r["players"][1]["connected"])
        assert room["game"]["tokens"] == before["tokens"]

        back = await connect(url)
        await back.send(type="rejoin", code=code, token=token)
        room = await back.until(lambda r: r["game"] is not None)
        assert back.welcome["playerId"] == gid and room["game"]["tokens"] == before["tokens"]
        await host.until(lambda r: r["players"][1]["connected"])

        # A soft rejoin (another tab) must not steal a live seat.
        other = await connect(url)
        await other.send(type="rejoin", code=code, token=token, soft=True)
        assert (await other.error())["code"] == "seat_in_use"

        # Stay away past the grace period on your turn: the server plays it.
        await back.ws.close()
        await host.until(lambda r: not r["players"][1]["connected"])
        game = host.state["room"]["game"]
        for _ in range(60):
            if game["turn"] == "yellow":
                break
            version = host.state["version"]
            if game["phase"] == "roll":
                await host.send(type="roll")
            else:
                await host.send(type="move", token=game["legal"][0])
            await host.until(lambda r: host.state["version"] > version)
            game = host.state["room"]["game"]
        assert game["turn"] == "yellow"
        await host.until(lambda r: r["game"]["turn"] == "red")

    asyncio.run(run())


def test_host_handover_leave_and_nudge(url):
    async def run():
        code, (host, guest) = await make_room(url, "2", 2)
        await start([host, guest])
        await asyncio.sleep(0.4)
        await guest.send(type="nudge")
        assert "host" in (await guest.error())["message"]
        await host.send(type="nudge")
        await guest.until(lambda r: any(e["type"] == "roll" for e in guest.state["events"]))
        await host.send(type="leave")
        room = await guest.until(lambda r: r["players"][0]["left"])
        assert room["hostId"] == guest.welcome["playerId"]

    asyncio.run(run())


def test_brief_drop_keeps_host_role_long_one_hands_it_over(url):
    async def run():
        code, (host, guest) = await make_room(url, "4", 2)
        token, hid = host.welcome["token"], host.welcome["playerId"]
        await host.ws.close()
        room = await guest.until(lambda r: not r["players"][0]["connected"])
        assert room["hostId"] == hid
        back = await connect(url)
        await back.send(type="rejoin", code=code, token=token)
        room = await back.until(lambda r: True)
        assert room["hostId"] == hid
        await back.ws.close()
        await guest.until(lambda r: r["hostId"] == guest.welcome["playerId"])

    asyncio.run(run())


def test_chat_is_shared_cleaned_limited_and_kept(url):
    async def run():
        code, (host, guest) = await make_room(url, "2", 2)
        await host.send(type="chat", kind="text", value="early")
        assert (await host.error())["code"] == "chat"          # not before the match
        await start([host, guest])

        async def heard(client):
            while True:
                msg = await client.recv()
                if msg["type"] == "chat":
                    return msg

        await host.send(type="chat", kind="text", value="  hi \u202e <b>there</b>\n" + "x" * 500)
        a, b = await heard(host), await heard(guest)
        assert a == b and a["value"].startswith("hi <b>there</b> xx") and len(a["value"]) == 120
        assert a["name"] == "P0" and a["playerId"] == host.welcome["playerId"]
        await guest.send(type="chat", kind="sticker", value="laugh")
        assert (await heard(host))["value"] == "laugh"
        for bad in ({"kind": "sticker", "value": "nope"}, {"kind": "quick", "value": "made up"},
                    {"kind": "text", "value": "   "}, {"kind": "text", "value": 7}, {"kind": "x"}):
            await guest.send(type="chat", **bad)
            assert (await guest.error())["code"] == "chat"
        for _ in range(5):
            await host.send(type="chat", kind="quick", value="Oops!")
        assert "Slow" in (await host.error())["message"]

        back = await connect(url)
        await back.send(type="rejoin", code=code, token=guest.welcome["token"])
        await back.until(lambda r: True)
        history = back.welcome["chat"]["history"]
        assert [m["value"] for m in history[1:3]] == ["Oops!", "Oops!"]
        assert all(m["kind"] != "sticker" for m in history)

    asyncio.run(run())


def test_replies_and_voice_messages(url):
    base = url.replace("ws://", "http://").removesuffix("/ws")

    def http(path, token, data=None, **headers):
        request = urllib.request.Request(base + path, data=data,
                                         headers={"X-Seat-Token": token, **headers})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.read(), response.headers["content-type"]
        except urllib.error.HTTPError as error:
            return error.code, error.read(), None

    async def run():
        code, (host, guest) = await make_room(url, "2", 2)
        await start([host, guest])

        async def heard(client):
            while True:
                msg = await client.recv()
                if msg["type"] == "chat":
                    return msg

        await host.send(type="chat", kind="text", value="your move")
        first = await heard(guest)
        await guest.send(type="chat", kind="text", value="wait", replyTo=first["id"],
                         reply={"text": "forged"})
        answer = await heard(guest)
        assert answer["reply"]["text"] == "your move" and answer["reply"]["name"] == "P0"
        await guest.send(type="chat", kind="text", value="x", replyTo=9999)
        assert "reply" not in await heard(guest)

        mine, theirs = guest.welcome["token"], host.welcome["token"]
        audio = {"Content-Type": "audio/webm;codecs=opus", "X-Duration": "99",
                 "X-Reply-To": str(first["id"])}
        call = lambda *a, **k: asyncio.to_thread(http, *a, **k)
        assert (await call(f"/voice/{code}", "forged", b"abc", **audio))[0] == 403
        assert (await call("/voice/ZZZZZZ", mine, b"abc", **audio))[0] == 404
        assert (await call(f"/voice/{code}", mine, b"x" * 500_000, **audio))[0] in (413, 0)
        assert (await call(f"/voice/{code}", mine, b"abc", **{"Content-Type": "text/html"}))[0] == 400
        assert (await call(f"/voice/{code}", mine, b"RIFFvoice", **audio))[0] == 200
        note = await heard(host)
        while note["kind"] != "voice":
            note = await heard(host)
        assert note["seconds"] == 15 and note["reply"]["id"] == first["id"]
        status, body, mime = await call(f"/voice/{code}/{note['value']}", theirs)
        assert (status, body, mime) == (200, b"RIFFvoice", "audio/webm")
        assert (await call(f"/voice/{code}/{note['value']}", "forged"))[0] == 403

    asyncio.run(run())
