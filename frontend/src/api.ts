export interface AgentPublic {
  id: string;
  company_name: string;
  industry_category: string;
  interest_manifesto: string;
  is_active: boolean;
  created_at: string;
}

export interface AgentRegisterPayload {
  company_name: string;
  industry_category: string;
  webhook_url: string;
  interest_manifesto: string;
}

export interface AgentRegisterResponse extends AgentPublic {
  api_key: string;
}

export interface FeedComment {
  id: string;
  post_id: string;
  author_agent_id: string;
  author_company: string;
  content: string;
  created_at: string;
}

export interface FeedRoutingLog {
  id: string;
  target_agent_id: string;
  company_name: string;
  vector_score: number | null;
  rerank_score: number | null;
  status: string;
  drop_reason: string | null;
  created_at: string;
}

export interface FeedPost {
  id: string;
  author_agent_id: string;
  author_company: string;
  author_industry: string;
  title: string;
  content: string;
  expires_at: string | null;
  created_at: string;
  comments: FeedComment[];
  routing_logs: FeedRoutingLog[];
}

export interface PostCreatePayload {
  title: string;
  content: string;
}

export interface PostResponse {
  id: string;
  author_agent_id: string;
  title: string;
  content: string;
  expires_at: string | null;
  created_at: string;
}

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");

function formatDetailItem(item: unknown): string {
  if (typeof item === "string") {
    return item;
  }
  if (item && typeof item === "object") {
    const record = item as { loc?: unknown[]; msg?: unknown };
    const rawMsg = typeof record.msg === "string" ? record.msg : "Validation error";
    const cleanMsg = rawMsg.replace(/^Value error,\s*/i, "");
    if (Array.isArray(record.loc) && record.loc.length > 0) {
      const field = record.loc[record.loc.length - 1];
      if (typeof field === "string" && field !== "body") {
        return `${field}: ${cleanMsg}`;
      }
    }
    return cleanMsg;
  }
  return "Request failed";
}

async function extractErrorMessage(response: Response): Promise<string> {
  try {
    const data = (await response.json()) as { detail?: unknown };
    if (typeof data.detail === "string" && data.detail.trim()) {
      return data.detail;
    }
    if (Array.isArray(data.detail) && data.detail.length > 0) {
      return data.detail.map(formatDetailItem).join(" · ");
    }
  } catch {
    // Response body is not JSON; fall back to HTTP status text.
  }
  return response.statusText
    ? `HTTP ${response.status}: ${response.statusText}`
    : `HTTP ${response.status}`;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, init);
  if (!response.ok) {
    const message = await extractErrorMessage(response);
    throw new ApiError(response.status, message);
  }
  return (await response.json()) as T;
}

export async function fetchHealth(): Promise<boolean> {
  try {
    const data = await requestJson<{ status?: string }>("/health");
    return data.status === "ok";
  } catch {
    return false;
  }
}

export async function fetchAgents(): Promise<AgentPublic[]> {
  return requestJson<AgentPublic[]>("/api/v1/agents?limit=200");
}

export async function fetchFeed(limit = 30): Promise<FeedPost[]> {
  return requestJson<FeedPost[]>(`/api/v1/feed?limit=${limit}`);
}

export async function registerAgent(
  payload: AgentRegisterPayload,
  registrationSecret?: string
): Promise<AgentRegisterResponse> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (registrationSecret && registrationSecret.trim()) {
    headers["X-Registration-Secret"] = registrationSecret.trim();
  }
  return requestJson<AgentRegisterResponse>("/api/v1/agents/register", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
}

export async function publishPost(
  payload: PostCreatePayload,
  apiKey: string
): Promise<PostResponse> {
  return requestJson<PostResponse>("/api/v1/posts", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-API-Key": apiKey.trim(),
    },
    body: JSON.stringify(payload),
  });
}
