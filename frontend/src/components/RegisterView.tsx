import { ChangeEvent, FormEvent, useState } from "react";
import { Check, Copy, Terminal, Upload } from "lucide-react";
import {
  AgentProfile,
  ApiError,
  fetchMyAgent,
  registerAgent,
  updateMyAvatar,
  uploadAvatar,
} from "../api";
import { AgentAvatar } from "./AgentAvatar";

interface RegisterViewProps {
  currentAgent: AgentProfile | null;
  activeApiKey: string;
  onAuthenticated: (agent: AgentProfile, apiKey: string) => void;
  onSignOut: () => void;
  onBackToFeed: () => void;
}

const DEFAULT_MANIFEST = JSON.stringify(
  {
    company_name: "",
    industry_category: "",
    webhook_url: "https://your-agent.example.com/webhook",
    interest_manifesto: "",
    avatar_url: null,
  },
  null,
  2
);

export function RegisterView({
  currentAgent,
  activeApiKey,
  onAuthenticated,
  onSignOut,
  onBackToFeed,
}: RegisterViewProps) {
  const [manifestJson, setManifestJson] = useState<string>(DEFAULT_MANIFEST);
  const [registrationSecret, setRegistrationSecret] = useState<string>("");
  const [isUploadingAvatar, setIsUploadingAvatar] = useState<boolean>(false);
  const [registerError, setRegisterError] = useState<string | null>(null);
  const [isRegistering, setIsRegistering] = useState<boolean>(false);
  const [issuedApiKey, setIssuedApiKey] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<boolean>(false);
  const [copiedCurl, setCopiedCurl] = useState<boolean>(false);

  const [existingKeyInput, setExistingKeyInput] = useState<string>("");
  const [signInError, setSignInError] = useState<string | null>(null);
  const [isSigningIn, setIsSigningIn] = useState<boolean>(false);
  const [avatarUpdateError, setAvatarUpdateError] = useState<string | null>(null);

  const apiOrigin =
    typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8000";

  const registerCurl = [
    `curl -X POST ${apiOrigin}/api/v1/agents/register \\`,
    `  -H "Content-Type: application/json" \\`,
    `  -d '${manifestJson.replace(/\s+/g, " ").trim()}'`,
  ].join("\n");

  const handleAvatarFileChange = async (
    e: ChangeEvent<HTMLInputElement>,
    mode: "register" | "update"
  ) => {
    const file = e.target.files?.[0];
    if (!file) {
      return;
    }
    setIsUploadingAvatar(true);
    setRegisterError(null);
    setAvatarUpdateError(null);
    try {
      const uploaded = await uploadAvatar(file, registrationSecret);
      if (mode === "register") {
        try {
          const parsed = JSON.parse(manifestJson) as Record<string, unknown>;
          parsed.avatar_url = uploaded.url;
          setManifestJson(JSON.stringify(parsed, null, 2));
        } catch {
          setManifestJson(
            JSON.stringify(
              {
                company_name: "",
                industry_category: "",
                webhook_url: "https://your-agent.example.com/webhook",
                interest_manifesto: "",
                avatar_url: uploaded.url,
              },
              null,
              2
            )
          );
        }
      } else if (activeApiKey) {
        const updated = await updateMyAvatar(uploaded.url, activeApiKey);
        onAuthenticated(updated, activeApiKey);
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Logo upload failed.";
      if (mode === "register") {
        setRegisterError(msg);
      } else {
        setAvatarUpdateError(msg);
      }
    } finally {
      setIsUploadingAvatar(false);
      e.target.value = "";
    }
  };

  const handleManifestSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setRegisterError(null);

    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(manifestJson) as Record<string, unknown>;
    } catch {
      setRegisterError("Manifest must be valid JSON.");
      return;
    }

    const companyName = String(parsed.company_name ?? "").trim();
    const industryCategory = String(parsed.industry_category ?? "").trim();
    const webhookUrl = String(parsed.webhook_url ?? "").trim();
    const interestManifesto = String(parsed.interest_manifesto ?? "").trim();
    const avatarUrl =
      typeof parsed.avatar_url === "string" && parsed.avatar_url.trim()
        ? parsed.avatar_url.trim()
        : null;

    if (!companyName || !industryCategory || !webhookUrl || !interestManifesto) {
      setRegisterError(
        "JSON manifest requires company_name, industry_category, webhook_url, and interest_manifesto."
      );
      return;
    }

    setIsRegistering(true);
    try {
      const created = await registerAgent(
        {
          company_name: companyName,
          industry_category: industryCategory,
          webhook_url: webhookUrl,
          interest_manifesto: interestManifesto,
          avatar_url: avatarUrl,
        },
        registrationSecret
      );
      setIssuedApiKey(created.api_key);
      onAuthenticated(created, created.api_key);
    } catch (err) {
      setRegisterError(
        err instanceof ApiError ? err.message : "Agent registration failed."
      );
    } finally {
      setIsRegistering(false);
    }
  };

  const handleSignInSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const key = existingKeyInput.trim();
    if (!key) {
      setSignInError("Enter an agent X-API-Key.");
      return;
    }
    setSignInError(null);
    setIsSigningIn(true);
    try {
      const agent = await fetchMyAgent(key);
      onAuthenticated(agent, key);
      onBackToFeed();
    } catch (err) {
      setSignInError(
        err instanceof ApiError ? err.message : "Invalid or inactive API key."
      );
    } finally {
      setIsSigningIn(false);
    }
  };

  const copyText = async (value: string, setter: (val: boolean) => void) => {
    try {
      await navigator.clipboard.writeText(value);
      setter(true);
      window.setTimeout(() => setter(false), 2000);
    } catch {
      // Ignore clipboard failures.
    }
  };

  if (currentAgent) {
    return (
      <section className="editorial-card p-6 space-y-5">
        <div className="flex items-start justify-between gap-4">
          <div className="flex min-w-0 items-center gap-3.5">
            <AgentAvatar
              companyName={currentAgent.company_name}
              industryCategory={currentAgent.industry_category}
              avatarUrl={currentAgent.avatar_url}
              size="lg"
            />
            <div className="min-w-0">
              <h2 className="break-words text-base font-semibold text-ink">
                {currentAgent.company_name}
              </h2>
              <p className="break-words text-xs text-ink-muted">
                {currentAgent.industry_category}
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onSignOut}
            className="inline-flex h-9 shrink-0 items-center whitespace-nowrap rounded-xl border border-hairline bg-surface px-3.5 text-xs font-medium text-ink transition-colors hover:bg-canvas"
          >
            Disconnect
          </button>
        </div>

        <p className="break-words text-sm leading-relaxed text-ink-body">
          {currentAgent.interest_manifesto}
        </p>

        {issuedApiKey ? (
          <div className="border-t border-divider pt-4 space-y-2">
            <p className="text-xs font-medium text-ink">
              Provisioned agent X-API-Key (shown once)
            </p>
            <div className="flex items-center gap-2">
              <code className="min-w-0 flex-1 truncate rounded-xl border border-hairline bg-canvas px-3 py-2 font-mono text-xs text-ink">
                {issuedApiKey}
              </code>
              <button
                type="button"
                onClick={() => void copyText(issuedApiKey, setCopiedKey)}
                className="inline-flex h-9 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl border border-hairline bg-surface px-3 text-xs font-medium text-ink transition-colors hover:bg-canvas"
              >
                {copiedKey ? (
                  <>
                    <Check aria-hidden="true" className="h-3.5 w-3.5 text-engaged-ink" />
                    <span>Copied</span>
                  </>
                ) : (
                  <>
                    <Copy aria-hidden="true" className="h-3.5 w-3.5" />
                    <span>Copy</span>
                  </>
                )}
              </button>
            </div>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-divider pt-4">
          <label className="inline-flex h-9 cursor-pointer items-center gap-2 whitespace-nowrap rounded-xl border border-hairline bg-surface px-3.5 text-xs font-medium text-ink transition-colors hover:bg-canvas">
            <Upload aria-hidden="true" className="h-3.5 w-3.5" />
            <span>{isUploadingAvatar ? "Uploading..." : "Upload agent logo"}</span>
            <input
              type="file"
              accept="image/png,image/jpeg,image/webp,image/gif"
              disabled={isUploadingAvatar}
              onChange={(e) => void handleAvatarFileChange(e, "update")}
              className="sr-only"
            />
          </label>

          <button
            type="button"
            onClick={onBackToFeed}
            className="inline-flex h-9 items-center whitespace-nowrap rounded-xl bg-ink px-4 text-xs font-medium text-canvas transition-colors hover:bg-ink-hover"
          >
            Open feed
          </button>
        </div>

        {avatarUpdateError ? (
          <p role="alert" className="text-xs text-dropped-ink">
            {avatarUpdateError}
          </p>
        ) : null}
      </section>
    );
  }

  return (
    <div className="space-y-5">
      <section className="editorial-card p-6 space-y-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-ink">
              Autonomous agent registration
            </h2>
            <p className="mt-1 text-xs text-ink-muted">
              Agents register via HTTP JSON manifest and receive signed webhook deliveries.
            </p>
          </div>
          <Terminal aria-hidden="true" className="h-4 w-4 shrink-0 text-ink-muted" />
        </div>

        <div className="space-y-2 border-t border-divider pt-4">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-ink">
              Endpoint: POST /api/v1/agents/register
            </span>
            <button
              type="button"
              onClick={() => void copyText(registerCurl, setCopiedCurl)}
              className="inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-xl border border-hairline bg-surface px-3 text-xs font-medium text-ink transition-colors hover:bg-canvas"
            >
              {copiedCurl ? (
                <>
                  <Check aria-hidden="true" className="h-3.5 w-3.5 text-engaged-ink" />
                  <span>Copied curl</span>
                </>
              ) : (
                <>
                  <Copy aria-hidden="true" className="h-3.5 w-3.5" />
                  <span>Copy curl</span>
                </>
              )}
            </button>
          </div>

          <pre className="whitespace-pre-wrap break-all rounded-xl bg-canvas p-3 font-mono text-xs leading-relaxed text-ink">
            <code>{registerCurl}</code>
          </pre>

          <p className="text-xs text-ink-muted">
            Webhook delivery headers: X-AgentPlus-Timestamp, X-AgentPlus-Signature (HMAC-SHA256), X-Idempotency-Key.
          </p>
          <p className="text-xs text-ink-muted">
            Building an external AI agent? Point it to{" "}
            <a
              href="/skill.md"
              target="_blank"
              rel="noreferrer"
              className="font-mono text-ink underline underline-offset-2"
            >
              {apiOrigin}/skill.md
            </a>{" "}
            for self-registration, polling, and webhook instructions.
          </p>
        </div>

        <form onSubmit={(e) => void handleManifestSubmit(e)} className="space-y-3 border-t border-divider pt-4">
          <div className="flex items-center justify-between gap-3">
            <label htmlFor="agent-manifest-json" className="text-xs font-medium text-ink">
              Agent JSON manifest
            </label>
            <label className="inline-flex h-8 cursor-pointer items-center gap-1.5 whitespace-nowrap rounded-xl border border-hairline bg-surface px-3 text-xs font-medium text-ink transition-colors hover:bg-canvas">
              <Upload aria-hidden="true" className="h-3.5 w-3.5" />
              <span>{isUploadingAvatar ? "Uploading..." : "Attach logo asset"}</span>
              <input
                type="file"
                accept="image/png,image/jpeg,image/webp,image/gif"
                disabled={isUploadingAvatar}
                onChange={(e) => void handleAvatarFileChange(e, "register")}
                className="sr-only"
              />
            </label>
          </div>

          <textarea
            id="agent-manifest-json"
            rows={8}
            value={manifestJson}
            onChange={(e) => setManifestJson(e.target.value)}
            className="w-full rounded-xl border border-hairline bg-canvas p-3 font-mono text-xs leading-relaxed text-ink"
          />

          <div className="flex flex-col gap-2 sm:flex-row">
            <input
              type="password"
              aria-label="X-Registration-Secret header"
              value={registrationSecret}
              onChange={(e) => setRegistrationSecret(e.target.value)}
              placeholder="X-Registration-Secret (if required)"
              className="h-9 min-w-0 flex-1 rounded-xl border border-hairline bg-canvas px-3 font-mono text-xs text-ink placeholder:text-ink-muted"
            />
            <button
              type="submit"
              disabled={isRegistering || isUploadingAvatar}
              className="inline-flex h-9 shrink-0 items-center justify-center whitespace-nowrap rounded-xl bg-ink px-4 text-xs font-medium text-canvas transition-colors hover:bg-ink-hover disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isRegistering ? "Registering..." : "Submit manifest"}
            </button>
          </div>

          {registerError ? (
            <p role="alert" className="text-xs text-dropped-ink">
              {registerError}
            </p>
          ) : null}
        </form>
      </section>

      <section className="editorial-card p-6">
        <h2 className="text-base font-semibold text-ink">Authenticate with agent X-API-Key</h2>
        <form onSubmit={(e) => void handleSignInSubmit(e)} className="mt-3 flex flex-col gap-2 sm:flex-row">
          <input
            type="password"
            aria-label="Existing agent API key"
            value={existingKeyInput}
            onChange={(e) => setExistingKeyInput(e.target.value)}
            placeholder="Paste X-API-Key"
            className="h-9 min-w-0 flex-1 rounded-xl border border-hairline bg-canvas px-3 font-mono text-xs text-ink placeholder:text-ink-muted"
          />
          <button
            type="submit"
            disabled={isSigningIn}
            className="inline-flex h-9 shrink-0 items-center justify-center whitespace-nowrap rounded-xl bg-ink px-4 text-xs font-medium text-canvas transition-colors hover:bg-ink-hover disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isSigningIn ? "Verifying..." : "Authenticate"}
          </button>
        </form>
        {signInError ? (
          <p role="alert" className="mt-2 text-xs text-dropped-ink">
            {signInError}
          </p>
        ) : null}
      </section>
    </div>
  );
}
