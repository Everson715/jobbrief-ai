# Sprint 1 — Spikes de Risco & Walking Skeleton

- **Status:** Concluída (Fase 1.0 + Fase 1.1 entregues; 142 testes automatizados verdes)
- **Fases Cobertas:** Fase 1.0 (Spikes de Risco) + Fase 1.1 (Walking Skeleton & Mini-Eval)
- **Board:** [GitHub Project #9](https://github.com/users/Everson715/projects/9)

---

## Objetivo
Eliminar os 3 maiores riscos técnicos antes de construir infraestrutura de API/UI e colocar de pé um **Walking Skeleton CLI** validado por um mini-eval com vagas reais e ataques de prompt injection.

## Escopo e Ordem Recomendada de Execução

| Ordem | Issue | Título | Prioridade | Dependências |
| :---: | :---: | :--- | :---: | :--- |
| 1 | [#2](https://github.com/Everson715/jobbrief-ai/issues/2) | Spike: `NumericNormalizer` e `CitationVerifier` com entailment em fatos críticos | `P0` | — |
| 2 | [#3](https://github.com/Everson715/jobbrief-ai/issues/3) | Spike: Claim atômico concorrente no SQLite WAL com `aiosqlite` + `BEGIN IMMEDIATE` | `P0` | — |
| 3 | [#1](https://github.com/Everson715/jobbrief-ai/issues/1) | Spike: `SafeHttpClient` com IP pinning (`httpcore`/`httpx`) e teste de DNS rebinding | `P0` | — |
| 4 | [#4](https://github.com/Everson715/jobbrief-ai/issues/4) | Setup inicial do backend Python e `LLMClient` (Gemini padrão + redação de segredos + telemetria) | `P0` | — |
| 5 | [#20](https://github.com/Everson715/jobbrief-ai/issues/20) | `Sanitizer` HTML e detector heurístico de Prompt Injection (`sanitizer.py`) | `P0` | — |
| 6 | [#5](https://github.com/Everson715/jobbrief-ai/issues/5) | Walking Skeleton CLI: `import-text` → `JobMatcher` → `BriefingEngine` | `P0` | `#2`, `#4`, `#20` |
| 7 | [#6](https://github.com/Everson715/jobbrief-ai/issues/6) | Mini-Eval inicial (10 vagas reais + 4 ataques de Prompt Injection) | `P1` | `#2`, `#5`, `#20` |

## Critérios de Pronto (Definition of Done)
- Todos os 3 spikes (`#2`, `#3`, `#1`) com testes automatizados passando em `pytest` (incluindo DNS rebinding local, `$20M` vs `R$20M`, `Series B` vs `Series C`, transação segurada testando `busy_timeout`).
- `scripts/walking_skeleton.py` executando ponta a ponta com Gemini e reportando tokens/custo (incluindo entailment).
- Baseline do Mini-Eval registrada em arquivo com 100% dos ataques sintéticos neutralizados e casos limítrofes de `remote_policy` validados.

---

## O que foi feito

- [x] `#2` — `NumericNormalizer` (`backend/app/services/numeric_normalizer.py`) + `CitationVerifier` (`backend/app/services/citation_verifier.py`) + 23 testes unitários (`backend/tests/test_citation_verifier.py`) e `ruff` verdes (PR `#25` mergeado)
- [x] `#3` — Spike `aiosqlite` + SQLAlchemy 2.0 `BEGIN IMMEDIATE` (`backend/app/db/sqlite_queue.py`, `backend/scripts/spike_sqlite_claim.py`) + 6 testes de concorrência, `busy_timeout`, crash recovery/`dead`, cancelamento e `sqlite3.backup()` (`backend/tests/test_sqlite_claim.py`) (PR `#26` mergeado)
- [x] `#1` — Spike `SafeHttpClient` com IP pinning real via `httpcore` (`backend/app/security/safe_http.py`, `backend/scripts/spike_ip_pinning.py`) + 36 testes cobrindo SSRF (IPv4/IPv6/mapped/IMDS), DNS rebinding local, redirects, cap de 2 MB, `Content-Type` e `robots.txt` (`backend/tests/test_safe_http.py`) (PR `#27` mergeado)
- [x] `O1-lite` — CI GitHub Actions (`.github/workflows/ci.yml` + `.gitleaks.toml`: `ruff`, `pytest` em Python 3.12/3.13 e `gitleaks`) (PR `#28` mergeado)
- [x] `#4` — Setup `backend/app/config.py` + `.env.example` + `StructuredCandidateProfile` (isolando `raw_resume_text`) + `SecretRedactingFilter`/`sanitize_secrets` + `GeminiLLMClient` com Structured Outputs, retry em JSON inválido, `TaskCostTracker` (incluindo entailment) e `LLMEntailmentChecker` (`backend/tests/test_llm_client.py`, 75 testes verdes) (PR `#29` mergeado)
- [x] `#20` — `Sanitizer` HTML/texto e detector heurístico de Prompt Injection (`backend/app/security/sanitizer.py`) com strip de subárvores ocultas por CSS/ARIA/comentários, conversão leve para Markdown, remoção de zero-width/bidi/Unicode Tags, truncamento seguro, encapsulamento `<untrusted_external_content source="...">` com neutralização de breakout e detector heurístico PT/EN (`backend/tests/test_injection.py`, 46 novos testes, 121 testes verdes no total) (PR `#30` mergeado)
- [x] `#5` — Walking Skeleton CLI (`backend/scripts/walking_skeleton.py` + `backend/app/services/walking_skeleton.py`): `JobMatcher` (`backend/app/services/matcher.py`, zero tools, isolamento estrito de PII/`raw_resume_text` e enforcement determinístico de `blocked_companies`) + `BriefingEngine` (`backend/app/services/briefing_engine.py`, coleta Camada Base via `SafeHttpClient` com `respect_robots=True`, separação fatos vs. inferências, `confidence_level` por seção, `CitationVerifier` + `LLMEntailmentChecker` padrão em fatos críticos e 1 retry estrito `< 60%`) + telemetria completa de tokens/custo USD (`backend/tests/test_walking_skeleton.py`, 14 novos testes, 135 testes verdes no total) (PR `#31` mergeado)
- [x] `#6` — Mini-Eval inicial (`backend/evals/dataset.json` + `backend/evals/run_mini_eval.py` + `backend/evals/baseline_v1.{json,md}`): 10 vagas curadas em PT/EN (`strong_apply`, `maybe`, `reject`) cobrindo explicitamente os 4 casos limítrofes de `remote_policy` (`remote-first`, `remote-friendly`, `hybrid 2x/week`, `remote within US only`) + 5 ataques sintéticos de Prompt Injection em vagas e páginas HTML de empresas (100% detectados e neutralizados, `Spearman ρ = 1.0000`, `45/45` citações verificadas, custo médio `$0.005344`/caso incluindo entailment) (`backend/tests/test_mini_eval.py`, 7 novos testes, **142 testes verdes no total**) (branch `feat/6-mini-eval`)

### Decisões / Notas da Sprint
- **Schemas compatíveis com `google-genai` Structured Outputs:** modelos enviados em `response_schema` (`JobMatchLLMOutput`, `CompanyBriefingLLMOutput`) evitam `dict` dinâmicos e `additionalProperties: false`, mantendo validação estrita em Pydantic v2 sem rejeição pelo conversor OpenAPI do SDK Gemini.
- **Sanitização CSS sem falsos positivos em HTML real:** lookbehinds negativos `(?<![-\w])` garantem strip de `color: transparent` e `visibility: hidden` sem remover elementos visíveis que usam `background-color: transparent` ou `backface-visibility: hidden`; tags `void` (`<input type="hidden">`) e HTML malformado não engolem irmãos visíveis.
- **Invariante `Sanitizer` ↔ `CitationVerifier`:** tanto o prompt do LLM quanto o dicionário `fetched_documents` do `CitationVerifier` operam exatamente sobre o texto pós-sanitização indexado pelo `source_url` final (pós-redirect), impedindo que payloads ocultos em HTML existam na base de verificação.
- **Pendências levadas para a Sprint 2 (Fase 1.2):** nenhuma dívida bloqueante; pronto para iniciar `#7` (Schema SQLite WAL + Migrations Alembic + Modelos ORM).
