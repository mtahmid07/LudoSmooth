"""Real-browser test: several players, desktop and emulated phones.

    pip install playwright pytest && playwright install chromium
    pytest e2e -q
Screenshots are written to e2e/screenshots/.
"""
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from app.main import app, hub

SHOTS = Path(__file__).parent / "screenshots"
DEVICES = {
    "desktop": dict(viewport={"width": 1366, "height": 768}),
    "android": dict(viewport={"width": 360, "height": 740}, is_mobile=True, has_touch=True, device_scale_factor=2),
    "iphone": dict(viewport={"width": 390, "height": 664}, is_mobile=True, has_touch=True, device_scale_factor=2),
    "landscape": dict(viewport={"width": 844, "height": 390}, is_mobile=True, has_touch=True),
}


@pytest.fixture(scope="module")
def server():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    while not srv.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}", srv
    srv.should_exit = True
    thread.join(5)


def positions(page):
    """Where every visible token is drawn, as this player sees it."""
    return page.eval_on_selector_all(
        "#board .token",
        "els => els.filter(e => e.style.display !== 'none')"
        ".map(e => e.dataset.color + e.dataset.index + '@' + e.dataset.progress).sort()",
    )


def assert_in_sync(pages, room):
    deadline = time.time() + 8
    while True:
        views = [positions(p) for p in pages]
        if all(v == views[0] for v in views):
            return
        assert time.time() < deadline, "browsers disagree"
        time.sleep(0.2)


def overflow(page):
    return page.evaluate("document.documentElement.scrollWidth - innerWidth")


def test_four_browsers_play_together(server):
    url, _ = server
    SHOTS.mkdir(exist_ok=True)
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        pages = {}
        for name, options in DEVICES.items():
            context = browser.new_context(**options)
            page = context.new_page()
            page.on("pageerror", lambda e, n=name: errors.append(f"{n}: {e}"))
            page.on("console", lambda m, n=name: m.type == "error" and errors.append(f"{n}: {m.text}"))
            pages[name] = page
        host = pages["desktop"]
        players = list(pages.values())

        host.goto(url)
        host.screenshot(path=SHOTS / "01-home.png")
        host.fill("#name", "Rafi")
        host.click("#create")
        expect(host.locator("#lobby")).to_be_visible()
        link = host.input_value("#invite")
        code = link.split("room=")[1]

        for name, friend in (("android", "Nila"), ("iphone", "<b>Sam</b>"), ("landscape", "Tanim")):
            page = pages[name]
            page.goto(link)
            expect(page.locator("#inviteCode")).to_have_text(code)
            page.fill("#name", friend)
            page.click("#joinInvite")
            expect(page.locator("#readyBtn")).to_be_visible()
        expect(host.locator("#startBtn")).to_be_disabled()
        for page in players[1:]:
            page.click("#readyBtn")
        expect(host.locator("#startBtn")).to_be_enabled()
        host.screenshot(path=SHOTS / "02-lobby-desktop.png")
        pages["android"].screenshot(path=SHOTS / "03-lobby-phone.png", full_page=True)
        host.click("#startBtn")
        for page in players:
            expect(page.locator("#board")).to_be_visible()
            assert overflow(page) <= 0, "page scrolls sideways"

        room = hub.rooms[code]
        by_color = {p.color: pages[n] for p, n in zip(room.players, DEVICES)}

        def play(actions):
            done = 0
            deadline = time.time() + 150
            while done < actions:
                assert time.time() < deadline, "game stalled"
                game = room.game
                page = by_color[game.turn]
                version = room.version
                expect(page.locator("body")).to_have_attribute("data-version", str(version))
                if game.phase == "roll":
                    page.locator("#die:not([disabled])").click()
                else:
                    index = game.legal_moves()[0]
                    page.locator(f'.token.movable[data-index="{index}"]').click(force=True)
                for _ in range(100):
                    if room.version > version:
                        break
                    host.wait_for_timeout(50)
                assert room.version > version, "click had no effect"
                done += 1

        play(25)
        assert_in_sync(players, room)

        # Put tokens on the board (server side) and watch a capture and a move choice.
        def set_board(tokens, turn):
            for color, t in tokens.items():
                room.game.tokens[color] = list(t)
            room.game.turn, room.game.phase, room.game.sixes = turn, "roll", 0

        set_board({"red": [3, 20, 56, -1], "green": [44, 8, -1, -1],
                   "yellow": [30, 51, 53, -1], "blue": [12, 2, -1, -1]}, "red")
        for page in players:          # reload restores the official state
            page.reload()
            expect(page.locator("#board")).to_be_visible()
        assert_in_sync(players, room)
        play(12)
        assert_in_sync(players, room)
        for name, page in pages.items():
            page.wait_for_timeout(1500)
            page.screenshot(path=SHOTS / f"04-game-{name}.png")
            assert overflow(page) <= 0
        for name in ("android", "iphone", "desktop", "landscape"):
            box = pages[name].locator("#die").bounding_box()
            assert box["y"] + box["height"] <= DEVICES[name]["viewport"]["height"], f"{name}: dice off screen"

        # A player closes the tab and comes back through the same link.
        phone = pages["android"]
        context = phone.context
        phone.close()
        expect(host.locator("#players")).to_contain_text("offline")
        again = context.new_page()
        again.goto(link)
        expect(again.locator("#board")).to_be_visible()
        expect(host.locator("#players")).not_to_contain_text("offline")
        for color, page in by_color.items():
            if page is phone:
                by_color[color] = again
        pages["android"] = again
        players = list(pages.values())
        assert_in_sync(players, room)

        # Finish: red needs one exact roll of 1.
        set_board({"red": [56, 56, 56, 55]}, "red")
        room.game.dice, room.game.phase = 1, "move"
        for page in players:
            page.reload()
            expect(page.locator("#board")).to_be_visible()
        host.locator('.token.movable[data-index="3"]').click(force=True)
        expect(host.locator("#winTitle")).to_contain_text("You win")
        expect(again.locator("#winTitle")).to_contain_text("Rafi wins")
        host.wait_for_timeout(3000)
        host.screenshot(path=SHOTS / "05-winner.png")
        host.click("#again")
        for page in players:
            expect(page.locator("#modal")).to_be_hidden()
        assert all(p == -1 for t in room.game.tokens.values() for p in t)
        browser.close()
    assert not errors, errors


def test_og_mode_on_two_phones(server):
    url, _ = server
    SHOTS.mkdir(exist_ok=True)
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        a = browser.new_context(**DEVICES["android"]).new_page()
        b = browser.new_context(**DEVICES["iphone"]).new_page()
        for page in (a, b):
            page.on("pageerror", lambda e: errors.append(str(e)))
        a.goto(url)
        a.fill("#name", "Rafi")
        a.click('[data-mode="2"]')
        expect(a.locator("#ogNote")).to_be_hidden()
        a.click('#ruleSeg [data-og="1"]')
        expect(a.locator("#ogNote")).to_be_visible()
        a.screenshot(path=SHOTS / "06-og-home.png", full_page=True)
        a.click("#create")
        expect(a.locator("#lobbyNote")).to_be_visible()
        b.goto(a.input_value("#invite"))
        b.fill("#name", "Nila")
        b.click("#joinInvite")
        expect(b.locator("#lobbyNote")).to_be_visible()
        code = a.input_value("#invite").split("room=")[1]
        b.click("#readyBtn")
        a.click("#startBtn")
        expect(b.locator("#ogBadge")).to_be_visible()
        room = hub.rooms[code]
        assert room.game.og

        # Red has a pair on an ordinary square and has just rolled a 4.
        room.game.tokens["red"] = [5, 5, -1, -1]
        room.game.tokens["yellow"] = [29, -1, -1, -1]       # two squares behind red's block
        room.game.turn, room.game.phase, room.game.dice = "red", "move", 4
        a.reload()
        expect(a.locator("#board rect.block")).to_have_count(1)
        a.locator('.token.movable[data-color="red"][data-index="1"]').click(force=True)
        expect(a.locator("#pickPair")).to_have_text("Move both together (2 each)")
        # the browser's own focus ring must not be drawn (it scales up with the board)
        assert a.evaluate("[...document.querySelectorAll('#board .token')]"
                          ".every(t => getComputedStyle(t).outlineStyle === 'none')")
        expect(a.locator("#pickSolo")).to_have_text("Move one token (4)")
        a.screenshot(path=SHOTS / "07-og-choice.png")
        a.click("#pickPair")
        expect(b.locator("#turnText")).to_have_text("Your turn (Yellow)")
        assert room.game.tokens["red"][:2] == [7, 7]

        # An odd roll gives no choice: the tap moves one token straight away.
        room.game.tokens["red"] = [7, 7, -1, -1]
        room.game.turn, room.game.phase, room.game.dice = "red", "move", 3
        a.reload()
        a.locator('.token.movable[data-color="red"][data-index="1"]').click(force=True)
        expect(b.locator("#turnText")).to_have_text("Your turn (Yellow)")
        expect(a.locator("#chooser")).to_be_hidden()
        assert sorted(room.game.tokens["red"][:2]) == [7, 10]
        browser.close()
    assert not errors, errors


def test_phone_tap_on_pair_after_rolling_a_six(server, monkeypatch):
    """The real sequence: tap the dice, then finger-tap the stacked square."""
    url, _ = server
    monkeypatch.setattr("app.rooms.secrets.randbelow", lambda n: 5)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        a = browser.new_context(**DEVICES["iphone"]).new_page()
        b = browser.new_context(**DEVICES["android"]).new_page()
        a.goto(url)
        a.fill("#name", "A")
        a.click('[data-mode="2"]')
        a.click('#ruleSeg [data-og="1"]')
        a.click("#create")
        expect(a.locator("#lobby")).to_be_visible()
        code = a.input_value("#invite").split("room=")[1]
        b.goto(a.input_value("#invite"))
        b.fill("#name", "B")
        b.click("#joinInvite")
        b.click("#readyBtn")
        a.click("#startBtn")
        expect(a.locator("#board")).to_be_visible()
        hub.rooms[code].game.tokens["red"] = [2, 2, -1, -1]
        a.reload()
        a.locator("#die:not([disabled])").tap()
        expect(a.locator(".token.movable")).to_have_count(4)
        box = a.locator("#board").bounding_box()
        unit = box["width"] / 15
        # A is red, so the board is turned: progress 2 is at grid (6, 11)
        a.touchscreen.tap(box["x"] + 6.5 * unit, box["y"] + 11.5 * unit)
        expect(a.locator("#pickPair")).to_have_text("Move both together (3 each)")
        a.locator("#pickPair").tap()
        expect(a.locator("#turnText")).to_have_text("Your turn (Red)")
        a.wait_for_timeout(1500)
        assert hub.rooms[code].game.tokens["red"][:2] == [5, 5]
        browser.close()


CHECK_VIEW = """() => {
  const mine = document.querySelector('.seat .pname') && [...document.querySelectorAll('.seat')]
    .find(s => s.textContent.includes('(you)'));
  const color = mine.dataset.color, b = document.querySelector('#board').getBoundingClientRect();
  const yard = [...document.querySelectorAll(`#board .token[data-color="${color}"]`)].map(t => t.getBoundingClientRect());
  return {corner: mine.dataset.corner,
          yardBottomLeft: yard.every(r => r.x < b.x + b.width / 2 && r.y > b.y + b.height / 2),
          dieSeat: document.querySelector('#die').closest('.seat').dataset.color};
}"""


@pytest.mark.parametrize("device", list(DEVICES))
def test_own_court_is_near_and_dice_follows_the_turn(server, device):
    url, _ = server
    SHOTS.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        pages = [browser.new_context(**DEVICES[device]).new_page() for _ in range(4)]
        host = pages[0]
        host.goto(url)
        host.fill("#name", "Rafi")
        host.click("#create")
        expect(host.locator("#lobby")).to_be_visible()
        link = host.input_value("#invite")
        for page, name in zip(pages[1:], ("Nila", "Sam", "Tanim")):
            page.goto(link)
            page.fill("#name", name)
            page.click("#joinInvite")
            page.click("#readyBtn")
        host.click("#startBtn")
        room = hub.rooms[link.split("room=")[1]]
        for page in pages:
            expect(page.locator("#board")).to_be_visible()
        for turn in room.game.colors:
            room.game.turn = turn
            for n, page in enumerate(pages):
                page.reload()
                expect(page.locator(f'.seat[data-color="{turn}"] #die')).to_be_visible()
                view = page.evaluate(CHECK_VIEW)
                assert view == {"corner": "bl", "yardBottomLeft": True, "dieSeat": turn}, (n, view)
                box = page.locator("#die").bounding_box()
                size = DEVICES[device]["viewport"]
                assert box["y"] + box["height"] <= size["height"] and box["x"] >= 0
                assert overflow(page) <= 0
        host.screenshot(path=SHOTS / f"08-view-{device}.png")
        browser.close()


SPY = """
  window.__buzz = []; window.__tones = 0;
  navigator.vibrate = (p) => { window.__buzz.push(p); return true; };
  const make = AudioContext.prototype.createOscillator;
  AudioContext.prototype.createOscillator = function () { window.__tones++; return make.call(this); };
"""


def test_sounds_vibration_and_mute(server, monkeypatch):
    url, _ = server
    monkeypatch.setattr("app.rooms.secrets.randbelow", lambda n: 0)   # a 1 passes the turn
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        a = browser.new_context(**DEVICES["android"]).new_page()
        b = browser.new_context(**DEVICES["iphone"]).new_page()
        errors = []
        for page in (a, b):
            page.add_init_script(SPY)
            page.on("pageerror", lambda e: errors.append(str(e)))
        a.goto(url)
        a.fill("#name", "A")
        a.click('[data-mode="2"]')
        a.click("#create")
        expect(a.locator("#lobby")).to_be_visible()
        b.goto(a.input_value("#invite"))
        b.fill("#name", "B")
        b.click("#joinInvite")
        b.click("#readyBtn")
        a.click("#startBtn")
        expect(b.locator("#board")).to_be_visible()
        assert overflow(a) <= 0 and overflow(b) <= 0
        a.locator("#die:not([disabled])").tap()
        expect(b.locator("#turnText")).to_have_text("Your turn (Yellow)")
        b.wait_for_function("window.__buzz.length > 0 && window.__tones > 0")
        assert a.evaluate("window.__tones") > 0

        # Muting stops new sounds and vibration, and survives a reload.
        b.click("#soundBtn")
        b.click("#vibrateBtn")
        b.reload()
        expect(b.locator("#soundBtn")).to_have_attribute("aria-pressed", "false")
        b.locator("#die:not([disabled])").tap()
        expect(a.locator("#turnText")).to_have_text("Your turn (Red)")
        b.wait_for_timeout(1500)
        assert b.evaluate("[window.__tones, window.__buzz.length]") == [0, 0]
        b.screenshot(path=SHOTS / "09-sound-buttons.png")
        browser.close()
    assert not errors, errors


def test_home_burst_and_win_celebration(server, monkeypatch):
    url, _ = server
    monkeypatch.setattr("app.rooms.secrets.randbelow", lambda n: 0)   # always a 1
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        a = browser.new_context(**DEVICES["android"]).new_page()
        b = browser.new_context(**DEVICES["iphone"]).new_page()
        errors = []
        for page in (a, b):
            page.add_init_script(SPY)
            page.on("pageerror", lambda e: errors.append(str(e)))
        a.goto(url)
        a.fill("#name", "A")
        a.click('[data-mode="2"]')
        a.click("#create")
        expect(a.locator("#lobby")).to_be_visible()
        link = a.input_value("#invite")
        b.goto(link)
        b.fill("#name", "B")
        b.click("#joinInvite")
        b.click("#readyBtn")
        a.click("#startBtn")
        expect(b.locator("#board")).to_be_visible()
        room = hub.rooms[link.split("=")[1]]

        def one_step_from_home(tokens):
            room.game.tokens["red"] = tokens
            room.game.turn, room.game.phase, room.game.sixes = "red", "roll", 0
            a.reload()
            expect(a.locator("#die:not([disabled])")).to_be_visible()
            a.locator("#die").tap()

        # A token gets home, but the game goes on: burst and vibration, no confetti.
        one_step_from_home([55, -1, -1, -1])
        for page in (a, b):
            expect(page.locator(".fx-home")).to_have_count(1)
            expect(page.locator(".confetti")).to_have_count(0)
        assert [80, 50, 80, 50, 160] in a.evaluate("window.__buzz")
        assert 70 in b.evaluate("window.__buzz")
        a.wait_for_timeout(300)
        a.screenshot(path=SHOTS / "15-home-burst.png")
        expect(a.locator(".fx-home")).to_have_count(0)

        # The last token gets home: confetti on every screen, which then clears.
        one_step_from_home([56, 56, 56, 55])
        for page in (a, b):
            expect(page.locator(".confetti")).to_have_count(1)
        expect(a.locator("#modal")).to_be_visible()
        a.wait_for_timeout(700)
        a.screenshot(path=SHOTS / "16-win.png")
        a.click("#closeModal")       # the confetti never blocks taps
        for page in (a, b):
            expect(page.locator(".confetti")).to_have_count(0, timeout=8000)
        browser.close()
    assert not errors, errors


def clear_of(page, one, other):
    a, b = page.locator(one).bounding_box(), page.locator(other).bounding_box()
    return (a["x"] + a["width"] <= b["x"] or b["x"] + b["width"] <= a["x"]
            or a["y"] + a["height"] <= b["y"] or b["y"] + b["height"] <= a["y"])


def swipe_right(page, selector):
    """A real touch drag (CDP), so touch-action and scrolling behave as on a phone."""
    box = page.locator(selector).bounding_box()
    x, y = box["x"] + 20, box["y"] + box["height"] / 2
    cdp = page.context.new_cdp_session(page)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    for step in range(1, 9):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x + step * 11, "y": y}]})
        page.wait_for_timeout(16)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


@pytest.mark.parametrize("device", list(DEVICES))
def test_chat_emoji_reply_and_voice(server, device):
    url, _ = server
    SHOTS.mkdir(exist_ok=True)
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--use-fake-device-for-media-stream",
                                           "--use-fake-ui-for-media-stream"])
        a = browser.new_context(permissions=["microphone"], **DEVICES[device]).new_page()
        b = browser.new_context(**DEVICES["iphone"]).new_page()
        for page in (a, b):
            page.on("pageerror", lambda e: errors.append(str(e)))
        a.goto(url)
        a.fill("#name", "Rafi")
        a.click('[data-mode="2"]')
        a.click("#create")
        expect(a.locator("#lobby")).to_be_visible()
        b.goto(a.input_value("#invite"))
        b.fill("#name", "Nila")
        b.click("#joinInvite")
        b.click("#readyBtn")
        a.click("#startBtn")
        expect(b.locator("#board")).to_be_visible()
        size = DEVICES[device]["viewport"]
        for button in ("#emojiBtn", "#chatBtn"):
            box = a.locator(button).bounding_box()
            assert box["x"] >= 0 and box["y"] + box["height"] <= size["height"], f"{button} off screen"
            for other in ("#board", ".seat[data-corner=bl]"):
                assert clear_of(a, button, other), f"{button} covers {other}"
        left, right = (a.locator(s).bounding_box()["x"] for s in ("#emojiBtn", "#chatBtn"))
        assert left < size["width"] / 2 < right

        # Emojis: their own pop-up, shown on the board, not in the chat.
        a.click("#emojiBtn")
        expect(a.locator("#stickers button")).to_have_count(8)
        expect(a.locator("#chatPanel")).to_be_hidden()
        a.wait_for_timeout(350)  # let the pop-in animation finish
        assert clear_of(a, "#emojiPanel", "#emojiBtn"), "pop-up covers its button"
        popup = a.locator("#emojiPanel").bounding_box()
        assert popup["y"] >= 0 and popup["y"] + popup["height"] <= size["height"]
        a.screenshot(path=SHOTS / f"12-emoji-{device}.png")
        a.click('#stickers [data-sticker="laugh"]')
        expect(a.locator("#emojiPanel")).to_be_hidden()
        expect(b.locator(".seat[data-color=red] .bubble")).to_contain_text("😂")
        expect(b.locator("#chatCount")).to_be_hidden()

        a.click("#chatBtn")
        a.fill("#chatText", "<img src=x onerror=alert(1)> your turn")
        a.press("#chatText", "Enter")
        expect(b.locator("#chatCount")).to_have_text("1")
        b.click("#chatBtn")
        assert b.locator("#chatLog img").count() == 0
        panel = b.locator("#chatPanel").bounding_box()
        assert panel["height"] <= 0.45 * DEVICES["iphone"]["viewport"]["height"]

        # Swipe the opponent's message to reply to it.
        swipe_right(b, "#chatLog li >> nth=0")
        expect(b.locator("#replyName")).to_have_text("Replying to Rafi")
        b.fill("#chatText", "one second")
        b.press("#chatText", "Enter")
        expect(b.locator("#replyBar")).to_be_hidden()
        expect(a.locator("#chatLog .quote")).to_contain_text("your turn")

        # Record and send a voice message (Chromium's fake microphone).
        a.click("#micBtn")
        expect(a.locator("#recBar")).to_be_visible()
        a.wait_for_timeout(1500)
        a.click("#recSend")
        expect(b.locator("#chatLog .voice")).to_have_count(1)
        b.click("#chatLog .voice")
        expect(b.locator("#chatLog .voice")).to_have_class("voice playing")
        expect(b.locator("#chatLog .voice")).to_have_class("voice", timeout=8000)   # played to the end

        a.click("#micBtn")                                  # cancelling sends nothing
        a.click("#recCancel")
        expect(a.locator("#chatForm")).to_be_visible()
        a.wait_for_timeout(500)
        expect(b.locator("#chatLog .voice")).to_have_count(1)

        box = a.locator("#chatPanel").bounding_box()
        assert box["x"] >= 0 and box["y"] >= 0 and box["y"] + box["height"] <= size["height"] + 1
        assert overflow(a) <= 0 and overflow(b) <= 0
        b.screenshot(path=SHOTS / "13-chat-phone.png")
        a.screenshot(path=SHOTS / f"14-chat-{device}.png")

        a.reload()                                          # history survives, emojis excluded
        expect(a.locator("#board")).to_be_visible()
        a.click("#chatBtn")
        expect(a.locator("#chatLog li")).to_have_count(3)
        expect(a.locator("#chatLog .voice")).to_have_count(1)
        browser.close()
    assert not errors, errors


def test_connection_drop_recovers_without_reload(server, monkeypatch):
    url, _ = server
    monkeypatch.setattr("app.rooms.secrets.randbelow", lambda n: 0)   # a 1 passes the turn
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        a = browser.new_context().new_page()
        b = browser.new_context().new_page()
        a.goto(url)
        a.fill("#name", "A")
        a.click('[data-mode="2"]')
        a.click("#create")
        expect(a.locator("#lobby")).to_be_visible()
        code = a.input_value("#invite").split("room=")[1]
        b.goto(url)
        b.fill("#name", "B")
        b.fill("#code", code.lower())
        b.click("#joinForm button")
        b.click("#readyBtn")
        a.click("#startBtn")
        expect(b.locator("#board")).to_be_visible()
        # The server drops B's socket; the page must reconnect by itself.
        player = hub.rooms[code].players[1]
        old = player.conn
        app_loop_close(old)
        a.wait_for_timeout(2500)
        assert player.conn is not None and player.conn is not old
        a.click("#die")
        expect(b.locator("#turnText")).to_have_text("Your turn (Yellow)", timeout=8000)
        browser.close()


def app_loop_close(conn):
    """Close a server connection from the test thread."""
    loop = conn.writer.get_loop()
    loop.call_soon_threadsafe(conn.close)
