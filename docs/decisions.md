# Decision & Implementation Log — JobBrief AI

Este documento complementa a baseline congelada do [SDD v1.3](./sdd.md). Ele registra decisões de implementação, refinamentos levantados após o congelamento do SDD e pontos a validar nos spikes da **Fase 1.0** antes da implementação da Fase 1.2.

---

## Ordem de Prioridade (Implementação & Spikes)

### P0 — Segurança da API Local e Proteções Complementares
- **Status:** `Decidido — implementar na Fase 1.2`
- **Validação de `Host` e `Origin` (anti-DNS-rebinding / CSRF local):**
  - Middleware dedicado no FastAPI rejeita requisições cujo header `Host` não seja `127.0.0.1:8000` ou `localhost:8000` (HTTP `403`).
  - Para requisições mutáveis (`POST`, `PUT`, `PATCH`, `DELETE`) e `GET /api/v1/export`, valida `Origin` (quando presente) contra `http://localhost:3000` / `http://127.0.0.1:3000` e exige `Content-Type: application/json` nos `POST`/`PUT`/`PATCH` JSON (evitando requisições "simples" cross-origin sem preflight CORS).
- **Exportação sensível (`/api/v1/export`):**
  - Protegido pela validação de `Host`/`Origin` acima (e preferencialmente acionado via `POST /api/v1/export` com `Content-Type: application/json` ou token local de sessão, evitando disparo passivo por link `GET`).
  - A UI exibe aviso explícito de que o backup exportado contém dados pessoais (`raw_resume_text`, perfil, notas) **sem criptografia**.
- **Redação de segredos em logs do `LLMClient`:**
  - Filtro de logging e wrapper de exceção sanitizam headers (`Authorization`, `x-goog-api-key`, `x-api-key`) e query params de chaves de API antes de gravar stack traces ou `error_message`.
- **Playwright (Tier 2 Opt-in — Fase 4):**
  - Como o browser não passa pelo `SafeHttpClient`, interceptar navegações via `context.route("**/*", ...)` bloqueando redirecionamentos ou sub-requests para IPs privados, loopback ou metadados de nuvem (`127.0.0.0/8`, `10/8`, `172.16/12`, `192.168/16`, `169.254.169.254`, `::1`, `fc00::/7`).

---

### P1 — Fila SQLite, Worker e Controle de `import_tasks`
- **Status:** `Spike obrigatório na Fase 1.0`
- **Spike de claim atômico concorrente (`aiosqlite` + `BEGIN IMMEDIATE`):**
  - Validar explicitamente em `backend/scripts/spike_sqlite_claim.py` o comportamento de transações implícitas do SQLAlchemy async + `aiosqlite` (usando `isolation_level=None` e `BEGIN IMMEDIATE` explícito) com 2 workers concorrentes disputando a mesma fila, garantindo zero double-claim e zero `database is locked` indevido.
- **Semântica de tentativas em crash:**
  - Fica explícito que um crash conta como tentativa: o claim incrementa `attempts = attempts + 1`; a varredura de lease expirado (`heartbeat_at < now - 90s`) apenas devolve para `status = 'queued'` se `attempts < max_attempts`, ou marca `status = 'dead'` caso contrário.
- **Cancelamento e listagem de `import_tasks`:**
  - Adicionar estado `cancelling` / `cancelled` e endpoint `POST /api/v1/tasks/{task_id}/cancel` (além do cancelamento já previsto para `search_runs`).
  - Adicionar endpoint `GET /api/v1/tasks?status=failed,dead,running,queued` para a UI listar importações falhas ou mortas mesmo quando `job_id` ainda é `NULL`.
- **Independência dos slots P0/P1:**
  - Como os 2 slots interativos (`import_tasks`) e o 1 slot batch (`search_runs`) rodam em coroutines/loops separados, uma run em lote nunca bloqueia o claim imediato de uma `import_task` (a checagem extra "antes de avançar estágio" mencionada no SDD é dispensável).

---

### P2 — SSE e Retenção de `task_events`
- **Status:** `Decidido — implementar na Fase 1.2`
- **Evento terminal explícito (`stream_closed`):**
  - Ao finalizar qualquer `import_task` ou `search_run` (`completed`, `failed`, `cancelled`, `dead`), o Worker grava o evento terminal `stream_closed` em `task_events`.
  - O endpoint SSE encerra imediatamente a conexão HTTP ao entregar `stream_closed` (ou se detectar que a task já está em estado terminal no início da conexão), evitando polling infinito em abas abertas.
- **Política de retenção:**
  - Rotina de limpeza periódica no Worker (1x por dia e no startup) apaga linhas de `task_events` com `created_at < now - 7 days` pertencentes a streams encerrados.

---

### P3 — `CitationVerifier`, Normalização Numérica e Mini-Eval
- **Status:** `Spike obrigatório na Fase 1.0`
- **Faixas numéricas (`50–100`, `between 50 and 100`, `de 50 a 100`):**
  - Normalizar como estrutura de intervalo `Range(min=50, max=100)` **e** aceitar equivalência tanto contra o mesmo intervalo quanto contra os dois limites exatos presentes no trecho fonte; rejeitar se o claim afirmar um número fora da faixa ou transformar uma faixa (`50–100`) em ponto único arbitrário não citado.
- **Rodadas de investimento e multiplicadores como tokens categóricos exatos:**
  - Tratar `Pre-Seed`, `Seed`, `Series A`..`Series F`, `IPO`, `Bootstrapped` e multiplicadores (`2x`, `3x`, `dobrou`/`doubled`) como tokens categóricos verificados em match exato (bloqueando distorções como `Series B` → `Series C`).
- **Números por extenso (PT/EN):**
  - Suportar conversão dos casos frequentes em texto corrido (`cem`/`hundred`, `duzentos`/`two hundred`, `mil`/`thousand`, `milhão`/`million`, `bilhão`/`billion`) no `numeric_normalizer.py` com testes bidirecionais.
- **Suposição explícita de moeda para `$`:**
  - `$` sem prefixo de país (`CA$`, `A$`, `R$`, `US$`) é normalizado por padrão como `USD` — premissa documentada e coberta por testes (não sobrescreve moedas explicitamente qualificadas).
- **Casos de `remote_policy` no mini-eval (Fase 1.1):**
  - Incluir obrigatoriamente casos limítrofes (`remote-first` vs. `remote-friendly` vs. `hybrid 2x/week` vs. `remote within US only`) para validar o passe de entailment padrão.

---

### P4 — Ajustes de Modelo de Dados e Configurações
- **Status:** `Decidido — incorporar nas migrations iniciais (Fase 1.2)`
- **Linha inicial em `job_status_history`:**
  - Ao criar qualquer vaga em `jobs` (`user_status = 'new'`), gravar na mesma transação o registro inicial em `job_status_history` com `from_status = NULL` e `to_status = 'new'`, mantendo a timeline completa desde o surgimento da vaga.
- **Índice de consulta do briefing ativo:**
  - Criar `CREATE INDEX idx_company_briefings_active ON company_briefings(company_id, is_superseded, expires_at);`.
- **Auditoria do Opt-in Tier 2 e `fx_rates` datado:**
  - Criar tabela leve `app_settings (key PK, value_json, updated_at)` ou colunas dedicadas na tabela de fontes (`tier2_opt_in_at`, `tier2_tos_version`) registrando **quando** o usuário aceitou o aviso de ToS do Tier 2.
  - Armazenar `fx_rates_updated_at` junto à tabela de câmbio configurada e indicar na UI que conversões multi-moeda são **aproximadas** com a data da referência.

---

### P5 — Provedor LLM Padrão e Operação
- **Status:** `Decidido`
- **ADR-01 — Provedor LLM Padrão (Fase 1.1+): Gemini (Google AI API)**
  - **Modelo rápido (matching, extração HTML fallback, entailment de fatos críticos):** família **Gemini Flash** (baixo custo e latência, suporte nativo a Structured Outputs / JSON Schema).
  - **Modelo de raciocínio (síntese do `CompanyBriefing`):** família **Gemini Pro** (ou Flash configurável para modo econômico via `.env`).
  - **Embeddings (Fase 3):** `gemini-embedding-001` / `text-embedding-004` ou modelo local leve (`nomic-embed-text` / `bge-small`), abstraído pela interface `EmbeddingClient`.
  - A abstração `LLMClient` continua *provider-agnostic* (suportando OpenAI, Anthropic e Ollama via configuração).
- **Prompt Caching:**
  - Não assumir economia automática sem medir; validar na Fase 3 se o prefixo (`System Prompt + StructuredProfile`) atinge o limiar mínimo de cache do provedor configurado.
- **Estimativa de custo em imports individuais:**
  - Incluir o custo do passe de entailment em fatos críticos no `cost_estimator.py` (tanto para `/runs/estimate` quanto na telemetria de cada `import_task`).
- **Ollama Local (Modelo Mínimo Recomendado):**
  - Quando o usuário optar por operação 100% local via Ollama, recomendar modelos com bom suporte a JSON estruturado e janela ≥ 32k (ex.: `qwen2.5:14b` ou `llama3.1:8b` como mínimo aceitável), alertando na UI caso um modelo muito pequeno aumente a taxa de briefings `unreliable_low_evidence`.

---

### P6 — Camada de Operação e Infraestrutura (`docs/sdd-ops.md`)
- **Status:** `Decidido — execução após Sprint 3 (exceto CI básico na Sprint 1)`
- **ADR-OPS-01 — Camada de operação separada do produto e exceções para modo container/AWS**
  - **Contexto:** o SDD v1.3 está congelado como baseline de produto. Para demonstrar entrega, operação e confiabilidade ponta a ponta (containerização, IaC, CI/CD, observabilidade e backup/restore), foi definida uma camada operacional em [`docs/sdd-ops.md`](./sdd-ops.md).
  - **Decisão:**
    1. Documentar a camada operacional em `docs/sdd-ops.md`, com código isolado em `infra/`, `deploy/` e `observability/`, sem alterar o `docs/sdd.md`.
    2. Aplicar gates claros: apenas CI básico (`ruff`, `pytest`, `gitleaks`) entra na Sprint 1; containerização (`O0`) e provisionamento/observabilidade (`O2`–`O4`) iniciam somente após a Sprint 3 (quando `web`, `api` e `worker` rodam ponta a ponta).
    3. **Exceção de bind e `Host`/`Origin` para modo container/Nginx:** manter `127.0.0.1:8000` como padrão fora de container, mas parametrizar `API_BIND_HOST`, `ALLOWED_HOSTS` e `ALLOWED_ORIGINS` via `.env` para permitir `api` em `0.0.0.0:8000` **exclusivamente na rede interna do Docker Compose** (sem porta publicada no host) atrás do Nginx (`127.0.0.1:8080`, acessado via túnel SSM port-forward).
    4. **Transparência de privacidade (adendo ao RNF-04):** na instalação em nuvem, o modelo muda de *100% máquina local* para *self-hosted single-tenant na conta AWS pessoal do usuário* (EBS e S3 criptografados, zero exposição pública, IMDSv2 com `hop_limit = 1`).
  - **Consequências:** o produto permanece totalmente funcional em modo local sem Docker/AWS; a camada de operação evolui de forma independente (inclusive rumo a K3s/GitOps na v2) e garante compatibilidade com o middleware de segurança da Fase 1.2.
