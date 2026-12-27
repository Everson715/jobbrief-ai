import type { JobUserStatus } from "@/lib/types";

export const JOB_STATUS_LABELS: Record<JobUserStatus, string> = {
  new: "Nova",
  reviewing: "Em análise",
  saved: "Salva",
  applied: "Candidatada",
  interview: "Entrevista",
  offer: "Proposta",
  dismissed: "Descartada",
};

export function BriefingStatusBadge({ status }: { status: string | null }) {
  if (!status) {
    return (
      <span className="inline-flex items-center rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-600">
        Sem briefing
      </span>
    );
  }

  const config: Record<string, { label: string; cls: string }> = {
    verified: {
      label: "Briefing Verificado",
      cls: "bg-emerald-100 text-emerald-800",
    },
    partial_warning: {
      label: "Briefing Parcial",
      cls: "bg-amber-100 text-amber-800",
    },
    insufficient_evidence: {
      label: "Evidência Escassa",
      cls: "bg-slate-200 text-slate-700",
    },
    unreliable_low_evidence: {
      label: "Baixa Confiabilidade",
      cls: "bg-rose-100 text-rose-800",
    },
    failed: {
      label: "Falha no Briefing",
      cls: "bg-rose-100 text-rose-800",
    },
  };

  const entry = config[status] ?? {
    label: status,
    cls: "bg-slate-100 text-slate-700",
  };

  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${entry.cls}`}
    >
      {entry.label}
    </span>
  );
}

export function UserStatusBadge({ status }: { status: JobUserStatus }) {
  const clsMap: Record<JobUserStatus, string> = {
    new: "bg-indigo-100 text-indigo-800",
    reviewing: "bg-sky-100 text-sky-800",
    saved: "bg-violet-100 text-violet-800",
    applied: "bg-amber-100 text-amber-800",
    interview: "bg-emerald-100 text-emerald-800",
    offer: "bg-green-200 text-green-900",
    dismissed: "bg-slate-200 text-slate-600",
  };

  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${clsMap[status] ?? "bg-slate-100 text-slate-700"}`}
    >
      {JOB_STATUS_LABELS[status] ?? status}
    </span>
  );
}

export function FitScoreBadge({ score }: { score: number }) {
  const cls =
    score >= 75
      ? "bg-emerald-600 text-white"
      : score >= 50
        ? "bg-amber-500 text-white"
        : "bg-slate-500 text-white";

  return (
    <span
      className={`inline-flex items-center rounded-lg px-2.5 py-1 text-xs font-bold ${cls}`}
    >
      Fit {score}
    </span>
  );
}
