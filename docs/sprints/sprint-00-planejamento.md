# Sprint 0 — Planejamento, Arquitetura & Setup do Projeto

- **Status:** Concluída
- **Data:** 2026-12-06
- **Milestone / Escopo:** Definição do SDD, mitigação prévia de riscos, repositório GitHub e estruturação do Roadmap no GitHub Projects.

---

## Objetivo
Fechar uma especificação técnica madura, validada contra riscos reais (segurança, custo, privacidade, confiabilidade da fila e alucinação de LLM), congelar a baseline de documentação e montar o board de execução antes de escrever a primeira linha de código.

---

## O que foi feito

### 1. Software Design Document (`docs/sdd.md`) — Evolução v1.0 → v1.3 (congelada)
- **v1.0:** definição do problema, arquitetura local-first (FastAPI + Playwright + Next.js), tiers de fontes e conceito do Briefing da Empresa.
- **v1.1:** inclusão de seção dedicada de segurança (Prompt Injection + SSRF), transparência de PII (redação + Ollama), estratégia de descoberta de tokens no Tier 1 (+ Workable, SmartRecruiters, Recruitee, Gupy), Tier 2 como opt-in, revisão do modelo de dados (`run_jobs`, `profile_version`/`prompt_version`, ciclo de vida, histórico de funil, salário estruturado), verificação programática de citações, estágio de embeddings, worker isolado, plano de avaliação com Golden Set e inversão do roadmap pela fatia vertical (`/jobs/import-url` + Briefing).
- **v1.2:** IP pinning anti-DNS-rebinding no `SafeHttpClient`, `raw_resume_text` isolado de LLMs em nuvem, `CitationVerifier` com match numérico exato + política `< 60%`, detector heurístico de prompt injection, `/jobs/import-url` assíncrono (`202` + SSE) + extração em cascata + fallback `/jobs/import-text` (incluindo política explícita para LinkedIn), tabela `company_boards`, `UNIQUE` de idempotência em `job_evaluations`, claim atômico/heartbeat SQLite, contract tests com fixtures e mini-eval antecipado para a Fase 1.
- **v1.3 (baseline congelada):** IPC entre FastAPI e Worker via tabela append-only `task_events` (SSE tailing com `Last-Event-ID`), filas priorizadas P0/P1 com `attempts`/`dead`, `input_text` em `import_tasks`, distinção semântica `briefing_status` vs. `confidence_level`, normalizador numérico PT/EN + mínimo de fatos (`insufficient_evidence`) + entailment padrão em fatos críticos, política salarial multi-moeda, índice parcial de `slug`, semáforos, `/runs/estimate`, `/export` e fatiamento da Fase 1 em 1.0 → 1.3.
- **Errata aplicada (`9724d4c`):** nota no topo de `docs/sdd.md` apontando para `docs/decisions.md`.

### 2. Decision & Implementation Log (`docs/decisions.md`)
- Priorização formal das pendências de implementação (P0 → P5): validação `Host`/`Origin` + `Content-Type`, spike `aiosqlite` + cancelamento/listagem de `import_tasks`, retenção de 7 dias + evento `stream_closed` no SSE, regras de borda do `CitationVerifier` (faixas, rodadas de investimento, números por extenso, `$` → `USD`), ajustes de dados (`job_status_history` inicial, índice `idx_company_briefings_active`, `app_settings`) e **ADR-01: Gemini (Google AI API)** como provedor LLM padrão.

### 3. Repositório GitHub e Project Board
- Repositório público criado em [`Everson715/jobbrief-ai`](https://github.com/Everson715/jobbrief-ai) com `README.md`, `.gitignore`, `docs/sdd.md` e `docs/decisions.md`.
- **GitHub Project #9** (`JobBrief AI — Roadmap`) criado e vinculado ao repositório com:
  - Colunas Kanban (`Status`): `Backlog` · `A Fazer` · `Em Progresso` · `Revisão / Testes` · `Concluído`;
  - Campos customizados coloridos: `Phase`, `Priority` e `Sprint`;
  - **7 labels**, **8 milestones** e **24 issues** com dependências e critérios de aceite detalhados (incluindo divisão de épicos e cobertura de `sanitizer.py`, `PIIRedactor`, `CompanyResolver` e Dedup/Ciclo de Vida).

---

## Entregas / Commits
- `7c85ebf` — `docs: add initial SDD v1.3, decisions log, and README`
- `9724d4c` — `docs: add errata pointer from SDD v1.3 to decisions.md`

## Próximo Passo
Iniciar a **Sprint 1** pela **Issue `#2`** (`NumericNormalizer` + `CitationVerifier`), seguida de `#3` e `#1`.
