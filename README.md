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
- **Próximo Passo — Sprint 2 (Fase 1.2 — Core Backend, Worker P0/P1 & Importação):**
  1. `#7` — Schema SQLite WAL, Migrations Alembic e Modelos ORM completos
  2. `#21` — `CompanyResolver` (`canonical_domain`) e merge determinístico de empresas
  3. `#8` — API FastAPI (`127.0.0.1`) com segurança local (`Host`/`Origin`, `Content-Type`), `PIIRedactor` e endpoints core
  4. `#9` — Worker isolado (filas P0/P1), Semáforos e SSE via `task_events`
  5. `#10` — Extração em cascata (`/jobs/import-url`) e fallback (`/jobs/import-text`)
