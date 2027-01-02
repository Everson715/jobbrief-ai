"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  ExternalLink,
  Loader2,
  MapPin,
  RefreshCw,
  Save,
  ShieldAlert,
} from "lucide-react";
import { BriefingPanel } from "@/components/jobs/BriefingPanel";
import {
  FitScoreBadge,
  JOB_STATUS_LABELS,
  RECOMMENDATION_LABELS,
  REMOTE_TYPE_LABELS,
  UserStatusBadge,
} from "@/components/jobs/JobBadges";
import {
  ApiError,
  getJobDetail,
  reEvaluateJob,
  updateJobStatus,
} from "@/lib/api";
import { subscribeTaskEvents } from "@/lib/sse";
import type { JobUserStatus } from "@/lib/types";

const USER_STATUSES = Object.keys(JOB_STATUS_LABELS) as JobUserStatus[];

function asStringList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === "string" && item.trim().length > 0);
}

function FitAnalysisBreakdown({ analysis }: { analysis: Record<string, unknown> }) {
  const summary = typeof analysis.summary === "string" ? analysis.summary : null;
  const matchReasons = asStringList(analysis.match_reasons ?? analysis.strengths);
  const skillGaps = asStringList(analysis.skill_gaps);
  const redFlags = asStringList(analysis.red_flags);
  const hasStructured =
    Boolean(summary) ||
    matchReasons.length > 0 ||
    skillGaps.length > 0 ||
    redFlags.length > 0;

  if (!hasStructured) {
    if (Object.keys(analysis).length === 0) {
      return (
        <p className="text-xs text-zinc-600">
          Nenhum detalhe adicional registrado nesta avaliação.
        </p>
      );
    }
    return (
      <pre className="max-h-48 overflow-auto rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-3 text-xs text-zinc-800">
        {JSON.stringify(analysis, null, 2)}
      </pre>
    );
  }

  return (
    <div className="space-y-3 text-sm">
      {summary && <p className="leading-relaxed text-zinc-800">{summary}</p>}

      {matchReasons.length > 0 && (
        <div className="rounded-md border border-emerald-200 bg-emerald-50/70 p-3">
          <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-emerald-950">
            Pontos fortes
          </h3>
          <ul className="space-y-1 text-xs text-emerald-950">
            {matchReasons.map((item, idx) => (
              <li key={idx}>• {item}</li>
            ))}
          </ul>
        </div>
      )}

      {skillGaps.length > 0 && (
        <div className="rounded-md border border-amber-200 bg-amber-50/80 p-3">
          <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-amber-950">
            Lacunas técnicas
          </h3>
          <ul className="space-y-1 text-xs text-amber-950">
            {skillGaps.map((item, idx) => (
              <li key={idx}>• {item}</li>
            ))}
          </ul>
        </div>
      )}

      {redFlags.length > 0 && (
        <div className="rounded-md border border-rose-200 bg-rose-50/80 p-3">
          <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-rose-950">
            Alertas e restrições
          </h3>
          <ul className="space-y-1 text-xs text-rose-950">
            {redFlags.map((item, idx) => (
              <li key={idx}>• {item}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export default function JobWorkspacePage() {
  const params = useParams<{ id: string }>();
  const jobId = params.id;
  const queryClient = useQueryClient();

  const {
    data: job,
    isLoading,
    isError,
    error,
  } = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => getJobDetail(jobId),
    enabled: Boolean(jobId),
  });

  const [selectedStatus, setSelectedStatus] = useState<JobUserStatus>("new");
  const [transitionNote, setTransitionNote] = useState("");
  const [userNotes, setUserNotes] = useState("");
  const [statusSavedMsg, setStatusSavedMsg] = useState<string | null>(null);
  const [reEvalTaskId, setReEvalTaskId] = useState<string | null>(null);
  const [reEvalNotice, setReEvalNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!job) return;
    setSelectedStatus(job.user_status);
    setUserNotes(job.user_notes ?? "");
  }, [job]);

  useEffect(() => {
    if (!reEvalTaskId) return;
    const unsubscribe = subscribeTaskEvents(reEvalTaskId, {
      onEvent: () => {},
      onStreamClosed: (msg) => {
        setReEvalTaskId(null);
        const finalStatus =
          typeof msg.data.status === "string" ? msg.data.status : "completed";
        setReEvalNotice(
          finalStatus === "completed"
            ? "Reavaliação concluída."
            : `Reavaliação encerrada (${finalStatus}).`,
        );
        queryClient.invalidateQueries({ queryKey: ["job", jobId] });
        queryClient.invalidateQueries({ queryKey: ["jobs"] });
      },
      onError: () => {
        setReEvalTaskId(null);
        setReEvalNotice("Conexão interrompida ao acompanhar a reavaliação.");
      },
    });
    return () => unsubscribe();
  }, [reEvalTaskId, jobId, queryClient]);

  const statusMutation = useMutation({
    mutationFn: () =>
      updateJobStatus(jobId, {
        user_status: selectedStatus,
        note: transitionNote.trim() || null,
        user_notes: userNotes,
      }),
    onSuccess: (updated) => {
      setTransitionNote("");
      setStatusSavedMsg(
        `Status atualizado para "${JOB_STATUS_LABELS[updated.user_status] ?? updated.user_status}".`,
      );
      queryClient.invalidateQueries({ queryKey: ["job", jobId] });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
  });

  const reEvalMutation = useMutation({
    mutationFn: () => reEvaluateJob(jobId),
    onSuccess: (task) => {
      setReEvalNotice(null);
      setReEvalTaskId(task.id);
    },
  });

  function handleStatusSubmit(e: FormEvent) {
    e.preventDefault();
    setStatusSavedMsg(null);
    statusMutation.mutate();
  }

  if (isLoading) {
    return (
      <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-sm text-zinc-600">
        Carregando dossiê da vaga...
      </div>
    );
  }

  if (isError || !job) {
    return (
      <div className="space-y-4 rounded-lg border border-rose-300 bg-rose-50 p-6 text-sm text-rose-900">
        <p>
          Não foi possível carregar a vaga:{" "}
          {error instanceof ApiError ? error.detail : "Vaga não encontrada."}
        </p>
        <Link
          href="/"
          className="inline-flex min-h-10 items-center gap-1.5 font-semibold text-rose-950 hover:underline"
        >
          <ArrowLeft className="h-4 w-4" />
          Voltar para Vagas
        </Link>
      </div>
    );
  }

  const locationLabel =
    job.location_raw || REMOTE_TYPE_LABELS[job.remote_type] || job.remote_type;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          href="/"
          className="inline-flex min-h-10 items-center gap-1.5 text-sm font-medium text-zinc-700 hover:text-zinc-950"
        >
          <ArrowLeft className="h-4 w-4" />
          Voltar para Vagas
        </Link>
        <UserStatusBadge status={job.user_status} />
      </div>

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Coluna Esquerda: Vaga, Fit, Funil & Histórico */}
        <div className="space-y-5 lg:col-span-6">
          <section className="space-y-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
            <h1 className="text-xl font-bold tracking-tight text-zinc-950">
              {job.title}
            </h1>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-zinc-600">
              <span className="font-semibold text-zinc-900">
                {job.company.name}
              </span>
              <span className="inline-flex items-center gap-1">
                <MapPin className="h-3.5 w-3.5 text-zinc-500" />
                {locationLabel}
              </span>
              {job.salary_raw && (
                <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2 py-0.5 font-medium text-zinc-800">
                  {job.salary_raw}
                </span>
              )}
            </div>

            {job.sources.length > 0 && (
              <div className="flex flex-wrap gap-2 pt-1">
                {job.sources.map((src) =>
                  src.source_url ? (
                    <a
                      key={src.id}
                      href={src.source_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--accent-soft)] px-2.5 py-1 text-xs font-medium text-[var(--accent)] hover:underline"
                    >
                      {src.source_id} <ExternalLink className="h-3 w-3" />
                    </a>
                  ) : (
                    <span
                      key={src.id}
                      className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2.5 py-1 text-xs text-zinc-700"
                    >
                      {src.source_id}
                    </span>
                  ),
                )}
              </div>
            )}

            {job.suspected_injection && (
              <div className="rounded-md border border-rose-300 bg-rose-50 p-3 text-xs text-rose-950">
                <div className="flex items-center gap-1.5 font-semibold">
                  <ShieldAlert className="h-4 w-4 text-rose-700" />
                  Alerta: conteúdo suspeito detectado no anúncio da vaga
                </div>
                {job.injection_signals_json.length > 0 && (
                  <p className="mt-1 font-mono text-[11px] text-rose-900">
                    Sinais: {job.injection_signals_json.join(", ")}
                  </p>
                )}
              </div>
            )}
          </section>

          <section className="space-y-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-base font-bold text-zinc-950">
                Aderência ao perfil
              </h2>
              <button
                type="button"
                onClick={() => reEvalMutation.mutate()}
                disabled={reEvalMutation.isPending || reEvalTaskId !== null}
                className="inline-flex min-h-9 items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-semibold text-zinc-800 hover:bg-[var(--bg-subtle)] disabled:opacity-50"
              >
                {reEvalTaskId || reEvalMutation.isPending ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    Reavaliando...
                  </>
                ) : (
                  <>
                    <RefreshCw className="h-3.5 w-3.5" />
                    Reavaliar vaga
                  </>
                )}
              </button>
            </div>

            {reEvalMutation.isError && (
              <div className="flex items-center gap-2 rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-900">
                <AlertTriangle className="h-4 w-4 shrink-0 text-rose-700" />
                {reEvalMutation.error instanceof ApiError
                  ? reEvalMutation.error.detail
                  : "Não foi possível enfileirar a reavaliação."}
              </div>
            )}

            {reEvalNotice && (
              <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-3 py-2 text-xs text-zinc-800">
                {reEvalNotice}
              </div>
            )}

            {job.evaluation ? (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center gap-2">
                  <FitScoreBadge score={job.evaluation.fit_score} />
                  <span className="text-sm font-semibold text-zinc-900">
                    {RECOMMENDATION_LABELS[job.evaluation.recommendation] ??
                      job.evaluation.recommendation}
                  </span>
                  <span className="text-xs text-zinc-600">
                    (Perfil v{job.evaluation.profile_version})
                  </span>
                  {job.evaluation.is_stale && (
                    <span className="rounded-md border border-amber-300 bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-950">
                      Avaliação desatualizada
                    </span>
                  )}
                </div>
                <FitAnalysisBreakdown analysis={job.evaluation.analysis_json ?? {}} />
              </div>
            ) : (
              <p className="text-sm text-zinc-600">
                Nenhuma avaliação registrada ainda para esta vaga.
              </p>
            )}
          </section>

          <section className="space-y-4 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
            <h2 className="text-base font-bold text-zinc-950">
              Funil e notas pessoais
            </h2>

            <form onSubmit={handleStatusSubmit} className="space-y-3">
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="job-user-status"
                    className="mb-1 block text-xs font-medium text-zinc-700"
                  >
                    Status no funil
                  </label>
                  <select
                    id="job-user-status"
                    value={selectedStatus}
                    onChange={(e) =>
                      setSelectedStatus(e.target.value as JobUserStatus)
                    }
                    className="min-h-10 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-sm text-zinc-900"
                  >
                    {USER_STATUSES.map((st) => (
                      <option key={st} value={st}>
                        {JOB_STATUS_LABELS[st]}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label
                    htmlFor="job-transition-note"
                    className="mb-1 block text-xs font-medium text-zinc-700"
                  >
                    Nota da mudança (opcional)
                  </label>
                  <input
                    id="job-transition-note"
                    type="text"
                    value={transitionNote}
                    onChange={(e) => setTransitionNote(e.target.value)}
                    placeholder="Ex: Enviei currículo ajustado"
                    className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
                  />
                </div>
              </div>

              <div>
                <label
                  htmlFor="job-user-notes"
                  className="mb-1 block text-xs font-medium text-zinc-700"
                >
                  Anotações da vaga
                </label>
                <textarea
                  id="job-user-notes"
                  rows={3}
                  value={userNotes}
                  onChange={(e) => setUserNotes(e.target.value)}
                  placeholder="Anotações sobre entrevista, contatos, remuneração..."
                  className="w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
                />
              </div>

              {statusSavedMsg && (
                <div className="flex items-center gap-2 rounded-md border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-700" />
                  {statusSavedMsg}
                </div>
              )}

              {statusMutation.isError && (
                <div className="flex items-center gap-2 rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-900">
                  <AlertTriangle className="h-4 w-4 shrink-0 text-rose-700" />
                  {statusMutation.error instanceof ApiError
                    ? statusMutation.error.detail
                    : "Erro ao atualizar status da vaga."}
                </div>
              )}

              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={statusMutation.isPending}
                  className="inline-flex min-h-10 items-center gap-1.5 rounded-md bg-[var(--accent)] px-4 py-2 text-sm font-semibold text-white hover:bg-[var(--accent-hover)] disabled:opacity-50"
                >
                  <Save className="h-4 w-4" />
                  {statusMutation.isPending ? "Salvando..." : "Atualizar status"}
                </button>
              </div>
            </form>

            <div className="border-t border-[var(--border-subtle)] pt-4">
              <h3 className="mb-2 flex items-center gap-1.5 text-xs font-bold tracking-wide text-zinc-700 uppercase">
                <Clock className="h-3.5 w-3.5" />
                Histórico de status
              </h3>
              {job.status_history.length === 0 ? (
                <p className="text-xs text-zinc-600">
                  Nenhuma mudança de status registrada ainda.
                </p>
              ) : (
                <ul className="space-y-2 text-xs">
                  {job.status_history.map((h) => (
                    <li
                      key={h.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-3 py-2"
                    >
                      <div>
                        <span className="font-semibold text-zinc-900">
                          {h.from_status
                            ? JOB_STATUS_LABELS[h.from_status as JobUserStatus] ??
                              h.from_status
                            : "Início"}{" "}
                          →{" "}
                          {JOB_STATUS_LABELS[h.to_status as JobUserStatus] ??
                            h.to_status}
                        </span>
                        {h.note && (
                          <span className="ml-2 text-zinc-700">— {h.note}</span>
                        )}
                      </div>
                      <span className="font-mono text-[11px] text-zinc-600">
                        {new Date(h.changed_at).toLocaleString("pt-BR")}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>

          <section className="space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
            <h2 className="text-base font-bold text-zinc-950">
              Descrição da vaga
            </h2>
            <div className="max-h-96 overflow-y-auto rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-4 text-sm leading-relaxed whitespace-pre-wrap text-zinc-800">
              {job.description_md}
            </div>
          </section>
        </div>

        {/* Coluna Direita: Briefing da Empresa */}
        <div className="lg:col-span-6">
          <BriefingPanel
            jobId={job.id}
            companyId={job.company.id}
            companyName={job.company.name}
            briefing={job.briefing}
          />
        </div>
      </div>
    </div>
  );
}
