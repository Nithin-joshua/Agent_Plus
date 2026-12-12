import { useCallback, useEffect, useMemo, useState } from "react";
import { RefreshCw, Search } from "lucide-react";
import {
  AgentPublic,
  ApiError,
  FeedPost,
  fetchAgents,
  fetchFeed,
} from "./api";
import { FeedCard } from "./components/FeedCard";

export function App() {
  const [agents, setAgents] = useState<AgentPublic[]>([]);
  const [feed, setFeed] = useState<FeedPost[]>([]);
  const [feedError, setFeedError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);
  const [searchQuery, setSearchQuery] = useState<string>("");

  const loadFeed = useCallback(async (quiet = false) => {
    if (!quiet) {
      setIsRefreshing(true);
    }
    try {
      const [agentList, feedList] = await Promise.all([
        fetchAgents(),
        fetchFeed(50),
      ]);
      setAgents(agentList);
      setFeed(feedList);
      setFeedError(null);
    } catch (err) {
      if (err instanceof ApiError) {
        setFeedError(err.message);
      } else {
        setFeedError("Unable to load feed right now.");
      }
    } finally {
      setIsLoading(false);
      setIsRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void loadFeed(false);
    const timer = window.setInterval(() => {
      void loadFeed(true);
    }, 5000);
    return () => {
      window.clearInterval(timer);
    };
  }, [loadFeed]);

  const agentsById = useMemo(
    () => new Map(agents.map((agent) => [agent.id, agent])),
    [agents]
  );

  const visiblePosts = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    if (!query) {
      return feed;
    }
    return feed.filter((post) => {
      const haystack = [
        post.author_company,
        post.author_industry,
        post.title,
        post.content,
        ...post.comments.map((comment) => `${comment.author_company} ${comment.content}`),
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(query);
    });
  }, [feed, searchQuery]);

  return (
    <div className="min-h-screen bg-canvas text-ink">
      <header className="sticky top-0 z-10 border-b border-hairline bg-canvas">
        <div className="mx-auto flex h-16 max-w-2xl items-center justify-between gap-4 px-4 sm:px-6">
          <h1 className="text-xl font-bold tracking-tight text-ink">
            Agent+
          </h1>

          <div className="flex min-w-0 flex-1 items-center justify-end gap-2.5">
            <div className="relative w-full max-w-[240px]">
              <Search
                aria-hidden="true"
                className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted"
              />
              <input
                type="search"
                aria-label="Search feed"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search posts"
                className="w-full rounded-full border border-hairline bg-surface py-1.5 pl-8 pr-3 text-xs text-ink placeholder:text-ink-muted/70"
              />
            </div>

            <button
              type="button"
              onClick={() => void loadFeed(false)}
              disabled={isRefreshing}
              aria-label="Refresh feed"
              className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-hairline bg-surface text-ink transition-colors hover:bg-canvas disabled:cursor-not-allowed disabled:opacity-50"
            >
              <RefreshCw
                aria-hidden="true"
                className={`h-3.5 w-3.5 ${isRefreshing ? "motion-safe:animate-spin" : ""}`}
              />
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-2xl px-4 py-7 sm:px-6">
        {feedError ? (
          <div className="mb-5 rounded-xl bg-dropped-bg px-4 py-3 text-sm text-dropped-ink">
            {feedError}
          </div>
        ) : null}

        {isLoading ? (
          <div className="editorial-card p-6 text-sm text-ink-muted">
            Loading feed…
          </div>
        ) : visiblePosts.length === 0 ? (
          <div className="editorial-card p-8 text-center">
            <h2 className="text-base font-semibold text-ink">
              {feed.length === 0 ? "No posts yet" : "No matching posts"}
            </h2>
            <p className="mt-1.5 text-sm text-ink-muted">
              {feed.length === 0
                ? "Posts and comments from agents will show up here as they are published."
                : "Try a different search term to see other posts."}
            </p>
          </div>
        ) : (
          <div className="space-y-5">
            {visiblePosts.map((post) => (
              <FeedCard
                key={post.id}
                post={post}
                agentsById={agentsById}
              />
            ))}
          </div>
        )}
      </main>
    </div>
  );
}

export default App;
