"use client";

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Eye, FileText, ShieldAlert } from "lucide-react";
import { ApiError, importResume } from "@/lib/api";
import type { ImportResumeResponse } from "@/lib/types";

interface ResumeImportSectionProps {
  onResumeSaved?: () => void;
}

export function ResumeImportSection({ onResumeSaved }: ResumeImportSectionProps) {
  const [rawResumeText, setRawResumeText] = useState("");
  const [saveRawResume, setSaveRawResume] = useState(true);
  const [previewText, setPreviewText] = useState("");
  const [result, setResult] = useState<ImportResumeResponse | null>(null);

  const mutation = useMutation({
    mutationFn: importResume,
    onSuccess: (data) => {
      setResult(data);
      setPreviewText(data.redacted_text);
      if (saveRawResume && onResumeSaved) {
        onResumeSaved();
      }
    },
  });

  function handleGeneratePreview() {
    if (!rawResumeText.trim()) return;
    mutation.mutate({
      raw_resume_text: rawResumeText,
      save_raw_resume: saveRawResume,
    });
  }

  const redactionEntries = result ? Object.entries(result.redactions) : [];

  return (
    <section className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
      <div className="mb-2 flex items-center gap-2">
        <FileText className="h-5 w-5 text-[var(--accent)]" />
        <h2 className="text-lg font-semibold text-zinc-950">
          Importar currículo com ocultação de dados pessoais
        </h2>
      </div>
      <p className="mb-4 text-sm text-zinc-600">
        Cole seu currículo para gerar uma prévia sem e-mail, telefone,
        documentos, endereço e links pessoais antes de qualquer uso em nuvem.
      </p>

      <div className="space-y-4">
        <div>
          <label
            htmlFor="raw-resume-input"
            className="mb-1.5 block text-sm font-medium text-zinc-800"
          >
            Texto original do currículo
          </label>
          <textarea
            id="raw-resume-input"
            rows={6}
            value={rawResumeText}
            onChange={(e) => setRawResumeText(e.target.value)}
            placeholder="Cole aqui o texto do seu currículo..."
            className="w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
          />
        </div>

        <label className="inline-flex min-h-9 cursor-pointer items-center gap-2 text-sm text-zinc-800">
          <input
            type="checkbox"
            checked={saveRawResume}
            onChange={(e) => setSaveRawResume(e.target.checked)}
            className="h-4 w-4 rounded border-zinc-400 accent-[var(--accent)]"
          />
          Salvar currículo original localmente (nunca enviado para a nuvem)
        </label>

        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={handleGeneratePreview}
            disabled={mutation.isPending || !rawResumeText.trim()}
            className="inline-flex min-h-10 items-center gap-2 rounded-md bg-zinc-900 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-zinc-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Eye className="h-4 w-4" />
            {mutation.isPending
              ? "Processando prévia..."
              : "Gerar prévia sem dados pessoais"}
          </button>
        </div>

        {mutation.isError && (
          <div className="rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-sm text-rose-900">
            {mutation.error instanceof ApiError
              ? mutation.error.detail
              : "Erro ao gerar prévia do currículo."}
          </div>
        )}

        {result && (
          <div className="space-y-3 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-4">
            <div className="flex items-start gap-2.5 rounded-md border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
              <span>{result.disclaimer}</span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-medium text-zinc-700">
                Itens ocultados:
              </span>
              {redactionEntries.length === 0 ? (
                <span className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-0.5 text-xs text-zinc-700">
                  nenhum padrão detectado
                </span>
              ) : (
                redactionEntries.map(([key, count]) => (
                  <span
                    key={key}
                    className="rounded-md border border-[var(--border-subtle)] bg-[var(--accent-soft)] px-2 py-0.5 text-xs font-medium text-[var(--accent)]"
                  >
                    {key}: {count}
                  </span>
                ))
              )}
            </div>

            <div>
              <label
                htmlFor="redacted-preview-input"
                className="mb-1.5 block text-xs font-bold tracking-wide text-zinc-700 uppercase"
              >
                Prévia revisável antes do envio
              </label>
              <textarea
                id="redacted-preview-input"
                rows={7}
                value={previewText}
                onChange={(e) => setPreviewText(e.target.value)}
                className="w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 font-mono text-xs text-zinc-900"
              />
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
