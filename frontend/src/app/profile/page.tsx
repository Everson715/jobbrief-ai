"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { CheckCircle2, Cloud, Laptop, Save, Shield, UserCircle } from "lucide-react";
import { BackupSection } from "@/components/profile/BackupSection";
import { ResumeImportSection } from "@/components/profile/ResumeImportSection";
import { ApiError, getProfile, upsertProfile } from "@/lib/api";
import type {
  ContractType,
  PrivacyMode,
  ProfileResponse,
  SeniorityLevel,
  WorkMode,
} from "@/lib/types";

const SENIORITIES: SeniorityLevel[] = [
  "junior",
  "mid",
  "senior",
  "staff",
  "lead",
  "principal",
];
const WORK_MODES: WorkMode[] = ["remote", "hybrid", "onsite"];
const CONTRACT_TYPES: ContractType[] = ["CLT", "PJ", "Contractor", "Full-Time"];
const CURRENCIES = ["BRL", "USD", "EUR", "GBP"];

function splitCsv(value: string): string[] {
  return value
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

function joinCsv(items: string[] | undefined): string {
  return (items ?? []).join(", ");
}

function PrivacyBanner({ mode }: { mode: PrivacyMode }) {
  if (mode === "ollama_local") {
    return (
      <div className="flex items-center gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
        <Laptop className="h-5 w-5 shrink-0 text-emerald-600" />
        <div>
          <span className="font-semibold">Ollama Local — 100% na sua máquina.</span>{" "}
          Nenhuma informação do perfil ou currículo sai do seu ambiente local.
        </div>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-3 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-sm text-indigo-950">
      <Cloud className="h-5 w-5 shrink-0 text-indigo-600" />
      <div>
        <span className="font-semibold">
          Cloud — apenas Perfil Estruturado
        </span>{" "}
        (<code className="rounded bg-indigo-100 px-1 py-0.5 text-xs">raw_resume_text</code>{" "}
        nunca enviado para matching ou briefing).
      </div>
    </div>
  );
}

export default function ProfilePage() {
  const queryClient = useQueryClient();
  const { data: profile, isLoading, isError, error } = useQuery({
    queryKey: ["profile"],
    queryFn: getProfile,
  });

  const [name, setName] = useState("");
  const [preferredCurrency, setPreferredCurrency] = useState("BRL");
  const [seniority, setSeniority] = useState<SeniorityLevel>("senior");
  const [yearsExperience, setYearsExperience] = useState(5);
  const [workModes, setWorkModes] = useState<WorkMode[]>(["remote"]);
  const [contractTypes, setContractTypes] = useState<ContractType[]>([]);
  const [minSalary, setMinSalary] = useState("");
  const [idealSalary, setIdealSalary] = useState("");
  const [targetRoles, setTargetRoles] = useState("");
  const [coreSkills, setCoreSkills] = useState("");
  const [secondarySkills, setSecondarySkills] = useState("");
  const [learningInterests, setLearningInterests] = useState("");
  const [languages, setLanguages] = useState("");
  const [timezones, setTimezones] = useState("");
  const [blockedCompanies, setBlockedCompanies] = useState("");
  const [dealBreakerTerms, setDealBreakerTerms] = useState("");
  const [excludedStacks, setExcludedStacks] = useState("");
  const [redactPiiForCloud, setRedactPiiForCloud] = useState(true);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!profile) return;
    setName(profile.name);
    setPreferredCurrency(profile.preferred_currency || "BRL");
    setSeniority(profile.preferences.seniority ?? "senior");
    setYearsExperience(profile.preferences.years_experience ?? 0);
    setWorkModes(profile.preferences.work_modes ?? ["remote"]);
    setContractTypes(profile.preferences.contract_types ?? []);
    setMinSalary(
      profile.preferences.min_salary !== null
        ? String(profile.preferences.min_salary)
        : "",
    );
    setIdealSalary(
      profile.preferences.ideal_salary !== null
        ? String(profile.preferences.ideal_salary)
        : "",
    );
    setTargetRoles(joinCsv(profile.preferences.target_roles));
    setCoreSkills(joinCsv(profile.skills.core_skills));
    setSecondarySkills(joinCsv(profile.skills.secondary_skills));
    setLearningInterests(joinCsv(profile.skills.learning_interests));
    setLanguages(joinCsv(profile.skills.languages));
    setTimezones(joinCsv(profile.preferences.timezones_or_regions));
    setBlockedCompanies(joinCsv(profile.exclusions.blocked_companies));
    setDealBreakerTerms(joinCsv(profile.exclusions.deal_breaker_terms));
    setExcludedStacks(joinCsv(profile.exclusions.excluded_stacks));
    setRedactPiiForCloud(profile.redact_pii_for_cloud);
  }, [profile]);

  const saveMutation = useMutation({
    mutationFn: upsertProfile,
    onSuccess: (updated: ProfileResponse) => {
      queryClient.setQueryData(["profile"], updated);
      setSavedNotice(`Perfil salvo com sucesso (v${updated.version}).`);
    },
  });

  function toggleWorkMode(mode: WorkMode) {
    setWorkModes((prev) =>
      prev.includes(mode) ? prev.filter((m) => m !== mode) : [...prev, mode],
    );
  }

  function toggleContractType(ct: ContractType) {
    setContractTypes((prev) =>
      prev.includes(ct) ? prev.filter((c) => c !== ct) : [...prev, ct],
    );
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setSavedNotice(null);
    saveMutation.mutate({
      name: name.trim() || "Candidato",
      preferred_currency: preferredCurrency,
      redact_pii_for_cloud: redactPiiForCloud,
      skills: {
        core_skills: splitCsv(coreSkills),
        secondary_skills: splitCsv(secondarySkills),
        learning_interests: splitCsv(learningInterests),
        languages: splitCsv(languages),
      },
      preferences: {
        target_roles: splitCsv(targetRoles),
        seniority,
        years_experience: Number.isFinite(yearsExperience) ? yearsExperience : 0,
        work_modes: workModes.length > 0 ? workModes : ["remote"],
        timezones_or_regions: splitCsv(timezones),
        contract_types: contractTypes,
        preferred_currency: preferredCurrency,
        min_salary: minSalary.trim() ? Number(minSalary) : null,
        ideal_salary: idealSalary.trim() ? Number(idealSalary) : null,
        company_stages: profile?.preferences.company_stages ?? [],
        domains_of_interest: profile?.preferences.domains_of_interest ?? [],
        cultural_signals: profile?.preferences.cultural_signals ?? [],
      },
      exclusions: {
        blocked_companies: splitCsv(blockedCompanies),
        deal_breaker_terms: splitCsv(dealBreakerTerms),
        excluded_stacks: splitCsv(excludedStacks),
      },
    });
  }

  if (isLoading) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        Carregando perfil...
      </div>
    );
  }

  if (isError) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-800">
        Erro ao conectar com a API local:{" "}
        {error instanceof ApiError ? error.detail : "verifique se o backend está ativo."}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <UserCircle className="h-7 w-7 text-indigo-600" />
          <div>
            <h1 className="text-2xl font-bold text-slate-900">
              Meu Perfil & Privacidade
            </h1>
            <p className="text-sm text-slate-600">
              Alterações incrementam a versão do perfil e sinalizam avaliações
              antigas para reavaliação.
            </p>
          </div>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-900 px-3 py-1 text-xs font-semibold text-white">
          <Shield className="h-3.5 w-3.5 text-indigo-300" />
          {profile ? `profile_version: v${profile.version}` : "Novo perfil (v1)"}
        </span>
      </div>

      <PrivacyBanner mode={profile?.privacy_mode ?? "cloud_structured_only"} />

      <form
        onSubmit={handleSubmit}
        className="space-y-6 rounded-xl border border-slate-200 bg-white p-6 shadow-sm"
      >
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="sm:col-span-2">
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Nome (uso local)
            </label>
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Seu nome"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Senioridade
            </label>
            <select
              value={seniority}
              onChange={(e) => setSeniority(e.target.value as SeniorityLevel)}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            >
              {SENIORITIES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Anos de experiência
            </label>
            <input
              type="number"
              min={0}
              value={yearsExperience}
              onChange={(e) => setYearsExperience(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-3">
          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Moeda preferida
            </label>
            <select
              value={preferredCurrency}
              onChange={(e) => setPreferredCurrency(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            >
              {CURRENCIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Salário mínimo
            </label>
            <input
              type="number"
              min={0}
              value={minSalary}
              onChange={(e) => setMinSalary(e.target.value)}
              placeholder="Ex: 12000"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Salário ideal
            </label>
            <input
              type="number"
              min={0}
              value={idealSalary}
              onChange={(e) => setIdealSalary(e.target.value)}
              placeholder="Ex: 18000"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>
        </div>

        <div className="grid gap-6 sm:grid-cols-2">
          <div>
            <span className="mb-2 block text-sm font-medium text-slate-700">
              Modelos de trabalho
            </span>
            <div className="flex flex-wrap gap-3">
              {WORK_MODES.map((mode) => (
                <label key={mode} className="flex items-center gap-1.5 text-sm text-slate-700">
                  <input
                    type="checkbox"
                    checked={workModes.includes(mode)}
                    onChange={() => toggleWorkMode(mode)}
                    className="h-4 w-4 rounded border-slate-300 text-indigo-600"
                  />
                  {mode}
                </label>
              ))}
            </div>
          </div>

          <div>
            <span className="mb-2 block text-sm font-medium text-slate-700">
              Tipos de contrato
            </span>
            <div className="flex flex-wrap gap-3">
              {CONTRACT_TYPES.map((ct) => (
                <label key={ct} className="flex items-center gap-1.5 text-sm text-slate-700">
                  <input
                    type="checkbox"
                    checked={contractTypes.includes(ct)}
                    onChange={() => toggleContractType(ct)}
                    className="h-4 w-4 rounded border-slate-300 text-indigo-600"
                  />
                  {ct}
                </label>
              ))}
            </div>
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Cargos-alvo (separados por vírgula)
            </label>
            <input
              type="text"
              value={targetRoles}
              onChange={(e) => setTargetRoles(e.target.value)}
              placeholder="Backend Engineer, Staff Engineer"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Timezones / Regiões
            </label>
            <input
              type="text"
              value={timezones}
              onChange={(e) => setTimezones(e.target.value)}
              placeholder="UTC-3, Americas, Global"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Skills principais (Core)
            </label>
            <input
              type="text"
              value={coreSkills}
              onChange={(e) => setCoreSkills(e.target.value)}
              placeholder="Python, FastAPI, SQLite, PostgreSQL"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Skills secundárias
            </label>
            <input
              type="text"
              value={secondarySkills}
              onChange={(e) => setSecondarySkills(e.target.value)}
              placeholder="Docker, Redis, TypeScript"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Interesses de aprendizado
            </label>
            <input
              type="text"
              value={learningInterests}
              onChange={(e) => setLearningInterests(e.target.value)}
              placeholder="Rust, OpenTelemetry"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Idiomas
            </label>
            <input
              type="text"
              value={languages}
              onChange={(e) => setLanguages(e.target.value)}
              placeholder="Português (nativo), Inglês (avançado)"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>
        </div>

        <div className="grid gap-4 border-t border-slate-100 pt-4 sm:grid-cols-3">
          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Empresas bloqueadas
            </label>
            <input
              type="text"
              value={blockedCompanies}
              onChange={(e) => setBlockedCompanies(e.target.value)}
              placeholder="Empresa X"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Deal-breakers
            </label>
            <input
              type="text"
              value={dealBreakerTerms}
              onChange={(e) => setDealBreakerTerms(e.target.value)}
              placeholder="100% presencial, banco de horas"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">
              Stacks excluídas
            </label>
            <input
              type="text"
              value={excludedStacks}
              onChange={(e) => setExcludedStacks(e.target.value)}
              placeholder="PHP, COBOL"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>
        </div>

        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={redactPiiForCloud}
            onChange={(e) => setRedactPiiForCloud(e.target.checked)}
            className="h-4 w-4 rounded border-slate-300 text-indigo-600"
          />
          Exigir pré-redação de PII antes de enviar texto de currículo para LLM em nuvem
        </label>

        {savedNotice && (
          <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
            {savedNotice}
          </div>
        )}

        {saveMutation.isError && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
            {saveMutation.error instanceof ApiError
              ? saveMutation.error.detail
              : "Erro ao salvar perfil."}
          </div>
        )}

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={saveMutation.isPending}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <Save className="h-4 w-4" />
            {saveMutation.isPending ? "Salvando..." : "Salvar Perfil"}
          </button>
        </div>
      </form>

      <ResumeImportSection
        onResumeSaved={() => queryClient.invalidateQueries({ queryKey: ["profile"] })}
      />

      <BackupSection />
    </div>
  );
}
