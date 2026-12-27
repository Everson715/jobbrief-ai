"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, FileText, Loader2, XCircle } from "lucide-react";
import { cancelTask, listTasks } from "@/lib/api";

interface FailedTasksBannerProps {
  onOpenFallbackText: (sourceUrl: string) => void;
}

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
    <div className="space-y-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold text-slate-800">
          Fila de Importações ({tasks.length})
        </h2>
        <span className="text-xs text-slate-500">
          GET /tasks?status=failed,dead,running,queued
        </span>
      </div>

      <div className="space-y-2">
        {tasks.slice(0, 6).map((task) => {
          const isActive = task.status === "queued" || task.status === "running";
          const isBlocked = task.error_code === "login_wall_or_blocked";

          return (
            <div
              key={task.id}
              className={`flex flex-wrap items-center justify-between gap-3 rounded-lg border px-3 py-2 text-xs ${
                isActive
                  ? "border-indigo-200 bg-indigo-50/60 text-indigo-950"
                  : "border-rose-200 bg-rose-50/60 text-rose-950"
              }`}
            >
              <div className="flex min-w-0 items-center gap-2">
                {isActive ? (
                  <Loader2 className="h-4 w-4 shrink-0 animate-spin text-indigo-600" />
                ) : (
                  <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
                )}
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold uppercase">{task.status}</span>
                    <span className="rounded bg-white/80 px-1.5 py-0.5 font-mono text-[11px]">
                      {task.input_type}
                    </span>
                    {task.error_code && (
                      <span className="rounded bg-rose-100 px-1.5 py-0.5 font-mono text-[11px] text-rose-800">
                        {task.error_code}
                      </span>
                    )}
                    <span className="text-slate-500">
                      tentativas: {task.attempts}/{task.max_attempts}
                    </span>
                  </div>
                  {task.input_url && (
                    <p className="truncate text-slate-600">{task.input_url}</p>
                  )}
                </div>
              </div>

              <div className="flex items-center gap-2">
                {isBlocked && (
                  <button
                    type="button"
                    onClick={() => onOpenFallbackText(task.input_url ?? "")}
                    className="inline-flex items-center gap-1 rounded-md bg-amber-600 px-2.5 py-1 font-semibold text-white hover:bg-amber-700"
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
                    className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100"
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
