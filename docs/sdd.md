# Software Design Document (SDD) — JobBrief AI
> **Plataforma Local-First de Coleta Inteligente de Vagas e Briefing de Empresas**

- **Versão:** 1.3 (Baseline congelada para execução da Fase 1)
- **Data:** 2026-12-06
- **Stack Principal:** Python (FastAPI + Worker Assíncrono + Playwright Opt-in + SQLAlchemy) · Next.js (React + TypeScript) · LLM + Embeddings
- **Status:** Pronto para Fase 1.0 (Spikes de Risco)

> **Nota de Errata / Decisões de Implementação:** Esta baseline v1.3 está congelada. Refinamentos operacionais e decisões fechadas após o congelamento (validação `Host`/`Origin` + `Content-Type`, cancelamento/listagem de `import_tasks`, retenção/`stream_closed` em `task_events`, regras do `CitationVerifier`, `app_settings`, linha inicial em `job_status_history` e ADR-01 Gemini) estão documentados com autoridade em [`docs/decisions.md`](./decisions.md) e devem ser lidos em conjunto com este SDD.

---

## 1. Visão Geral e Objetivos

### 1.1 Contexto e Problema
Procurar vagas qualificadas exige tempo repetitivo em duas frentes distintas:
1. **Descoberta e triagem:** monitorar dezenas de quadros de ATS, feeds e portais, filtrar ruído (vagas desalinhadas de senioridade, stack, salário ou modelo de trabalho) e lidar com anúncios duplicados ou expirados.
2. **Pesquisa sobre a empresa:** antes de investir tempo em uma candidatura, o candidato precisa entender *como a empresa realmente funciona* — produto, modelo de negócio, cultura de engenharia, stack real, reputação e sinais de risco.

### 1.2 Proposta da Solução
O **JobBrief AI** é uma aplicação web local-first centrada em dois pilares complementares:
1. **Inteligência sob demanda (Fatia Vertical):** a partir de uma URL colada (`/jobs/import-url`) ou texto colado (`/jobs/import-text` para portais atrás de login como LinkedIn), o sistema avalia a aderência da vaga e gera um **Briefing estruturado da empresa** com citações verificadas por código.
2. **Coleta multi-fonte confiável:** combina ATS públicos estruturados (Tier 1), feeds e descoberta assistida de quadros de vagas, mantendo fontes web frágeis (Tier 2) como módulos estritamente **opt-in**.

### 1.3 Escopo

| Dentro do Escopo (v1) | Fora do Escopo (v1) |
| :--- | :--- |
| Perfil versionado do candidato (+ redação *best-effort* de PII e suporte Ollama) | Envio automático de candidaturas (*auto-apply*) |
| Importação assíncrona por URL (`/jobs/import-url`) e fallback por texto (`/jobs/import-text`) | Bypass de CAPTCHA, Cloudflare, login-walls ou anti-bot |
| Coletores **Tier 1** (Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Recruitee, Gupy público, RSS/JSON) | Coletor automatizado para **LinkedIn** (ToS restritivo e bloqueio HTTP 999; usar `/jobs/import-text`) |
| Catálogo multi-board (`company_boards`) e descoberta assistida de tokens | Autenticação multi-usuário / SaaS multi-tenant |
| Pré-filtro determinístico + **embeddings** + *matching* via LLM | Envio automatizado de mensagens para recrutadores |
| **Briefing da Empresa** com verificação de citações em código e cache TTL | Reescrita automática de PDF de currículo (pós-v1) |
| Coletores **Tier 2** (Indeed, Glassdoor, Wellfound) estritamente **opt-in** | |
| Dashboard web local + estimativa prévia de custo + backup/export local | |

---

## 2. Requisitos

### 2.1 Requisitos Funcionais (RF)

- **RF-01 — Perfil Versionado do Candidato:** cadastrar e editar características técnicas, preferências (modalidade, fuso, faixa salarial + moeda preferida, tipo de contrato, porte/domínio, sinais culturais) e exclusões (*blocklist*). Cada alteração incrementa `profile_version`. Suporta importação inicial via PDF/Markdown.
- **RF-02 — Importação Assíncrona por URL e Texto:**
  - `POST /api/v1/jobs/import-url` retorna `202 Accepted` com `task_id` e stream SSE, executa extração em cascata (ATS API → JSON-LD `JobPosting` → HTML→Markdown + LLM), avalia aderência e gera briefing da empresa.
  - `POST /api/v1/jobs/import-text` persiste o texto colado em `import_tasks.input_text` e executa o mesmo pipeline para vagas protegidas por login (ex.: LinkedIn, Indeed fechado).
- **RF-03 — Planejamento de Busca e Descoberta por IA:** gera critérios de filtragem local para boards Tier 1, consultas de descoberta de novos `board_tokens` (via Search API opcional) e queries para fontes pesquisáveis, gravando eficácia em `search_query_history`.
- **RF-04 — Coleta Multi-Fonte em Tiers:**
  - **Tier 1 (Padrão):** Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Recruitee, Gupy público (BR/LatAm) e feeds RSS/Atom/JSON.
  - **Tier 2 (Opt-in):** Wellfound, Indeed e Glassdoor via Playwright isolado, desligados por padrão com aviso explícito de ToS e fragilidade.
- **RF-05 — Normalização, Deduplicação e Ciclo de Vida:** padroniza salário (`min`/`max`/`currency`/`period`), trata comparações multi-moeda explicitamente, deduplica em dois níveis e detecta vagas encerradas (`closed_at`) apenas para vagas originadas de boards monitorados (`company_board_id IS NOT NULL`) cujo coletor concluiu com sucesso.
- **RF-06 — Funil de Ranqueamento (Regras → Embeddings → LLM):** pré-filtro determinístico, ranqueamento semântico por embeddings (Top-N) e avaliação via LLM com idempotência por `(job_id, profile_version, prompt_version, model_used)`.
- **RF-07 — Briefing da Empresa ("Como a empresa funciona"):** gera dossiê estruturado com verificação programática de citações, normalização numérica/datas, entailment padrão para fatos críticos e degradação transparente quando evidências forem escassas ou fontes opcionais estiverem ausentes.
- **RF-08 — Dashboard, Funil Auditável e Export:** lista priorizada, workspace Vaga + Briefing, transições auditáveis em `job_status_history` usando o enum canônico (`new`, `reviewing`, `saved`, `applied`, `interview`, `offer`, `dismissed`), estimativa prévia de custo antes de runs grandes e export/backup local do banco.
- **RF-09 — Execuções Resilientes e Priorizadas:** tarefas interativas (`import_tasks`) têm prioridade sobre coletas em lote (`search_runs`); suporta cancelamento gracioso, limite de tentativas (`attempts`/`dead`) e progresso via SSE.

### 2.2 Requisitos Não-Funcionais (RNF)

- **RNF-01 — Conformidade, Opt-in e Degradação Graciosa:** Tier 2 desabilitado por padrão com opt-in explícito. Zero tentativa de bypass de CAPTCHA/login-wall; falhas degradam graciosamente e sugerem `/jobs/import-text`.
- **RNF-02 — Controle de Custos e Concorrência:** pré-filtro determinístico, embeddings Top-N, *prompt caching*, semáforos de concorrência (LLM e HTTP por domínio), estimativa prévia na UI, cache de briefing (TTL 14 dias) e custo persistido em `estimated_cost_usd`.
- **RNF-03 — Verificabilidade Anti-Alucinação (e limites explícitos):** citações verificadas por código com normalização numérica/datas + entailment padrão em fatos críticos (`funding`, `headcount`, `revenue_model`, `remote_policy`) + regra de mínimo de fatos + política `< 60%`.
- **RNF-04 — Local-First e Privacidade Honesta:** banco, notas e chaves ficam locais. LLMs em nuvem recebem **apenas o perfil estruturado** (nunca `raw_resume_text`) em matching/planning/briefing. A importação de CV por nuvem usa pré-redação regex/NER (*best-effort*, não garantia absoluta); **Ollama local** é suportado para privacidade estrita.
- **RNF-05 — Segurança Contra Conteúdo Hostil e Rede Local:** defesa em profundidade contra Prompt Injection (delimitadores + zero tools + sinal heurístico), SSRF com **IP pinning** (anti-DNS-rebinding), isolamento de ambiente no Playwright opt-in, bind exclusivo em `127.0.0.1` e CORS estrito.
- **RNF-06 — Observabilidade e Testabilidade:** auditoria via `run_jobs`/`run_source_logs`, contract tests com fixtures gravadas por coletor e suíte de avaliação offline (mini-eval na Fase 1, Golden Set na Fase 3).

---

## 3. Arquitetura do Sistema

### 3.1 Visão Macro (API Desacoplada do Worker + IPC via `task_events`)

O FastAPI é o plano de controle/leitura (`127.0.0.1:8000`) e o `worker.py` é um **processo OS isolado** que executa tanto tarefas interativas quanto coletas em lote. Como ambos são processos distintos sem broker Redis, a comunicação em tempo real para os endpoints **SSE** ocorre via tabela append-only **`task_events`** no SQLite WAL: o Worker grava eventos de progresso e o endpoint SSE do FastAPI faz *tailing* leve (polling a cada 500 ms com `WHERE id > last_event_id`, suportando reconexão via header `Last-Event-ID`).

```mermaid
flowchart TD
    UI["Dashboard Web Local (Next.js - localhost:3000)"]
    API["FastAPI Control Plane (127.0.0.1:8000 - REST + SSE Tail)"]
    WORKER["Worker Process Isolado (P0 Import + P1 Batch + Semaphores)"]
    DB[("SQLite Local WAL (SQLAlchemy + Alembic + task_events)")]

    subgraph PIPELINE ["Estágios Idempotentes"]
        S1["1. Planning / Import Extraction"]
        S2["2. Collecting (Tier 1 + Tier 2 Opt-in)"]
        S3["3. Normalizing & Dedup (Domain + Fuzzy)"]
        S4["4. Pre-Filter & Embeddings (Top-N)"]
        S5["5. Matching (Structured Profile + Injection Signal)"]
        S6["6. Briefing (IP-Pinned Fetch + CitationVerifier + Entailment)"]
    end

    subgraph SOURCES ["Fontes Externas"]
        T1["Tier 1: Greenhouse / Lever / Ashby / Workable / SmartRecruiters / Recruitee / Gupy / RSS"]
        DISC["Descoberta de Boards (Catálogo + Search API opcional)"]
        T2["Tier 2 Opt-in: Wellfound / Indeed / Glassdoor (Playwright Isolado)"]
        CORP["Site Oficial da Empresa (IP-Pinned + robots.txt + Bot UA)"]
    end

    LLM["Provedor LLM + Embeddings (Cloud sem raw_resume_text ou Ollama Local)"]

    UI <-->|"REST (202) + SSE"| API
    API <-->|"Leituras + Enqueue + Tail task_events"| DB
    WORKER <-->|"Atomic Claim P0/P1 + Heartbeat 15s + Append task_events"| DB
    WORKER --> S1
    S1 --> S2 --> S3 --> S4 --> S5 --> S6
    S1 --> DISC
    S2 --> T1
    S2 -.->|"Opt-in explícito"| T2
    S6 --> CORP
    S1 <--> LLM
    S4 <--> LLM
    S5 <--> LLM
    S6 <--> LLM
```

### 3.2 Filas Priorizadas no SQLite, Concorrência e Resiliência

1. **Duas filas com prioridade estrita e slots separados:**
   - **Fila P0 (Interativa — `import_tasks`):** `import-url`, `import-text` e `briefing_refresh`. O worker mantém até **2 slots interativos** dedicados; uma importação do usuário **nunca** fica presa atrás de uma `search_run` em lote.
   - **Fila P1 (Batch — `search_runs`):** **1 slot** por vez, com verificação de `import_tasks` pendentes antes de avançar.
2. **Claim atômico com controle de tentativas (`attempts` / `dead`):**
   Executado dentro de `BEGIN IMMEDIATE` tanto para `import_tasks` quanto para `search_runs`:
   ```sql
   UPDATE import_tasks
   SET status = 'running',
       worker_id = :worker_id,
       heartbeat_at = :now,
       attempts = attempts + 1
   WHERE id = (
       SELECT id FROM import_tasks
       WHERE status = 'queued' AND attempts < max_attempts
       ORDER BY created_at ASC
       LIMIT 1
   )
   RETURNING *;
   ```
   *(Mesma estrutura para `search_runs`, ordenada por `started_at ASC`.)*
3. **Heartbeat, Retomada e Dead-Letter:**
   - Heartbeat atualizado a cada **15 segundos**; lease expira após **90 segundos** sem atualização.
   - Na recuperação de crash (startup + varredura a cada 60 s):
     - Se `attempts < max_attempts` (padrão `3`): recoloca em `queued` preservando `current_stage` para retomada idempotente.
     - Se `attempts >= max_attempts`: transiciona para **`status = 'dead'`** com `error_code = 'max_attempts_exceeded'`, evitando loops infinitos de crash.
4. **Propriedade de Escrita no SQLite e Transações Curtas:**
   - **API escreve apenas:** `candidate_profiles`, `company_boards`/fontes, `job_status_history` (+ `jobs.user_status`), inserção em `import_tasks`/`search_runs` e flag `cancelling`.
   - **Worker escreve:** resultados de pipeline (`companies`, `jobs`, `job_sources`, `run_*`, `job_evaluations`, `company_briefings`, `task_events`).
   - **Regra obrigatória:** **nunca** manter transação SQLite aberta durante chamadas HTTP ou de LLM (ler → fechar sessão → executar I/O → abrir transação curta para persistir).
5. **Semáforos de Concorrência no Worker:**
   - `llm_semaphore`: máx. **3** chamadas simultâneas (configurável).
   - `collector_semaphore`: máx. **4** boards/coletores simultâneos.
   - `domain_semaphores[host]`: máx. **1–2** requisições simultâneas por domínio + intervalo mínimo configurável.

---

## 4. Design Detalhado dos Componentes

### 4.1 Perfil do Candidato e Política de PII
- O `CandidateProfile` mantém `version` incremental e separa estritamente:
  - **Perfil Estruturado** (`target_roles`, `seniority`, `years_experience`, `skills_json`, `preferences_json`, `exclusions_json`): único bloco enviado a LLMs em nuvem em matching/planning/briefing.
  - **`raw_resume_text`**: mantido apenas localmente; **nunca** trafega para LLMs em nuvem fora do fluxo explícito de importação inicial.
- **Importação de CV (`/profile/import-resume`):** oferece modo **Ollama local** ou **Cloud com pré-redação** (regex + NER local removendo e-mail, telefone, URLs pessoais, documentos e cabeçalho, com prévia editável antes do envio), deixando claro na UI que redação automática é *best-effort* e não garantia de anonimização absoluta.

### 4.2 Extração em Cascata (`/jobs/import-url`) e Fallback (`/jobs/import-text`)
1. **Detector de ATS conhecido:** reconhece URLs de Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Recruitee e Gupy → consulta JSON da API pública diretamente e registra o board em `company_boards`.
2. **Metadados estruturados HTML:** lê `<script type="application/ld+json">` (`@type: "JobPosting"`) + OpenGraph.
3. **HTML limpo + LLM:** `trafilatura`/Readability → extração com schema estrito.
4. **Falha graciosa (`login_wall_or_blocked`):** diante de `401`/`403`/`429`/`999` ou redirect para login (ex.: **LinkedIn**), encerra rapidamente e oferece na UI o modal pré-preenchido para **`POST /api/v1/jobs/import-text`**, salvando o texto em `import_tasks.input_text`.

### 4.3 Catálogo Multi-Board Tier 1 & Fontes
- **Tier 1 (Padrão):** Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Recruitee, Gupy público (BR/LatAm) e Feeds RSS/Atom/JSON.
  - Descoberta de `company_boards`: (1) catálogo semente `data/ats_catalog.json` (Global + BR/LatAm); (2) descoberta assistida via Search API opcional (`site:boards.greenhouse.io`, `site:jobs.ashbyhq.com`, `site:gupy.io`, etc.); (3) captura orgânica (*snowball*) ao importar vagas.
- **Tier 2 (Opt-in):** Wellfound, Indeed, Glassdoor via Playwright — desligados por padrão, com aviso explícito de ToS.
- **LinkedIn:** sem coletor automatizado (ToS e HTTP 999); suportado via `/jobs/import-text`.

### 4.4 Normalização, Multi-Moeda, Merge de Empresas, Dedup e Ciclo de Vida
1. **Resolução e Merge de Empresas:**
   - Identidade primária por `canonical_domain` (`UNIQUE`), com índice único parcial em `slug WHERE canonical_domain IS NULL` evitando empresas duplicadas sem domínio.
   - **Merge (`source_B -> target_A`):** reaponta `jobs`, `company_boards`, une `aliases_json`; mantém ativo o briefing não expirado com maior `citation_verification_rate` (desempate por `generated_at`), marca antigos como `is_superseded = true` e sinaliza `needs_refresh_on_next_view = true`.
2. **Salário Estruturado e Política Multi-Moeda:**
   - Parser extrai `salary_min`, `salary_max`, `salary_currency` e `salary_period` (normalizando valores mensais/por hora para equivalente anual na comparação interna).
   - **Regra de filtro salarial:** se `salary_currency == profile.preferred_currency`, compara diretamente. Se a moeda diferir (ex.: vaga em `USD`, perfil em `BRL`), converte usando tabela de câmbio configurável (`fx_rates` no `.env`/config com fallback estático); se a moeda não estiver mapeada ou o salário for ausente, **não descarta** a vaga — marca `salary_filter_status = "unverified_currency"` para revisão humana.
3. **Deduplicação em Dois Níveis:** `UNIQUE(source_id, external_id)` em `job_sources` + dedup *cross-source* na aplicação por `(company_id, dedup_fingerprint)` + trigram Jaccard ≥ 0.85.
4. **Ciclo de Vida (`missed_runs_count`):**
   - **Apenas vagas com `company_board_id IS NOT NULL`** participam de expiração automática por ausência.
   - `missed_runs_count` só incrementa quando o coletor daquele `company_board_id` terminar com `status = 'success'` na run. Com `missed_runs_count >= 2`, define `is_active = false` e `closed_at = now()`.
   - Vagas com `company_board_id IS NULL` (importadas manualmente, RSS ou Tier 2) **não expiram automaticamente** por `missed_runs_count`; podem ser encerradas manualmente pelo usuário ou por checagem opcional de HTTP 404/410 após 30 dias.
5. **Avaliação Exibida na UI:** havendo múltiplas linhas em `job_evaluations` (troca de modelo ou prompt), a UI exibe a **mais recente da `profile_version` atual**; se não existir, exibe a mais recente disponível com badge *"Perfil atualizado — reavaliar"*.

### 4.5 `CitationVerifier` Robusto + Entailment Padrão para Fatos Críticos

#### Distinção Semântica: `briefing_status` vs. `confidence_level`
- **`briefing_status` (veredito global da linha `company_briefings`):** mede a **confiabilidade de verificação das citações** do briefing inteiro (`verified`, `partial_warning`, `insufficient_evidence`, `unreliable_low_evidence`, `failed`).
- **`confidence_level` (por seção dentro de `briefing_json`):** mede a **amplitude/riqueza das evidências disponíveis** naquela dimensão (`high`, `medium`, `low`). Exemplo: um briefing pode ter `briefing_status = "verified"` (100% das citações batem) e `confidence_level = "low"` na seção *Cultura* por falta de fontes externas.

#### Pipeline de Verificação
Para cada fato retornado (`{category, claim, source_url, exact_quote}`):
1. **Origem:** `source_url` deve existir na lista de URLs baixadas na sessão.
2. **Normalizador Numérico e de Datas (obrigatório):** antes de comparar números/datas entre `claim`, `exact_quote` e o texto fonte, o módulo `numeric_normalizer.py` converte representações equivalentes em PT/EN para forma canônica:
   - Separadores e ordens de grandeza: `"1,000"`, `"1.000"`, `"1 mil"`, `"1k"` → `1000`; `"$20M"`, `"US$ 20 milhões"`, `"20 million USD"` → `(20_000_000, "USD")`.
   - Datas: `"março de 2021"`, `"March 2021"`, `"03/2021"` → `2021-03`.
   - Todos os valores numéricos/datas normalizados do `claim`/`exact_quote` precisam existir com **igualdade exata** na fonte (bloqueando `"50"` vs `"500"` sem gerar falsos negativos entre `"1.000"` e `"1,000"`).
3. **Match Textual da Citação:** substring normalizada ou fuzzy ≥ 0.90 apenas para pontuação/espaçamento da prosa não numérica.
4. **Entailment Padrão em Fatos Críticos (desde a Fase 1):** para fatos das categorias críticas (`funding`, `headcount`, `revenue_model`, `remote_policy`), o modelo leve executa por padrão um passe de verificação lógica: *"O trecho citado sustenta diretamente a afirmação? (`supported` | `unsupported` | `overstated`)"*. Fatos `unsupported`/`overstated` são descartados. *(Para fatos descritivos gerais, mantém-se a verificação textual como camada principal, assumindo o trade-off de custo.)*
5. **Mínimo de Fatos e Política de Taxa:**
   - Se `total_claims < 4` (evidência de entrada escassa): classifica como **`briefing_status = "insufficient_evidence"`** (exibe os fatos verificados com aviso *"Poucas informações públicas disponíveis"* sem acionar retry inútil).
   - Se `total_claims >= 4`:
     - `rate >= 0.85` → `briefing_status = "verified"`.
     - `0.60 <= rate < 0.85` → `briefing_status = "partial_warning"` (descarta não verificados + banner de aviso).
     - `rate < 0.60` → **1 retry automático em modo estrito** (temperatura 0). Persistindo `< 0.60`, grava `briefing_status = "unreliable_low_evidence"` e exibe apenas banner de alerta + links das fontes brutas.

---

## 5. Segurança e Privacidade

### 5.1 Defesa Contra Prompt Injection
1. **Sanitização pré-LLM:** strip de elementos ocultos (`display:none`, `visibility:hidden`, `font-size:0`, `aria-hidden`, comentários HTML) e cap de caracteres.
2. **Isolamento + Zero Tools:** conteúdo externo dentro de `<untrusted_external_content source="...">...</untrusted_external_content>` e *tool calling* estritamente desabilitado em `JobMatcher` e `BriefingEngine`.
3. **Detector Heurístico (`suspected_injection`) — explicitamente um sinal, não garantia:** busca padrões de override em PT/EN e caracteres zero-width em vagas e páginas de empresas. **Limitação assumida:** não bloqueia ataques sutis ou em outros idiomas; serve apenas como alerta adicional de transparência na UI somado às barreiras estruturais.

### 5.2 Proteção SSRF com IP Pinning (`SafeHttpClient`)
- **Spike obrigatório na Fase 1.0:** implementação de transport customizado sobre `httpcore.AsyncConnectionPool` / `AsyncNetworkBackend` conectando o socket **diretamente ao IP validado** preservando `Host` e `sni_hostname`, validado com teste local simulando DNS rebinding.
- **Bloqueios explícitos:** esquemas fora de `http`/`https`, IPv4-mapped IPv6 (`::ffff:127.0.0.1` via `ipv4_mapped`), loopback (`127.0.0.0/8`, `::1`), RFC1918 (`10/8`, `172.16/12`, `192.168/16`), link-local e metadados de nuvem (`169.254.0.0/16`, `169.254.169.254`, `fe80::/10`, `fd00:ec2::254`), ULA (`fc00::/7`), unspecified e multicast.
- **Redirects:** manuais (máx. 3 saltos), repetindo resolução + validação + IP pinning a cada salto.
- **Limites:** connect 5 s, read 10 s, payload máx. 2 MB, validação de `Content-Type`.
- **`robots.txt` e User-Agent:** crawling automatizado do `BriefingEngine` identifica-se com User-Agent explícito (`JobBriefAI-LocalBot/1.0 (+local-personal-research)`) e respeita `robots.txt`; `/jobs/import-url` (ação explícita do usuário em URL única) não faz crawling recursivo e aplica SSRF/timeout/tamanho.

### 5.3 Isolamento do Playwright (Tier 2 Opt-in) e API Local
- **Playwright:** roda em `BrowserContext` efêmero/descartável por execução (sem persistência de cookies/storage, downloads desabilitados), iniciado com **variáveis de ambiente sanitizadas** (sem chaves de API / `.env` visíveis ao processo do navegador). Opcionalmente, o `docker-compose.yml` permite rodar o worker em container dedicado sem acesso ao host.
- **API Local:** bind exclusivo em `127.0.0.1:8000`, CORS estrito (`http://localhost:3000`, `http://127.0.0.1:3000`), segredos apenas em `.env`.

---

## 6. Modelo de Dados

Banco padrão: **SQLite (WAL + `busy_timeout=5000` + `PRAGMA foreign_keys = ON`)** via **SQLAlchemy 2.0 (async)** + **Alembic**.

```mermaid
erDiagram
    CANDIDATE_PROFILES ||--o{ SEARCH_RUNS : "inicia"
    CANDIDATE_PROFILES ||--o{ JOB_EVALUATIONS : "versiona"
    COMPANIES ||--o{ COMPANY_BOARDS : "possui_board"
    COMPANIES ||--o{ COMPANY_BRIEFINGS : "possui_briefing"
    COMPANIES ||--o{ JOBS : "publica"
    COMPANY_BOARDS ||--o{ RUN_SOURCE_LOGS : "monitorado_em"
    SEARCH_RUNS ||--o{ RUN_SOURCE_LOGS : "audita"
    SEARCH_RUNS ||--o{ RUN_JOBS : "descobre"
    SEARCH_RUNS ||--o{ SEARCH_QUERY_HISTORY : "executa"
    JOBS ||--o{ JOB_SOURCES : "encontrada_em"
    JOBS ||--o{ RUN_JOBS : "registrada_em"
    JOBS ||--o{ JOB_EVALUATIONS : "avaliada_em"
    JOBS ||--o{ JOB_STATUS_HISTORY : "historico"
    JOBS ||--o{ IMPORT_TASKS : "importada_por"

    CANDIDATE_PROFILES {
        string id PK
        int version
        string name
        string preferred_currency
        json skills_json
        json preferences_json
        json exclusions_json
        text raw_resume_text
        bool redact_pii_for_cloud
        datetime updated_at
    }

    COMPANIES {
        string id PK
        string canonical_domain UK
        string slug
        string name
        json aliases_json
        string industry
        string size_band
        datetime created_at
        datetime updated_at
    }

    COMPANY_BOARDS {
        string id PK
        string company_id FK
        string ats_type
        string ats_token
        string board_url
        bool is_active
        datetime last_success_at
        datetime created_at
    }

    COMPANY_BRIEFINGS {
        string id PK
        string company_id FK
        string briefing_status
        bool is_superseded
        bool needs_refresh_on_next_view
        json briefing_json
        json verified_sources_json
        int total_claims
        int verified_claims
        float citation_verification_rate
        bool suspected_injection
        string model_used
        string prompt_version
        datetime generated_at
        datetime expires_at
    }

    JOBS {
        string id PK
        string company_id FK
        string company_board_id FK
        string dedup_fingerprint
        string title
        string location_raw
        string remote_type
        string seniority
        string salary_raw
        float salary_min
        float salary_max
        string salary_currency
        string salary_period
        text description_md
        string canonical_url
        string user_status
        text user_notes
        bool suspected_injection
        json injection_signals_json
        bool is_active
        int missed_runs_count
        datetime posted_at
        datetime first_seen_at
        datetime last_seen_at
        datetime closed_at
    }

    JOB_SOURCES {
        string id PK
        string job_id FK
        string source_id
        string external_id
        string source_url
        datetime collected_at
    }

    JOB_EVALUATIONS {
        string id PK
        string job_id FK
        string profile_id FK
        int profile_version
        string prompt_version
        string model_used
        int fit_score
        string recommendation
        json analysis_json
        datetime evaluated_at
    }

    JOB_STATUS_HISTORY {
        string id PK
        string job_id FK
        string from_status
        string to_status
        text note
        datetime changed_at
    }

    IMPORT_TASKS {
        string id PK
        string input_type
        string input_url
        text input_text
        json input_metadata_json
        string job_id FK
        string status
        string current_stage
        int attempts
        int max_attempts
        string error_code
        string error_message
        string worker_id
        datetime heartbeat_at
        datetime created_at
        datetime finished_at
    }

    SEARCH_RUNS {
        string id PK
        string profile_id FK
        int profile_version
        string trigger_type
        string status
        string current_stage
        int attempts
        int max_attempts
        string worker_id
        json search_plan_json
        json metrics_json
        int total_tokens_in
        int total_tokens_out
        float estimated_cost_usd
        datetime heartbeat_at
        datetime started_at
        datetime finished_at
    }

    TASK_EVENTS {
        int id PK
        string stream_type
        string stream_id
        string event_type
        json payload_json
        datetime created_at
    }

    RUN_SOURCE_LOGS {
        string id PK
        string run_id FK
        string company_board_id FK
        string source_id
        string stage
        string status
        int raw_count
        int new_count
        int duplicate_count
        string error_message
        datetime started_at
        int duration_ms
    }

    RUN_JOBS {
        string run_id FK
        string job_id FK
        string source_id
        string outcome
        float embedding_score
        datetime recorded_at
    }

    SEARCH_QUERY_HISTORY {
        string id PK
        string run_id FK
        string source_id
        string query_text
        int jobs_found
        int high_fit_count
        datetime executed_at
    }
```

### Constraints e Índices Essenciais
- `companies`: `UNIQUE(canonical_domain)` + índice parcial `CREATE UNIQUE INDEX uq_companies_slug_no_domain ON companies(slug) WHERE canonical_domain IS NULL;`
- `company_boards`: `UNIQUE(ats_type, ats_token)`
- `job_sources`: `UNIQUE(source_id, external_id)` + índice em `(job_id)`
- `job_evaluations`: `UNIQUE(job_id, profile_version, prompt_version, model_used)`
- `run_jobs`: PK composta `(run_id, job_id, source_id)`
- `jobs.user_status`: cache desnormalizado sincronizado na mesma transação de cada insert em `job_status_history`
- Índices de polling/SSE:
  - `idx_import_tasks_queue ON import_tasks(status, created_at)`
  - `idx_search_runs_queue ON search_runs(status, started_at)`
  - `idx_task_events_stream ON task_events(stream_type, stream_id, id)`
  - `idx_jobs_dedup ON jobs(company_id, dedup_fingerprint)` e `idx_jobs_active_status ON jobs(is_active, user_status)`

---

## 7. Contrato de API (FastAPI)

Base URL local: `http://127.0.0.1:8000/api/v1`

| Método | Endpoint | Resposta / Descrição |
| :--- | :--- | :--- |
| `GET` / `PUT` | `/profile` | Consulta ou atualiza perfil (incrementa `profile_version`) |
| `POST` | `/profile/import-resume` | Extrai campos do CV (Ollama local ou Cloud com pré-redação *best-effort*) |
| `POST` | `/jobs/import-url` | **Assíncrono (`202`)**: cria `ImportTask` P0 (extração em cascata + fit + briefing) |
| `POST` | `/jobs/import-text` | **Assíncrono (`202`)**: cria `ImportTask` P0 a partir de texto colado (`input_text`) |
| `GET` | `/tasks/{task_id}` | Consulta estado da `ImportTask` (`queued`/`running`/`completed`/`failed`/`dead`) |
| `GET` | `/tasks/{task_id}/events` | Stream **SSE** (tail de `task_events`, suporta `Last-Event-ID`) |
| `GET` | `/jobs` | Lista vagas filtráveis por `min_score`, `source`, `remote_type`, `user_status`, `is_active`, `salary_min`, `stale_evaluation`, `suspected_injection` |
| `GET` | `/jobs/{job_id}` | Detalhes da vaga, fontes, avaliação ativa, histórico de status e briefing |
| `POST` | `/jobs/{job_id}/re-evaluate` | Reavalia contra a `profile_version` atual |
| `PATCH` | `/jobs/{job_id}/status` | Atualiza status canônico + grava `job_status_history` atomicamente |
| `GET` | `/companies/{company_id}/briefing` | Retorna briefing ativo (`briefing_status`, `citation_verification_rate`, seções com `confidence_level`) |
| `POST` | `/companies/{company_id}/briefing/refresh` | **Assíncrono (`202`)**: enfileira regeneração P0 do briefing |
| `GET` / `POST` | `/sources` | Lista ou adiciona boards (`company_boards`), feeds RSS/JSON ou fontes |
| `PATCH` / `DELETE` | `/sources/{source_id}` | Edita configuração/habilita opt-in Tier 2 ou remove fonte |
| `POST` | `/runs/estimate` | **Estimativa prévia de custo/volume** com base nas fontes ativas e tetos antes de rodar |
| `POST` | `/runs` | **Assíncrono (`202`)**: enfileira nova `SearchRun` P1 no worker |
| `GET` | `/runs` | Lista histórico de execuções com métricas e `estimated_cost_usd` |
| `POST` | `/runs/{run_id}/cancel` | Solicita cancelamento gracioso da execução |
| `GET` | `/runs/{run_id}/events` | Stream **SSE** (tail de `task_events`) |
| `GET` | `/export` | Gera download de backup local (snapshot SQLite online via `sqlite3.backup()` ou bundle JSON portátil) |

---

## 8. Interface do Usuário (Dashboard Local Next.js)

Stack: **Next.js (App Router) + TypeScript + Tailwind CSS + shadcn/ui + TanStack Query**.

1. **Feed de Vagas Priorizadas (`/`)**
   - Ações principais: **"+ Importar Vaga (URL ou Texto)"** e **"Executar Coleta"** (abre modal de confirmação com **estimativa prévia de custo** via `/runs/estimate`).
   - Badges nos cards: `fit_score`, aviso de avaliação desatualizada (`profile_version`), alerta `suspected_injection` e `briefing_status` (`Verificado`, `Parcial`, `Evidência Escassa`, `Baixa Confiabilidade`, `Gerando...`).
2. **Workspace da Vaga + Briefing (`/jobs/[id]`)**
   - **Esquerda:** Fit Score, motivos, lacunas, alertas, salário normalizado, links das fontes, status do funil + timeline `job_status_history` e notas.
   - **Direita — Briefing ("Como a empresa funciona"):** progresso SSE ao vivo durante geração; seções com `confidence_level` individual + citações verificadas clicáveis; se `unreliable_low_evidence`, exibe banner de alerta + links das fontes brutas.
3. **Meu Perfil & Backup (`/profile`)**
   - Editor estruturado + indicador de privacidade (**Ollama Local** vs. **Cloud — apenas perfil estruturado**) + importação de CV com prévia pós-redação + botão **"Exportar Backup Local"** (`/export`).
4. **Fontes & Execuções (`/sources` e `/runs`)**
   - Gestão de `company_boards`, feeds Tier 1, toggle **Tier 2 Opt-in** com aviso de ToS e painel de runs com `estimated_cost_usd` e status por conector.

---

## 9. Plano de Testes e Avaliação

### 9.1 Gates Obrigatórios de CI (`pytest`)
- **SSRF & IP Pinning (`test_safe_http.py`):** bloqueio de `127.0.0.1`, `169.254.169.254`, `10.0.0.1`, `::1`, `::ffff:127.0.0.1`, redirect para IP privado e teste com servidor local simulando DNS rebinding.
- **Verificação de Citações e Normalização Numérica (`test_citation_verifier.py`):** equivalência bidirecional (`1,000` ↔ `1.000` ↔ `mil`, `$20M` ↔ `20 milhões`, datas PT/EN), bloqueio de distorção numérica (`50` vs `500`), regra de `total_claims < 4` (`insufficient_evidence`) e disparo da política `< 60%`.
- **Prompt Injection (`test_injection.py`):** detector heurístico + suite sintética em **descrições de vagas hostis** e **páginas HTML de empresas hostis**.
- **Contract Tests de Coletores (`test_collectors_contracts.py`):** fixtures JSON/HTML gravadas por conector Tier 1 + script manual `scripts/smoke_collectors.py`.

### 9.2 Avaliação Offline (`backend/evals/`)
- **Fase 1.1 — Mini-eval inicial (10 vagas reais + 4 casos de injection)** rodando direto no walking skeleton para calibrar prompts antes da UI.
- **Fase 3 — Golden Set expandido (30–50 vagas rotuladas):** indicadores direcionais (baselines de regressão, não gates estatísticos duros) de *Precision@10* (alvo ≥ 0.80), *Spearman ρ* (≥ 0.70), falsos negativos em `strong_apply` (≤ 10%) e *Citation Verification Rate* (≥ 0.90).

---

## 10. Estrutura de Diretórios do Projeto

```text
jobbrief-ai/
├── backend/
│   ├── app/
│   │   ├── main.py                    # Entrypoint FastAPI (127.0.0.1 + CORS estrito)
│   │   ├── worker.py                  # Worker isolado (P0/P1, attempts/dead, heartbeat 15s, semáforos)
│   │   ├── config.py                  # Settings (.env, fx_rates, limites, modelos, opt-in)
│   │   ├── api/v1/                    # Routers REST + SSE (tail de task_events) + /export
│   │   ├── models/                    # SQLAlchemy ORM (incl. company_boards, import_tasks, task_events)
│   │   ├── schemas/                   # Pydantic (API + LLM Structured Outputs)
│   │   ├── security/
│   │   │   ├── safe_http.py           # SafeHttpClient (httpcore IP pinning, SSRF, robots.txt + Bot UA)
│   │   │   ├── pii_redactor.py        # Pré-redação best-effort para import-resume
│   │   │   └── sanitizer.py           # Strip HTML oculto + detector heurístico (sinal)
│   │   ├── services/
│   │   │   ├── numeric_normalizer.py  # Normalização numérica e de datas PT/EN
│   │   │   ├── citation_verifier.py   # Verificador + entailment em fatos críticos + política <60%
│   │   │   ├── job_extractor.py       # Extração em cascata (ATS -> JSON-LD -> HTML/LLM)
│   │   │   ├── company_resolver.py    # Resolução por domínio + merge determinístico
│   │   │   ├── normalizer.py          # Salário multi-moeda + dedup 2 níveis + ciclo de vida
│   │   │   ├── embeddings.py          # Ranqueamento semântico Top-N
│   │   │   ├── matcher.py             # AI Job Matcher (structured profile + caching)
│   │   │   ├── briefing_engine.py     # Pesquisa + síntese de empresas
│   │   │   ├── planner.py             # AI Search Planner + search_query_history
│   │   │   ├── cost_estimator.py      # Estimativa prévia de runs (/runs/estimate)
│   │   │   └── pipeline.py            # Orquestrador retomável (ImportTask P0 + SearchRun P1)
│   │   ├── collectors/                # BaseJobCollector + Tier 1 + tier2_optin/ (Playwright isolado)
│   │   ├── llm/                       # Client provider-agnostic + prompts versionados
│   │   └── db/                        # SQLite WAL, sessions curtas, Alembic, backup/export
│   ├── scripts/
│   │   ├── spike_ip_pinning.py        # Spike Fase 1.0
│   │   ├── walking_skeleton.py        # CLI síncrono Fase 1.1
│   │   └── smoke_collectors.py        # Smoke test ao vivo sob demanda
│   ├── evals/                         # Mini-eval (Fase 1.1) -> Golden set (Fase 3)
│   ├── tests/                         # Unit + SSRF/Rebinding + CitationVerifier + Injection + Contracts
│   └── pyproject.toml
├── frontend/
│   ├── src/
│   │   ├── app/                       # Rotas Next.js App Router
│   │   ├── components/                # JobCard, BriefingPanel, ImportDialog, CostEstimateModal
│   │   └── lib/                       # API client + TanStack Query + SSE
│   └── package.json
├── data/
│   └── ats_catalog.json               # Catálogo semente curado (Global + BR/LatAm)
├── .env.example
└── docker-compose.yml                 # Opcional (API + Worker isolado + Frontend)
```

---

## 11. Riscos e Mitigações

| Risco | Impacto | Mitigação |
| :--- | :---: | :--- |
| **SSRF / DNS Rebinding** | Alto | Spike inicial de IP pinning via `httpcore`, bloqueio de `169.254.169.254` / `::ffff:127.0.0.1` / privados e teste local de rebinding. |
| **Prompt Injection em vagas ou sites** | Alto | Delimitadores estritos, zero tools, strip de HTML oculto, sinal heurístico (`suspected_injection`) e testes sintéticos em vagas e páginas de empresas. |
| **Alucinação ou distorção numérica no briefing** | Alto | `CitationVerifier` com normalização numérica PT/EN, entailment padrão em fatos críticos, mínimo de fatos (`insufficient_evidence`) e retry/bloqueio `< 60%`. |
| **Loop infinito de crash no Worker** | Médio | `attempts` + `max_attempts` → estado terminal `dead`; heartbeat 15 s / lease 90 s; transações SQLite curtas sem I/O aberto. |
| **Mudança de API/layout nos coletores** | Médio | Contract tests com fixtures gravadas + smoke test manual + `missed_runs_count` incrementado apenas em sucesso do board. |
| **Links atrás de login (LinkedIn / Indeed)** | Médio | Falha rápida `login_wall_or_blocked` com fallback imediato para `/jobs/import-text`. |
| **Exposição de PII / Custo de LLM** | Médio | `raw_resume_text` nunca enviado no matching; redação *best-effort* no `import-resume`; suporte Ollama; estimativa prévia `/runs/estimate` e semáforos de concorrência. |

---

## 12. Roadmap de Implementação (Fatiado por Risco)

### Fase 1 — Fatia Vertical (Subdividida para reduzir risco)
- **Fase 1.0 — Spikes de Risco:** validar **IP pinning** com `httpx`/`httpcore` (com teste local de rebinding) + implementar e testar `numeric_normalizer.py` e `citation_verifier.py` (incluindo entailment de fatos críticos).
- **Fase 1.1 — Walking Skeleton Síncrono (CLI):** pipeline mínimo `import-text` → `JobMatcher` → `BriefingEngine` + `CitationVerifier` em script local + **mini-eval (10 vagas reais + 4 ataques de injection)**. Calibra prompts e qualidade antes de construir fila ou UI.
- **Fase 1.2 — API + Worker Priorizado + Cascata de URL:** FastAPI (`127.0.0.1`), SQLite WAL + Alembic, `worker.py` (filas P0/P1, `attempts`/`dead`, heartbeat 15 s, semáforos), tabela `task_events` + SSE, `POST /jobs/import-url` (cascata ATS → JSON-LD → HTML/LLM) + `POST /jobs/import-text` + `/export`.
- **Fase 1.3 — Dashboard Web Local:** Next.js UI para Perfil (+ indicador de privacidade e backup), Modal *"Importar URL / Texto"* com SSE, Lista de Vagas, Workspace **Vaga + Briefing** e funil com histórico.

### Fase 2 — Coleta Tier 1, Catálogo Multi-Board & Contract Tests
- Conectores Tier 1 (**Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Recruitee, Gupy público e RSS/JSON**) + **contract tests com fixtures gravadas**.
- `company_boards`, `data/ats_catalog.json`, captura orgânica (*snowball*) e descoberta assistida via Search API opcional.
- Salário estruturado multi-moeda, deduplicação em 2 níveis, `run_jobs`, `search_query_history`, estimativa prévia `/runs/estimate` e ciclo de vida (`missed_runs_count` apenas em sucesso do board).

### Fase 3 — Escala, Custo & Golden Set Completo
- Estágio de **embeddings** (Top-N) + *prompt caching* do perfil + reavaliação seletiva por `profile_version`.
- Expansão do mini-eval para **Golden Set de 30–50 vagas** com comparativo de prompts/modelos.

### Fase 4 — Automação Contínua & Tier 2 (Opt-in)
- Agendamento recorrente no `worker.py`, cancelamento gracioso (`POST /runs/{id}/cancel`), retomada pós-crash e painel de custos (`estimated_cost_usd`).
- Conectores **Tier 2** (Wellfound, Indeed, Glassdoor via Playwright em contexto isolado e env sanitizado) estritamente **opt-in**.

### Fase 5 — Evoluções Pós-v1
- Sugestão de ajustes de currículo e respostas personalizadas para vagas selecionadas.
- Notificações diárias (Telegram / Discord / E-mail) para vagas `fit_score >= 85` com resumo do briefing.
- Roteiro de preparação para entrevista cruzando briefing verificado + *gaps* da vaga.
