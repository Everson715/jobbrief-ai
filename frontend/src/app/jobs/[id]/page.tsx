"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import {
  ArrowLeft,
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
  const [reEvalTaskId, setReEvalTaskId] = useState<string | null>(null);

  useEffect(() => {
    if (!job) return;
    setSelectedStatus(job.user_status);
    setUserNotes(job.user_notes ?? "");
  }, [job]);

  useEffect(() => {
    if (!reEvalTaskId) return;
    const unsubscribe = subscribeTaskEvents(reEvalTaskId, {
      onEvent: () => {},
      onStreamClosed: () => {
        setReEvalTaskId(null);
        queryClient.invalidateQueries({ queryKey: ["job", jobId] });
      },
      onError: () => setReEvalTaskId(null),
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
    onSuccess: () => {
      setTransitionNote("");
      queryClient.invalidateQueries({ queryKey: ["job", jobId] });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
  });

  const reEvalMutation = useMutation({
    mutationFn: () => reEvaluateJob(jobId),
    onSuccess: (task) => {
      setReEvalTaskId(task.id);
    },
  });

  function handleStatusSubmit(e: FormEvent) {
    e.preventDefault();
    statusMutation.mutate();
  }

  if (isLoading) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        Carregando workspace da vaga...
      </div>
    );
  }

  if (isError || !job) {
    return (
      <div className="space-y-4 rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-800">
        <p>
          Não foi possível carregar a vaga:{" "}
          {error instanceof ApiError ? error.detail : "Vaga não encontrada."}
        </p>
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 font-semibold text-rose-900 hover:underline"
        >
          <ArrowLeft className="h-4 w-4" />
          Voltar ao Feed
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-4 w-4" />
          Voltar ao Feed
        </Link>
        <UserStatusBadge status={job.user_status} />
      </div>

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Coluna Esquerda: Vaga, Fit, Funil & Timeline */}
        <div className="space-y-5 lg:col-span-6">
          <section className="space-y-3 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
            <h1 className="text-xl font-bold text-slate-900">{job.title}</h1>
            <div className="flex flex-wrap items-center gap-3 text-xs text-slate-600">
              <span className="font-semibold text-slate-800">
                {job.company.name}
              </span>
              <span className="inline-flex items-center gap-1">
                <MapPin className="h-3.5 w-3.5 text-slate-400" />
                {job.location_raw || job.remote_type}
              </span>
              {job.salary_raw && (
                <span className="rounded bg-slate-100 px-2 py-0.5 font-medium text-slate-700">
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
                      className="inline-flex items-center gap-1 rounded-md bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700 hover:underline"
                    >
                      {src.source_id} <ExternalLink className="h-3 w-3" />
                    </a>
                  ) : (
                    <span
                      key={src.id}
                      className="rounded-md bg-slate-100 px-2.5 py-1 text-xs text-slate-600"
                    >
                      {src.source_id}
                    </span>
                  ),
                )}
              </div>
            )}

            {job.suspected_injection && (
              <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900">
                <div className="flex items-center gap-1.5 font-semibold">
                  <ShieldAlert className="h-4 w-4 text-rose-600" />
                  Alerta: Suspeita de Prompt Injection detectada nesta vaga
                </div>
                {job.injection_signals_json.length > 0 && (
                  <p className="mt-1 font-mono text-[11px]">
                    Sinais: {job.injection_signals_json.join(", ")}
                  </p>
                )}
              </div>
            )}
          </section>

          <section className="space-y-3 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="flex items-center justify-between gap-3">
              <h2 className="text-base font-bold text-slate-900">
                Aderência ao Perfil (Fit Score)
              </h2>
              <button
                type="button"
                onClick={() => reEvalMutation.mutate()}
                disabled={reEvalMutation.isPending || reEvalTaskId !== null}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
              >
                {reEvalTaskId ? (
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

            {job.evaluation ? (
              <div className="space-y-2 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <FitScoreBadge score={job.evaluation.fit_score} />
                  <span className="font-semibold text-slate-800">
                    {job.evaluation.recommendation}
                  </span>
                  <span className="text-xs text-slate-500">
                    (perfil v{job.evaluation.profile_version})
                  </span>
                  {job.evaluation.is_stale && (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">
                      Avaliação desatualizada
                    </span>
                  )}
                </div>
                <pre className="max-h-48 overflow-auto rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
                  {JSON.stringify(job.evaluation.analysis_json, null, 2)}
                </pre>
              </div>
            ) : (
              <p className="text-sm text-slate-500">
                Nenhuma avaliação registrada ainda para esta vaga.
              </p>
            )}
          </section>

          <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
            <h2 className="text-base font-bold text-slate-900">
              Funil & Notas Pessoais
            </h2>

            <form onSubmit={handleStatusSubmit} className="space-y-3">
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    Status do Funil
                  </label>
                  <select
                    value={selectedStatus}
                    onChange={(e) =>
                      setSelectedStatus(e.target.value as JobUserStatus)
                    }
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                  >
                    {USER_STATUSES.map((st) => (
                      <option key={st} value={st}>
                        {JOB_STATUS_LABELS[st]}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    Nota da transição (timeline)
                  </label>
                  <input
                    type="text"
                    value={transitionNote}
                    onChange={(e) => setTransitionNote(e.target.value)}
                    placeholder="Ex: Enviei CV ajustado"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  Notas da vaga
                </label>
                <textarea
                  rows={3}
                  value={userNotes}
                  onChange={(e) => setUserNotes(e.target.value)}
                  placeholder="Anotações pessoais sobre entrevista, contatos, etc."
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>

              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={statusMutation.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  <Save className="h-4 w-4" />
                  {statusMutation.isPending ? "Salvando..." : "Atualizar Status"}
                </button>
              </div>
            </form>

            <div className="border-t border-slate-100 pt-4">
              <h3 className="mb-2 flex items-center gap-1.5 text-xs font-bold tracking-wide text-slate-600 uppercase">
                <Clock className="h-3.5 w-3.5" />
                Histórico (job_status_history)
              </h3>
              <ul className="space-y-2 text-xs">
                {job.status_history.map((h) => (
                  <li
                    key={h.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2"
                  >
                    <div>
                      <span className="font-semibold text-slate-800">
                        {h.from_status ?? "início"} → {h.to_status}
                      </span>
                      {h.note && (
                        <span className="ml-2 text-slate-600">— {h.note}</span>
                      )}
                    </div>
                    <span className="font-mono text-[11px] text-slate-400">
                      {new Date(h.changed_at).toLocaleString("pt-BR")}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </section>

          <section className="space-y-2 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
            <h2 className="text-base font-bold text-slate-900">
              Descrição da Vaga
            </h2>
            <div className="max-h-96 overflow-y-auto rounded-lg bg-slate-50 p-4 text-sm whitespace-pre-wrap text-slate-700">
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
