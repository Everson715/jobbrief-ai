# Sprint 5 — Escala, Embeddings & Golden Set

- **Status:** Concluída
- **Fases Cobertas:** Fase 3 (Escala, Embeddings & Golden Set)
- **Board:** [GitHub Project #9](https://github.com/users/Everson715/projects/9)

---

## Objetivo
Otimizar custo e qualidade do funil de ranqueamento em coletas maiores introduzindo o estágio de embeddings (Top-N), medindo empiricamente o prompt caching e consolidando um Golden Set de 30–50 vagas para prevenir regressões em prompts e modelos.

## Escopo e Ordem Recomendada de Execução

| Ordem | Issue | Título | Prioridade | Dependências |
| :---: | :---: | :--- | :---: | :--- |
| 1 | [#15](https://github.com/Everson715/jobbrief-ai/issues/15) | Estágio de Embeddings (Top-N), Reavaliação Seletiva e Medição de Prompt Caching | `P2` | Sprint 4 |
| 2 | [#16](https://github.com/Everson715/jobbrief-ai/issues/16) | Golden Set Completo (30–50 vagas) e Suite de Regressão Offline | `P2` | `#6`, `#15` |

## Critérios de Pronto (Definition of Done)
- `EmbeddingClient` reduzindo chamadas ao LLM nas `SearchRuns` sem exceder 10% de falsos negativos em `strong_apply`.
- Reavaliação seletiva operacional na API/UI quando `profile_version` mudar.
- Relatório reproduzível do `backend/evals/run_eval.py` com baselines de `Precision@10`, `Spearman ρ`, `Citation Verification Rate`, medição real de prompt caching e comparativo Gemini Flash/Pro vs. Ollama mínimo recomendado.

---

## O que foi feito
> *A preencher conforme as issues desta sprint forem executadas.*

- [x] `#15` — Embeddings Top-N + reavaliação seletiva + benchmark de prompt caching (`backend/app/services/embeddings.py`, telemetria `cached_tokens`/`cache_hit_rate` em `backend/app/llm/client.py`, endpoint `POST /api/v1/jobs/re-evaluate-stale` e `backend/tests/test_embeddings_caching.py`; `222 passed` no `pytest`)
- [x] `#16` — Golden Set (30–50 vagas) + `evals/run_eval.py` (`backend/evals/golden_set.json` com 35 vagas reais + 5 injections, `backend/evals/run_eval.py`, `golden_baseline_v1.json`/`.md` e `backend/tests/test_golden_eval.py` — `P@10=1.0000`, `Spearman ρ=0.9996`, `Embedding Top-24 FN=0.0833` economizando `11` chamadas LLM, `Citation Verification Rate=1.0000`, `Prompt Cache Hit Rate=0.7081`)

### Decisões / Notas da Sprint
- *(registrar aqui métricas obtidas no Golden Set e comparativo de custo/qualidade entre modelos)*
