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

## Próximo Passo — Fase 1.0 (Spikes de Risco)

1. `spike_ip_pinning.py` — IP pinning com `httpx`/`httpcore` + teste local de DNS rebinding
2. `numeric_normalizer.py` + `citation_verifier.py` — faixas, rodadas de funding, numerais por extenso e testes unitários
3. `spike_sqlite_claim.py` — claim atômico concorrente com `aiosqlite` + `BEGIN IMMEDIATE`
