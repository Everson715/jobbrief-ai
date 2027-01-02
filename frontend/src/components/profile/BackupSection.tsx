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
    <section className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
      <div className="mb-4 flex items-center gap-2">
        <Download className="h-5 w-5 text-[var(--accent)]" />
        <h2 className="text-lg font-semibold text-zinc-950">Backup local</h2>
      </div>

      <div className="mb-4 flex items-start gap-3 rounded-md border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-700" />
        <p>
          <strong>Atenção:</strong> o backup exportado inclui currículo, perfil e
          notas pessoais <strong>sem criptografia</strong>. Guarde em local
          seguro.
        </p>
      </div>

      {error && (
        <div className="mb-4 rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-sm text-rose-900">
          {error}
        </div>
      )}

      <div className="flex flex-wrap gap-3">
        <button
          type="button"
          onClick={() => handleExport("json")}
          disabled={downloading !== null}
          className="inline-flex min-h-10 items-center gap-2 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-4 py-2 text-sm font-medium text-zinc-900 transition-colors hover:bg-[var(--bg-subtle)] disabled:cursor-not-allowed disabled:opacity-60"
        >
          <FileJson className="h-4 w-4 text-[var(--accent)]" />
          {downloading === "json"
            ? "Exportando JSON..."
            : "Exportar JSON (.json)"}
        </button>

        <button
          type="button"
          onClick={() => handleExport("sqlite")}
          disabled={downloading !== null}
          className="inline-flex min-h-10 items-center gap-2 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-4 py-2 text-sm font-medium text-zinc-900 transition-colors hover:bg-[var(--bg-subtle)] disabled:cursor-not-allowed disabled:opacity-60"
        >
          <Database className="h-4 w-4 text-emerald-700" />
          {downloading === "sqlite"
            ? "Exportando banco..."
            : "Exportar banco SQLite (.db)"}
        </button>
      </div>
    </section>
  );
}
