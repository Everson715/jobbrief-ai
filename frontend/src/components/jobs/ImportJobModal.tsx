"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FileText,
  Link2,
  Loader2,
  X,
  XCircle,
} from "lucide-react";
import {
  ApiError,
  cancelTask,
  importJobByText,
  importJobByUrl,
} from "@/lib/api";
import { subscribeTaskEvents, type SSEEventMessage } from "@/lib/sse";
import type { TaskResponse } from "@/lib/types";

interface ImportJobModalProps {
  open: boolean;
  onClose: () => void;
  initialMode?: "url" | "text";
  initialSourceUrl?: string;
  onImported?: (jobId: string | null) => void;
}

function formatImportEvent(ev: SSEEventMessage): string {
  if (ev.event === "stage_changed") {
    const stage = typeof ev.data.stage === "string" ? ev.data.stage : "processando";
    return `Etapa: ${stage}`;
  }
  if (ev.event === "job_imported") {
    return "Vaga salva e estruturada.";
  }
  if (ev.event === "stream_closed") {
    const status = typeof ev.data.status === "string" ? ev.data.status : "concluído";
    return `Encerrado (${status})`;
  }
  return ev.event;
}

export function ImportJobModal({
  open,
  onClose,
  initialMode = "url",
  initialSourceUrl = "",
  onImported,
}: ImportJobModalProps) {
  const [mode, setMode] = useState<"url" | "text">(initialMode);
  const [url, setUrl] = useState(initialSourceUrl);
  const [companyName, setCompanyName] = useState("");
  const [companyDomain, setCompanyDomain] = useState("");

  const [text, setText] = useState("");
  const [title, setTitle] = useState("");
  const [sourceUrl, setSourceUrl] = useState(initialSourceUrl);

  const [submitting, setSubmitting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [activeTask, setActiveTask] = useState<TaskResponse | null>(null);
  const [events, setEvents] = useState<SSEEventMessage[]>([]);
  const [streamResult, setStreamResult] = useState<{
    status: string;
    errorCode?: string;
    jobId?: string | null;
  } | null>(null);

  useEffect(() => {
    if (!open) return;
    setMode(initialMode);
    if (initialSourceUrl) {
      setUrl(initialSourceUrl);
      setSourceUrl(initialSourceUrl);
    }
  }, [open, initialMode, initialSourceUrl]);

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        onClose();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

  useEffect(() => {
    if (!activeTask) return;
    let importedJobId: string | null = activeTask.job_id ?? null;

    const unsubscribe = subscribeTaskEvents(activeTask.id, {
      onEvent: (msg) => {
        setEvents((prev) => [...prev, msg]);
        if (msg.event === "job_imported" && typeof msg.data.job_id === "string") {
          importedJobId = msg.data.job_id;
        }
      },
      onStreamClosed: (msg) => {
        const finalStatus =
          typeof msg.data.status === "string" ? msg.data.status : "completed";
        const errCode =
          typeof msg.data.error_code === "string" ? msg.data.error_code : undefined;
        setStreamResult({
          status: finalStatus,
          errorCode: errCode,
          jobId: importedJobId,
        });
        if (finalStatus === "completed") {
          onImported?.(importedJobId);
        } else {
          onImported?.(null);
        }
      },
      onError: () => {
        setStreamResult((prev) =>
          prev ?? { status: "disconnected", errorCode: "sse_connection_error" },
        );
      },
    });

    return () => {
      unsubscribe();
    };
  }, [activeTask, onImported]);

  if (!open) return null;

  function resetTaskState() {
    setActiveTask(null);
    setEvents([]);
    setStreamResult(null);
    setSubmitError(null);
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    resetTaskState();
    setSubmitting(true);
    try {
      const task =
        mode === "url"
          ? await importJobByUrl({
              url: url.trim(),
              company_name: companyName.trim() || null,
              company_domain: companyDomain.trim() || null,
            })
          : await importJobByText({
              text: text.trim(),
              title: title.trim() || null,
              company_name: companyName.trim() || null,
              company_domain: companyDomain.trim() || null,
              source_url: sourceUrl.trim() || null,
            });
      setActiveTask(task);
    } catch (err) {
      setSubmitError(
        err instanceof ApiError ? err.detail : "Falha ao enviar a importação.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function handleCancel() {
    if (!activeTask) return;
    setCancelling(true);
    try {
      await cancelTask(activeTask.id);
    } catch (err) {
      setSubmitError(
        err instanceof ApiError ? err.detail : "Não foi possível cancelar.",
      );
    } finally {
      setCancelling(false);
    }
  }

  function switchToFallbackText() {
    const blockedUrl = url.trim() || sourceUrl.trim();
    resetTaskState();
    setSourceUrl(blockedUrl);
    setMode("text");
  }

  const isRunning = activeTask !== null && streamResult === null;
  const isBlocked = streamResult?.errorCode === "login_wall_or_blocked";
  const hasGenericStreamError =
    streamResult !== null &&
    streamResult.status !== "completed" &&
    !isBlocked;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/60 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="import-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget && !submitting) {
          onClose();
        }
      }}
    >
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-lg sm:p-6">
        <div className="mb-4 flex items-center justify-between gap-3">
          <h2 id="import-modal-title" className="text-lg font-bold text-zinc-950">
            Importar vaga
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex min-h-9 min-w-9 items-center justify-center rounded-md text-zinc-600 hover:bg-[var(--bg-subtle)] hover:text-zinc-950"
            aria-label="Fechar modal"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="mb-4 flex flex-wrap gap-2 border-b border-[var(--border-subtle)] pb-3">
          <button
            type="button"
            onClick={() => {
              resetTaskState();
              setMode("url");
            }}
            className={`inline-flex min-h-10 items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium ${
              mode === "url"
                ? "bg-[var(--accent)] text-white"
                : "border border-[var(--border-subtle)] bg-[var(--bg-subtle)] text-zinc-800 hover:bg-zinc-200"
            }`}
          >
            <Link2 className="h-4 w-4" />
            Importar por URL
          </button>
          <button
            type="button"
            onClick={() => {
              resetTaskState();
              setMode("text");
            }}
            className={`inline-flex min-h-10 items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium ${
              mode === "text"
                ? "bg-[var(--accent)] text-white"
                : "border border-[var(--border-subtle)] bg-[var(--bg-subtle)] text-zinc-800 hover:bg-zinc-200"
            }`}
          >
            <FileText className="h-4 w-4" />
            Colar texto
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === "url" ? (
            <div>
              <label
                htmlFor="import-job-url"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                URL da vaga
              </label>
              <input
                id="import-job-url"
                type="url"
                required
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://boards.greenhouse.io/empresa/jobs/123"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>
          ) : (
            <>
              <div>
                <label
                  htmlFor="import-job-text"
                  className="mb-1 block text-sm font-medium text-zinc-800"
                >
                  Descrição da vaga (mín. 10 caracteres)
                </label>
                <textarea
                  id="import-job-text"
                  required
                  minLength={10}
                  rows={6}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder="Cole aqui o título, requisitos e descrição da vaga..."
                  className="w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
                />
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="import-job-title"
                    className="mb-1 block text-xs font-medium text-zinc-700"
                  >
                    Título (opcional)
                  </label>
                  <input
                    id="import-job-title"
                    type="text"
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="Ex: Senior Backend Engineer"
                    className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
                  />
                </div>
                <div>
                  <label
                    htmlFor="import-job-source-url"
                    className="mb-1 block text-xs font-medium text-zinc-700"
                  >
                    URL de origem (opcional)
                  </label>
                  <input
                    id="import-job-source-url"
                    type="url"
                    value={sourceUrl}
                    onChange={(e) => setSourceUrl(e.target.value)}
                    placeholder="https://www.linkedin.com/jobs/view/..."
                    className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
                  />
                </div>
              </div>
            </>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="import-company-name"
                className="mb-1 block text-xs font-medium text-zinc-700"
              >
                Nome da empresa (opcional)
              </label>
              <input
                id="import-company-name"
                type="text"
                value={companyName}
                onChange={(e) => setCompanyName(e.target.value)}
                placeholder="Ex: Acme Corp"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>
            <div>
              <label
                htmlFor="import-company-domain"
                className="mb-1 block text-xs font-medium text-zinc-700"
              >
                Domínio oficial (opcional)
              </label>
              <input
                id="import-company-domain"
                type="text"
                value={companyDomain}
                onChange={(e) => setCompanyDomain(e.target.value)}
                placeholder="Ex: acme.io"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>
          </div>

          {submitError && (
            <div className="rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-sm text-rose-900">
              {submitError}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-end gap-2">
            {isRunning && (
              <button
                type="button"
                onClick={handleCancel}
                disabled={cancelling}
                className="inline-flex min-h-10 items-center gap-1.5 rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-sm font-medium text-rose-900 hover:bg-rose-100 disabled:opacity-50"
              >
                <XCircle className="h-4 w-4" />
                {cancelling ? "Cancelando..." : "Cancelar"}
              </button>
            )}
            <button
              type="submit"
              disabled={submitting || isRunning}
              className="inline-flex min-h-10 items-center gap-2 rounded-md bg-[var(--accent)] px-4 py-2 text-sm font-semibold text-white hover:bg-[var(--accent-hover)] disabled:opacity-50"
            >
              {submitting || isRunning ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Processando...
                </>
              ) : (
                "Importar vaga"
              )}
            </button>
          </div>
        </form>

        {activeTask && (
          <div className="mt-5 space-y-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-4">
            <div className="flex items-center justify-between text-xs text-zinc-700">
              <span>Progresso da importação</span>
              <span className="font-semibold">
                {streamResult ? streamResult.status : "em andamento"}
              </span>
            </div>

            {events.length > 0 && (
              <ul className="space-y-1.5 text-xs">
                {events.map((ev, idx) => (
                  <li
                    key={`${ev.id ?? idx}-${ev.event}`}
                    className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-zinc-800"
                  >
                    {formatImportEvent(ev)}
                  </li>
                ))}
              </ul>
            )}

            {isBlocked && (
              <div className="space-y-2 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
                <div className="flex items-center gap-2 font-semibold">
                  <AlertTriangle className="h-4 w-4 text-amber-700" />
                  Site bloqueado ou exigindo login
                </div>
                <p className="text-xs">
                  Copie a descrição da vaga no navegador e cole manualmente na aba{" "}
                  <strong>Colar texto</strong>.
                </p>
                <button
                  type="button"
                  onClick={switchToFallbackText}
                  className="inline-flex min-h-9 items-center gap-1.5 rounded-md bg-amber-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-900"
                >
                  Colar texto agora
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            )}

            {hasGenericStreamError && (
              <div className="rounded-md border border-rose-300 bg-rose-50 p-3 text-xs text-rose-900">
                A importação foi encerrada ({streamResult.status}
                {streamResult.errorCode ? ` — ${streamResult.errorCode}` : ""}).
                Você pode tentar novamente ou usar a aba <strong>Colar texto</strong>.
              </div>
            )}

            {streamResult?.status === "completed" && streamResult.jobId && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-emerald-300 bg-emerald-50 p-3 text-sm text-emerald-950">
                <span className="inline-flex items-center gap-1.5 font-medium">
                  <CheckCircle2 className="h-4 w-4 text-emerald-700" />
                  Vaga importada com sucesso.
                </span>
                <Link
                  href={`/jobs/${streamResult.jobId}`}
                  onClick={onClose}
                  className="inline-flex min-h-9 items-center gap-1 rounded-md bg-emerald-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-900"
                >
                  Abrir vaga
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
