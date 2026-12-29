# Ludo with Friends

Online multiplayer Ludo that runs in the browser. Private rooms, invite links, 2/3/4 players and 2 vs 2, no accounts.

## Run it on your computer

Needs Python 3.11 or newer.

    python -m venv .venv
    source .venv/bin/activate          # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    uvicorn app.main:app --reload

Open http://localhost:8000. To try two players, use a normal window and a private window.

## Put it online

Three different kinds of hosting are involved:

| What | What it does | Used here |
|---|---|---|
| GitHub repository | Stores the source code. It does not run it. | Yes |
| Frontend hosting (GitHub Pages, Vercel, Netlify) | Serves HTML, CSS and JavaScript files. GitHub Pages cannot run Python or keep a WebSocket server running. | Not needed |
| Python backend hosting (Render, Railway) | Runs the server program all the time and holds the live connections. | Render |

The Python server also serves the web page, so one Render service gives you one link and there is nothing to connect or configure (no CORS, no second URL).

### 1. Upload to GitHub
1. Create a new repository at https://github.com/new (public or private).
2. Choose **uploading an existing file**, then drag in the *contents* of this folder (`app`, `static`, `requirements.txt`, ... so that `requirements.txt` is at the top level).
3. Commit.

### 2. Deploy on Render
1. Sign in at https://render.com with GitHub.
2. **New > Web Service**, then pick the repository.
3. Set:
   - Language: `Python 3`
   - Region: `Singapore` (closest to Bangladesh)
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT --ws-max-size 4096`
   - Instance type: `Free`
4. Deploy. Your link looks like `https://<name>.onrender.com`.

(`render.yaml` holds the same settings if you prefer **New > Blueprint**.)

### Render free tier limits (checked December 2026; they change, so re-check)
- Sleeps after 15 minutes with no HTTP request or incoming WebSocket message. Waking takes about a minute. An open game sends a heartbeat every 25 s, so it should stay awake while people are connected.
- 750 instance hours per workspace per month, 512 MB RAM, and a monthly bandwidth cap (reported as 5 GB).
- Render may restart a free service at any time. **Rooms live in memory, so a restart or a new deploy ends running games.**
- Do not push to GitHub while friends are playing: Render redeploys on each push.

If sleeping or restarts become a problem, a paid Render instance (from about $7/month) does not sleep.
Alternative: Railway has a free plan with a small monthly usage credit. Vercel is a poor fit for this long-running server.

**Run only one instance / one worker.** Room state is held in the process.

## Rules used

- Clockwise turns: Red, Green, Yellow, Blue. 52-square track, 5-square home column.
- A 6 is needed to leave the yard. A 6 gives another roll, even if no token can move.
- Three 6s in a row: the third is cancelled and the turn ends. Earlier moves stay.
- Safe squares: the 4 start squares and 4 star squares. Colours share them without capture.
- Landing on an opponent elsewhere sends it to its yard. Passing over does nothing.
- Blockade (host can switch off): two tokens of one colour on a track square stop opponents passing or landing. Leaving your yard onto your own start square is always allowed.
- Bonus roll (host can switch off): for a capture or for getting a token home.
- Exact number needed to finish. If any move is legal you must make one. If all legal moves are identical, the server makes it.
- 3 or 4 players: the first to finish wins; the rest may play on for places.
- 2 vs 2: Red+Yellow against Green+Blue. No capturing or blocking your partner. When your four are home you roll for your partner. The team wins when all eight are home.

## Disconnections
- Reopen the same link in the same browser and you get your seat back.
- If it is your turn while you are away, the server waits 45 s, then plays for you until you return.
- If someone is connected but idle for 30 s, the host can press **Play turn for them**.
- Pressing **Leave** hands your seat to the server for the rest of the game.
- If the host is gone for 45 s, another player becomes host.

## How it is built
- Backend: Python, FastAPI, WebSockets. No database.
- Frontend: plain HTML, CSS, JavaScript and SVG. No build step.
- The server rolls the dice, checks every move and owns the state. The browser only sends requests (roll, move token N) and draws what it receives.

| Path | Contents |
|---|---|
| `app/engine.py` | Ludo rules |
| `app/rooms.py` | Rooms, lobby, reconnection, auto-play |
| `app/main.py` | Web server and WebSocket protocol |
| `static/` | The web client |
| `tests/` | Rule tests and multiplayer server tests |
| `e2e/` | Browser tests |

## Tests

    pip install -r requirements-dev.txt
    python -m pytest                    # rules + server (about 5 minutes)
    python -m playwright install chromium
    python -m pytest e2e                # browser test

## Not yet verified
- Safari and Firefox, and real phones. Phone layouts were tested only by emulation in Chromium.
- The public deployment.
