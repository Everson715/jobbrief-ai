"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import {
  Calculator,
  CalendarClock,
  CheckCircle2,
  Play,
  Save,
  XCircle,
} from "lucide-react";
import {
  ApiError,
  cancelRun,
  createRun,
  estimateRunCost,
  getSchedule,
  listRuns,
  updateSchedule,
} from "@/lib/api";
import type { RunCostEstimateResponse } from "@/lib/types";

const RUN_STATUS_LABELS: Record<string, string> = {
  queued: "Na fila",
  running: "Em execução",
  cancelling: "Cancelando",
  cancelled: "Cancelada",
  completed: "Concluída",
  failed: "Falhou",
  dead: "Encerrada com erro",
};

export default function RunsPage() {
  const queryClient = useQueryClient();

  const { data: runsData, isLoading, isError, error } = useQuery({
    queryKey: ["runs"],
    queryFn: listRuns,
    refetchInterval: 5_000,
  });

  const { data: scheduleData } = useQuery({
    queryKey: ["runs-schedule"],
    queryFn: getSchedule,
  });

  const [schedEnabled, setSchedEnabled] = useState(false);
  const [intervalHours, setIntervalHours] = useState(12);
  const [schedNotice, setSchedNotice] = useState<string | null>(null);
  const [estimate, setEstimate] = useState<RunCostEstimateResponse | null>(null);
  const [runNotice, setRunNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!scheduleData) return;
    setSchedEnabled(scheduleData.enabled);
    setIntervalHours(scheduleData.interval_hours);
  }, [scheduleData]);

  const estimateMutation = useMutation({
    mutationFn: () => estimateRunCost({ include_catalog_boards: true }),
    onSuccess: (res) => setEstimate(res),
  });

  const startRunMutation = useMutation({
    mutationFn: () => createRun(),
    onSuccess: (run) => {
      setRunNotice(`Execução ${run.id.slice(0, 8)} enfileirada.`);
      queryClient.invalidateQueries({ queryKey: ["runs"] });
    },
  });

  const cancelMutation = useMutation({
    mutationFn: cancelRun,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["runs"] });
    },
  });

  const scheduleMutation = useMutation({
    mutationFn: () =>
      updateSchedule({
        enabled: schedEnabled,
        interval_hours: Math.max(1, Math.min(168, intervalHours || 12)),
        max_jobs_to_evaluate: scheduleData?.max_jobs_to_evaluate ?? null,
        max_briefings: scheduleData?.max_briefings ?? null,
        last_enqueued_at: scheduleData?.last_enqueued_at ?? null,
        next_run_at: scheduleData?.next_run_at ?? null,
      }),
    onSuccess: (updated) => {
      queryClient.setQueryData(["runs-schedule"], updated);
      setSchedNotice(
        updated.enabled
          ? `Agendamento ativo a cada ${updated.interval_hours}h.`
          : "Agendamento recorrente desativado.",
      );
    },
  });

  function handleScheduleSubmit(e: FormEvent) {
    e.preventDefault();
    setSchedNotice(null);
    scheduleMutation.mutate();
  }

  const runs = runsData?.items ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-zinc-950">
            Execuções e custos
          </h1>
          <p className="text-sm text-zinc-600">
            Estime tokens antes de coletar, dispare buscas manuais, configure o
            agendamento e acompanhe custos por conector.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => estimateMutation.mutate()}
            disabled={estimateMutation.isPending}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3.5 py-2 text-sm font-semibold text-zinc-900 hover:bg-[var(--bg-subtle)] disabled:opacity-50"
          >
            <Calculator className="h-4 w-4 text-[var(--accent)]" />
            {estimateMutation.isPending ? "Estimando..." : "Estimar custo"}
          </button>

          <button
            type="button"
            onClick={() => {
              setRunNotice(null);
              startRunMutation.mutate();
            }}
            disabled={startRunMutation.isPending}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-md bg-[var(--accent)] px-4 py-2 text-sm font-semibold text-white hover:bg-[var(--accent-hover)] disabled:opacity-50"
          >
            <Play className="h-4 w-4" />
            {startRunMutation.isPending ? "Enfileirando..." : "Iniciar busca"}
          </button>
        </div>
      </div>

      {runNotice && (
        <div className="flex items-center gap-2 rounded-md border border-emerald-300 bg-emerald-50 px-3 py-2 text-sm text-emerald-900">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-700" />
          {runNotice}
        </div>
      )}

      {startRunMutation.isError && (
        <div className="rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-sm text-rose-900">
          {startRunMutation.error instanceof ApiError
            ? startRunMutation.error.detail
            : "Erro ao iniciar busca."}
        </div>
      )}

      {estimate && (
        <section className="rounded-lg border border-[var(--border-subtle)] bg-[var(--accent-soft)] p-4 text-xs text-zinc-900">
          <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
            <span>
              Prévia de custo ({estimate.llm_provider} — {estimate.fast_model})
            </span>
            <span className="font-mono text-sm">
              Est. ${estimate.estimated_cost_usd.toFixed(4)} USD
            </span>
          </div>
          <p className="mt-1 text-zinc-700">
            Fontes ativas: {estimate.active_boards_count} · Vagas a avaliar (teto):{" "}
            {estimate.estimated_jobs_to_evaluate} · Briefings estimados:{" "}
            {estimate.estimated_briefings} · Câmbio atualizado em{" "}
            {estimate.fx_rates_updated_at}
          </p>
        </section>
      )}

      <form
        onSubmit={handleScheduleSubmit}
        className="space-y-4 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6"
      >
        <div className="flex items-center gap-2">
          <CalendarClock className="h-5 w-5 text-[var(--accent)]" />
          <h2 className="text-base font-bold text-zinc-950">
            Agendamento recorrente
          </h2>
        </div>

        <div className="flex flex-wrap items-end gap-4">
          <label className="inline-flex min-h-10 cursor-pointer items-center gap-2 text-sm text-zinc-800">
            <input
              type="checkbox"
              checked={schedEnabled}
              onChange={(e) => setSchedEnabled(e.target.checked)}
              className="h-4 w-4 rounded border-zinc-400 accent-[var(--accent)]"
            />
            Ativar coleta automática
          </label>

          <div>
            <label
              htmlFor="schedule-interval"
              className="mb-1 block text-xs font-medium text-zinc-700"
            >
              Intervalo (horas)
            </label>
            <input
              id="schedule-interval"
              type="number"
              min={1}
              max={168}
              value={intervalHours}
              onChange={(e) => setIntervalHours(Number(e.target.value))}
              className="min-h-10 w-28 rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
            />
          </div>

          <button
            type="submit"
            disabled={scheduleMutation.isPending}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-4 py-2 text-sm font-semibold text-zinc-900 hover:bg-[var(--bg-subtle)] disabled:opacity-50"
          >
            <Save className="h-4 w-4" />
            {scheduleMutation.isPending ? "Salvando..." : "Salvar agendamento"}
          </button>

          {scheduleData?.next_run_at && (
            <span className="text-xs text-zinc-600">
              Próxima execução:{" "}
              {new Date(scheduleData.next_run_at).toLocaleString("pt-BR")}
            </span>
          )}
        </div>

        {schedNotice && (
          <p className="text-xs font-medium text-emerald-800">{schedNotice}</p>
        )}
      </form>

      {isLoading ? (
        <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-sm text-zinc-600">
          Carregando execuções...
        </div>
      ) : isError ? (
        <div className="rounded-lg border border-rose-300 bg-rose-50 p-6 text-sm text-rose-900">
          Erro ao carregar execuções:{" "}
          {error instanceof ApiError ? error.detail : "verifique o backend."}
        </div>
      ) : runs.length === 0 ? (
        <div className="rounded-lg border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-10 text-center text-sm text-zinc-700">
          Nenhuma busca executada ainda. Clique em <strong>Iniciar busca</strong>{" "}
          para começar.
        </div>
      ) : (
        <div className="divide-y divide-[var(--border-subtle)] overflow-hidden rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
          {runs.map((run) => {
            const isActive =
              run.status === "queued" ||
              run.status === "running" ||
              run.status === "cancelling";
            return (
              <div key={run.id} className="space-y-3 p-4 sm:p-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2 py-0.5 text-xs font-semibold text-zinc-900">
                        {RUN_STATUS_LABELS[run.status] ?? run.status}
                      </span>
                      <span className="text-xs font-medium text-zinc-700">
                        {run.trigger_type === "scheduled" ? "Agendada" : "Manual"} ·
                        Etapa: {run.current_stage}
                      </span>
                    </div>
                    <div className="text-xs text-zinc-600">
                      Início:{" "}
                      {new Date(run.started_at).toLocaleString("pt-BR")} · Perfil v
                      {run.profile_version} · Tentativas: {run.attempts}/
                      {run.max_attempts}
                    </div>
                  </div>

                  <div className="flex items-center gap-3">
                    <div className="text-right font-mono text-xs text-zinc-800">
                      <div className="font-bold">
                        ${run.estimated_cost_usd.toFixed(4)} USD
                      </div>
                      <div className="text-[11px] text-zinc-600">
                        {run.total_tokens_in} in / {run.total_tokens_out} out
                      </div>
                    </div>

                    {isActive && (
                      <button
                        type="button"
                        onClick={() => cancelMutation.mutate(run.id)}
                        disabled={cancelMutation.isPending}
                        className="inline-flex min-h-9 items-center gap-1 rounded-md border border-rose-300 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-900 hover:bg-rose-100 disabled:opacity-50"
                      >
                        <XCircle className="h-3.5 w-3.5" />
                        Cancelar
                      </button>
                    )}
                  </div>
                </div>

                {run.source_logs.length > 0 && (
                  <div className="overflow-x-auto rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)]">
                    <table className="w-full text-left text-[11px]">
                      <thead className="border-b border-[var(--border-subtle)] text-zinc-700 uppercase">
                        <tr>
                          <th className="px-3 py-2 font-semibold">Conector</th>
                          <th className="px-3 py-2 font-semibold">Status</th>
                          <th className="px-3 py-2 font-semibold">Coletadas</th>
                          <th className="px-3 py-2 font-semibold">Novas</th>
                          <th className="px-3 py-2 font-semibold">Duplicadas</th>
                          <th className="px-3 py-2 font-semibold">Tempo</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--border-subtle)]">
                        {run.source_logs.map((log) => (
                          <tr key={log.id}>
                            <td className="px-3 py-1.5 font-mono font-semibold text-zinc-900">
                              {log.source_id}
                            </td>
                            <td className="px-3 py-1.5 text-zinc-800">
                              {log.status}
                              {log.error_message && ` (${log.error_message})`}
                            </td>
                            <td className="px-3 py-1.5 font-mono">{log.raw_count}</td>
                            <td className="px-3 py-1.5 font-mono">{log.new_count}</td>
                            <td className="px-3 py-1.5 font-mono">
                              {log.duplicate_count}
                            </td>
                            <td className="px-3 py-1.5 font-mono">
                              {log.duration_ms} ms
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
