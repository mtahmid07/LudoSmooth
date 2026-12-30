# Ludo Smooth

[![CI](https://github.com/mtahmid07/LudoSmooth/actions/workflows/ci.yml/badge.svg)](https://github.com/mtahmid07/LudoSmooth/actions/workflows/ci.yml)

Online multiplayer Ludo that runs in the browser. No account, nothing to install.

**Play:** https://ludosmooth.onrender.com
*(Free hosting: after a quiet spell the first load takes about a minute.)*

## Features
- Private rooms with invitation links
- 2, 3 and 4 players, and 2 vs 2
- Classic rules or OG Mode
- In-match chat with voice messages and replies, plus animated emojis
- The server rolls the dice and checks every move
- Reconnect to a running game; the server covers for absent players
- Works on desktop and mobile layouts

## Quick start
Needs Python 3.11 or newer.

    python -m venv .venv
    .venv\Scripts\activate             # macOS/Linux: source .venv/bin/activate
    pip install -r requirements.txt
    uvicorn app.main:app --reload

Open http://localhost:8000. Use a normal and a private window to try two players.

## Tests
    pip install -r requirements-dev.txt
    python -m pytest                    # rules, server, release checks (about 5 minutes)
    python -m playwright install chromium
    python -m pytest e2e                # browser tests

## Documentation
| Document | Contents |
|---|---|
| [Game rules](docs/RULES.md) | The exact ruleset and disconnection behaviour |
| [Architecture](docs/ARCHITECTURE.md) | Components and the WebSocket protocol |
| [Deployment](docs/DEPLOYMENT.md) | Render setup, limits and rollback |
| [Contributing](CONTRIBUTING.md) | Branches, commits, versions and releases |
| [Roadmap](docs/ROADMAP.md) | Known gaps and ideas |
| [Changelog](CHANGELOG.md) | What changed in each version |

## Technology
Python, FastAPI and WebSockets on the server; plain HTML, CSS, JavaScript and SVG in the browser. No database and no build step.
