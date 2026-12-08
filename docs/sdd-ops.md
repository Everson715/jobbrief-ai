# SDD-OPS — Camada de Operação e Confiabilidade do JobBrief AI

**Status:** v0.2 (Alinhada ao SDD v1.3 e `docs/decisions.md`) · **Data:** 2026-12-08
**Complementa:** [`docs/sdd.md`](./sdd.md) (v1.3, congelado) e [`docs/decisions.md`](./decisions.md). Este documento **não altera** a baseline de produto; ele especifica como o JobBrief AI é empacotado, entregue, operado e observado.
**Local no repositório:** `docs/sdd-ops.md`

---

## 1. Visão geral e escopo

**Objetivo.** Demonstrar domínio prático do ciclo completo de entrega e operação de software sobre um produto real: containerização, Infraestrutura como Código (IaC), CI/CD automatizado, observabilidade com SLIs/SLOs e alertas, backup/restore e segurança por padrão.

**Premissa de uso e privacidade.** O JobBrief AI é desenhado como *local-first* para uso pessoal. A instalação em nuvem descrita neste documento é uma **instância pessoal *self-hosted single-tenant* na conta AWS do próprio usuário**, **sem exposição pública**. Ao optar por rodar na AWS, os dados pessoais (`raw_resume_text`, perfil, vagas e notas) passam a residir criptografados em repouso na conta AWS pessoal (EBS + S3), além do tráfego já documentado no RNF-04 do SDD v1.3 para o provedor LLM (Gemini).

**Escopo incluído (v1)**

- Containerização de `web` (Next.js), `api` (FastAPI) e `worker` (Python), com proxy reverso Nginx.
- Provisionamento via Terraform/OpenTofu: rede, instância EC2 (com IMDSv2 + `hop_limit = 1`), volume de dados EBS, buckets S3, IAM/OIDC, parâmetros de segredos e alerta de custo.
- Pipeline no GitHub Actions: lint, testes, build, scans (Trivy, gitleaks), plano/aplicação de IaC e deploy seriado (`concurrency`).
- Observabilidade com Prometheus (raspando `api`, `worker`, `litestream` e `node_exporter`) e Grafana, SLOs, alertas e um postmortem simulado.
- Backup contínuo do SQLite (Litestream → S3) com restore testado.

**Fora de escopo (v1)**

- Kubernetes (EKS/GKE/K3s), alta disponibilidade e multi-região (ver seção 12).
- Exposição pública, domínio próprio, CDN, multiusuário.
- Troca do SQLite por banco gerenciado.
- Playwright/Chromium (Tier 2 opt-in) dentro da imagem padrão do `worker` na VM (fica em perfil/serviço separado na Fase 4 para não inflar disco e RAM).
- Qualquer alteração de regras de negócio do SDD v1.3 (ADR-01 Gemini, CitationVerifier, filas P0/P1).

**Pré-requisitos (gates por etapa)**

- **CI básico (`O1-lite`: ruff, pytest, gitleaks):** pode entrar já na **Sprint 1 (Fase 1.0)** para proteger os spikes desde o início.
- **Containerização completa (`O0`) e Infra/CD/Observabilidade (`O2`–`O4`):** só iniciam após a conclusão da **Sprint 3 (Fase 1.3)**, quando `web`, `api` e `worker` existem e rodam ponta a ponta.

---

## 2. Componentes e topologia

| Serviço | Tecnologia | Exposição |
| :--- | :--- | :--- |
| `web` | Next.js (build `standalone`) | Interna (rede do Compose) |
| `api` | FastAPI (`0.0.0.0:8000` apenas na rede interna do Compose); expõe `/health` e `/metrics` | Interna (sem porta publicada no host; `/metrics` bloqueado no Nginx) |
| `worker` | Processo Python consumindo `import_tasks` (P0), `search_runs` (P1) e gravando `task_events`; servidor HTTP interno só para `/metrics` (`:9100`) | Interna (`:9100` apenas na rede do Compose) |
| `proxy` | Nginx (roteia `web` + `api`, com SSE sem buffering em `/api/v1/**/events`) | `127.0.0.1:8080` do host, acessível só por túnel SSM |
| `litestream` | Serviço **`systemd` direto no host EC2** (lê `/var/lib/jobbrief` e usa IMDSv2 nativamente, preservando `hop_limit = 1` para 100% dos containers); expõe métricas em `:9091/metrics` | Interna do host (`host-gateway:9091` para o Prometheus); saída HTTPS para o S3 |
| `prometheus`, `node_exporter` | Perfil `observability` | Internas (rede do Compose) |
| `grafana` | Perfil `observability` | `127.0.0.1:3000` do host, acessível por túnel SSM direto (fora do Nginx) |

```text
Máquina local ──(SSM port-forward :8080)──► EC2 127.0.0.1:8080 ──► Nginx ──► web / api (SSE unbuffered)
Máquina local ──(SSM port-forward :3000)──► EC2 127.0.0.1:3000 ──► Grafana (profile observability)

                                            api + worker ──► SQLite WAL (EBS /var/lib/jobbrief, UID/GID compartilhado)
                                                            └─► Litestream (systemd no host, IMDSv2 nativo, :9091/metrics) ──► S3 (backups)
                                            Prometheus ──► scrape: api:8000, worker:9100, host.docker.internal:9091 (litestream), node_exporter:9100

EC2 ──(HTTPS, somente saída)──► Gemini API · GHCR · SSM · S3 · serviço de heartbeat externo
```

### Compatibilidade com o SDD v1.3 e `docs/decisions.md`
- **Bind e validação `Host`/`Origin`:** o acesso por túnel SSM entrega a aplicação em `http://localhost:8080`. Para manter compatibilidade com a proteção local contra CSRF/DNS rebinding do `docs/decisions.md` (P0), o backend parametriza `API_BIND_HOST` (padrão `127.0.0.1` fora de container; `0.0.0.0` dentro da rede isolada do Compose sem porta publicada no host), `ALLOWED_HOSTS` (incluindo `localhost:8080`, `127.0.0.1:8080`) e `ALLOWED_ORIGINS` (`http://localhost:8080`, `http://127.0.0.1:8080`). Essa exceção é registrada formalmente no `ADR-OPS-01` em `docs/decisions.md`.
- **Nginx + SSE (`task_events`):** nas rotas `/api/v1/tasks/*/events` e `/api/v1/runs/*/events`, o Nginx **deve** configurar `proxy_http_version 1.1`, `proxy_set_header Connection ""`, `proxy_buffering off`, `proxy_cache off`, `chunked_transfer_encoding off` e `proxy_read_timeout 3600s` para não travar o stream SSE.
- **Grafana fora do Nginx:** expor o Grafana em `127.0.0.1:3000` (túnel SSM dedicado) desacopla o `nginx.conf` do perfil opcional `--profile observability`, evitando erro de upstream ausente quando o stack sobe sem Prometheus/Grafana.
- **Endpoints operacionais (`/health` e `/metrics`):**
  - `GET /health`: verifica API viva + leitura leve no SQLite (`SELECT 1`) + opcionalmente status de heartbeat recente do worker; isento da checagem de `Origin` na rede interna.
  - `GET /metrics`: acessível apenas na rede interna do Compose (bloqueado por regra `location = /metrics { deny all; }` no Nginx).
- **Volume compartilhado não-root:** `api`, `worker` e `litestream` compartilham um **UID/GID dedicado** (ex.: `10001:10001`) com permissão sobre `/var/lib/jobbrief` para ler e escrever `.db`, `-wal` e `-shm` sem erro de permissão.

---

## 3. Requisitos e metas de confiabilidade (SLIs/SLOs)

Valores iniciais, a calibrar com dados reais após a primeira semana de operação.

| Categoria | Requisito / Meta | Como é verificado |
| :--- | :--- | :--- |
| Reprodutibilidade | `docker compose up` sobe `web`, `api`, `worker` e `proxy` em 1 comando; `--profile observability` adiciona Prometheus/Grafana/`node_exporter` (na EC2, o Litestream roda via `systemd` no host) | Job de CI em runner limpo |
| Disponibilidade (SLO-1) | 99,5% das verificações de `/health` com sucesso em 30 dias (orçamento de erro ≈ 3,6 h/mês) | Health check interno (Prometheus) + heartbeat externo para falha da VM |
| Latência (SLO-2) | p95 < 250 ms nas **rotas de leitura**, sob carga nominal (ex.: 5 VUs por 5 min). Rotas que chamam LLM ou fazem coleta ficam fora | Histograma HTTP no Prometheus + teste **k6 executado localmente contra o Compose ou direto na EC2 (`http://127.0.0.1:8080`), nunca atravessando o túnel SSM** |
| Fila/worker (SLO-3) | 95% das `import_tasks` concluídas em até **N min** (N calibrado na Sprint 1/2) | Histograma de duração + gauge da idade da tarefa pendente mais antiga |
| Durabilidade (SLO-4) | RPO ≤ 5 min · RTO ≤ 30 min | Restore drill mensal documentado em runbook |
| Segurança | Zero segredos no Git; imagem sem CVE CRITICAL; IaC sem *findings* críticos; **zero portas de entrada** no Security Group; IMDSv2 `hop_limit = 1` | gitleaks, Trivy (imagem e config) e revisão do `terraform plan` |
| Custo | Alerta de orçamento mensal baixo (valor a definir) | AWS Budgets |

**Métricas de produto (observadas, sem SLO):** taxa de citações rejeitadas pelo `CitationVerifier`, falhas por provedor LLM, latência das chamadas ao LLM e `estimated_cost_usd` acumulado.

---

## 4. Estrutura do repositório (adições)

```text
jobbrief-ai/
├── .github/workflows/
│   ├── ci.yml                  # lint, testes, build, Trivy, gitleaks, terraform plan
│   └── cd.yml                  # push GHCR, terraform apply (com aprovação), deploy via SSM (concurrency)
├── infra/
│   ├── main.tf                 # VPC, subnet, SG, EC2 (IMDSv2 hop_limit=1), EBS, S3, IAM, Budgets
│   ├── backend.tf              # state remoto no S3
│   ├── iam-oidc.tf             # role OIDC do GitHub Actions (plan somente leitura / apply)
│   ├── variables.tf
│   └── outputs.tf
├── deploy/
│   ├── docker-compose.prod.yml # override de produção (UID/GID EBS, Litestream S3, Grafana 127.0.0.1:3000)
│   ├── nginx.conf              # proxy web + api (SSE unbuffered, bloqueio de /metrics)
│   ├── litestream.yml          # replicação SQLite -> S3 + addr :9091 para métricas
│   └── deploy.sh               # pull, alembic upgrade head, up -d, health check, rollback automático
├── observability/
│   ├── prometheus.yml          # scrape: api:8000, worker:9100, host.docker.internal:9091 (litestream), node_exporter:9100
│   ├── alerts.yml
│   └── grafana/dashboards/     # JSON versionado
├── docs/
│   ├── sdd-ops.md              # este documento
│   ├── runbooks/               # restore-sqlite.md, rollback.md, rotate-secrets.md
│   ├── postmortem-exemplo.md
│   └── load-test.js            # k6 (rodar contra Compose local ou direto na EC2 em 127.0.0.1:8080)
└── docker-compose.yml          # stack local (com profiles)
```

---

## 5. Pipeline CI/CD

### Pull Request (`ci.yml`)
1. Lint (`ruff`, `eslint`) e testes (unitários, segurança SSRF/injection, contract tests e integração).
2. `docker build` de `web`, `api` e `worker` (a partir de `O0`).
3. Trivy na imagem (falha se houver `CRITICAL`) e Trivy `config` nos Dockerfiles e no Terraform.
4. `gitleaks` para varredura de segredos.
5. `terraform fmt -check`, `validate` e **`terraform plan -lock=false`**, com credencial OIDC **estritamente somente leitura** (o `-lock=false` evita exigir escrita de `.tflock` na Role 1 de PR; alternativa: liberar `s3:PutObject`/`DeleteObject` apenas em `*.tflock`).

### Push na `main` (`cd.yml`)
- **Controle de concorrência obrigatório** para evitar `terraform apply` ou `deploy.sh` simultâneos em pushes seguidos:
  ```yaml
  concurrency:
    group: deploy-prod
    cancel-in-progress: false
  ```
  *(Manter `cancel-in-progress: false` para nunca interromper um `terraform apply` ou deploy no meio — execuções novas aguardam na fila.)*
1. Build com tag imutável pelo SHA do commit e push para o GHCR.
2. Se `infra/` mudou: `terraform apply` em um *Environment* do GitHub com **aprovação manual**.
3. Deploy: OIDC → AWS → **SSM Run Command** executa `deploy/deploy.sh` na instância (sem SSH).
4. **`deploy.sh` com migrations e rollback seguro:**
   - Executa `docker compose pull`.
   - Roda migrations explicitamente antes de subir a nova versão: `docker compose run --rm api alembic upgrade head`.
   - Executa `docker compose up -d`.
   - Aguarda `GET http://127.0.0.1:8080/health` responder `200`. Se falhar, executa rollback automático para o SHA anterior (persistido em arquivo na VM).
   - **Regra de compatibilidade de schema:** toda migration Alembic deve ser *backward-compatible* (*expand-and-contract*) em relação à release imediatamente anterior, garantindo que o rollback automático por SHA não quebre o banco.

---

## 6. Infraestrutura (Terraform/OpenTofu)

- **Rede:** VPC com sub-rede pública; Security Group **sem regras de entrada**; saída liberada (necessária para Gemini, GHCR, SSM, S3 e heartbeat externo; restrição de saída fica para a v2).
- **Computação:** 1 EC2 com *instance profile* para SSM e S3; volume EBS separado e criptografado para dados (`/var/lib/jobbrief`).
  - **Hardening de metadados obrigatório:** `metadata_options { http_endpoint = "enabled"; http_tokens = "required"; http_put_response_hop_limit = 1 }` — bloqueia acesso ao IMDS a partir de **todos** os containers Docker (mesmo em falha hipotética do `SafeHttpClient`). Como o **Litestream roda via `systemd` no host EC2**, ele acessa o IMDSv2 nativamente sem exigir relaxar o `hop_limit`.
- **Armazenamento:** bucket de backups (versionado, criptografado SSE-S3/KMS, *block public access*, com *lifecycle*) e bucket de state.
- **Identidade:** role OIDC para o GitHub Actions com permissões segregadas (`plan` somente leitura; `apply` restrito à `main`).
- **Segredos:** parâmetros no SSM Parameter Store (`SecureString`). O Terraform cria apenas o **parâmetro vazio** (`lifecycle { ignore_changes = [value] }`) e o valor é gravado fora do Terraform para nunca entrar no state.
- **State:** bucket S3 privado, criptografado e versionado, com lock nativo (`use_lockfile` em Terraform ≥ 1.10 ou DynamoDB como alternativa). O bucket de state é criado em *bootstrap* separado e documentado.
- **Custo:** alerta no AWS Budgets. Conferir regras vigentes de preço/Free Tier da AWS antes de provisionar.

---

## 7. Segurança e gestão de segredos

- Containers rodando como **não-root** (UID/GID compartilhado no volume do SQLite); imagens multi-stage.
- Nenhuma porta de entrada no Security Group; acesso administrativo e de uso exclusivamente via SSM Session Manager / port-forward.
- Defesa em profundidade contra SSRF na EC2: `SafeHttpClient` (IP pinning + bloqueio de `169.254.169.254` e RFC1918 `172.16/12` — protegendo também os containers irmãos) **+** IMDSv2 com `hop_limit = 1` na EC2.
- Chave da API do Gemini no SSM Parameter Store; injetada em arquivo `.env` com permissão `600` no deploy. Nunca em Git, imagem ou `.tfvars`.
- Credenciais AWS no CI apenas via federação **OIDC**.
- Scans obrigatórios no PR (Trivy imagem + config, `gitleaks`).
- Backups criptografados no S3 com acesso restrito à *instance role*.

---

## 8. Observabilidade

**Coleta (`observability/prometheus.yml`):** scrape a cada 15 s em quatro alvos internos:
- `api:8000/metrics` (latência HTTP, erros 5xx, métricas de produto e fila derivadas do SQLite);
- `worker:9100/metrics` (duração de `import_tasks`/`search_runs`, falhas, idade da tarefa pendente mais antiga, semáforos);
- `host.docker.internal:9091/metrics` via `host-gateway` (saúde do serviço `systemd` Litestream no host, `litestream_sync_count`, erros de sync e posição WAL replicada);
- `node_exporter:9100/metrics` (CPU, RAM, disco EBS `/var/lib/jobbrief`).

**Alertas (limiares iniciais, a calibrar)**

| Alerta | Condição | Severidade |
| :--- | :--- | :--- |
| `ApiErrorRate` | 5xx > 2% por 5 min | Alta |
| `QueueStuck` | Tarefa pendente mais antiga (`import_tasks`) > N min | Alta |
| `WorkerFailureRate` | Falhas / tarefas `dead` acima do limiar por 10 min | Média |
| `DiskUsageHigh` | Uso do volume de dados EBS > 80% | Média |
| `BackupStale` | `up{job="litestream"} == 0` por 5 min **ou** erros de sync no Litestream **ou** ausência de réplica bem-sucedida por > 15 min quando houve escrita no banco | Alta |
| `Watchdog` | Sempre ativo; envia *heartbeat* a um serviço externo | Detecta VM ou Prometheus fora do ar |

> **Nota sobre `BackupStale` em banco ocioso:** como o uso é pessoal, podem ocorrer janelas sem novas escritas no SQLite. O alerta deve combinar disponibilidade do exporter (`up{job="litestream"} == 0`), contadores de erro de replicação e defasagem entre o WAL local e o replicado (ou heartbeat periódico do worker), evitando falsos positivos de madrugada.

**Por que o heartbeat externo.** Um alerta gerado pelo Prometheus rodando na mesma VM não dispara quando a VM cai. Como o Security Group não aceita entrada, a detecção é por *dead man's switch*: a VM envia um sinal periódico a um serviço externo (ex.: Healthchecks.io ou Grafana Cloud), que notifica quando o sinal para de chegar.

**Dashboards (JSON versionado):** visão geral e SLOs, worker e fila, durabilidade/Litestream e host.

---

## 9. Runbooks e documentação operacional

- `docs/runbooks/restore-sqlite.md`: restauração do SQLite a partir do S3 com Litestream, com tempo cronometrado no restore drill mensal.
- `docs/runbooks/rollback.md`: retorno para o SHA anterior e verificação de compatibilidade de schema Alembic.
- `docs/runbooks/rotate-secrets.md`: rotação da chave do Gemini e tokens no SSM Parameter Store.
- `docs/postmortem-exemplo.md`: incidente **provocado** (ex.: encher o disco ou derrubar o worker durante o teste de carga k6 executado diretamente na EC2), com linha do tempo, causa raiz, impacto no orçamento de erro e ações corretivas.

---

## 10. Riscos e decisões em aberto

| # | Risco / decisão | Mitigação |
| :--- | :--- | :--- |
| R1 | **Dimensionamento de RAM:** Next.js + API + Worker + Nginx + Litestream + Prometheus + Grafana **não cabem em 1 GB (`t3.micro`)**; embeddings locais (`bge-small`) ou Playwright (Fase 4) agravam ainda mais | Usar `t3.small` (2 GB) ou mover métricas para Grafana Cloud; preferir **Gemini Embeddings API** em nuvem (ADR-01); manter Playwright Tier 2 fora do container padrão da VM |
| R2 | SQLite em WAL compartilhado entre `api`, `worker`, `litestream` e `/export` (`sqlite3.backup()`) no mesmo EBS | Validar permissões UID/GID compartilhado e interação de checkpoint WAL + `sqlite3.backup()` junto ao spike **#3** (`aiosqlite`) |
| R3 | Regras de custo/Free Tier da AWS mudam | Conferir antes de provisionar; manter alerta no AWS Budgets |
| R4 | A camada de infra atrasar o produto | Respeitar os gates: apenas `O1-lite` (CI) na Sprint 1; `O0` e `O2`–`O4` somente após a Sprint 3 (MVP rodando) |
| R5 | Custo e cota da API do Gemini | Tetos por execução, `estimated_cost_usd`, limites no provedor e painel no Grafana |
| R6 | Imagens no GHCR: públicas ou privadas | Decidir; se privadas, token de leitura (`read:packages`) no SSM Parameter Store |
| R7 | Compatibilidade com `Host`/`Origin` e bind loopback do SDD v1.3 | Parametrizar `API_BIND_HOST`, `ALLOWED_HOSTS`, `ALLOWED_ORIGINS` via `.env` (registrado em `ADR-OPS-01`) |
| R8 | Migration Alembic destrutiva quebrar rollback automático por SHA | Adotar regra de migrations *expand-and-contract* e validar rollback no runbook |

---

## 11. Fases e critérios de aceite

**O1-lite — CI de Qualidade e Segurança (entra na Sprint 1)**
- [ ] `ruff`, `pytest` e `gitleaks` verdes em todo PR

**O0 — Containerização (gate: após Sprint 3 / Fase 1.3)**
- [ ] `docker compose up` local sobe `web`, `api`, `worker` e `proxy` ponta a ponta
- [ ] Imagens multi-stage, usuário não-root com UID/GID compartilhado no volume SQLite, health checks e SSE sem buffering no Nginx

**O1 — CI Completo (Build & Security Scans)**
- [ ] `docker build` + Trivy (imagem e config) + `terraform fmt/validate` e `terraform plan -lock=false` (OIDC estritamente read-only) verdes no PR
- [ ] Push de imagens com tag SHA imutável no GHCR

**O2 — IaC e Deploy**
- [ ] `terraform apply` com aprovação manual e `concurrency` (`cancel-in-progress: false`) no `cd.yml`
- [ ] EC2 com zero portas de entrada e IMDSv2 `http_put_response_hop_limit = 1`
- [ ] Deploy via OIDC + SSM rodando `alembic upgrade head`, health check e rollback automático testado
- [ ] Acesso à app (`127.0.0.1:8080`) e Grafana (`127.0.0.1:3000`) por port-forward SSM

**O3 — Observabilidade e SLOs**
- [ ] Prometheus raspando `api:8000`, `worker:9100`, `host.docker.internal:9091` (Litestream `systemd`) e `node_exporter:9100`; dashboards e alertas versionados
- [ ] Heartbeat externo validado (derrubar a VM e receber a notificação)
- [ ] Teste k6 executado diretamente na EC2 (`127.0.0.1:8080`, sem túnel SSM) dentro do SLO-2 e postmortem simulado publicado

**O4 — Durabilidade e Hardening**
- [ ] Litestream replicando para S3; alerta `BackupStale` testado; restore drill executado e cronometrado
- [ ] Runbooks completos; alerta de orçamento ativo no AWS Budgets

---

## 12. Evolução (v2)

- Substituir a VM única por K3s (ou Kind no ambiente local), com Helm e ArgoCD em fluxo GitOps.
- Centralizar logs com Grafana Loki; avaliar traces com OpenTelemetry.
- Restringir tráfego de saída por destino (egress filtering).
- Qualquer troca do SQLite por banco gerenciado exige ADR própria, pois altera decisões estruturais do produto.
