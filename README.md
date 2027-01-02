# JobBrief AI

Plataforma local-first de coleta inteligente de vagas, avaliação de aderência por perfil e geração de briefings verificados sobre **como cada empresa funciona**.

## Documentação

- [Software Design Document (SDD v1.3 — Baseline Congelada)](./docs/sdd.md)
- [SDD-OPS — Camada de Operação e Confiabilidade (v0.2)](./docs/sdd-ops.md)
- [Decision & Implementation Log (`docs/decisions.md`)](./docs/decisions.md)
- [Sprints e Diário de Execução (`docs/sprints/`)](./docs/sprints/README.md)
- [GitHub Project #9 — Roadmap & Kanban](https://github.com/users/Everson715/projects/9)

## Stack e Decisões Iniciais

- **Backend:** Python (FastAPI em `127.0.0.1:8000` + Worker assíncrono isolado + SQLite WAL / SQLAlchemy 2.0 / Alembic)
- **Frontend:** Next.js (App Router) + TypeScript + Tailwind CSS + TanStack Query
- **LLM Padrão (Fase 1.1+):** Gemini (Google AI API), mantendo abstração *provider-agnostic* para OpenAI, Anthropic e Ollama local
- **Segurança:** IP pinning anti-SSRF (`httpcore`/`httpx`), defesa em profundidade contra prompt injection, validação `Host`/`Origin`, redação *best-effort* de PII

## Status Atual & Próximo Passo

- **Sprint 0 (Planejamento & SDD v1.3 / SDD-OPS v0.2):** Concluída
- **Sprint 1 (Fase 1.0 Spikes + Fase 1.1 Walking Skeleton & Mini-Eval):** Concluída (`142` testes automatizados em `pytest` + CI GitHub Actions + baseline `backend/evals/baseline_v1.md`)
- **Sprint 2 (Fase 1.2 — Core Backend, Worker P0/P1 & Importação):** Concluída (`185` testes automatizados em `pytest` cobrindo `#7`, `#21`, `#8`, `#9` e `#10`)
- **Sprint 3 (Fase 1.3 — Dashboard Web Local MVP v1):** Concluída (`#11` e `#12` — `/`, `/profile`, `/jobs/[id]`, Modal Import URL/Texto com SSE e Briefing verificado)
- **Sprint 4 (Fase 2 — Coleta Tier 1 & Catálogo Multi-Board):** Concluída (`219` testes automatizados em `pytest` cobrindo `#13`, `#22`, `#23`, `#24` e `#14` — 8 conectores Tier 1, dedup 2 níveis, ciclo de vida, catálogo `data/ats_catalog.json`, filtro multi-moeda FX, Search Planner e `POST /runs/estimate`)
- **Sprint 5 (Fase 3 — Escala, Embeddings & Golden Set):** Concluída (`225` testes automatizados em `pytest` cobrindo `#15` e `#16` — `EmbeddingRanker` Top-N, telemetria de prompt caching, `POST /jobs/re-evaluate-stale`, Golden Set de 40 casos e `evals/run_eval.py`)
- **Sprint 6 (Fase 4 + Fase 5 — Automação Contínua, Tier 2 Opt-in & Pós-v1):** Concluída (`242` testes automatizados em `pytest` cobrindo `#17`, `#18` e `#19` — Scheduler recorrente, `/sources` e `/runs`, conectores Tier 2 Playwright isolados com opt-in, adaptação de CV, prep de entrevista e alertas `fit >= 85`)
- **Próximo Passo — Sprint 7:** Hardening, Pipelines Reais & Sistemas Distribuídos (`docs/sprints/sprint-07-hardening-e-sd.md`)

## Como Rodar Localmente

```bash
# 1. Backend API (http://127.0.0.1:8000)
cd backend
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000

# 2. Worker isolado (filas P0/P1 + SSE task_events)
cd backend
.venv/bin/python -m app.worker

# 3. Frontend Dashboard (http://127.0.0.1:3000)
cd frontend
npm run dev
```
