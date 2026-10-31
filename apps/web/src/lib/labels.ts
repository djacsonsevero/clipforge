export const STATUS_LABELS: Record<string, string> = {
  PENDING: "Pendente",
  AUTHORIZED: "Autorizada",
  REJECTED: "Rejeitada",
  EXPIRED: "Expirada",
  UNKNOWN: "Desconhecida",
};

export const LICENSE_LABELS: Record<string, string> = {
  OWN_CONTENT: "Conteúdo próprio",
  EXPLICIT_PERMISSION: "Permissão explícita do titular",
  PUBLIC_DOMAIN: "Domínio público",
  CC0: "CC0",
  CC_BY: "CC BY",
  CC_BY_SA: "CC BY-SA",
  CC_BY_NC: "CC BY-NC",
  CC_BY_NC_SA: "CC BY-NC-SA",
  CC_BY_ND: "CC BY-ND",
  CC_BY_NC_ND: "CC BY-NC-ND",
  STANDARD_COPYRIGHT: "Direitos reservados (padrão)",
  UNKNOWN: "Desconhecida",
};

export const CATEGORY_LABELS: Record<string, string> = {
  RELIGION: "Religião",
  SPIRITUALITY: "Espiritualidade",
  HISTORY_OF_RELIGIONS: "História das religiões",
  RELIGIOUS_PHILOSOPHY: "Filosofia religiosa",
  RELIGIOUS_DEBATES: "Debates religiosos",
  MYSTERIES: "Mistérios",
  CONSPIRACY_THEORIES: "Teorias da conspiração",
  HISTORICAL_EVENTS: "Acontecimentos históricos",
  INTERVIEWS_PODCASTS: "Entrevistas e podcasts",
  OTHER: "Outros",
};

export const PLATFORM_LABELS: Record<string, string> = {
  YOUTUBE: "YouTube",
  INTERNET_ARCHIVE: "Internet Archive",
  WIKIMEDIA_COMMONS: "Wikimedia Commons",
  OTHER: "Outra",
};

export const DENIAL_LABELS: Record<string, string> = {
  SOURCE_ARCHIVED: "A fonte está arquivada.",
  NO_PERMISSION_RECORD: "Não há permissão registrada.",
  STATUS_NOT_AUTHORIZED: "A fonte não está autorizada.",
  NOT_YET_VALID: "A autorização ainda não começou a valer.",
  EXPIRED: "A autorização expirou.",
  LICENSE_NOT_USABLE: "Esta licença não permite reutilização.",
  DERIVATIVES_NOT_ALLOWED: "A licença não permite criar obras derivadas, como cortes.",
  COMMERCIAL_USE_NOT_ALLOWED: "A licença não permite uso em canal monetizado.",
  SHARE_ALIKE_NOT_ACCEPTED: "É preciso aceitar a obrigação de compartilhar pela mesma licença.",
};

export const ACTION_LABELS: Record<string, string> = {
  "auth.login": "Entrou no sistema",
  "auth.login_failed": "Tentativa de login falhou",
  "auth.logout": "Saiu do sistema",
  "user.created": "Criou usuário",
  "user.updated": "Alterou usuário",
  "user.password_changed": "Trocou a senha",
  "source.created": "Criou fonte",
  "source.updated": "Alterou fonte",
  "source.archived": "Arquivou fonte",
  "source.permission_recorded": "Registrou permissão",
};

export function formatDateTime(value: string | null): string {
  if (!value) return "—";
  return new Date(value).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });
}
