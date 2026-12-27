# Sprint 3 — Dashboard Web Local (MVP v1)

- **Status:** Concluída
- **Fases Cobertas:** Fase 1.3 (Dashboard Web Local)
- **Board:** [GitHub Project #9](https://github.com/users/Everson715/projects/9)

---

## Objetivo
Entregar a primeira versão utilizável de ponta a ponta pelo navegador (MVP da fatia vertical): configurar perfil, importar vagas por URL ou texto acompanhando o progresso em tempo real (SSE), inspecionar aderência + Briefing verificado da empresa e controlar o funil de candidatura.

## Escopo e Ordem Recomendada de Execução

| Ordem | Issue | Título | Prioridade | Dependências |
| :---: | :---: | :--- | :---: | :--- |
| 1 | [#11](https://github.com/Everson715/jobbrief-ai/issues/11) | Setup Next.js + Telas de Perfil, Privacidade e Backup Local | `P1` | `#8` |
| 2 | [#12](https://github.com/Everson715/jobbrief-ai/issues/12) | Feed de Vagas, Modal de Importação (URL/Texto + SSE) e Workspace Vaga + Briefing | `P1` | `#8`, `#9`, `#10`, `#11` |

## Critérios de Pronto (Definition of Done)
- Edição de perfil (`profile_version`), prévia de importação de CV pós-redação, indicador **Ollama vs. Cloud** e download de backup local funcionando.
- Fluxo ponta a ponta no navegador: colar URL (ou cair no fallback de texto para LinkedIn) → acompanhar SSE até `stream_closed` (com opção de cancelar) → visualizar Fit + Briefing com citações clicáveis e `confidence_level` por seção → atualizar status com timeline `job_status_history`.
- Tasks falhas/mortas visíveis via `GET /tasks?status=failed,dead`.

---

## O que foi feito
> *A preencher conforme as issues desta sprint forem executadas.*

- [x] `#11` — Setup Next.js + `/profile` + privacidade + backup `/export` (`frontend/` com Next.js 15 App Router, TypeScript, Tailwind CSS v4, TanStack Query, cliente tipado `src/lib/api.ts`, editor de perfil com `profile_version`, indicador Ollama vs. Cloud, prévia editável de redação de PII em `/profile/import-resume` e download JSON/SQLite com aviso de backup não criptografado)
- [x] `#12` — Feed `/` + Modal Import URL/Texto + SSE + Workspace `/jobs/[id]` (`src/lib/sse.ts`, `ImportJobModal.tsx` com fallback `login_wall_or_blocked`, `FailedTasksBanner.tsx`, Feed `/` com filtros, Workspace `/jobs/[id]` com `BriefingPanel.tsx`, timeline `job_status_history` e atualização SSE de reavaliação/briefing)

### Decisões / Notas da Sprint
- *(registrar aqui decisões de UX/UI, componentes criados e testes E2E/manuais)*
