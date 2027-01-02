# Sprint 4 — Coleta Tier 1, Catálogo Multi-Board & Integridade

- **Status:** Concluída
- **Fases Cobertas:** Fase 2 (Coleta Tier 1 & Catálogo Multi-Board)
- **Board:** [GitHub Project #9](https://github.com/users/Everson715/projects/9)

---

## Objetivo
Habilitar a coleta automatizada em lote (`SearchRun` P1) sobre conectores estruturados Tier 1 (Global + BR/LatAm), com contract tests no CI, catálogo multi-board, normalização salarial multi-moeda, deduplicação em 2 níveis e ciclo de vida confiável de vagas.

## Escopo e Ordem Recomendada de Execução

| Ordem | Issue | Título | Prioridade | Dependências |
| :---: | :---: | :--- | :---: | :--- |
| 1 | [#13](https://github.com/Everson715/jobbrief-ai/issues/13) | `BaseJobCollector` e Conectores Tier 1 (A): Greenhouse, Lever, Ashby + Contract Tests | `P1` | `#1`, `#7` |
| 2 | [#22](https://github.com/Everson715/jobbrief-ai/issues/22) | Conectores Tier 1 (B): Workable, SmartRecruiters e Recruitee + Contract Tests | `P1` | `#13` |
| 3 | [#23](https://github.com/Everson715/jobbrief-ai/issues/23) | Conectores Tier 1 (C): Gupy público (BR/LatAm) e Feeds RSS/Atom/JSON + Contract Tests | `P1` | `#13` |
| 4 | [#24](https://github.com/Everson715/jobbrief-ai/issues/24) | Deduplicação em 2 níveis (`run_jobs`) e Ciclo de Vida de Vagas (`missed_runs_count`) | `P1` | `#7`, `#13`, `#21` |
| 5 | [#14](https://github.com/Everson715/jobbrief-ai/issues/14) | Catálogo Multi-Board, Search Planner, Salário Multi-Moeda (FX) e `/runs/estimate` | `P1` | `#13`, `#22`, `#23`, `#21` |

## Critérios de Pronto (Definition of Done)
- Todos os 8 conectores Tier 1 cobertos por **contract tests** com fixtures gravadas no CI + `scripts/smoke_collectors.py`.
- Deduplicação cross-source validada em testes (`1 jobs` + `N job_sources` + `run_jobs.outcome = 'duplicate'`) e `missed_runs_count` incrementando **somente** em sucesso do board.
- `data/ats_catalog.json` semente populado (Global + BR/LatAm), `POST /runs/estimate` funcional e filtro salarial multi-moeda com `fx_rates_updated_at`.

---

## O que foi feito
> *A preencher conforme as issues desta sprint forem executadas.*

- [x] `#13` — `BaseJobCollector` + Grupo A (Greenhouse, Lever, Ashby) + Contract Tests (`backend/app/collectors/base.py`, `greenhouse.py`, `lever.py`, `ashby.py`, `backend/tests/fixtures/collectors/`, `backend/tests/test_collectors_contracts.py` com 16 contract tests offline + `backend/scripts/smoke_collectors.py`; `201 passed` no `pytest`)
- [x] `#22` — Grupo B (Workable, SmartRecruiters, Recruitee) + Contract Tests (`backend/app/collectors/workable.py`, `smartrecruiters.py`, `recruitee.py`, fixtures e contract tests em `backend/tests/test_collectors_contracts.py` + `smoke_collectors.py`; `204 passed` no `pytest`)
- [x] `#23` — Grupo C (Gupy público + RSS/Atom/JSON) + Contract Tests (`backend/app/collectors/gupy.py`, `feed.py`, `fetch_payload` em `base.py`, fixtures Gupy/RSS/Atom/JSON Feed e contract tests em `backend/tests/test_collectors_contracts.py` + `smoke_collectors.py` com `--url`; `210 passed` no `pytest`)
- [x] `#24` — Dedup 2 níveis (`run_jobs`) + Ciclo de Vida (`missed_runs_count`) (`backend/app/services/normalizer.py` e `backend/tests/test_dedup_lifecycle.py`; `214 passed` no `pytest`)
- [x] `#14` — Catálogo Multi-Board + Search Planner + Multi-Moeda (FX) + `/runs/estimate` (`data/ats_catalog.json`, `backend/app/services/catalog.py`, `salary.py`, `planner.py`, `cost_estimator.py`, `POST /api/v1/runs/estimate` e `backend/tests/test_catalog_planner_fx.py`; `219 passed` no `pytest`)

### Decisões / Notas da Sprint
- *(registrar aqui boards adicionados ao catálogo, taxas de dedup observadas e ajustes de parsers)*
