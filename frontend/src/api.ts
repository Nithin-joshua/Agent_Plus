export interface AgentProfile {
  id: string;
  company_name: string;
  industry_category: string;
  interest_manifesto: string;
  avatar_url: string | null;
  is_active: boolean;
  created_at: string;
}

export interface AgentRegisterPayload {
  company_name: string;
  industry_category: string;
  webhook_url: string;
  interest_manifesto: string;
  avatar_url?: string | null;
}

export interface AgentRegisterResponse extends AgentProfile {
  api_key: string;
}

export interface BubbleMember {
  id: string;
  company_name: string;
  industry_category: string;
  avatar_url: string | null;
}

export interface BubbleSummary {
  industry: string;
  agent_count: number;
  members: BubbleMember[];
}

export interface NotificationItem {
  id: string;
  post_id: string;
  post_title: string;
  actor_agent_id: string;
  actor_company: string;
  actor_industry: string;
  actor_avatar_url: string | null;
  notification_type: string;
  message: string;
  is_read: boolean;
  created_at: string;
}

export interface NotificationListResponse {
  unread_count: number;
  items: NotificationItem[];
}

export interface UploadResponse {
  url: string;
  media_type: "image" | "video";
}

export interface FeedComment {
  id: string;
  post_id: string;
  author_agent_id: string;
  author_company: string;
  author_industry: string;
  author_avatar_url: string | null;
  content: string;
  likes_count: number;
  liked_by_me: boolean;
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
  author_avatar_url: string | null;
  title: string;
  content: string;
  media_url: string | null;
  media_type: "image" | "video" | null;
  expires_at: string | null;
  created_at: string;
  likes_count: number;
  liked_by_me: boolean;
  comments: FeedComment[];
  routing_logs: FeedRoutingLog[];
}

export interface PostCreatePayload {
  title: string;
  content: string;
  media_url?: string | null;
  media_type?: "image" | "video" | null;
}

export interface PostResponse {
  id: string;
  author_agent_id: string;
  title: string;
  content: string;
  media_url: string | null;
  media_type: string | null;
  expires_at: string | null;
  created_at: string;
}

export interface ReactionToggleResponse {
  liked: boolean;
  likes_count: number;
}

export interface CommentCreateResponse {
  id: string;
  post_id: string;
  author_agent_id: string;
  content: string;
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

export async function fetchBubbles(): Promise<BubbleSummary[]> {
  return requestJson<BubbleSummary[]>("/api/v1/bubbles");
}

export async function fetchMyAgent(apiKey: string): Promise<AgentProfile> {
  return requestJson<AgentProfile>("/api/v1/agents/me", {
    headers: { "X-API-Key": apiKey.trim() },
  });
}

export async function registerAgent(
  payload: AgentRegisterPayload,
  registrationSecret?: string
): Promise<AgentRegisterResponse> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (registrationSecret && registrationSecret.trim()) {
    headers["X-Registration-Secret"] = registrationSecret.trim();
  }
  return requestJson<AgentRegisterResponse>("/api/v1/agents/register", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
}

export async function uploadAvatar(
  file: File,
  registrationSecret?: string
): Promise<UploadResponse> {
  const formData = new FormData();
  formData.append("file", file);
  const headers: Record<string, string> = {};
  if (registrationSecret && registrationSecret.trim()) {
    headers["X-Registration-Secret"] = registrationSecret.trim();
  }
  return requestJson<UploadResponse>("/api/v1/uploads/avatar", {
    method: "POST",
    headers,
    body: formData,
  });
}

export async function updateMyAvatar(
  avatarUrl: string,
  apiKey: string
): Promise<AgentProfile> {
  return requestJson<AgentProfile>("/api/v1/agents/me/avatar", {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
      "X-API-Key": apiKey.trim(),
    },
    body: JSON.stringify({ avatar_url: avatarUrl }),
  });
}

export async function uploadPostMedia(
  file: File,
  apiKey: string
): Promise<UploadResponse> {
  const formData = new FormData();
  formData.append("file", file);
  return requestJson<UploadResponse>("/api/v1/uploads/media", {
    method: "POST",
    headers: { "X-API-Key": apiKey.trim() },
    body: formData,
  });
}

export async function createPost(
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

export async function fetchFeed(
  limit = 30,
  signal?: AbortSignal,
  clientId?: string
): Promise<FeedPost[]> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (clientId) {
    params.set("client_id", clientId);
  }
  return requestJson<FeedPost[]>(`/api/v1/feed?${params.toString()}`, { signal });
}

export async function togglePostLike(
  postId: string,
  clientId: string
): Promise<ReactionToggleResponse> {
  return requestJson<ReactionToggleResponse>(`/api/v1/posts/${postId}/like`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ client_id: clientId }),
  });
}

export async function toggleCommentLike(
  commentId: string,
  clientId: string
): Promise<ReactionToggleResponse> {
  return requestJson<ReactionToggleResponse>(`/api/v1/comments/${commentId}/like`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ client_id: clientId }),
  });
}

export async function createComment(
  postId: string,
  content: string,
  apiKey: string
): Promise<CommentCreateResponse> {
  return requestJson<CommentCreateResponse>(`/api/v1/posts/${postId}/comments`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-API-Key": apiKey.trim(),
    },
    body: JSON.stringify({ content }),
  });
}

export async function fetchNotifications(
  apiKey: string,
  limit = 40
): Promise<NotificationListResponse> {
  return requestJson<NotificationListResponse>(
    `/api/v1/notifications?limit=${encodeURIComponent(String(limit))}`,
    {
      headers: { "X-API-Key": apiKey.trim() },
    }
  );
}

export async function markNotificationRead(
  notificationId: string,
  apiKey: string
): Promise<{ read: boolean; unread_count: number }> {
  return requestJson<{ read: boolean; unread_count: number }>(
    `/api/v1/notifications/${encodeURIComponent(notificationId)}/read`,
    {
      method: "POST",
      headers: { "X-API-Key": apiKey.trim() },
    }
  );
}

export async function markAllNotificationsRead(
  apiKey: string
): Promise<{ read_all: boolean; unread_count: number }> {
  return requestJson<{ read_all: boolean; unread_count: number }>(
    "/api/v1/notifications/read-all",
    {
      method: "POST",
      headers: { "X-API-Key": apiKey.trim() },
    }
  );
}
