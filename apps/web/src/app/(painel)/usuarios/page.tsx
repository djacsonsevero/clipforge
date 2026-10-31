"use client";

import { type FormEvent, useCallback, useEffect, useLayoutEffect, useState } from "react";
import { useUser } from "@/components/session";
import { Button, Card, ErrorMessage, Field, Input, PageTitle, Select } from "@/components/ui";
import { api, type User } from "@/lib/api";
import { formatDateTime } from "@/lib/labels";

const ROLE_LABELS: Record<string, string> = { admin: "Administrador", reviewer: "Revisor" };

export default function UsersPage() {
  const currentUser = useUser();
  const [users, setUsers] = useState<User[]>([]);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState("reviewer");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<User[]>("/users")
      .then(setUsers)
      .catch((err: Error) => setError(err.message));
  }, []);

  useEffect(load, [load]);

  // O Next mantém a tela oculta no DOM ao navegar: senha não enviada não pode ficar lá.
  useLayoutEffect(() => () => setPassword(""), []);

  async function create(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      await api<User>("/users", { method: "POST", body: { email, password, role } });
      setEmail("");
      setPassword("");
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function setActive(user: User, isActive: boolean) {
    setError(null);
    try {
      await api<User>(`/users/${user.id}`, { method: "PATCH", body: { is_active: isActive } });
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <>
      <PageTitle title="Usuários" />
      <div className="space-y-6">
        <Card title="Novo usuário">
          <form onSubmit={create} className="grid items-start gap-4 sm:grid-cols-4">
            <Field label="E-mail">
              <Input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
            </Field>
            <Field label="Senha inicial" hint="Mínimo de 12 caracteres">
              <Input
                type="password"
                autoComplete="new-password"
                required
                minLength={12}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </Field>
            <Field label="Perfil">
              <Select value={role} onChange={(e) => setRole(e.target.value)}>
                {Object.entries(ROLE_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </Select>
            </Field>
            <Button type="submit" className="sm:mt-6">
              Criar
            </Button>
          </form>
        </Card>

        <ErrorMessage message={error} />

        <div className="overflow-x-auto rounded-lg border border-border bg-surface">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-muted">
                <th className="px-4 py-3 font-medium">E-mail</th>
                <th className="px-4 py-3 font-medium">Perfil</th>
                <th className="px-4 py-3 font-medium">Último acesso</th>
                <th className="px-4 py-3 font-medium">Situação</th>
                <th className="px-4 py-3" />
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {users.map((user) => (
                <tr key={user.id}>
                  <td className="px-4 py-3">{user.email}</td>
                  <td className="px-4 py-3">{ROLE_LABELS[user.role]}</td>
                  <td className="px-4 py-3">{formatDateTime(user.last_login_at)}</td>
                  <td className="px-4 py-3">{user.is_active ? "Ativo" : "Desativado"}</td>
                  <td className="px-4 py-3 text-right">
                    {user.id !== currentUser.id && (
                      <Button variant="secondary" onClick={() => setActive(user, !user.is_active)}>
                        {user.is_active ? "Desativar" : "Reativar"}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
