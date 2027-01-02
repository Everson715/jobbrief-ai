"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, FileText, Loader2, XCircle } from "lucide-react";
import { cancelTask, listTasks } from "@/lib/api";

interface FailedTasksBannerProps {
  onOpenFallbackText: (sourceUrl: string) => void;
}

const STATUS_LABELS: Record<string, string> = {
  queued: "Na fila",
  running: "Processando",
  failed: "Falhou",
  dead: "Encerrada com erro",
};

const TYPE_LABELS: Record<string, string> = {
  url: "URL",
  text: "Texto",
  re_evaluate: "Reavaliação",
  briefing_refresh: "Briefing",
};

export function FailedTasksBanner({
  onOpenFallbackText,
}: FailedTasksBannerProps) {
  const queryClient = useQueryClient();
  const { data } = useQuery({
    queryKey: ["tasks", "attention"],
    queryFn: () => listTasks(["failed", "dead", "running", "queued"]),
    refetchInterval: 5_000,
  });

  const cancelMutation = useMutation({
    mutationFn: cancelTask,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["tasks"] });
    },
  });

  const tasks = data?.items ?? [];
  if (tasks.length === 0) return null;

  return (
    <div className="space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-zinc-900">
          Fila de tarefas ({tasks.length})
        </h2>
        <span className="text-xs text-zinc-600">Atualização automática</span>
      </div>

      <div className="space-y-2">
        {tasks.slice(0, 6).map((task) => {
          const isActive = task.status === "queued" || task.status === "running";
          const isBlocked = task.error_code === "login_wall_or_blocked";

          return (
            <div
              key={task.id}
              className={`flex flex-wrap items-center justify-between gap-3 rounded-md border px-3 py-2 text-xs ${
                isActive
                  ? "border-[var(--border-subtle)] bg-[var(--accent-soft)] text-zinc-900"
                  : "border-rose-300 bg-rose-50 text-rose-950"
              }`}
            >
              <div className="flex min-w-0 items-center gap-2">
                {isActive ? (
                  <Loader2 className="h-4 w-4 shrink-0 animate-spin text-[var(--accent)]" />
                ) : (
                  <AlertCircle className="h-4 w-4 shrink-0 text-rose-700" />
                )}
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold">
                      {STATUS_LABELS[task.status] ?? task.status}
                    </span>
                    <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-1.5 py-0.5 text-[11px] text-zinc-700">
                      {TYPE_LABELS[task.input_type] ?? task.input_type}
                    </span>
                    {isBlocked && (
                      <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[11px] font-medium text-amber-950">
                        Site bloqueado / login
                      </span>
                    )}
                    <span className="text-zinc-600">
                      tentativa {task.attempts}/{task.max_attempts}
                    </span>
                  </div>
                  {task.input_url && (
                    <p className="truncate text-zinc-700">{task.input_url}</p>
                  )}
                </div>
              </div>

              <div className="flex items-center gap-2">
                {isBlocked && (
                  <button
                    type="button"
                    onClick={() => onOpenFallbackText(task.input_url ?? "")}
                    className="inline-flex min-h-8 items-center gap-1 rounded-md bg-amber-800 px-2.5 py-1 font-semibold text-white hover:bg-amber-900"
                  >
                    <FileText className="h-3.5 w-3.5" />
                    Colar texto
                  </button>
                )}
                {isActive && (
                  <button
                    type="button"
                    onClick={() => cancelMutation.mutate(task.id)}
                    disabled={cancelMutation.isPending}
                    className="inline-flex min-h-8 items-center gap-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 font-medium text-zinc-800 hover:bg-[var(--bg-subtle)]"
                  >
                    <XCircle className="h-3.5 w-3.5" />
                    Cancelar
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
