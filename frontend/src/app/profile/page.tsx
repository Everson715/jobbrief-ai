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

const SENIORITIES: { value: SeniorityLevel; label: string }[] = [
  { value: "junior", label: "Júnior" },
  { value: "mid", label: "Pleno" },
  { value: "senior", label: "Sênior" },
  { value: "staff", label: "Staff" },
  { value: "lead", label: "Tech Lead" },
  { value: "principal", label: "Principal" },
];
const WORK_MODES: { value: WorkMode; label: string }[] = [
  { value: "remote", label: "Remoto" },
  { value: "hybrid", label: "Híbrido" },
  { value: "onsite", label: "Presencial" },
];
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
      <div className="flex items-center gap-3 rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-3 text-sm text-emerald-950">
        <Laptop className="h-5 w-5 shrink-0 text-emerald-700" />
        <div>
          <span className="font-semibold">Ollama local — 100% na sua máquina.</span>{" "}
          Nenhuma informação do perfil ou currículo sai do seu ambiente local.
        </div>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--accent-soft)] px-4 py-3 text-sm text-zinc-900">
      <Cloud className="h-5 w-5 shrink-0 text-[var(--accent)]" />
      <div>
        <span className="font-semibold">
          Nuvem — apenas perfil estruturado:
        </span>{" "}
        seu currículo completo fica salvo apenas localmente e nunca é enviado nas
        avaliações de vagas ou briefings.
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
      setSavedNotice(`Perfil salvo com sucesso (versão ${updated.version}).`);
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
      <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-sm text-zinc-600">
        Carregando perfil...
      </div>
    );
  }

  if (isError) {
    return (
      <div className="rounded-lg border border-rose-300 bg-rose-50 p-6 text-sm text-rose-900">
        Erro ao conectar com a API local:{" "}
        {error instanceof ApiError ? error.detail : "verifique se o backend está ativo."}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <UserCircle className="h-7 w-7 text-[var(--accent)]" />
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-zinc-950">
              Meu perfil e privacidade
            </h1>
            <p className="text-sm text-zinc-600">
              Salvar alterações cria uma nova versão do perfil e sinaliza vagas
              anteriores para reavaliação.
            </p>
          </div>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-zinc-900 px-3 py-1 font-mono text-xs font-semibold text-white">
          <Shield className="h-3.5 w-3.5 text-emerald-300" />
          {profile ? `Perfil v${profile.version}` : "Novo perfil (v1)"}
        </span>
      </div>

      <PrivacyBanner mode={profile?.privacy_mode ?? "cloud_structured_only"} />

      <form
        onSubmit={handleSubmit}
        className="space-y-6 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6"
      >
        <fieldset className="space-y-4">
          <legend className="text-xs font-bold tracking-wide text-zinc-700 uppercase">
            Identificação e experiência
          </legend>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="sm:col-span-2">
              <label
                htmlFor="profile-name"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Nome (uso local)
              </label>
              <input
                id="profile-name"
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Seu nome"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>

            <div>
              <label
                htmlFor="profile-seniority"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Senioridade
              </label>
              <select
                id="profile-seniority"
                value={seniority}
                onChange={(e) => setSeniority(e.target.value as SeniorityLevel)}
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-sm text-zinc-900"
              >
                {SENIORITIES.map((s) => (
                  <option key={s.value} value={s.value}>
                    {s.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="profile-years"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Anos de experiência
              </label>
              <input
                id="profile-years"
                type="number"
                min={0}
                value={yearsExperience}
                onChange={(e) => setYearsExperience(Number(e.target.value))}
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>
          </div>
        </fieldset>

        <fieldset className="space-y-4 border-t border-[var(--border-subtle)] pt-5">
          <legend className="text-xs font-bold tracking-wide text-zinc-700 uppercase">
            Remuneração e modalidade
          </legend>
          <div className="grid gap-4 sm:grid-cols-3">
            <div>
              <label
                htmlFor="profile-currency"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Moeda preferida
              </label>
              <select
                id="profile-currency"
                value={preferredCurrency}
                onChange={(e) => setPreferredCurrency(e.target.value)}
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-sm text-zinc-900"
              >
                {CURRENCIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="profile-min-salary"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Salário mínimo (anual)
              </label>
              <input
                id="profile-min-salary"
                type="number"
                min={0}
                value={minSalary}
                onChange={(e) => setMinSalary(e.target.value)}
                placeholder="Ex: 144000"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>

            <div>
              <label
                htmlFor="profile-ideal-salary"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Salário ideal (anual)
              </label>
              <input
                id="profile-ideal-salary"
                type="number"
                min={0}
                value={idealSalary}
                onChange={(e) => setIdealSalary(e.target.value)}
                placeholder="Ex: 216000"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>
          </div>

          <div className="grid gap-6 sm:grid-cols-2">
            <div>
              <span className="mb-2 block text-sm font-medium text-zinc-800">
                Modelos de trabalho
              </span>
              <div className="flex flex-wrap gap-4">
                {WORK_MODES.map((mode) => (
                  <label
                    key={mode.value}
                    className="inline-flex min-h-9 cursor-pointer items-center gap-2 text-sm text-zinc-800"
                  >
                    <input
                      type="checkbox"
                      checked={workModes.includes(mode.value)}
                      onChange={() => toggleWorkMode(mode.value)}
                      className="h-4 w-4 rounded border-zinc-400 accent-[var(--accent)]"
                    />
                    {mode.label}
                  </label>
                ))}
              </div>
            </div>

            <div>
              <span className="mb-2 block text-sm font-medium text-zinc-800">
                Tipos de contrato
              </span>
              <div className="flex flex-wrap gap-4">
                {CONTRACT_TYPES.map((ct) => (
                  <label
                    key={ct}
                    className="inline-flex min-h-9 cursor-pointer items-center gap-2 text-sm text-zinc-800"
                  >
                    <input
                      type="checkbox"
                      checked={contractTypes.includes(ct)}
                      onChange={() => toggleContractType(ct)}
                      className="h-4 w-4 rounded border-zinc-400 accent-[var(--accent)]"
                    />
                    {ct}
                  </label>
                ))}
              </div>
            </div>
          </div>
        </fieldset>

        <fieldset className="space-y-4 border-t border-[var(--border-subtle)] pt-5">
          <legend className="text-xs font-bold tracking-wide text-zinc-700 uppercase">
            Cargos e competências
          </legend>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="profile-target-roles"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Cargos-alvo (separados por vírgula)
              </label>
              <input
                id="profile-target-roles"
                type="text"
                value={targetRoles}
                onChange={(e) => setTargetRoles(e.target.value)}
                placeholder="Backend Engineer, Staff Engineer"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>

            <div>
              <label
                htmlFor="profile-timezones"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Fusos horários ou regiões
              </label>
              <input
                id="profile-timezones"
                type="text"
                value={timezones}
                onChange={(e) => setTimezones(e.target.value)}
                placeholder="UTC-3, Américas, Global"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>

            <div>
              <label
                htmlFor="profile-core-skills"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Competências principais
              </label>
              <input
                id="profile-core-skills"
                type="text"
                value={coreSkills}
                onChange={(e) => setCoreSkills(e.target.value)}
                placeholder="Python, FastAPI, SQLite, PostgreSQL"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>

            <div>
              <label
                htmlFor="profile-secondary-skills"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Competências secundárias
              </label>
              <input
                id="profile-secondary-skills"
                type="text"
                value={secondarySkills}
                onChange={(e) => setSecondarySkills(e.target.value)}
                placeholder="Docker, Redis, TypeScript"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>

            <div>
              <label
                htmlFor="profile-learning"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Interesses de aprendizado
              </label>
              <input
                id="profile-learning"
                type="text"
                value={learningInterests}
                onChange={(e) => setLearningInterests(e.target.value)}
                placeholder="Rust, OpenTelemetry"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>

            <div>
              <label
                htmlFor="profile-languages"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Idiomas
              </label>
              <input
                id="profile-languages"
                type="text"
                value={languages}
                onChange={(e) => setLanguages(e.target.value)}
                placeholder="Português (nativo), Inglês (avançado)"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>
          </div>
        </fieldset>

        <fieldset className="space-y-4 border-t border-[var(--border-subtle)] pt-5">
          <legend className="text-xs font-bold tracking-wide text-zinc-700 uppercase">
            Exclusões e privacidade
          </legend>
          <div className="grid gap-4 sm:grid-cols-3">
            <div>
              <label
                htmlFor="profile-blocked"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Empresas bloqueadas
              </label>
              <input
                id="profile-blocked"
                type="text"
                value={blockedCompanies}
                onChange={(e) => setBlockedCompanies(e.target.value)}
                placeholder="Empresa X"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>

            <div>
              <label
                htmlFor="profile-deal-breakers"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Termos eliminatórios
              </label>
              <input
                id="profile-deal-breakers"
                type="text"
                value={dealBreakerTerms}
                onChange={(e) => setDealBreakerTerms(e.target.value)}
                placeholder="100% presencial, banco de horas"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>

            <div>
              <label
                htmlFor="profile-excluded-stacks"
                className="mb-1 block text-sm font-medium text-zinc-800"
              >
                Tecnologias excluídas
              </label>
              <input
                id="profile-excluded-stacks"
                type="text"
                value={excludedStacks}
                onChange={(e) => setExcludedStacks(e.target.value)}
                placeholder="PHP, COBOL"
                className="min-h-10 w-full rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm text-zinc-900"
              />
            </div>
          </div>

          <label className="inline-flex min-h-9 cursor-pointer items-center gap-2 text-sm text-zinc-800">
            <input
              type="checkbox"
              checked={redactPiiForCloud}
              onChange={(e) => setRedactPiiForCloud(e.target.checked)}
              className="h-4 w-4 rounded border-zinc-400 accent-[var(--accent)]"
            />
            Exigir remoção prévia de dados pessoais antes de enviar currículo para
            modelo em nuvem
          </label>
        </fieldset>

        {savedNotice && (
          <div className="flex items-center gap-2 rounded-md border border-emerald-300 bg-emerald-50 px-3 py-2 text-sm text-emerald-900">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-700" />
            {savedNotice}
          </div>
        )}

        {saveMutation.isError && (
          <div className="rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-sm text-rose-900">
            {saveMutation.error instanceof ApiError
              ? saveMutation.error.detail
              : "Erro ao salvar perfil."}
          </div>
        )}

        <div className="flex justify-end border-t border-[var(--border-subtle)] pt-4">
          <button
            type="submit"
            disabled={saveMutation.isPending}
            className="inline-flex min-h-11 items-center gap-2 rounded-md bg-[var(--accent)] px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[var(--accent-hover)] disabled:cursor-not-allowed disabled:opacity-60"
          >
            <Save className="h-4 w-4" />
            {saveMutation.isPending ? "Salvando..." : "Salvar perfil"}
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
