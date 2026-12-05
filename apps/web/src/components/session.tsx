"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, type ReactNode, use, useEffect, useState } from "react";
import { api, type SessionInfo, setCsrfToken, type User } from "@/lib/api";

const SessionContext = createContext<User | null>(null);

export function useUser(): User {
  const user = use(SessionContext);
  if (!user) throw new Error("useUser fora do painel autenticado");
  return user;
}

export function useIsAdmin(): boolean {
  return useUser().role === "admin";
}

const NAV = [
  { href: "/", label: "Status", adminOnly: false },
  { href: "/fontes", label: "Fontes", adminOnly: false },
  { href: "/videos", label: "Vídeos", adminOnly: false },
  { href: "/cortes", label: "Cortes", adminOnly: false },
  { href: "/perfis", label: "Perfis", adminOnly: false },
  { href: "/jobs", label: "Jobs", adminOnly: false },
  { href: "/usuarios", label: "Usuários", adminOnly: true },
  { href: "/auditoria", label: "Auditoria", adminOnly: true },
  { href: "/conta", label: "Conta", adminOnly: false },
];

export function AuthenticatedShell({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const pathname = usePathname();

  useEffect(() => {
    // Um 401 aqui redireciona para o login dentro de api().
    api<SessionInfo>("/auth/me")
      .then((session) => {
        setCsrfToken(session.csrf_token);
        setUser(session.user);
      })
      .catch(() => undefined);
  }, []);

  async function logout() {
    await api<void>("/auth/logout", { method: "POST" });
    setCsrfToken(null);
    window.location.assign("/login");
  }

  if (!user) {
    return <p className="p-8 text-sm text-muted">Carregando…</p>;
  }

  return (
    <SessionContext value={user}>
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-6 gap-y-2 px-6 py-3">
          <span className="font-semibold tracking-tight">ClipForge</span>
          <nav aria-label="Principal" className="flex flex-wrap gap-4 text-sm">
            {NAV.filter((item) => !item.adminOnly || user.role === "admin").map((item) => {
              const active =
                item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={active ? "font-medium" : "text-muted"}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
          <div className="ml-auto flex items-center gap-3 text-sm">
            <span className="text-muted">{user.email}</span>
            <button type="button" onClick={logout} className="underline">
              Sair
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-5xl px-6 py-8">{children}</main>
    </SessionContext>
  );
}
