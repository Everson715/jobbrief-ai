# Sprint 2 — Core Backend, Worker P0/P1 & Importação Assíncrona

- **Status:** Concluída
- **Fases Cobertas:** Fase 1.2 (API, Worker Priorizado & Import URL)
- **Board:** [GitHub Project #9](https://github.com/users/Everson715/projects/9)

---

## Objetivo
Transformar o Walking Skeleton da Sprint 1 em uma arquitetura backend resiliente com banco SQLite WAL versionado por Alembic, FastAPI protegido localmente (`127.0.0.1`), Worker isolado com filas P0/P1, streaming SSE via `task_events` e extração em cascata por URL.

## Escopo e Ordem Recomendada de Execução

| Ordem | Issue | Título | Prioridade | Dependências |
| :---: | :---: | :--- | :---: | :--- |
| 1 | [#7](https://github.com/Everson715/jobbrief-ai/issues/7) | Schema SQLite WAL, Migrations Alembic e Modelos ORM completos | `P0` | Sprint 1 |
| 2 | [#21](https://github.com/Everson715/jobbrief-ai/issues/21) | `CompanyResolver` (`canonical_domain`) e merge determinístico de empresas | `P0` | `#7` |
| 3 | [#8](https://github.com/Everson715/jobbrief-ai/issues/8) | API FastAPI (`127.0.0.1`) com segurança local (`Host`/`Origin`, `Content-Type`), `PIIRedactor` e endpoints core | `P0` | `#4`, `#7` |
| 4 | [#9](https://github.com/Everson715/jobbrief-ai/issues/9) | Worker isolado (filas P0/P1), Semáforos e SSE via `task_events` | `P0` | `#3`, `#7` |
| 5 | [#10](https://github.com/Everson715/jobbrief-ai/issues/10) | Extração em cascata (`/jobs/import-url`) e fallback (`/jobs/import-text`) | `P1` | `#1`, `#7`, `#9`, `#21` |

## Critérios de Pronto (Definition of Done)
- `alembic upgrade head` limpo, com linha inicial automática em `job_status_history`, índice `idx_company_briefings_active` e tabela `app_settings`.
- API rejeitando `Host`/`Origin` inválidos e `Content-Type` ausente; `PIIRedactor`, `GET /tasks?status=...`, `POST /tasks/{id}/cancel` e `/export` cobertos por testes.
- Worker executando imports P0 com SSE fechando no evento terminal `stream_closed` e rotina de retenção de 7 dias em `task_events`.
- `/jobs/import-url` resolvendo ATS, JSON-LD, HTML genérico e falhando graciosamente com `login_wall_or_blocked` para redirecionar ao `import-text`.

---

## O que foi feito
> *A preencher conforme as issues desta sprint forem executadas.*

- [x] `#7` — Schema SQLite WAL + Alembic + modelos ORM (`feat/7-schema-alembic`, 15 tabelas, trigger `trg_jobs_initial_status_history`, `app_settings`, `idx_company_briefings_active`, `transition_job_status` + testes em `test_db_schema.py`)
- [x] `#21` — `CompanyResolver` + merge determinístico (`feat/21-company-resolver`, `extract_canonical_domain` com blocklist de ATS, `normalize_company_slug`, promoção/auto-merge, reconciliação de briefings + testes em `test_company_resolver.py`)
- [x] `#8` — FastAPI local (`127.0.0.1`) + `LocalSecurityMiddleware` (ASGI puro: `Host`/`Origin`/`Content-Type`) + `PIIRedactor` + `/profile`, `/jobs`, `/companies`, `/tasks`, `/export` + testes em `test_pii_redactor.py` e `test_api_core.py`
- [x] `#9` — `worker.py` (filas P0/P1 em slots independentes, semáforos LLM/coletor/domínio, heartbeat/lease recovery, cancelamento gracioso, retenção 7d em `task_events`) + SSE (`/tasks/{id}/events`, `/runs/{id}/events`, `Last-Event-ID`, `stream_closed`) + `POST /runs/{id}/cancel` + testes em `test_worker_sse.py`
- [x] `#10` — `job_extractor.py` (cascata ATS → JSON-LD → OpenGraph/HTML + LLM → `import-text`, falha graciosa `login_wall_or_blocked`) + `import_pipeline.py` (`CompanyResolver` + `CompanyBoard` + `JobSource`) + `POST /jobs/import-url` & `POST /jobs/import-text` + testes em `test_job_extractor.py`

### Decisões / Notas da Sprint
- **Issue `#7`:** `alembic>=1.13,<2.0` adicionado ao `backend/pyproject.toml`. Trigger SQLite `trg_jobs_initial_status_history` garante inserção automática da linha inicial (`from_status = NULL`, `to_status = NEW.user_status`) em `job_status_history`. `import_tasks` inclui `server_default` compatível com o spike `sqlite_queue.py`.
