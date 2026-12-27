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

function ConfidenceBadge({ level }: { level: string }) {
  const normalized = level.toLowerCase();
  const cls =
    normalized === "high"
      ? "bg-emerald-100 text-emerald-800"
      : normalized === "medium"
        ? "bg-amber-100 text-amber-800"
        : "bg-rose-100 text-rose-800";

  return (
    <span
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold uppercase ${cls}`}
    >
      confiança: {level}
    </span>
  );
}

function renderSectionValue(value: unknown) {
  if (typeof value === "string") {
    return <p className="text-sm whitespace-pre-wrap text-slate-700">{value}</p>;
  }
  if (!value || typeof value !== "object") {
    return <p className="text-sm text-slate-500">—</p>;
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
        <p className="text-sm whitespace-pre-wrap text-slate-700">{summary}</p>
      )}
      {claims && claims.length > 0 && (
        <ul className="space-y-1.5 text-xs text-slate-700">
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
                <li key={idx} className="rounded bg-slate-50 p-2">
                  <span>{claimText}</span>
                  {sourceUrl && (
                    <a
                      href={sourceUrl}
                      target="_blank"
                      rel="noreferrer"
                      className="ml-2 inline-flex items-center gap-0.5 font-medium text-indigo-600 hover:underline"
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
                  className="inline-flex items-center gap-1 rounded bg-indigo-50 px-2 py-0.5 text-xs text-indigo-700 hover:underline"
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
                    className="inline-flex items-center gap-1 rounded bg-indigo-50 px-2 py-0.5 text-xs text-indigo-700 hover:underline"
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
        <pre className="overflow-x-auto rounded bg-slate-50 p-2 text-xs text-slate-600">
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

  const refreshMutation = useMutation({
    mutationFn: () => refreshCompanyBriefing(companyId),
    onSuccess: (task) => {
      setSseEvents([]);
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
      onError: () => setRefreshTaskId(null),
    });
    return () => unsubscribe();
  }, [refreshTaskId, jobId, queryClient]);

  const sections = briefing ? Object.entries(briefing.briefing_json ?? {}) : [];
  const sources = briefing?.verified_sources_json ?? [];

  return (
    <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <Building2 className="h-5 w-5 text-indigo-600" />
            <h2 className="text-lg font-bold text-slate-900">
              Como a empresa funciona — {companyName}
            </h2>
          </div>
          {briefing && (
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
              <BriefingStatusBadge status={briefing.briefing_status} />
              <span className="inline-flex items-center gap-1 rounded bg-slate-100 px-2 py-0.5 font-medium">
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
                Citações verificadas: {briefing.verified_claims}/
                {briefing.total_claims} (
                {Math.round(briefing.citation_verification_rate * 100)}%)
              </span>
              {briefing.is_expired && (
                <span className="rounded bg-amber-100 px-2 py-0.5 font-medium text-amber-800">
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
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
        >
          {refreshTaskId ? (
            <>
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Gerando (SSE)...
            </>
          ) : (
            <>
              <RefreshCw className="h-3.5 w-3.5" />
              Atualizar Briefing
            </>
          )}
        </button>
      </div>

      {refreshMutation.isError && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {refreshMutation.error instanceof ApiError
            ? refreshMutation.error.detail
            : "Erro ao solicitar atualização do briefing."}
        </div>
      )}

      {sseEvents.length > 0 && (
        <div className="rounded-lg border border-indigo-200 bg-indigo-50 p-3 text-xs text-indigo-950">
          <div className="mb-1 font-semibold">Progresso SSE:</div>
          <ul className="space-y-1 font-mono">
            {sseEvents.map((ev, idx) => (
              <li key={idx}>
                {ev.event}: {JSON.stringify(ev.data)}
              </li>
            ))}
          </ul>
        </div>
      )}

      {!briefing ? (
        <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 p-6 text-center text-sm text-slate-600">
          Nenhum briefing gerado para esta empresa ainda. Clique em{" "}
          <strong>Atualizar Briefing</strong> para enfileirar a pesquisa
          verificada.
        </div>
      ) : (
        <div className="space-y-4">
          {briefing.briefing_status === "unreliable_low_evidence" && (
            <div className="flex items-start gap-2.5 rounded-lg border border-rose-200 bg-rose-50 p-3.5 text-xs text-rose-900">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
              <div>
                <strong>Atenção — Baixa Confiabilidade:</strong> menos de 60% das
                afirmações passaram pela verificação de citações. Confira as
                fontes brutas abaixo antes de tomar decisões.
              </div>
            </div>
          )}

          {sections.map(([sectionKey, sectionValue]) => (
            <div
              key={sectionKey}
              className="space-y-2 rounded-lg border border-slate-200 p-4"
            >
              <h3 className="text-xs font-bold tracking-wide text-slate-700 uppercase">
                {sectionKey.replaceAll("_", " ")}
              </h3>
              {renderSectionValue(sectionValue)}
            </div>
          ))}

          {sources.length > 0 && (
            <div className="space-y-2 border-t border-slate-100 pt-3">
              <h3 className="text-xs font-bold tracking-wide text-slate-600 uppercase">
                Fontes Verificadas ({sources.length})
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
                          className="inline-flex items-center gap-1 text-indigo-600 hover:underline"
                        >
                          {title} <ExternalLink className="h-3 w-3" />
                        </a>
                      ) : (
                        <span className="text-slate-600">{title}</span>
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
