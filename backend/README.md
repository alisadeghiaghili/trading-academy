# Trading Academy — Backend

FastAPI application for the Trading Academy platform: authentication and
licensing, learning modules/lessons/quizzes with progress tracking, paper
trading with wallets and simulated order execution, gamification (XP,
levels, badges, daily challenges, leaderboards, tutorials, pattern games),
market-data ingestion (Celery tasks + Binance/CoinGecko fetchers from the
`shared` library), WebSocket market streaming, and i18n-aware error handling.

## Running

See the repository root [README](../README.md) for the full quick start
(Docker Compose or manual setup). Inside this container the app is served by
uvicorn on port 8000; the shared analysis library lives at `/app/trading_academy`.

## Database

- Schema is managed with Alembic (`alembic upgrade head`); `app.seed_data`
  and `app.seed_gamification` populate curriculum and gamification content.
- The paper-trading wallet starts at 10,000 simulated funds per user.

## Tests

`pytest` runs against SQLite (no PostgreSQL required) — see `app/../tests/`.