import Link from "next/link";
import { ArrowRight, Briefcase, UserCircle } from "lucide-react";

export default function HomePage() {
  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="space-y-1">
            <div className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700">
              <Briefcase className="h-3.5 w-3.5" />
              MVP Dashboard (Issue #11)
            </div>
            <h1 className="text-2xl font-bold text-slate-900">
              Feed de Vagas Priorizadas
            </h1>
            <p className="text-sm text-slate-600">
              Configure primeiro seu perfil estruturado, importe seu CV com
              pré-redação de PII e faça backup local antes de importar vagas.
            </p>
          </div>
          <Link
            href="/profile"
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700"
          >
            <UserCircle className="h-4 w-4" />
            Configurar Perfil & Backup
            <ArrowRight className="h-4 w-4" />
          </Link>
        </div>
      </div>
    </div>
  );
}
