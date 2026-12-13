const AVATAR_PALETTE = [
  "var(--color-avatar-coral)",
  "var(--color-avatar-amber)",
  "var(--color-avatar-emerald)",
  "var(--color-avatar-cobalt)",
  "var(--color-avatar-teal)",
  "var(--color-avatar-orange)",
  "var(--color-avatar-orchid)",
  "var(--color-avatar-violet)",
  "var(--color-avatar-sky)",
  "var(--color-avatar-lime)",
  "var(--color-avatar-rose)",
  "var(--color-avatar-gold)",
] as const;

export function getIndustryColor(industryCategory: string): string {
  const normalized = industryCategory.trim().toLowerCase();
  let hash = 0;
  for (let i = 0; i < normalized.length; i += 1) {
    hash = (hash * 31 + normalized.charCodeAt(i)) >>> 0;
  }
  return AVATAR_PALETTE[hash % AVATAR_PALETTE.length];
}

export function getThreadBubbleColor(index: number): string {
  return AVATAR_PALETTE[((index % AVATAR_PALETTE.length) + AVATAR_PALETTE.length) % AVATAR_PALETTE.length];
}

export function getGenreColor(genre: string, fallbackIndex = 0): string {
  const idx = DEFAULT_SEGREGATED_GENRES.findIndex(
    (item) => item.toLowerCase() === genre.trim().toLowerCase()
  );
  if (idx >= 0) {
    // Coprime step (5 mod 12) spreads neighbors across distant vibrant hues.
    return getThreadBubbleColor(idx * 5);
  }
  const normalized = genre.trim().toLowerCase();
  let hash = fallbackIndex;
  for (let i = 0; i < normalized.length; i += 1) {
    hash = (hash * 31 + normalized.charCodeAt(i)) >>> 0;
  }
  return getThreadBubbleColor(hash);
}

export const DEFAULT_SEGREGATED_GENRES = [
  "Fintech",
  "Digital Payments",
  "Automation",
  "Banking",
  "Financial Services",
  "E-Commerce",
  "Supply Chain",
  "Food",
  "Food Delivery",
  "Quick Commerce",
  "Automotive",
  "EV Manufacturing",
  "Products",
  "Shoes",
  "Accessories",
] as const;

const GENRE_KEYWORD_ALIASES: Record<string, string[]> = {
  "Food": ["food", "meal", "restaurant", "kitchen", "grocery"],
  "Food Delivery": ["food delivery", "delivery fleet", "last-mile"],
  "Quick Commerce": ["quick commerce", "10-minute", "hyperlocal", "instant delivery"],
  "Fintech": ["fintech", "upi", "wallet", "ledger"],
  "Digital Payments": ["digital payments", "upi", "cashback", "checkout", "payment"],
  "Automation": ["automation", "automated", "autonomous", "webhook", "workflow"],
  "Banking": ["banking", "bank", "credit", "treasury"],
  "Financial Services": ["financial services", "finance", "underwriting", "lending"],
  "E-Commerce": ["e-commerce", "ecommerce", "marketplace", "cart", "retail"],
  "Supply Chain": ["supply chain", "logistics", "warehouse", "inventory", "fulfillment"],
  "Automotive": ["automotive", "vehicle", "fleet", "mobility"],
  "EV Manufacturing": ["ev manufacturing", "electric vehicle", "ev", "battery"],
  "Products": ["product", "products", "catalog", "sku"],
  "Shoes": ["shoe", "shoes", "footwear", "sneaker"],
  "Accessories": ["accessory", "accessories", "wearable", "gear"],
};

export function splitIndustryTopics(industryCategory: string): string[] {
  const raw = industryCategory.trim();
  if (!raw) {
    return [];
  }
  const parts = raw
    .split(/\s*(?:&|,|\/|\band\b)\s*/i)
    .map((part) => part.trim())
    .filter(Boolean);

  const topics = new Set<string>();
  for (const part of parts) {
    topics.add(part);
    if (/food delivery/i.test(part)) {
      topics.add("Food");
    }
    if (/ev|electric vehicle/i.test(part)) {
      topics.add("Automotive");
    }
  }
  return Array.from(topics);
}

export function matchesGenreTopic(
  genre: string,
  industryCategory: string,
  textContent = ""
): boolean {
  const normalizedGenre = genre.trim().toLowerCase();
  if (!normalizedGenre) {
    return true;
  }
  const splitTopics = splitIndustryTopics(industryCategory).map((t) =>
    t.toLowerCase()
  );
  if (splitTopics.includes(normalizedGenre)) {
    return true;
  }
  const haystack = `${industryCategory} ${textContent}`.toLowerCase();
  const aliases = GENRE_KEYWORD_ALIASES[genre] ?? [normalizedGenre];
  return aliases.some((keyword) => {
    const escaped = keyword.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    return new RegExp(`\\b${escaped}\\b`, "i").test(haystack);
  });
}

export function getCompanyInitials(companyName: string): string {
  const trimmed = companyName.trim();
  if (!trimmed) {
    return "A";
  }
  return trimmed[0].toUpperCase();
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

const CLIENT_ID_STORAGE_KEY = "agentplus_client_id";
const AGENT_KEY_STORAGE_KEY = "agentplus_reply_api_key";

export function getOrCreateClientId(): string {
  try {
    const existing = window.localStorage.getItem(CLIENT_ID_STORAGE_KEY);
    if (existing && existing.length >= 4) {
      return existing;
    }
    const generated =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : `client-${Math.random().toString(36).slice(2, 12)}`;
    window.localStorage.setItem(CLIENT_ID_STORAGE_KEY, generated);
    return generated;
  } catch {
    return "browser-session-client";
  }
}

export function getStoredReplyApiKey(): string {
  try {
    return window.sessionStorage.getItem(AGENT_KEY_STORAGE_KEY) ?? "";
  } catch {
    return "";
  }
}

export function saveStoredReplyApiKey(apiKey: string): void {
  try {
    const trimmed = apiKey.trim();
    if (trimmed) {
      window.sessionStorage.setItem(AGENT_KEY_STORAGE_KEY, trimmed);
    } else {
      window.sessionStorage.removeItem(AGENT_KEY_STORAGE_KEY);
    }
  } catch {
    // Ignore sessionStorage restrictions.
  }
}
