"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Briefcase, Database, PlayCircle, ShieldCheck, UserCircle } from "lucide-react";

const NAV_ITEMS = [
  { href: "/", label: "Vagas", icon: Briefcase },
  { href: "/sources", label: "Fontes", icon: Database },
  { href: "/runs", label: "Execuções", icon: PlayCircle },
  { href: "/profile", label: "Perfil & Backup", icon: UserCircle },
];

export function Navbar() {
  const pathname = usePathname();

  return (
    <header className="sticky top-0 z-30 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]">
      <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-2 px-4 sm:px-6">
        <Link
          href="/"
          className="flex min-h-10 items-center gap-2.5 font-semibold text-zinc-900"
        >
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-[var(--accent)] font-mono text-xs font-bold text-white">
            JB
          </span>
          <span className="tracking-tight">JobBrief AI</span>
          <span className="hidden items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2 py-0.5 text-xs font-medium text-zinc-700 sm:inline-flex">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-700" />
            Local-first
          </span>
        </Link>

        <nav aria-label="Navegação principal" className="flex items-center gap-1">
          {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
            const isActive =
              href === "/" ? pathname === "/" : pathname.startsWith(href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={isActive ? "page" : undefined}
                className={`inline-flex min-h-10 items-center gap-1.5 rounded-md px-3 py-2 text-sm font-medium transition-colors ${
                  isActive
                    ? "bg-[var(--accent-soft)] text-[var(--accent)]"
                    : "text-zinc-700 hover:bg-[var(--bg-subtle)] hover:text-zinc-950"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span>{label}</span>
              </Link>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
