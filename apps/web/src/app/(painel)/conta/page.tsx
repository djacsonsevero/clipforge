"use client";

import { type FormEvent, useLayoutEffect, useState } from "react";
import { Button, Card, ErrorMessage, Field, Input, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";

export default function AccountPage() {
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  // O Next mantém a tela oculta no DOM ao navegar: senha não enviada não pode ficar lá.
  useLayoutEffect(
    () => () => {
      setCurrentPassword("");
      setNewPassword("");
    },
    [],
  );

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setSaved(false);
    try {
      await api<void>("/auth/change-password", {
        method: "POST",
        body: { current_password: currentPassword, new_password: newPassword },
      });
      setCurrentPassword("");
      setNewPassword("");
      setSaved(true);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <div className="max-w-md">
      <PageTitle title="Conta" />
      <Card title="Trocar senha">
        <form onSubmit={submit} className="space-y-4">
          <Field label="Senha atual">
            <Input
              type="password"
              autoComplete="current-password"
              required
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
            />
          </Field>
          <Field label="Nova senha" hint="Mínimo de 12 caracteres. As outras sessões serão encerradas.">
            <Input
              type="password"
              autoComplete="new-password"
              required
              minLength={12}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
            />
          </Field>
          <ErrorMessage message={error} />
          {saved && (
            <p role="status" className="text-sm text-up">
              Senha alterada.
            </p>
          )}
          <Button type="submit">Salvar</Button>
        </form>
      </Card>
    </div>
  );
}
