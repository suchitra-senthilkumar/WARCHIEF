# War Chief Frontend

Vite + React + TypeScript client for the War Chief War Room & Village Planner.

## Setup & Run

```bash
cd frontend
npm install
# Optional: set VITE_API_URL (defaults to http://localhost:8000)
# cp .env.example .env
npm run dev
```

Open `http://localhost:5173`. If the FastAPI backend is not running or unreachable, the UI automatically switches to **Offline Chronicle Mode** using bundled sample battle replay and village data.

## Build

```bash
npm run build
```
