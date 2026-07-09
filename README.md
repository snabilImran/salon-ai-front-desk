# 💇‍♀️ AI Front Desk — Beauty & Salon

An AI receptionist for beauty salons: answers customer questions from the salon's own
documents (RAG), and — in later phases — books appointments (MCP tools), reads intake
forms (OCR), and answers the phone (voice agent).

**Demo salon:** Glow & Grace Beauty Salon (fictional).

## Project layout
```
backend/    Python FastAPI server — the AI brain (RAG pipeline)
frontend/   Next.js chat widget — what customers see
ROADMAP.md  The 7-phase build plan with plain-English explanations
```

## Run it (Phase 1)

### 1. Backend
```powershell
cd backend
python -m venv venv
venv\Scripts\pip install -r requirements.txt
copy .env.example .env      # then paste your OpenAI API key into .env
venv\Scripts\python -m app.ingest    # build the knowledge index (one-time)
venv\Scripts\uvicorn app.main:app --reload --port 8000
```

### 2. Frontend
```powershell
cd frontend
npm run dev
```
Open http://localhost:3000 and ask: *"How much is balayage?"* or *"What's your cancellation policy?"*
