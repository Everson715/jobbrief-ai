"use client";

import { useState } from "react";
import { AlertTriangle, Database, Download, FileJson } from "lucide-react";
import { ApiError, downloadBackup } from "@/lib/api";
import type { ExportFormat } from "@/lib/types";

export function BackupSection() {
  const [downloading, setDownloading] = useState<ExportFormat | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function handleExport(format: ExportFormat) {
    setError(null);
    setDownloading(format);
    try {
      await downloadBackup(format);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.detail);
      } else {
        setError("Falha ao exportar backup local.");
      }
    } finally {
      setDownloading(null);
    }
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="mb-4 flex items-center gap-2">
        <Download className="h-5 w-5 text-indigo-600" />
        <h2 className="text-lg font-semibold text-slate-900">
          Backup Local (/api/v1/export)
        </h2>
      </div>

      <div className="mb-4 flex items-start gap-3 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
        <p>
          <strong>Atenção:</strong> o backup exportado contém dados pessoais (
          <code className="rounded bg-amber-100 px-1 py-0.5 text-xs">
            raw_resume_text
          </code>
          , perfil, notas) <strong>SEM criptografia</strong>. Armazene em local
          seguro.
        </p>
      </div>

      {error && (
        <div className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          {error}
        </div>
      )}

      <div className="flex flex-wrap gap-3">
        <button
          type="button"
          onClick={() => handleExport("json")}
          disabled={downloading !== null}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 shadow-xs transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
        >
          <FileJson className="h-4 w-4 text-indigo-600" />
          {downloading === "json"
            ? "Exportando JSON..."
            : "Exportar Bundle JSON (.json)"}
        </button>

        <button
          type="button"
          onClick={() => handleExport("sqlite")}
          disabled={downloading !== null}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 shadow-xs transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
        >
          <Database className="h-4 w-4 text-emerald-600" />
          {downloading === "sqlite"
            ? "Exportando SQLite..."
            : "Exportar Snapshot SQLite (.db)"}
        </button>
      </div>
    </section>
  );
}
