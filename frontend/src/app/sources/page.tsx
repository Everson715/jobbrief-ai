"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  ExternalLink,
  Plus,
  Trash2,
} from "lucide-react";
import {
  ApiError,
  createSource,
  deleteSource,
  listSources,
  seedCatalogSources,
  updateSource,
} from "@/lib/api";

const TIER1_TYPES = [
  "greenhouse",
  "lever",
  "ashby",
  "workable",
  "smartrecruiters",
  "recruitee",
  "gupy",
  "feed",
];
const TIER2_TYPES = ["wellfound", "indeed", "glassdoor"];

export default function SourcesPage() {
  const queryClient = useQueryClient();
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["sources"],
    queryFn: listSources,
  });

  const [companyName, setCompanyName] = useState("");
  const [companyDomain, setCompanyDomain] = useState("");
  const [atsType, setAtsType] = useState("greenhouse");
  const [atsToken, setAtsToken] = useState("");
  const [boardUrl, setBoardUrl] = useState("");
  const [acceptTier2Tos, setAcceptTier2Tos] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const isTier2Selected = TIER2_TYPES.includes(atsType);

  const seedMutation = useMutation({
    mutationFn: () => seedCatalogSources(),
    onSuccess: (res) => {
      setNotice(
        `Catálogo Tier 1 carregado: ${res.inserted_count} novas fontes adicionadas (total: ${res.total_boards}).`,
      );
      queryClient.invalidateQueries({ queryKey: ["sources"] });
    },
  });

  const createMutation = useMutation({
    mutationFn: createSource,
    onSuccess: (created) => {
      setCompanyName("");
      setCompanyDomain("");
      setAtsToken("");
      setBoardUrl("");
      setAcceptTier2Tos(false);
      setNotice(`Fonte "${created.company.name}" (${created.ats_type}) adicionada.`);
      queryClient.invalidateQueries({ queryKey: ["sources"] });
    },
  });

  const toggleMutation = useMutation({
    mutationFn: ({ id, isActive }: { id: string; isActive: boolean }) =>
      updateSource(id, { is_active: isActive }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["sources"] });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: deleteSource,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["sources"] });
    },
  });

  function handleCreate(e: FormEvent) {
    e.preventDefault();
    setNotice(null);
    createMutation.mutate({
      company_name: companyName.trim(),
      company_domain: companyDomain.trim() || null,
      ats_type: atsType,
      ats_token: atsToken.trim(),
      board_url: boardUrl.trim(),
      is_active: true,
      accept_tier2_tos: isTier2Selected ? acceptTier2Tos : false,
    });
  }

  const sources = data?.items ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-zinc-950">
            Fontes e quadros de vagas
          </h1>
          <p className="text-sm text-zinc-600">
            Gerencie quadros Tier 1, feeds RSS/JSON e fontes Tier 2 opcionais com
            aceite explícito de termos.
          </p>
        </div>

        <button
          type="button"
          onClick={() => {
            setNotice(null);
            seedMutation.mutate();
          }}
          disabled={seedMutation.isPending}
          className="inline-flex min-h-10 items-center gap-2 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-4 py-2 text-sm font-semibold text-zinc-900 hover:bg-[var(--bg-subtle)] disabled:opacity-50"
        >
          <Database className="h-4 w-4 text-[var(--accent)]" />
          {seedMutation.isPending
            ? "Carregando catálogo..."
            : "Carregar catálogo Tier 1"}
        </button>
      </div>

      {notice && (
        <div className="flex items-center gap-2 rounded-md border border-emerald-300 bg-emerald-50 px-3 py-2 text-sm text-emerald-900">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-700" />
          {notice}
        </div>
      )}

      {seedMutation.isError && (
        <div className="rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-sm text-rose-900">
          {seedMutation.error instanceof ApiError
            ? seedMutation.error.detail
            : "Erro ao carregar catálogo."}
        </div>
      )}

      <form
        onSubmit={handleCreate}
        className="space-y-4 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6"
      >
        <h2 className="text-base font-bold text-zinc-950">Adicionar fonte</h2>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <div>
            <label
              htmlFor="source-company"
              className="mb-1 block text-xs font-medium text-zinc-700"
            >
              Empresa
            </label>
            <input
              id="source-company"
              type="text"
              required
              value={companyName}
              onChange={(e) => setCompanyName(e.target.value)}
              placeholder="Ex: Stripe"
              className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
            />
          </div>

          <div>
            <label
              htmlFor="source-domain"
              className="mb-1 block text-xs font-medium text-zinc-700"
            >
              Domínio (opcional)
            </label>
            <input
              id="source-domain"
              type="text"
              value={companyDomain}
              onChange={(e) => setCompanyDomain(e.target.value)}
              placeholder="Ex: stripe.com"
              className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
            />
          </div>

          <div>
            <label
              htmlFor="source-type"
              className="mb-1 block text-xs font-medium text-zinc-700"
            >
              Conector
            </label>
            <select
              id="source-type"
              value={atsType}
              onChange={(e) => {
                setAtsType(e.target.value);
                setAcceptTier2Tos(false);
              }}
              className="min-h-10 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-sm text-zinc-900"
            >
              <optgroup label="Tier 1 (Estruturado)">
                {TIER1_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </optgroup>
              <optgroup label="Tier 2 (Opt-in)">
                {TIER2_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t} (Tier 2)
                  </option>
                ))}
              </optgroup>
            </select>
          </div>

          <div>
            <label
              htmlFor="source-token"
              className="mb-1 block text-xs font-medium text-zinc-700"
            >
              Token / slug do board
            </label>
            <input
              id="source-token"
              type="text"
              required
              value={atsToken}
              onChange={(e) => setAtsToken(e.target.value)}
              placeholder="Ex: stripe"
              className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
            />
          </div>

          <div>
            <label
              htmlFor="source-url"
              className="mb-1 block text-xs font-medium text-zinc-700"
            >
              URL do quadro / feed
            </label>
            <input
              id="source-url"
              type="url"
              required
              value={boardUrl}
              onChange={(e) => setBoardUrl(e.target.value)}
              placeholder="https://boards.greenhouse.io/stripe"
              className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
            />
          </div>
        </div>

        {isTier2Selected && (
          <div className="space-y-2 rounded-md border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
            <div className="flex items-center gap-1.5 font-semibold">
              <AlertTriangle className="h-4 w-4 text-amber-700" />
              Aviso de Tier 2 (Opt-in): uso sujeito aos Termos de Serviço da
              plataforma e sujeito a bloqueios anti-bot.
            </div>
            <label className="inline-flex min-h-8 cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                checked={acceptTier2Tos}
                onChange={(e) => setAcceptTier2Tos(e.target.checked)}
                className="h-4 w-4 rounded border-amber-500 accent-[var(--accent)]"
              />
              Confirmo que entendo os riscos de fragilidade e aceito habilitar esta
              fonte Tier 2.
            </label>
          </div>
        )}

        {createMutation.isError && (
          <div className="rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-sm text-rose-900">
            {createMutation.error instanceof ApiError
              ? createMutation.error.detail
              : "Erro ao adicionar fonte."}
          </div>
        )}

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={createMutation.isPending || (isTier2Selected && !acceptTier2Tos)}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-md bg-[var(--accent)] px-4 py-2 text-sm font-semibold text-white hover:bg-[var(--accent-hover)] disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Plus className="h-4 w-4" />
            {createMutation.isPending ? "Adicionando..." : "Adicionar fonte"}
          </button>
        </div>
      </form>

      {isLoading ? (
        <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-sm text-zinc-600">
          Carregando fontes...
        </div>
      ) : isError ? (
        <div className="rounded-lg border border-rose-300 bg-rose-50 p-6 text-sm text-rose-900">
          Erro ao carregar fontes:{" "}
          {error instanceof ApiError ? error.detail : "verifique o backend."}
        </div>
      ) : sources.length === 0 ? (
        <div className="rounded-lg border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-10 text-center text-sm text-zinc-700">
          Nenhuma fonte cadastrada ainda. Clique em{" "}
          <strong>Carregar catálogo Tier 1</strong> ou adicione uma fonte acima.
        </div>
      ) : (
        <div className="overflow-hidden rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[var(--border-subtle)] bg-[var(--bg-subtle)] text-zinc-700 uppercase">
                <tr>
                  <th className="px-4 py-3 font-semibold">Empresa</th>
                  <th className="px-4 py-3 font-semibold">Conector / Token</th>
                  <th className="px-4 py-3 font-semibold">Status</th>
                  <th className="px-4 py-3 font-semibold text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]">
                {sources.map((src) => (
                  <tr key={src.id} className="hover:bg-[var(--bg-subtle)]/50">
                    <td className="px-4 py-3">
                      <div className="font-semibold text-zinc-950">
                        {src.company.name}
                      </div>
                      <a
                        href={src.board_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-[11px] text-[var(--accent)] hover:underline"
                      >
                        {src.board_url} <ExternalLink className="h-3 w-3" />
                      </a>
                    </td>
                    <td className="px-4 py-3 font-mono text-zinc-800">
                      <span>{src.ats_type}</span>:{src.ats_token}
                      {src.is_tier2 && (
                        <span className="ml-2 rounded border border-amber-300 bg-amber-100 px-1.5 py-0.5 font-sans text-[10px] font-semibold text-amber-950">
                          Tier 2
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        onClick={() =>
                          toggleMutation.mutate({
                            id: src.id,
                            isActive: !src.is_active,
                          })
                        }
                        className={`inline-flex min-h-8 items-center rounded-md border px-2.5 py-1 font-medium ${
                          src.is_active
                            ? "border-emerald-300 bg-emerald-50 text-emerald-900"
                            : "border-zinc-300 bg-zinc-100 text-zinc-700"
                        }`}
                      >
                        {src.is_active ? "Ativa" : "Pausada"}
                      </button>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <button
                        type="button"
                        aria-label={`Remover fonte ${src.company.name}`}
                        onClick={() => deleteMutation.mutate(src.id)}
                        disabled={deleteMutation.isPending}
                        className="inline-flex min-h-8 items-center gap-1 rounded-md border border-rose-300 bg-rose-50 px-2.5 py-1 font-medium text-rose-900 hover:bg-rose-100 disabled:opacity-50"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        Remover
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
