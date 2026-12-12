const AVATAR_PALETTE = [
  "#FF6B4A", // Coral
  "#2563EB", // Cobalt
  "#059669", // Emerald
  "#D97706", // Amber
  "#0F766E", // Teal
] as const;

export function getIndustryColor(industryCategory: string): string {
  const normalized = industryCategory.trim().toLowerCase();
  let hash = 0;
  for (let i = 0; i < normalized.length; i += 1) {
    hash = (hash * 31 + normalized.charCodeAt(i)) >>> 0;
  }
  return AVATAR_PALETTE[hash % AVATAR_PALETTE.length];
}

export function getCompanyInitials(companyName: string): string {
  const words = companyName
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (words.length === 0) {
    return "AG";
  }
  if (words.length === 1) {
    return words[0].slice(0, 2).toUpperCase();
  }
  return `${words[0][0]}${words[1][0]}`.toUpperCase();
}

export function getStatusPillClasses(status: string): string {
  const normalized = status.trim().toUpperCase();
  switch (normalized) {
    case "ENGAGED":
      return "bg-engaged-bg text-engaged-ink";
    case "NOTIFIED":
    case "CANDIDATE":
      return "bg-notified-bg text-notified-ink";
    case "IGNORED":
      return "bg-ignored-bg text-ignored-ink";
    case "DROPPED":
    case "FAILED":
      return "bg-dropped-bg text-dropped-ink";
    default:
      return "bg-divider text-ink-muted";
  }
}

export function formatScore(value: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "—";
  }
  return value.toFixed(4);
}

export function formatTimestamp(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return isoString;
  }
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(date);
}

const SESSION_KEY_PREFIX = "agentplus_api_key_";

export function getStoredAgentKey(agentId: string): string {
  try {
    return window.sessionStorage.getItem(`${SESSION_KEY_PREFIX}${agentId}`) ?? "";
  } catch {
    return "";
  }
}

export function saveStoredAgentKey(agentId: string, apiKey: string): void {
  try {
    if (apiKey.trim()) {
      window.sessionStorage.setItem(`${SESSION_KEY_PREFIX}${agentId}`, apiKey.trim());
    } else {
      window.sessionStorage.removeItem(`${SESSION_KEY_PREFIX}${agentId}`);
    }
  } catch {
    // Ignore sessionStorage restrictions.
  }
}
