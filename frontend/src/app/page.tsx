"use client";

import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import {
  AlertTriangle,
  Briefcase,
  Building2,
  ExternalLink,
  Filter,
  MapPin,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  UserCircle,
  X,
} from "lucide-react";
import { FailedTasksBanner } from "@/components/jobs/FailedTasksBanner";
import { ImportJobModal } from "@/components/jobs/ImportJobModal";
import {
  BriefingStatusBadge,
  FitScoreBadge,
  JOB_STATUS_LABELS,
  RECOMMENDATION_LABELS,
  REMOTE_TYPE_LABELS,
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

  const [searchQuery, setSearchQuery] = useState("");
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

  function clearFilters() {
    setSearchQuery("");
    setStatusFilter("");
    setRemoteFilter("");
    setMinScore("");
    setStaleOnly(false);
    setInjectionOnly(false);
    setActiveOnly(true);
  }

  const hasActiveFilters =
    Boolean(searchQuery.trim()) ||
    Boolean(statusFilter) ||
    Boolean(remoteFilter) ||
    Boolean(minScore) ||
    staleOnly ||
    injectionOnly ||
    !activeOnly;

  const jobs = data?.items ?? [];
  const visibleJobs = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return jobs;
    return jobs.filter(
      (job) =>
        job.title.toLowerCase().includes(q) ||
        job.company.name.toLowerCase().includes(q),
    );
  }, [jobs, searchQuery]);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-zinc-950">
            Vagas coletadas
          </h1>
          <p className="text-sm text-zinc-600">
            Compare aderência ao seu perfil, alertas de segurança e briefings
            verificados por empresa.
          </p>
        </div>

        <button
          type="button"
          onClick={openImportUrl}
          className="inline-flex min-h-11 items-center gap-2 rounded-md bg-[var(--accent)] px-4 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[var(--accent-hover)]"
        >
          <Plus className="h-4 w-4" />
          Importar vaga
        </button>
      </div>

      <FailedTasksBanner onOpenFallbackText={openFallbackText} />

      <div className="space-y-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-zinc-700">
            <Filter className="h-4 w-4" />
            Filtros
          </div>

          <div className="relative min-w-[200px] flex-1 sm:max-w-xs">
            <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
            <input
              type="search"
              aria-label="Buscar por título ou empresa"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Buscar cargo ou empresa..."
              className="min-h-9 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] py-1.5 pr-3 pl-8 text-xs text-zinc-900"
            />
          </div>

          <select
            aria-label="Filtrar por status no funil"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="min-h-9 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-xs text-zinc-900"
          >
            <option value="">Todos os status</option>
            {USER_STATUSES.map((st) => (
              <option key={st} value={st}>
                {JOB_STATUS_LABELS[st]}
              </option>
            ))}
          </select>

          <select
            aria-label="Filtrar por modalidade de trabalho"
            value={remoteFilter}
            onChange={(e) => setRemoteFilter(e.target.value)}
            className="min-h-9 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-xs text-zinc-900"
          >
            <option value="">Qualquer modalidade</option>
            <option value="remote">Remoto</option>
            <option value="hybrid">Híbrido</option>
            <option value="onsite">Presencial</option>
            <option value="unknown">Não informada</option>
          </select>

          <input
            type="number"
            aria-label="Score mínimo de aderência"
            min={0}
            max={100}
            value={minScore}
            onChange={(e) => setMinScore(e.target.value)}
            placeholder="Fit mín."
            className="min-h-9 w-24 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-xs text-zinc-900"
          />

          {hasActiveFilters && (
            <button
              type="button"
              onClick={clearFilters}
              className="inline-flex min-h-9 items-center gap-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-subtle)] px-2.5 py-1.5 text-xs font-medium text-zinc-800 hover:bg-zinc-200"
            >
              <X className="h-3.5 w-3.5" />
              Limpar filtros
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-[var(--border-subtle)] pt-2.5">
          <label className="inline-flex min-h-8 cursor-pointer items-center gap-1.5 text-xs text-zinc-800">
            <input
              type="checkbox"
              checked={activeOnly}
              onChange={(e) => setActiveOnly(e.target.checked)}
              className="h-4 w-4 rounded border-zinc-400 accent-[var(--accent)]"
            />
            Apenas ativas
          </label>

          <label className="inline-flex min-h-8 cursor-pointer items-center gap-1.5 text-xs text-zinc-800">
            <input
              type="checkbox"
              checked={staleOnly}
              onChange={(e) => setStaleOnly(e.target.checked)}
              className="h-4 w-4 rounded border-zinc-400 accent-[var(--accent)]"
            />
            Avaliação desatualizada
          </label>

          <label className="inline-flex min-h-8 cursor-pointer items-center gap-1.5 text-xs text-zinc-800">
            <input
              type="checkbox"
              checked={injectionOnly}
              onChange={(e) => setInjectionOnly(e.target.checked)}
              className="h-4 w-4 rounded border-zinc-400 accent-rose-700"
            />
            Conteúdo suspeito
          </label>
        </div>
      </div>

      {isLoading ? (
        <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-sm text-zinc-600">
          Carregando vagas...
        </div>
      ) : isError ? (
        <div className="rounded-lg border border-rose-300 bg-rose-50 p-6 text-sm text-rose-900">
          Erro ao carregar vagas:{" "}
          {error instanceof ApiError
            ? error.detail
            : "verifique se o backend local está ativo."}
        </div>
      ) : visibleJobs.length === 0 ? (
        <div className="rounded-lg border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-10 text-center">
          <Briefcase className="mx-auto mb-3 h-9 w-9 text-zinc-500" />
          <h2 className="text-base font-semibold text-zinc-900">
            Nenhuma vaga encontrada
          </h2>
          <p className="mt-1 text-sm text-zinc-600">
            {hasActiveFilters
              ? "Tente ajustar ou limpar os filtros ativos."
              : "Importe uma vaga por URL ou texto colado, ou configure seu perfil primeiro."}
          </p>
          <div className="mt-4 flex flex-wrap justify-center gap-3">
            <button
              type="button"
              onClick={openImportUrl}
              className="inline-flex min-h-10 items-center gap-1.5 rounded-md bg-[var(--accent)] px-4 py-2 text-sm font-semibold text-white hover:bg-[var(--accent-hover)]"
            >
              <Plus className="h-4 w-4" />
              Importar vaga
            </button>
            <Link
              href="/profile"
              className="inline-flex min-h-10 items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-4 py-2 text-sm font-medium text-zinc-800 hover:bg-[var(--bg-subtle)]"
            >
              <UserCircle className="h-4 w-4" />
              Configurar perfil
            </Link>
          </div>
        </div>
      ) : (
        <div className="space-y-2">
          <p className="text-xs text-zinc-600">
            Exibindo {visibleJobs.length} de {data?.total ?? jobs.length} vagas
          </p>

          <div className="divide-y divide-[var(--border-subtle)] overflow-hidden rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
            {visibleJobs.map((job) => {
              const loc =
                job.location_raw ||
                REMOTE_TYPE_LABELS[job.remote_type] ||
                job.remote_type;
              return (
                <Link
                  key={job.id}
                  href={`/jobs/${job.id}`}
                  className="flex flex-col justify-between gap-3 p-4 transition-colors hover:bg-[var(--bg-subtle)]/60 sm:flex-row sm:items-center sm:px-5"
                >
                  <div className="min-w-0 space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-base font-semibold text-zinc-950">
                        {job.title}
                      </h2>
                      <UserStatusBadge status={job.user_status} />
                      <BriefingStatusBadge status={job.briefing_status} />
                      {job.suspected_injection && (
                        <span className="inline-flex items-center gap-1 rounded-md border border-rose-300 bg-rose-50 px-2 py-0.5 text-xs font-semibold text-rose-900">
                          <ShieldAlert className="h-3.5 w-3.5" />
                          Conteúdo suspeito
                        </span>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-zinc-600">
                      <span className="inline-flex items-center gap-1 font-medium text-zinc-900">
                        <Building2 className="h-3.5 w-3.5 text-zinc-500" />
                        {job.company.name}
                        {job.company.canonical_domain && (
                          <span className="text-zinc-600">
                            ({job.company.canonical_domain})
                          </span>
                        )}
                      </span>

                      <span className="inline-flex items-center gap-1">
                        <MapPin className="h-3.5 w-3.5 text-zinc-500" />
                        {loc}
                      </span>

                      {job.salary_raw && (
                        <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2 py-0.5 font-medium text-zinc-800">
                          {job.salary_raw}
                        </span>
                      )}

                      {job.canonical_url && (
                        <span className="inline-flex items-center gap-1 font-medium text-[var(--accent)]">
                          <ExternalLink className="h-3 w-3" />
                          Link original
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Elemento marcante único: coluna fixa de Fit + recomendação */}
                  <div className="flex shrink-0 flex-row items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-2 sm:w-44 sm:flex-col sm:items-end sm:border-t-0 sm:pt-0">
                    {job.evaluation ? (
                      <>
                        <FitScoreBadge score={job.evaluation.fit_score} />
                        <span className="text-xs font-medium text-zinc-700">
                          {RECOMMENDATION_LABELS[
                            job.evaluation.recommendation
                          ] ?? job.evaluation.recommendation}
                        </span>
                        {job.evaluation.is_stale && (
                          <span className="inline-flex items-center gap-1 rounded-md border border-amber-300 bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-950">
                            <RefreshCw className="h-3 w-3" />
                            Perfil v{job.evaluation.profile_version}
                          </span>
                        )}
                      </>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2.5 py-1 text-xs font-medium text-zinc-700">
                        <AlertTriangle className="h-3.5 w-3.5 text-zinc-600" />
                        Sem avaliação
                      </span>
                    )}
                  </div>
                </Link>
              );
            })}
          </div>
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
