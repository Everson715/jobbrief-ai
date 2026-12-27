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
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="mb-2 flex items-center gap-2">
        <FileText className="h-5 w-5 text-indigo-600" />
        <h2 className="text-lg font-semibold text-slate-900">
          Importar CV com Pré-redação de PII
        </h2>
      </div>
      <p className="mb-4 text-sm text-slate-600">
        Cole seu currículo para gerar uma prévia com remoção heurística de e-mail,
        telefone, CPF/CNPJ/RG, endereço e URLs pessoais antes de qualquer uso em
        nuvem.
      </p>

      <div className="space-y-4">
        <div>
          <label
            htmlFor="raw-resume-input"
            className="mb-1.5 block text-sm font-medium text-slate-700"
          >
            Texto bruto do currículo
          </label>
          <textarea
            id="raw-resume-input"
            rows={6}
            value={rawResumeText}
            onChange={(e) => setRawResumeText(e.target.value)}
            placeholder="Cole aqui o texto do seu currículo..."
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 focus:outline-none"
          />
        </div>

        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={saveRawResume}
            onChange={(e) => setSaveRawResume(e.target.checked)}
            className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
          />
          Salvar CV bruto localmente (nunca enviado em nuvem)
        </label>

        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={handleGeneratePreview}
            disabled={mutation.isPending || !rawResumeText.trim()}
            className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Eye className="h-4 w-4" />
            {mutation.isPending
              ? "Processando redação..."
              : "Gerar prévia com redação de PII"}
          </button>
        </div>

        {mutation.isError && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
            {mutation.error instanceof ApiError
              ? mutation.error.detail
              : "Erro ao gerar prévia do currículo."}
          </div>
        )}

        {result && (
          <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4">
            <div className="flex items-start gap-2.5 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <span>{result.disclaimer}</span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-medium text-slate-600">
                Itens redatados:
              </span>
              {redactionEntries.length === 0 ? (
                <span className="rounded-full bg-slate-200 px-2.5 py-0.5 text-xs text-slate-700">
                  nenhum padrão detectado
                </span>
              ) : (
                redactionEntries.map(([key, count]) => (
                  <span
                    key={key}
                    className="rounded-full bg-indigo-100 px-2.5 py-0.5 text-xs font-medium text-indigo-800"
                  >
                    {key}: {count}
                  </span>
                ))
              )}
            </div>

            <div>
              <label
                htmlFor="redacted-preview-input"
                className="mb-1.5 block text-xs font-semibold tracking-wide text-slate-600 uppercase"
              >
                Prévia pós-redação (editável)
              </label>
              <textarea
                id="redacted-preview-input"
                rows={7}
                value={previewText}
                onChange={(e) => setPreviewText(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-xs text-slate-900 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 focus:outline-none"
              />
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
