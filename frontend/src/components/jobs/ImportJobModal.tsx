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
        err instanceof ApiError ? err.detail : "Falha ao enfileirar importação.",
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

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-xs">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-slate-200 bg-white p-6 shadow-xl">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-bold text-slate-900">
            Importar Vaga (P0 Assíncrono)
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
            aria-label="Fechar modal"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="mb-4 flex gap-2 border-b border-slate-200 pb-3">
          <button
            type="button"
            onClick={() => {
              resetTaskState();
              setMode("url");
            }}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium ${
              mode === "url"
                ? "bg-indigo-600 text-white"
                : "bg-slate-100 text-slate-700 hover:bg-slate-200"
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
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium ${
              mode === "text"
                ? "bg-indigo-600 text-white"
                : "bg-slate-100 text-slate-700 hover:bg-slate-200"
            }`}
          >
            <FileText className="h-4 w-4" />
            Colar Texto (Fallback)
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === "url" ? (
            <div>
              <label className="mb-1 block text-sm font-medium text-slate-700">
                URL da vaga (ATS, página da empresa ou anúncio)
              </label>
              <input
                type="url"
                required
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://boards.greenhouse.io/empresa/jobs/123"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>
          ) : (
            <>
              <div>
                <label className="mb-1 block text-sm font-medium text-slate-700">
                  Descrição completa da vaga (mín. 10 caracteres)
                </label>
                <textarea
                  required
                  minLength={10}
                  rows={6}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder="Cole aqui o título, requisitos e descrição da vaga..."
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
                />
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    Título (opcional)
                  </label>
                  <input
                    type="text"
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="Ex: Senior Backend Engineer"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    URL de origem (opcional)
                  </label>
                  <input
                    type="url"
                    value={sourceUrl}
                    onChange={(e) => setSourceUrl(e.target.value)}
                    placeholder="https://www.linkedin.com/jobs/view/..."
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
                  />
                </div>
              </div>
            </>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Nome da empresa (opcional)
              </label>
              <input
                type="text"
                value={companyName}
                onChange={(e) => setCompanyName(e.target.value)}
                placeholder="Ex: Acme Corp"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Domínio oficial (opcional)
              </label>
              <input
                type="text"
                value={companyDomain}
                onChange={(e) => setCompanyDomain(e.target.value)}
                placeholder="Ex: acme.io"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          {submitError && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
              {submitError}
            </div>
          )}

          <div className="flex items-center justify-end gap-2">
            {isRunning && (
              <button
                type="button"
                onClick={handleCancel}
                disabled={cancelling}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3 py-2 text-sm font-medium text-rose-700 hover:bg-rose-100 disabled:opacity-50"
              >
                <XCircle className="h-4 w-4" />
                {cancelling ? "Cancelando..." : "Cancelar Task"}
              </button>
            )}
            <button
              type="submit"
              disabled={submitting || isRunning}
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {submitting || isRunning ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Processando...
                </>
              ) : (
                "Enfileirar Importação"
              )}
            </button>
          </div>
        </form>

        {activeTask && (
          <div className="mt-5 space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div className="flex items-center justify-between text-xs text-slate-600">
              <span>
                Task: <code className="font-mono">{activeTask.id}</code>
              </span>
              <span className="font-semibold">
                {streamResult ? streamResult.status : "streaming SSE..."}
              </span>
            </div>

            <ul className="space-y-1.5 text-xs">
              {events.map((ev, idx) => (
                <li
                  key={`${ev.id ?? idx}-${ev.event}`}
                  className="flex items-center justify-between rounded bg-white px-2.5 py-1.5 text-slate-700 shadow-2xs"
                >
                  <span className="font-mono font-semibold text-indigo-700">
                    {ev.event}
                  </span>
                  <span className="max-w-sm truncate font-mono text-slate-500">
                    {JSON.stringify(ev.data)}
                  </span>
                </li>
              ))}
            </ul>

            {isBlocked && (
              <div className="space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                <div className="flex items-center gap-2 font-semibold">
                  <AlertTriangle className="h-4 w-4 text-amber-600" />
                  Site bloqueado ou atrás de login (login_wall_or_blocked)
                </div>
                <p className="text-xs">
                  Copie a descrição da vaga no navegador e cole manualmente usando o
                  fallback de texto.
                </p>
                <button
                  type="button"
                  onClick={switchToFallbackText}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700"
                >
                  Usar fallback de Texto pré-preenchido
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            )}

            {streamResult?.status === "completed" && streamResult.jobId && (
              <div className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900">
                <span className="inline-flex items-center gap-1.5 font-medium">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  Vaga importada com sucesso!
                </span>
                <Link
                  href={`/jobs/${streamResult.jobId}`}
                  onClick={onClose}
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                >
                  Abrir Workspace da Vaga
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
