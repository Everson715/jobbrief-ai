# Sprint 6 — Automação Contínua, Tier 2 Opt-in & Pós-v1

- **Status:** Concluída
- **Fases Cobertas:** Fase 4 (Automação Contínua & Tier 2 Opt-in) + Fase 5 (Evoluções Pós-v1)
- **Board:** [GitHub Project #9](https://github.com/users/Everson715/projects/9)

---

## Objetivo
Fechar a operação recorrente do sistema (scheduler, painel de fontes e custos), oferecer conectores Tier 2 com Playwright isolado estritamente sob opt-in auditável e iniciar as evoluções pós-v1 de alto valor para o candidato.

## Escopo e Ordem Recomendada de Execução

| Ordem | Issue | Título | Prioridade | Dependências |
| :---: | :---: | :--- | :---: | :--- |
| 1 | [#17](https://github.com/Everson715/jobbrief-ai/issues/17) | Agendamento Recorrente, Cancelamento de Runs e Painel de Fontes/Custos | `P2` | Sprint 4 |
| 2 | [#18](https://github.com/Everson715/jobbrief-ai/issues/18) | Conectores Tier 2 Opt-in (Wellfound, Indeed, Glassdoor) com Playwright Isolado | `P3` | `#17` |
| 3 | [#19](https://github.com/Everson715/jobbrief-ai/issues/19) | Evoluções Pós-v1: Adaptação de CV, Alertas (Telegram/Discord) e Prep de Entrevista | `P3` | Sprint 5, `#17` |

## Critérios de Pronto (Definition of Done)
- Coletas agendadas rodando, cancelando graciosamente (`POST /runs/{id}/cancel`), retomando após crash e exibindo `estimated_cost_usd` + `run_source_logs` em `/sources` e `/runs`.
- Tier 2 desligado por padrão, exigindo aceite explícito (`tier2_opt_in_at`), rodando em `BrowserContext` efêmero com env sanitizado e bloqueio de IPs privados via `context.route()`.
- Backlog pós-v1 (`#19`) priorizado e entregas incrementais documentadas.

---

## O que foi feito
> *A preencher conforme as issues desta sprint forem executadas.*

- [x] `#17` — Scheduler + cancelamento de runs + telas `/sources` e `/runs` (`backend/app/services/scheduler.py`, `backend/app/api/v1/sources.py`, `runs.py`, `backend/tests/test_sources_runs_scheduler.py` e páginas `/sources` e `/runs` no `frontend/`)
- [x] `#18` — Conectores Tier 2 Opt-in (Playwright isolado + `context.route()`) (`backend/app/collectors/tier2_optin/` com `PlaywrightIsolatedFetcher`, `build_sanitized_browser_env`, `validate_browser_request_url`, `WellfoundCollector`, `IndeedCollector`, `GlassdoorCollector` e `backend/tests/test_tier2_optin.py`)
- [x] `#19` — Evoluções Pós-v1 (CV, Alertas Telegram/Discord, Prep de Entrevista) (`backend/app/services/notifications.py`, `career_prep.py`, endpoints `GET /jobs/{id}/tailor-resume`, `GET /jobs/{id}/interview-prep`, `GET /runs/alerts/preview` e `backend/tests/test_post_v1_features.py`)

### Decisões / Notas da Sprint
- *(registrar aqui resultados de estabilidade de fontes Tier 2 e prioridades pós-v1)*
