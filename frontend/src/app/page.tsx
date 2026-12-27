"use client";

import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  AlertTriangle,
  Briefcase,
  Building2,
  ExternalLink,
  Filter,
  MapPin,
  Plus,
  RefreshCw,
  ShieldAlert,
  UserCircle,
} from "lucide-react";
import { FailedTasksBanner } from "@/components/jobs/FailedTasksBanner";
import { ImportJobModal } from "@/components/jobs/ImportJobModal";
import {
  BriefingStatusBadge,
  FitScoreBadge,
  JOB_STATUS_LABELS,
  UserStatusBadge,
} from "@/components/jobs/JobBadges";
import { ApiError, listJobs, type JobListFilters } from "@/lib/api";
import type { JobUserStatus } from "@/lib/types";

const USER_STATUSES = Object.keys(JOB_STATUS_LABELS) as JobUserStatus[];

export default function HomePage() {
  const queryClient = useQueryClient();

  const [modalOpen, setModalOpen] = useState(false);
  const [modalMode, setModalMode] = useState<"url" | "text">("url");
  const [modalSourceUrl, setModalSourceUrl] = useState("");

  const [statusFilter, setStatusFilter] = useState("");
  const [remoteFilter, setRemoteFilter] = useState("");
  const [minScore, setMinScore] = useState("");
  const [staleOnly, setStaleOnly] = useState(false);
  const [injectionOnly, setInjectionOnly] = useState(false);
  const [activeOnly, setActiveOnly] = useState(true);

  const filters: JobListFilters = {
    user_status: statusFilter || undefined,
    remote_type: remoteFilter || undefined,
    min_score: minScore ? Number(minScore) : undefined,
    stale_evaluation: staleOnly ? true : undefined,
    suspected_injection: injectionOnly ? true : undefined,
    is_active: activeOnly ? true : undefined,
    limit: 50,
  };

  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["jobs", filters],
    queryFn: () => listJobs(filters),
  });

  function openImportUrl() {
    setModalMode("url");
    setModalSourceUrl("");
    setModalOpen(true);
  }

  function openFallbackText(sourceUrl: string) {
    setModalMode("text");
    setModalSourceUrl(sourceUrl);
    setModalOpen(true);
  }

  const jobs = data?.items ?? [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">
            Feed de Vagas Priorizadas
          </h1>
          <p className="text-sm text-slate-600">
            Acompanhe aderência ao perfil, alertas de injection e briefings
            verificados por empresa.
          </p>
        </div>

        <button
          type="button"
          onClick={openImportUrl}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700"
        >
          <Plus className="h-4 w-4" />
          Importar Vaga (URL ou Texto)
        </button>
      </div>

      <FailedTasksBanner onOpenFallbackText={openFallbackText} />

      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-600">
          <Filter className="h-4 w-4" />
          Filtros:
        </div>

        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800"
        >
          <option value="">Todos os status</option>
          {USER_STATUSES.map((st) => (
            <option key={st} value={st}>
              {JOB_STATUS_LABELS[st]}
            </option>
          ))}
        </select>

        <select
          value={remoteFilter}
          onChange={(e) => setRemoteFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800"
        >
          <option value="">Qualquer modalidade</option>
          <option value="remote">Remoto</option>
          <option value="hybrid">Híbrido</option>
          <option value="onsite">Presencial</option>
          <option value="unknown">Desconhecido</option>
        </select>

        <input
          type="number"
          min={0}
          max={100}
          value={minScore}
          onChange={(e) => setMinScore(e.target.value)}
          placeholder="Score mín."
          className="w-28 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs text-slate-800"
        />

        <label className="flex items-center gap-1.5 text-xs text-slate-700">
          <input
            type="checkbox"
            checked={activeOnly}
            onChange={(e) => setActiveOnly(e.target.checked)}
            className="h-3.5 w-3.5 rounded border-slate-300 text-indigo-600"
          />
          Apenas ativas
        </label>

        <label className="flex items-center gap-1.5 text-xs text-slate-700">
          <input
            type="checkbox"
            checked={staleOnly}
            onChange={(e) => setStaleOnly(e.target.checked)}
            className="h-3.5 w-3.5 rounded border-slate-300 text-indigo-600"
          />
          Avaliação desatualizada
        </label>

        <label className="flex items-center gap-1.5 text-xs text-slate-700">
          <input
            type="checkbox"
            checked={injectionOnly}
            onChange={(e) => setInjectionOnly(e.target.checked)}
            className="h-3.5 w-3.5 rounded border-slate-300 text-rose-600"
          />
          Suspeita de injection
        </label>
      </div>

      {isLoading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Carregando vagas...
        </div>
      ) : isError ? (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-800">
          Erro ao carregar vagas:{" "}
          {error instanceof ApiError
            ? error.detail
            : "verifique se o backend está rodando em 127.0.0.1:8000."}
        </div>
      ) : jobs.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <Briefcase className="mx-auto mb-3 h-10 w-10 text-slate-400" />
          <h2 className="text-base font-semibold text-slate-900">
            Nenhuma vaga encontrada
          </h2>
          <p className="mt-1 text-sm text-slate-600">
            Importe uma vaga por URL ou texto colado, ou configure seu perfil
            estruturado primeiro.
          </p>
          <div className="mt-4 flex flex-wrap justify-center gap-3">
            <button
              type="button"
              onClick={openImportUrl}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
            >
              <Plus className="h-4 w-4" />
              Importar Primeira Vaga
            </button>
            <Link
              href="/profile"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              <UserCircle className="h-4 w-4" />
              Configurar Perfil
            </Link>
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          <p className="text-xs text-slate-500">
            Exibindo {jobs.length} de {data?.total ?? jobs.length} vagas
          </p>

          {jobs.map((job) => (
            <Link
              key={job.id}
              href={`/jobs/${job.id}`}
              className="block rounded-xl border border-slate-200 bg-white p-5 shadow-xs transition hover:border-indigo-300 hover:shadow-md"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-base font-bold text-slate-900">
                      {job.title}
                    </h2>
                    <UserStatusBadge status={job.user_status} />
                    <BriefingStatusBadge status={job.briefing_status} />
                    {job.suspected_injection && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2.5 py-0.5 text-xs font-semibold text-rose-800">
                        <ShieldAlert className="h-3.5 w-3.5" />
                        suspected_injection
                      </span>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-3 text-xs text-slate-600">
                    <span className="inline-flex items-center gap-1 font-medium text-slate-800">
                      <Building2 className="h-3.5 w-3.5 text-slate-400" />
                      {job.company.name}
                      {job.company.canonical_domain && (
                        <span className="text-slate-400">
                          ({job.company.canonical_domain})
                        </span>
                      )}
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

                    {job.canonical_url && (
                      <span className="inline-flex items-center gap-1 text-indigo-600">
                        <ExternalLink className="h-3 w-3" />
                        Fonte
                      </span>
                    )}
                  </div>
                </div>

                <div className="flex flex-col items-end gap-1.5">
                  {job.evaluation ? (
                    <>
                      <FitScoreBadge score={job.evaluation.fit_score} />
                      <span className="text-xs font-medium text-slate-600">
                        {job.evaluation.recommendation}
                      </span>
                      {job.evaluation.is_stale && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-800">
                          <RefreshCw className="h-3 w-3" />
                          Perfil v{job.evaluation.profile_version} desatualizado
                        </span>
                      )}
                    </>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600">
                      <AlertTriangle className="h-3.5 w-3.5 text-slate-400" />
                      Sem avaliação
                    </span>
                  )}
                </div>
              </div>
            </Link>
          ))}
        </div>
      )}

      <ImportJobModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        initialMode={modalMode}
        initialSourceUrl={modalSourceUrl}
        onImported={() => {
          queryClient.invalidateQueries({ queryKey: ["jobs"] });
          queryClient.invalidateQueries({ queryKey: ["tasks"] });
        }}
      />
    </div>
  );
}
