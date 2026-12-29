# Deployment

GitHub stores the code. Render runs the Python server, which also serves the web page.

## Render settings (Web Service)
| Setting | Value |
|---|---|
| Language | Python 3 |
| Branch | `main` |
| Region | Singapore |
| Build command | `pip install -r requirements.txt` |
| Start command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT --ws-max-size 4096` |
| Instance type | Free |
| Health check path | `/healthz` |
| Auto-Deploy | After CI Checks Pass |

## Free plan limits (checked December 2026)
- Sleeps after 15 minutes without an HTTP request or incoming WebSocket message; waking takes about a minute.
- 750 instance hours per workspace per month.
- Files and in-memory rooms are lost on sleep, restart or deploy.

## Verify a release
Open `/healthz` on the live site and check that `version` matches the release, then play a short two-player game.

## Rollback
In Render, open **Deploys**, pick the last good deploy and choose **Rollback**. Then fix `main` with `git revert` so the next deploy does not bring the fault back.
