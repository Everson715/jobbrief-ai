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

export const RECOMMENDATION_LABELS: Record<string, string> = {
  strong_apply: "Forte aderência",
  apply: "Boa aderência",
  stretch: "Aderência parcial",
  skip: "Fora do perfil",
};

export const REMOTE_TYPE_LABELS: Record<string, string> = {
  remote: "Remoto",
  hybrid: "Híbrido",
  onsite: "Presencial",
  unknown: "Modalidade não informada",
};

export function BriefingStatusBadge({ status }: { status: string | null }) {
  if (!status) {
    return (
      <span className="inline-flex items-center rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2 py-0.5 text-xs font-medium text-zinc-700">
        Sem briefing
      </span>
    );
  }

  const config: Record<string, { label: string; cls: string }> = {
    verified: {
      label: "Briefing verificado",
      cls: "border-emerald-300 bg-emerald-50 text-emerald-900",
    },
    partial_warning: {
      label: "Briefing parcial",
      cls: "border-amber-300 bg-amber-100 text-amber-950",
    },
    insufficient_evidence: {
      label: "Evidência escassa",
      cls: "border-zinc-300 bg-zinc-100 text-zinc-800",
    },
    unreliable_low_evidence: {
      label: "Baixa confiabilidade",
      cls: "border-rose-300 bg-rose-50 text-rose-900",
    },
    failed: {
      label: "Falha no briefing",
      cls: "border-rose-300 bg-rose-50 text-rose-900",
    },
  };

  const entry = config[status] ?? {
    label: status,
    cls: "border-zinc-300 bg-zinc-100 text-zinc-800",
  };

  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-medium ${entry.cls}`}
    >
      {entry.label}
    </span>
  );
}

export function UserStatusBadge({ status }: { status: JobUserStatus }) {
  const clsMap: Record<JobUserStatus, string> = {
    new: "border-sky-300 bg-sky-50 text-sky-900",
    reviewing: "border-cyan-300 bg-cyan-50 text-cyan-950",
    saved: "border-stone-300 bg-stone-100 text-stone-900",
    applied: "border-amber-300 bg-amber-100 text-amber-950",
    interview: "border-emerald-300 bg-emerald-50 text-emerald-900",
    offer: "border-emerald-500 bg-emerald-100 text-emerald-950",
    dismissed: "border-zinc-300 bg-zinc-100 text-zinc-700",
  };

  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-medium ${clsMap[status] ?? "border-zinc-300 bg-zinc-100 text-zinc-800"}`}
    >
      {JOB_STATUS_LABELS[status] ?? status}
    </span>
  );
}

export function FitScoreBadge({ score }: { score: number }) {
  const cls =
    score >= 75
      ? "bg-emerald-800 text-white"
      : score >= 50
        ? "border border-amber-300 bg-amber-200 text-amber-950"
        : "border border-zinc-300 bg-zinc-200 text-zinc-900";

  return (
    <span
      className={`inline-flex items-center rounded-md px-2.5 py-1 font-mono text-xs font-bold tabular-nums ${cls}`}
    >
      Fit {score}
    </span>
  );
}
