# Sprint 7 — Hardening, Pipelines Reais & Sistemas Distribuídos

- **Status:** Planejada
- **Fases Cobertas:** Pós-v1 — Confiabilidade, Integração End-to-End & Segurança
- **Origem:** Auditoria multi-skill (`arquitetura-integracao`, `seguranca-sistemas`, `sistemas-distribuidos`, `UI/UX`)

---

## Objetivo
Fechar os gaps operacionais identificados na auditoria (pipelines reais de execução no worker, hardening de rede/CSRF/backup e completude da UI) e aplicar os conceitos de **Sistemas Distribuídos** que trazem confiabilidade mensurável para uma arquitetura **local-first sobre SQLite WAL**, evitando *overengineering*.

## Escopo e Ordem Recomendada de Execução

| Ordem | Item | Título | Prioridade | Dependências |
| :---: | :---: | :--- | :---: | :--- |
| 1 | `S7-1` | Pipelines Reais no Worker (`run_pipeline.py`, `re_evaluate`, `briefing_refresh` e Scheduler) | `P0` | Sprint 4, 5, 6 |
| 2 | `S7-2` | Fundamentos de Sistemas Distribuídos: Transactional Outbox, Fencing Tokens, Backoff+Jitter & Circuit Breaker | `P0` | `S7-1` |
| 3 | `S7-3` | Hardening de Segurança & Backup (`SafeHttpClient.post`, CSRF em `DELETE`, export completo) | `P1` | Sprint 6 |
| 4 | `S7-4` | UI/UX: Feedback de Erros em `/sources` e `/runs` + Painéis `#19` (CV, Entrevista e Alertas) | `P1` | `S7-1` |

---

## Detalhamento de Sistemas Distribuídos (`S7-2`)

### 1. Transactional Outbox (Fim do Dual-Write em `task_events`)
- **Problema atual:** `finish_task` / `finish_run` e `append_task_event('stream_closed')` executam em **duas transações SQLite separadas**, abrindo janela para eventos órfãos ou `stream_closed` atrasado (causa raiz do flake em `test_worker_lease_recovery_dead_letter_and_cancellation`).
- **Solução:** unificar a transição final (`status = completed|failed|cancelled|dead`) e o `INSERT INTO task_events` na **mesma transação `BEGIN IMMEDIATE`**, garantindo atomicidade *all-or-nothing* entre estado e evento SSE.

### 2. Fencing Tokens (`attempts` / `lease_epoch`)
- **Problema atual:** se um worker pausar/congelar por mais de `90s` e perder o lease para outro worker, ao acordar ele pode persistir resultados obsoletos antes de falhar no `finish_task`.
- **Solução:** usar o contador monotônico `attempts` (incrementado atomicamente no `claim`) como **fencing token**. Toda escrita de estado (`update_heartbeat`, `finish_task`, `finish_run` e persistência de resultados no banco) valida `WHERE id = :id AND worker_id = :worker_id AND attempts = :expected_attempt`, rejeitando qualquer worker zumbi.

### 3. Retry com Backoff Exponencial + Full Jitter + Circuit Breaker
- **Problema atual:** falhas transitórias (`429`, `502`, `503`, `504`, timeouts de rede) falham na primeira tentativa; boards fora do ar ou bloqueando o bot são consultados repetidamente em todas as runs.
- **Solução:**
  - **Retry com Full Jitter:** apenas em erros transitórios idempotentes (máx. 3 tentativas, respeitando `Retry-After` quando presente, com `sleep(random.uniform(0, min(cap, base * 2 ** attempt)))`).
  - **Circuit Breaker por `board_id` / domínio** (persistido em `app_settings` ou memória do worker + log): estados `closed` → `open` (após N falhas seguidas, com `cooldown`) → `half_open` (1 sonda para reabrir). Evita desperdício de janela e bloqueios por excesso de requisições.

### 4. Testes de Falha (Chaos / Fault Injection Offline)
- Worker lento que perde lease e tenta gravar com `attempts` antigo (**fencing rejeita**).
- Crash simulado entre estágios (`collecting` → `ranking` → `matching`) com retomada idempotente sem duplicar `jobs` nem `job_evaluations`.
- Simulação de `429` + `Retry-After` e abertura/recuperação (`half_open` → `closed`) do Circuit Breaker.

---

## O que NÃO entra (evitando *overengineering*)
Para manter a premissa **local-first** (API + Worker + SQLite WAL em máquina local ou VM única), descartamos deliberadamente:
- **Consenso distribuído (Raft / Paxos / ZooKeeper / etcd):** há apenas um nó de coordenação (SQLite WAL com `BEGIN IMMEDIATE` serializa escritas sem eleição de líder).
- **Two-Phase Commit (2PC) entre serviços:** não há múltiplos bancos independentes; a atomicidade local do SQLite resolve via *Transactional Outbox*.
- **Relógios vetoriais:** ordenação causal de eventos SSE já é garantida pelo `id INTEGER PRIMARY KEY AUTOINCREMENT` de `task_events`.
- **Brokers externos (Kafka / RabbitMQ / Redis):** a fila P0/P1 em SQLite atende à escala pessoal sem infraestrutura extra.

---

## Critérios de Pronto (Definition of Done)
- `POST /api/v1/runs` executa o pipeline completo (`SearchPlanner` → Coletores → Dedup/Ciclo de vida → `EmbeddingRanker` Top-N → `JobMatcher` → `BriefingEngine` + `CitationVerifier`) e atualiza `metrics_json` e `estimated_cost_usd`.
- `re_evaluate`, `briefing_refresh` e o scheduler recorrente funcionam ponta a ponta no worker.
- `finish_task`/`finish_run` + `stream_closed` são atômicos (zero flakes nos testes de SSE/lease) e protegidos por fencing token.
- Coletores usam backoff + jitter e circuit breaker; webhooks usam `SafeHttpClient` com IP pinning; UI exibe erros e painéis de `#19`.

---

## O que foi feito
> *A preencher conforme os itens desta sprint forem executados.*

- [ ] `S7-1` — Pipelines Reais no Worker (`run_pipeline.py`, `re_evaluate`, `briefing_refresh`, scheduler no loop)
- [ ] `S7-2` — Transactional Outbox + Fencing Token + Backoff/Jitter + Circuit Breaker + Testes de Falha
- [ ] `S7-3` — Hardening (`SafeHttpClient.post` no webhook, CSRF em `DELETE`, export JSON completo)
- [ ] `S7-4` — UI/UX (feedback de erros em `/sources` e `/runs` + painéis `#19` na UI)
