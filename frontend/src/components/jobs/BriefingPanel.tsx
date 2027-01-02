"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Building2,
  ExternalLink,
  Loader2,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { BriefingStatusBadge } from "@/components/jobs/JobBadges";
import { ApiError, refreshCompanyBriefing } from "@/lib/api";
import { subscribeTaskEvents, type SSEEventMessage } from "@/lib/sse";
import type { CompanyBriefingResponse } from "@/lib/types";

interface BriefingPanelProps {
  jobId: string;
  companyId: string;
  companyName: string;
  briefing: CompanyBriefingResponse | null;
}

const SECTION_LABELS: Record<string, string> = {
  overview: "Visão geral",
  business_model: "Modelo de negócio",
  revenue_model: "Modelo de receita",
  funding: "Investimentos e estágio",
  headcount: "Tamanho da equipe",
  remote_policy: "Política de trabalho remoto",
  engineering_culture: "Cultura de engenharia",
  culture: "Cultura",
  tech_stack: "Stack tecnológica",
  recent_news: "Notícias recentes",
  risks: "Riscos e pontos de atenção",
};

function formatSSEEventLabel(ev: SSEEventMessage): string {
  const stage = typeof ev.data.stage === "string" ? ev.data.stage : null;
  if (ev.event === "stage_changed" && stage) {
    return `Etapa: ${stage}`;
  }
  if (ev.event === "stream_closed") {
    const status = typeof ev.data.status === "string" ? ev.data.status : "concluído";
    return `Fluxo finalizado (${status})`;
  }
  return ev.event;
}

function ConfidenceBadge({ level }: { level: string }) {
  const normalized = level.toLowerCase();
  const cls =
    normalized === "high"
      ? "border-emerald-300 bg-emerald-50 text-emerald-900"
      : normalized === "medium"
        ? "border-amber-300 bg-amber-100 text-amber-950"
        : "border-rose-300 bg-rose-50 text-rose-900";

  const label =
    normalized === "high"
      ? "alta"
      : normalized === "medium"
        ? "média"
        : normalized === "low"
          ? "baixa"
          : level;

  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-semibold uppercase ${cls}`}
    >
      confiança: {label}
    </span>
  );
}

function renderSectionValue(value: unknown) {
  if (typeof value === "string") {
    return <p className="text-sm whitespace-pre-wrap text-zinc-800">{value}</p>;
  }
  if (!value || typeof value !== "object") {
    return <p className="text-sm text-zinc-600">—</p>;
  }

  const obj = value as Record<string, unknown>;
  const confidence =
    typeof obj.confidence_level === "string" ? obj.confidence_level : null;
  const summary =
    typeof obj.summary === "string"
      ? obj.summary
      : typeof obj.text === "string"
        ? obj.text
        : null;
  const claims = Array.isArray(obj.claims) ? obj.claims : null;
  const citations = Array.isArray(obj.citations) ? obj.citations : null;

  return (
    <div className="space-y-2">
      {confidence && <ConfidenceBadge level={confidence} />}
      {summary && (
        <p className="text-sm leading-relaxed whitespace-pre-wrap text-zinc-800">
          {summary}
        </p>
      )}
      {claims && claims.length > 0 && (
        <ul className="space-y-1.5 text-xs text-zinc-800">
          {claims.map((claim, idx) => {
            if (typeof claim === "string") {
              return <li key={idx}>• {claim}</li>;
            }
            if (claim && typeof claim === "object") {
              const c = claim as Record<string, unknown>;
              const claimText =
                typeof c.claim === "string"
                  ? c.claim
                  : typeof c.statement === "string"
                    ? c.statement
                    : JSON.stringify(c);
              const sourceUrl =
                typeof c.source_url === "string"
                  ? c.source_url
                  : typeof c.url === "string"
                    ? c.url
                    : null;
              return (
                <li
                  key={idx}
                  className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-2.5"
                >
                  <span>{claimText}</span>
                  {sourceUrl && (
                    <a
                      href={sourceUrl}
                      target="_blank"
                      rel="noreferrer"
                      className="ml-2 inline-flex items-center gap-0.5 font-medium text-[var(--accent)] hover:underline"
                    >
                      fonte <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                </li>
              );
            }
            return null;
          })}
        </ul>
      )}
      {citations && citations.length > 0 && (
        <div className="flex flex-wrap gap-2 pt-1">
          {citations.map((cit, idx) => {
            if (typeof cit === "string" && cit.startsWith("http")) {
              return (
                <a
                  key={idx}
                  href={cit}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-md bg-[var(--accent-soft)] px-2 py-0.5 text-xs font-medium text-[var(--accent)] hover:underline"
                >
                  Citação {idx + 1} <ExternalLink className="h-3 w-3" />
                </a>
              );
            }
            if (cit && typeof cit === "object") {
              const c = cit as Record<string, unknown>;
              const u = typeof c.url === "string" ? c.url : null;
              const label =
                typeof c.title === "string" ? c.title : `Citação ${idx + 1}`;
              if (u) {
                return (
                  <a
                    key={idx}
                    href={u}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-md bg-[var(--accent-soft)] px-2 py-0.5 text-xs font-medium text-[var(--accent)] hover:underline"
                  >
                    {label} <ExternalLink className="h-3 w-3" />
                  </a>
                );
              }
            }
            return null;
          })}
        </div>
      )}
      {!summary && !claims && !citations && (
        <pre className="overflow-x-auto rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-2 text-xs text-zinc-700">
          {JSON.stringify(obj, null, 2)}
        </pre>
      )}
    </div>
  );
}

export function BriefingPanel({
  jobId,
  companyId,
  companyName,
  briefing,
}: BriefingPanelProps) {
  const queryClient = useQueryClient();
  const [refreshTaskId, setRefreshTaskId] = useState<string | null>(null);
  const [sseEvents, setSseEvents] = useState<SSEEventMessage[]>([]);
  const [sseError, setSseError] = useState<string | null>(null);

  const refreshMutation = useMutation({
    mutationFn: () => refreshCompanyBriefing(companyId),
    onSuccess: (task) => {
      setSseEvents([]);
      setSseError(null);
      setRefreshTaskId(task.id);
    },
  });

  useEffect(() => {
    if (!refreshTaskId) return;
    const unsubscribe = subscribeTaskEvents(refreshTaskId, {
      onEvent: (msg) => setSseEvents((prev) => [...prev, msg]),
      onStreamClosed: () => {
        setRefreshTaskId(null);
        queryClient.invalidateQueries({ queryKey: ["job", jobId] });
      },
      onError: () => {
        setRefreshTaskId(null);
        setSseError("Conexão de progresso interrompida. Recarregue para conferir.");
      },
    });
    return () => unsubscribe();
  }, [refreshTaskId, jobId, queryClient]);

  const sections = briefing ? Object.entries(briefing.briefing_json ?? {}) : [];
  const sources = briefing?.verified_sources_json ?? [];

  return (
    <section className="space-y-4 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--border-subtle)] pb-4">
        <div className="space-y-1.5">
          <div className="flex items-center gap-2">
            <Building2 className="h-5 w-5 text-[var(--accent)]" />
            <h2 className="text-lg font-bold text-zinc-950">
              Como a empresa funciona — {companyName}
            </h2>
          </div>
          {briefing && (
            <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-700">
              <BriefingStatusBadge status={briefing.briefing_status} />
              <span className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2 py-0.5 font-medium">
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-700" />
                Citações verificadas: {briefing.verified_claims}/
                {briefing.total_claims} (
                {Math.round(briefing.citation_verification_rate * 100)}%)
              </span>
              {briefing.is_expired && (
                <span className="rounded-md border border-amber-300 bg-amber-100 px-2 py-0.5 font-medium text-amber-950">
                  Expirado
                </span>
              )}
            </div>
          )}
        </div>

        <button
          type="button"
          onClick={() => refreshMutation.mutate()}
          disabled={refreshMutation.isPending || refreshTaskId !== null}
          className="inline-flex min-h-9 items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-semibold text-zinc-800 hover:bg-[var(--bg-subtle)] disabled:opacity-50"
        >
          {refreshTaskId || refreshMutation.isPending ? (
            <>
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Atualizando...
            </>
          ) : (
            <>
              <RefreshCw className="h-3.5 w-3.5" />
              Atualizar briefing
            </>
          )}
        </button>
      </div>

      {refreshMutation.isError && (
        <div className="rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-900">
          {refreshMutation.error instanceof ApiError
            ? refreshMutation.error.detail
            : "Erro ao solicitar atualização do briefing."}
        </div>
      )}

      {sseError && (
        <div className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950">
          {sseError}
        </div>
      )}

      {sseEvents.length > 0 && (
        <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--accent-soft)] p-3 text-xs text-zinc-900">
          <div className="mb-1 font-semibold">Progresso da pesquisa:</div>
          <ul className="space-y-1">
            {sseEvents.map((ev, idx) => (
              <li key={idx}>• {formatSSEEventLabel(ev)}</li>
            ))}
          </ul>
        </div>
      )}

      {!briefing ? (
        <div className="rounded-md border border-dashed border-[var(--border-strong)] bg-[var(--bg-subtle)] p-6 text-center text-sm text-zinc-700">
          Nenhum briefing gerado para esta empresa ainda. Clique em{" "}
          <strong>Atualizar briefing</strong> para iniciar a pesquisa verificada.
        </div>
      ) : (
        <div className="space-y-4">
          {briefing.briefing_status === "unreliable_low_evidence" && (
            <div className="flex items-start gap-2.5 rounded-md border border-rose-300 bg-rose-50 p-3.5 text-xs text-rose-950">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-700" />
              <div>
                <strong>Atenção — Baixa confiabilidade:</strong> menos de 60% das
                afirmações passaram pela verificação de citações. Confira as
                fontes brutas abaixo antes de tomar decisões.
              </div>
            </div>
          )}

          {sections.map(([sectionKey, sectionValue]) => (
            <div
              key={sectionKey}
              className="space-y-2 rounded-md border border-[var(--border-subtle)] p-4"
            >
              <h3 className="text-xs font-bold tracking-wide text-zinc-700 uppercase">
                {SECTION_LABELS[sectionKey] ?? sectionKey.replaceAll("_", " ")}
              </h3>
              {renderSectionValue(sectionValue)}
            </div>
          ))}

          {sources.length > 0 && (
            <div className="space-y-2 border-t border-[var(--border-subtle)] pt-3">
              <h3 className="text-xs font-bold tracking-wide text-zinc-700 uppercase">
                Fontes verificadas ({sources.length})
              </h3>
              <ul className="space-y-1 text-xs">
                {sources.map((src, idx) => {
                  const url = typeof src.url === "string" ? src.url : null;
                  const title =
                    typeof src.title === "string" ? src.title : url ?? `Fonte ${idx + 1}`;
                  return (
                    <li key={idx}>
                      {url ? (
                        <a
                          href={url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 font-medium text-[var(--accent)] hover:underline"
                        >
                          {title} <ExternalLink className="h-3 w-3" />
                        </a>
                      ) : (
                        <span className="text-zinc-700">{title}</span>
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
