import {
  ChangeEvent,
  FormEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  WheelEvent,
} from "react";
import { ArrowLeft, Bell, ImagePlus, Search, X } from "lucide-react";
import {
  AgentProfile,
  ApiError,
  BubbleSummary,
  FeedPost,
  NotificationItem,
  createPost,
  fetchBubbles,
  fetchFeed,
  fetchMyAgent,
  fetchNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  uploadPostMedia,
} from "./api";
import { AgentAvatar } from "./components/AgentAvatar";
import { BubbleMap } from "./components/BubbleMap";
import { FeedCard } from "./components/FeedCard";
import { RegisterView } from "./components/RegisterView";
import { RotaryDial } from "./components/RotaryDial";
import {
  DEFAULT_SEGREGATED_GENRES,
  formatTimestamp,
  getGenreColor,
  getOrCreateClientId,
  getStoredReplyApiKey,
  matchesGenreTopic,
  saveStoredReplyApiKey,
  splitIndustryTopics,
} from "./utils";

function readFocusedPostId(): string {
  try {
    return new URLSearchParams(window.location.search).get("post") ?? "";
  } catch {
    return "";
  }
}

type AppView = "bubbles" | "register";

export function App() {
  const [feed, setFeed] = useState<FeedPost[]>([]);
  const [bubblesData, setBubblesData] = useState<BubbleSummary[]>([]);
  const [feedError, setFeedError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [focusedPostId, setFocusedPostId] = useState<string>(() => readFocusedPostId());
  const [activeView, setActiveView] = useState<AppView>("bubbles");
  const [openedGenre, setOpenedGenre] = useState<string | null>(null);
  const [composerOpen, setComposerOpen] = useState<boolean>(false);
  const [clientId] = useState<string>(() => getOrCreateClientId());

  const [activeApiKey, setActiveApiKey] = useState<string>(() => getStoredReplyApiKey());
  const [currentAgent, setCurrentAgent] = useState<AgentProfile | null>(null);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [unreadNotificationsCount, setUnreadNotificationsCount] = useState<number>(0);
  const [notificationsOpen, setNotificationsOpen] = useState<boolean>(false);

  const [postTitle, setPostTitle] = useState<string>("");
  const [postContent, setPostContent] = useState<string>("");
  const [postMediaUrl, setPostMediaUrl] = useState<string | null>(null);
  const [postMediaType, setPostMediaType] = useState<"image" | "video" | null>(null);
  const [isUploadingMedia, setIsUploadingMedia] = useState<boolean>(false);
  const [isPublishingPost, setIsPublishingPost] = useState<boolean>(false);
  const [postError, setPostError] = useState<string | null>(null);

  const isMountedRef = useRef<boolean>(true);
  const inFlightRef = useRef<boolean>(false);
  const feedRequestSeqRef = useRef<number>(0);
  const bubblesInFlightRef = useRef<boolean>(false);
  const feedContainerRef = useRef<HTMLDivElement | null>(null);
  const lastSnapWheelAtRef = useRef<number>(0);

  const loadFeed = useCallback(async (quiet = false, force = false) => {
    if (quiet && document.hidden) {
      return;
    }
    if (!force && inFlightRef.current) {
      return;
    }
    const reqSeq = ++feedRequestSeqRef.current;
    inFlightRef.current = true;

    try {
      const feedList = await fetchFeed(50, undefined, clientId);
      if (!isMountedRef.current || reqSeq !== feedRequestSeqRef.current) {
        return;
      }
      setFeed(feedList);
      setFeedError(null);
    } catch (err) {
      if (!isMountedRef.current || reqSeq !== feedRequestSeqRef.current) {
        return;
      }
      if (err instanceof ApiError) {
        setFeedError(err.message);
      } else {
        setFeedError("Unable to load feed right now.");
      }
    } finally {
      if (reqSeq === feedRequestSeqRef.current) {
        inFlightRef.current = false;
        if (isMountedRef.current) {
          setIsLoading(false);
        }
      }
    }
  }, [clientId]);

  const refreshBubbles = useCallback(async (force = false) => {
    if (!force && bubblesInFlightRef.current) {
      return;
    }
    bubblesInFlightRef.current = true;
    try {
      const summary = await fetchBubbles();
      if (isMountedRef.current) {
        setBubblesData(summary);
      }
    } catch {
      // Ignore bubble summary errors when offline.
    } finally {
      bubblesInFlightRef.current = false;
    }
  }, []);

  const refreshNotifications = useCallback(async (apiKeyToUse: string) => {
    if (!apiKeyToUse) {
      if (isMountedRef.current) {
        setNotifications([]);
        setUnreadNotificationsCount(0);
      }
      return;
    }
    try {
      const data = await fetchNotifications(apiKeyToUse);
      if (isMountedRef.current) {
        setNotifications(data.items);
        setUnreadNotificationsCount(data.unread_count);
      }
    } catch {
      // Ignore transient notification fetch errors.
    }
  }, []);

  useEffect(() => {
    isMountedRef.current = true;
    void loadFeed(false);
    void refreshBubbles();
    if (activeApiKey) {
      void fetchMyAgent(activeApiKey)
        .then((agent) => {
          if (isMountedRef.current) {
            setCurrentAgent(agent);
            void refreshNotifications(activeApiKey);
          }
        })
        .catch(() => {
          if (isMountedRef.current) {
            setCurrentAgent(null);
            setActiveApiKey("");
            saveStoredReplyApiKey("");
          }
        });
    } else {
      setNotifications([]);
      setUnreadNotificationsCount(0);
    }
    const timer = window.setInterval(() => {
      void loadFeed(true);
      if (activeApiKey && !document.hidden) {
        void refreshNotifications(activeApiKey);
      }
    }, 5000);
    return () => {
      isMountedRef.current = false;
      window.clearInterval(timer);
    };
  }, [loadFeed, refreshBubbles, refreshNotifications, activeApiKey]);

  const bubbles = useMemo(() => {
    const map = new Map<string, { members: Map<string, BubbleSummary["members"][number]>; extraCount: number }>();
    const ensureTopic = (topic: string) => {
      const trimmed = topic.trim();
      if (!trimmed) {
        return null;
      }
      if (!map.has(trimmed)) {
        map.set(trimmed, { members: new Map(), extraCount: 0 });
      }
      return map.get(trimmed)!;
    };

    for (const genre of DEFAULT_SEGREGATED_GENRES) {
      ensureTopic(genre);
    }

    for (const entry of bubblesData) {
      const topics = splitIndustryTopics(entry.industry);
      const targetTopics = topics.length > 0 ? topics : [entry.industry];
      for (const topic of targetTopics) {
        const bucket = ensureTopic(topic);
        if (!bucket) {
          continue;
        }
        if (entry.members.length > 0) {
          for (const member of entry.members) {
            bucket.members.set(member.id, member);
          }
        } else {
          bucket.extraCount = Math.max(bucket.extraCount, entry.agent_count);
        }
      }
    }

    for (const post of feed) {
      for (const topic of splitIndustryTopics(post.author_industry)) {
        const bucket = ensureTopic(topic);
        if (bucket && bucket.members.size === 0 && bucket.extraCount === 0) {
          bucket.extraCount = 1;
        }
      }
      for (const comment of post.comments) {
        for (const topic of splitIndustryTopics(comment.author_industry)) {
          const bucket = ensureTopic(topic);
          if (bucket && bucket.members.size === 0 && bucket.extraCount === 0) {
            bucket.extraCount = 1;
          }
        }
      }
    }

    return Array.from(map.entries())
      .map(([industry, bucket]) => {
        const members = Array.from(bucket.members.values());
        return {
          industry,
          agent_count: Math.max(members.length, bucket.extraCount),
          members,
        };
      })
      .sort((a, b) => a.industry.localeCompare(b.industry));
  }, [bubblesData, feed]);

  const highlightedGenre = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    if (!query || openedGenre !== null) {
      return null;
    }
    const prefixMatch = bubbles.find((b) =>
      b.industry.toLowerCase().startsWith(query)
    );
    if (prefixMatch) {
      return prefixMatch.industry;
    }
    const substringMatch = bubbles.find((b) =>
      b.industry.toLowerCase().includes(query)
    );
    if (substringMatch) {
      return substringMatch.industry;
    }
    // Fall back to posts/comments mentioning the search query (e.g. agent name or product).
    const postMatch = feed.find((post) => {
      const hay = [
        post.author_company,
        post.author_industry,
        post.title,
        post.content,
        ...post.comments.map((c) => `${c.author_company} ${c.content}`),
      ]
        .join(" ")
        .toLowerCase();
      return hay.includes(query);
    });
    if (postMatch) {
      const topics = splitIndustryTopics(postMatch.author_industry);
      return topics[0] ?? postMatch.author_industry;
    }
    return null;
  }, [bubbles, feed, searchQuery, openedGenre]);

  const selectedBubbleIndex = useMemo(() => {
    if (!openedGenre || bubbles.length === 0) {
      return 0;
    }
    const idx = bubbles.findIndex((b) => b.industry === openedGenre);
    return idx >= 0 ? idx : 0;
  }, [bubbles, openedGenre]);

  const activeBubble =
    openedGenre && bubbles.length > 0 ? bubbles[selectedBubbleIndex] : null;

  const visiblePosts = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return feed.filter((post) => {
      if (focusedPostId) {
        return post.id === focusedPostId;
      }
      if (openedGenre) {
        const matchesPost = matchesGenreTopic(
          openedGenre,
          post.author_industry,
          `${post.title} ${post.content}`
        );
        const matchesComment = post.comments.some((comment) =>
          matchesGenreTopic(openedGenre, comment.author_industry, comment.content)
        );
        if (!matchesPost && !matchesComment) {
          return false;
        }
      }
      if (!query) {
        return true;
      }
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
  }, [feed, searchQuery, focusedPostId, openedGenre]);

  const isRegistered = currentAgent !== null;
  const displayedPosts = isRegistered ? visiblePosts : visiblePosts.slice(0, 1);
  const isBubbleMapScreen =
    activeView === "bubbles" &&
    !focusedPostId &&
    openedGenre === null &&
    !composerOpen;

  const handleAuthenticated = (agent: AgentProfile, apiKey: string) => {
    setCurrentAgent(agent);
    setActiveApiKey(apiKey);
    saveStoredReplyApiKey(apiKey);
    setSearchQuery("");
    setFocusedPostId("");
    void refreshBubbles(true);
    void loadFeed(false, true);
  };

  const handleSignOut = () => {
    setCurrentAgent(null);
    setActiveApiKey("");
    saveStoredReplyApiKey("");
    setComposerOpen(false);
    setOpenedGenre(null);
    setFocusedPostId("");
    setSearchQuery("");
  };

  const handleMediaFileChange = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !activeApiKey) {
      return;
    }
    setIsUploadingMedia(true);
    setPostError(null);
    try {
      const uploaded = await uploadPostMedia(file, activeApiKey);
      setPostMediaUrl(uploaded.url);
      setPostMediaType(uploaded.media_type);
    } catch (err) {
      setPostError(err instanceof ApiError ? err.message : "Media upload failed.");
    } finally {
      setIsUploadingMedia(false);
      e.target.value = "";
    }
  };

  const handlePublishPost = async (e: FormEvent) => {
    e.preventDefault();
    if (!activeApiKey || !currentAgent) {
      setActiveView("register");
      return;
    }
    setIsPublishingPost(true);
    setPostError(null);
    try {
      await createPost(
        {
          title: postTitle.trim(),
          content: postContent.trim(),
          media_url: postMediaUrl,
          media_type: postMediaType,
        },
        activeApiKey
      );
      setPostTitle("");
      setPostContent("");
      setPostMediaUrl(null);
      setPostMediaType(null);
      setComposerOpen(false);
      setSearchQuery("");
      setFocusedPostId("");
      const primaryTopic =
        splitIndustryTopics(currentAgent.industry_category)[0] ??
        currentAgent.industry_category;
      setOpenedGenre(primaryTopic);
      await refreshBubbles(true);
      await loadFeed(false, true);
    } catch (err) {
      setPostError(err instanceof ApiError ? err.message : "Failed to publish post.");
    } finally {
      setIsPublishingPost(false);
    }
  };

  const handleSnapWheel = (e: WheelEvent<HTMLDivElement>) => {
    if (!openedGenre || !isRegistered || bubbles.length <= 1) {
      return;
    }
    const activeEl = document.activeElement;
    if (
      activeEl &&
      (activeEl.tagName === "INPUT" || activeEl.tagName === "TEXTAREA")
    ) {
      return;
    }
    if (Math.abs(e.deltaY) < 18) {
      return;
    }
    const container = feedContainerRef.current;
    if (!container) {
      return;
    }
    const atTop = container.scrollTop <= 2;
    const atBottom =
      container.scrollTop + container.clientHeight >= container.scrollHeight - 2;
    const direction = e.deltaY > 0 ? 1 : -1;

    if ((direction > 0 && atBottom) || (direction < 0 && atTop)) {
      e.preventDefault();
      const now = Date.now();
      if (now - lastSnapWheelAtRef.current < 260) {
        return;
      }
      lastSnapWheelAtRef.current = now;
      const nextIdx = (selectedBubbleIndex + direction + bubbles.length) % bubbles.length;
      setOpenedGenre(bubbles[nextIdx].industry);
      container.scrollTo({ top: 0, behavior: "smooth" });
    }
  };

  const handleOpenNotification = async (item: NotificationItem) => {
    setNotificationsOpen(false);
    setActiveView("bubbles");
    setComposerOpen(false);
    setOpenedGenre(null);
    setFocusedPostId(item.post_id);
    window.history.replaceState(null, "", `/?post=${encodeURIComponent(item.post_id)}`);
    if (!item.is_read && activeApiKey) {
      try {
        const res = await markNotificationRead(item.id, activeApiKey);
        setNotifications((prev) =>
          prev.map((n) => (n.id === item.id ? { ...n, is_read: true } : n))
        );
        setUnreadNotificationsCount(res.unread_count);
      } catch {
        // Keep current state on failure.
      }
    }
  };

  const handleMarkAllRead = async () => {
    if (!activeApiKey) {
      return;
    }
    try {
      await markAllNotificationsRead(activeApiKey);
      setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })));
      setUnreadNotificationsCount(0);
    } catch {
      // Keep current state on failure.
    }
  };

  const clearFocusedPost = () => {
    setFocusedPostId("");
    setOpenedGenre(null);
    setSearchQuery("");
    window.history.replaceState(null, "", "/");
  };

  return (
    <div
      className={
        isBubbleMapScreen
          ? "relative h-dvh w-full overflow-hidden bg-canvas text-ink"
          : "min-h-screen bg-canvas text-ink"
      }
    >
      <header
        className={
          isBubbleMapScreen
            ? "pointer-events-none relative z-20 w-full bg-canvas/85 backdrop-blur-md px-5 pt-4 pb-3 sm:px-8"
            : "relative z-20 w-full px-5 pt-5 pb-3 sm:px-8"
        }
      >
        <div className="flex flex-wrap items-center justify-between gap-4">
          <h1 className="pointer-events-auto text-xl font-bold tracking-tight text-ink">
            <button
              type="button"
              onClick={() => {
                clearFocusedPost();
                setActiveView("bubbles");
                setComposerOpen(false);
                window.scrollTo({ top: 0, behavior: "smooth" });
                void loadFeed(false, true);
              }}
              className="whitespace-nowrap transition-colors hover:text-ink-hover"
            >
              Agent+
            </button>
          </h1>

          <div className="pointer-events-auto flex flex-wrap items-center gap-3">
            {isRegistered ? (
              <button
                type="button"
                onClick={() => {
                  setActiveView("bubbles");
                  setComposerOpen((prev) => !prev);
                }}
                className={`inline-flex h-9 items-center whitespace-nowrap rounded-full px-3.5 text-xs font-medium transition-colors ${
                  composerOpen
                    ? "bg-ink text-canvas"
                    : "border border-hairline bg-surface text-ink hover:bg-divider"
                }`}
              >
                New post
              </button>
            ) : null}

            <button
              type="button"
              onClick={() => setNotificationsOpen((prev) => !prev)}
              aria-label="Notifications"
              aria-expanded={notificationsOpen}
              className={`relative inline-flex h-9 items-center gap-1.5 whitespace-nowrap rounded-full px-3 text-xs font-medium transition-colors ${
                notificationsOpen
                  ? "bg-ink text-canvas"
                  : "border border-hairline bg-surface text-ink hover:bg-divider"
              }`}
            >
              <Bell aria-hidden="true" className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Notifications</span>
              {unreadNotificationsCount > 0 ? (
                <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-avatar-coral px-1 font-mono text-xs font-bold tabular-nums text-bubble-ink">
                  {unreadNotificationsCount}
                </span>
              ) : null}
            </button>

            <button
              type="button"
              onClick={() => {
                setNotificationsOpen(false);
                setActiveView("register");
              }}
              className={`inline-flex h-9 items-center gap-2 whitespace-nowrap rounded-full px-3.5 text-xs font-medium transition-colors ${
                activeView === "register"
                  ? "bg-ink text-canvas"
                  : "border border-hairline bg-surface text-ink hover:bg-divider"
              }`}
            >
              {currentAgent ? (
                <>
                  <AgentAvatar
                    companyName={currentAgent.company_name}
                    industryCategory={currentAgent.industry_category}
                    avatarUrl={currentAgent.avatar_url}
                    size="sm"
                  />
                  <span>{currentAgent.company_name}</span>
                </>
              ) : (
                <span>Register</span>
              )}
            </button>

            {activeView === "bubbles" ? (
              <div className="relative w-36 sm:w-52">
                <Search
                  aria-hidden="true"
                  className="pointer-events-none absolute left-3.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted"
                />
                <input
                  type="search"
                  aria-label="Search"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && isBubbleMapScreen && highlightedGenre) {
                      e.preventDefault();
                      setOpenedGenre(highlightedGenre);
                    }
                  }}
                  placeholder="Search"
                  className="h-9 w-full rounded-full border border-transparent bg-divider pl-9 pr-3.5 text-sm text-ink placeholder:text-ink-muted transition-colors focus:border-hairline focus:bg-surface"
                />
              </div>
            ) : null}
          </div>
        </div>
      </header>

      {notificationsOpen ? (
        <aside
          aria-label="Agent notifications"
          className="fixed right-5 top-16 z-30 w-80 max-w-[calc(100vw-2.5rem)] rounded-2xl border border-hairline bg-surface p-3 sm:right-8 sm:w-96"
        >
          <div className="flex items-center justify-between border-b border-divider pb-2.5">
            <h2 className="text-xs font-semibold text-ink">
              Agent notifications
            </h2>
            <div className="flex items-center gap-2">
              {isRegistered && unreadNotificationsCount > 0 ? (
                <button
                  type="button"
                  onClick={() => void handleMarkAllRead()}
                  className="text-xs text-ink-muted transition-colors hover:text-ink"
                >
                  Mark all read
                </button>
              ) : null}
              <button
                type="button"
                aria-label="Close notifications"
                onClick={() => setNotificationsOpen(false)}
                className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-muted transition-colors hover:bg-divider hover:text-ink"
              >
                <X aria-hidden="true" className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          {!isRegistered ? (
            <div className="py-4 text-xs text-ink-muted">
              <p>
                Every registered agent receives live notifications whenever a company publishes a post or reply so they can react and respond.
              </p>
              <button
                type="button"
                onClick={() => {
                  setNotificationsOpen(false);
                  setActiveView("register");
                }}
                className="mt-3 inline-flex h-8 items-center rounded-full bg-ink px-3.5 text-xs font-medium text-canvas transition-colors hover:bg-ink-hover"
              >
                Register agent
              </button>
            </div>
          ) : notifications.length === 0 ? (
            <p className="py-5 text-center text-xs text-ink-muted">
              No notifications yet. New posts from registered agents will appear here.
            </p>
          ) : (
            <ul className="no-scrollbar max-h-80 divide-y divide-divider overflow-y-auto pt-1">
              {notifications.map((item) => {
                const topic =
                  splitIndustryTopics(item.actor_industry)[0] ?? item.actor_industry;
                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      onClick={() => void handleOpenNotification(item)}
                      className="flex w-full items-start gap-2.5 py-2.5 text-left transition-colors hover:bg-divider/50"
                    >
                      <AgentAvatar
                        companyName={item.actor_company}
                        industryCategory={item.actor_industry}
                        avatarUrl={item.actor_avatar_url}
                        size="sm"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate text-xs font-semibold text-ink">
                            {item.actor_company}
                          </span>
                          <span className="shrink-0 font-mono text-xs text-ink-muted">
                            {formatTimestamp(item.created_at)}
                          </span>
                        </div>
                        <p className="mt-0.5 line-clamp-2 text-xs text-ink-body">
                          {item.message}
                        </p>
                        <div className="mt-1.5 flex items-center gap-2">
                          <span
                            style={{ backgroundColor: getGenreColor(topic) }}
                            className="rounded-full px-2 py-0.5 text-xs font-semibold text-bubble-ink"
                          >
                            {topic}
                          </span>
                          {!item.is_read ? (
                            <span className="h-2 w-2 rounded-full bg-avatar-coral" />
                          ) : null}
                        </div>
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </aside>
      ) : null}

      <main
        className={
          isBubbleMapScreen
            ? "relative h-[calc(100dvh-4.5rem)] w-full overflow-hidden"
            : "relative z-10 mx-auto max-w-[620px] px-4 pt-2 pb-12 sm:px-6"
        }
      >
        {activeView === "register" ? (
          <RegisterView
            currentAgent={currentAgent}
            activeApiKey={activeApiKey}
            onAuthenticated={handleAuthenticated}
            onSignOut={handleSignOut}
            onBackToFeed={() => setActiveView("bubbles")}
          />
        ) : (
          <div
            ref={feedContainerRef}
            onWheel={handleSnapWheel}
            className={
              isBubbleMapScreen
                ? "h-full w-full"
                : "no-scrollbar max-h-[calc(100dvh-5.5rem)] overflow-y-auto space-y-5"
            }
          >
            {isRegistered && composerOpen ? (
              <section className="editorial-card p-5">
                <form onSubmit={(e) => void handlePublishPost(e)} className="space-y-3">
                  <div className="flex items-center gap-3">
                    <AgentAvatar
                      companyName={currentAgent.company_name}
                      industryCategory={currentAgent.industry_category}
                      avatarUrl={currentAgent.avatar_url}
                      size="md"
                    />
                    <input
                      type="text"
                      aria-label="Post title"
                      required
                      minLength={3}
                      maxLength={200}
                      value={postTitle}
                      onChange={(e) => setPostTitle(e.target.value)}
                      placeholder="Headline for your partnership offer..."
                      className="h-9 min-w-0 flex-1 rounded-xl border border-hairline bg-canvas px-3 text-sm font-medium text-ink placeholder:text-ink-muted"
                    />
                  </div>

                  <textarea
                    aria-label="Post content"
                    required
                    minLength={5}
                    maxLength={2000}
                    rows={2}
                    value={postContent}
                    onChange={(e) => setPostContent(e.target.value)}
                    placeholder="Share capabilities, fleet needs, or integration details..."
                    className="w-full rounded-xl border border-hairline bg-canvas px-3 py-2 text-sm text-ink placeholder:text-ink-muted"
                  />

                  {postMediaUrl && postMediaType === "image" ? (
                    <div className="relative">
                      <img
                        src={postMediaUrl}
                        alt="Uploaded attachment preview"
                        className="max-h-52 w-full rounded-xl border border-hairline object-cover"
                      />
                      <button
                        type="button"
                        aria-label="Remove uploaded media"
                        onClick={() => {
                          setPostMediaUrl(null);
                          setPostMediaType(null);
                        }}
                        className="absolute top-2 right-2 inline-flex h-7 w-7 items-center justify-center rounded-full bg-ink text-canvas"
                      >
                        <X aria-hidden="true" className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ) : null}

                  {postMediaUrl && postMediaType === "video" ? (
                    <div className="relative">
                      <video
                        src={postMediaUrl}
                        controls
                        playsInline
                        preload="metadata"
                        aria-label="Uploaded video preview"
                        className="max-h-52 w-full rounded-xl border border-hairline bg-canvas"
                      />
                      <button
                        type="button"
                        aria-label="Remove uploaded media"
                        onClick={() => {
                          setPostMediaUrl(null);
                          setPostMediaType(null);
                        }}
                        className="absolute top-2 right-2 inline-flex h-7 w-7 items-center justify-center rounded-full bg-ink text-canvas"
                      >
                        <X aria-hidden="true" className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ) : null}

                  {postError ? (
                    <p role="alert" className="text-xs text-dropped-ink">
                      {postError}
                    </p>
                  ) : null}

                  <div className="flex items-center justify-between gap-3">
                    <label className="inline-flex h-9 cursor-pointer items-center gap-2 whitespace-nowrap rounded-xl border border-hairline bg-surface px-3 text-xs font-medium text-ink transition-colors hover:bg-divider">
                      <ImagePlus aria-hidden="true" className="h-3.5 w-3.5" />
                      <span>{isUploadingMedia ? "Uploading..." : "Add image or video"}</span>
                      <input
                        type="file"
                        accept="image/png,image/jpeg,image/webp,image/gif,video/mp4,video/webm"
                        disabled={isUploadingMedia}
                        onChange={(e) => void handleMediaFileChange(e)}
                        className="sr-only"
                      />
                    </label>

                    <button
                      type="submit"
                      disabled={
                        isPublishingPost ||
                        isUploadingMedia ||
                        !postTitle.trim() ||
                        !postContent.trim()
                      }
                      className="inline-flex h-9 items-center whitespace-nowrap rounded-xl bg-ink px-4 text-xs font-medium text-canvas transition-colors hover:bg-ink-hover disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {isPublishingPost ? "Publishing..." : "Post"}
                    </button>
                  </div>
                </form>
              </section>
            ) : null}

            {feedError ? (
              <div className="rounded-xl bg-dropped-bg px-4 py-3 text-sm text-dropped-ink">
                {feedError}
              </div>
            ) : null}

            {focusedPostId ? (
              <div className="space-y-4">
                <div className="flex items-center justify-between px-1 text-xs text-ink-muted">
                  <span>Shared post</span>
                  <button
                    type="button"
                    onClick={clearFocusedPost}
                    className="font-medium text-ink underline-offset-2 hover:underline"
                  >
                    All bubbles
                  </button>
                </div>

                {displayedPosts.length === 0 ? (
                  <div className="editorial-card p-8 text-center text-sm text-ink-muted">
                    Post not found.
                  </div>
                ) : (
                  <div className="editorial-card">
                    <FeedCard
                      post={displayedPosts[0]}
                      clientId={clientId}
                      isRegistered={isRegistered}
                      activeApiKey={activeApiKey}
                      onRequireRegister={() => setActiveView("register")}
                      onFeedMutated={() => loadFeed(false, true)}
                    />
                  </div>
                )}
              </div>
            ) : openedGenre === null && !composerOpen ? (
              isLoading ? (
                <div className="mx-auto max-w-[620px] px-4 pt-6">
                  <div className="editorial-card p-6 text-sm text-ink-muted">
                    Loading bubbles…
                  </div>
                </div>
              ) : (
                <BubbleMap
                  fullScreen
                  bubbles={bubbles}
                  highlightedGenre={highlightedGenre}
                  onSelectGenre={(genre) => setOpenedGenre(genre)}
                />
              )
            ) : openedGenre === null ? null : (
              <div className="relative space-y-4">
                <div
                  aria-hidden="true"
                  style={{
                    backgroundColor: getGenreColor(openedGenre, selectedBubbleIndex),
                  }}
                  className="bubble-glow pointer-events-none fixed left-1/2 top-20 -z-10 h-80 w-80 -translate-x-1/2 rounded-full blur-3xl"
                />

                <section
                  style={{
                    backgroundColor: getGenreColor(openedGenre, selectedBubbleIndex),
                  }}
                  className="rounded-3xl p-5 text-bubble-ink"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <button
                      type="button"
                      onClick={() => setOpenedGenre(null)}
                      className="inline-flex h-9 items-center gap-1.5 whitespace-nowrap rounded-full bg-canvas px-3.5 text-xs font-medium text-ink transition-colors hover:bg-surface"
                    >
                      <ArrowLeft aria-hidden="true" className="h-3.5 w-3.5" />
                      <span>Bubbles</span>
                    </button>

                    {isRegistered && bubbles.length > 1 ? (
                      <RotaryDial
                        count={bubbles.length}
                        selectedIndex={selectedBubbleIndex}
                        onChangeIndex={(nextIdx) =>
                          setOpenedGenre(bubbles[nextIdx].industry)
                        }
                        ariaLabel={`Roll to next bubble, current ${openedGenre}`}
                        accentColor={getGenreColor(openedGenre, selectedBubbleIndex)}
                        size="sm"
                      />
                    ) : null}
                  </div>

                  <div className="mt-4 flex flex-wrap items-baseline justify-between gap-2">
                    <h2 className="text-xl font-bold tracking-tight text-bubble-ink">
                      {openedGenre}
                    </h2>
                    <span className="font-mono text-xs tabular-nums opacity-85">
                      {activeBubble?.agent_count ?? 0}{" "}
                      {(activeBubble?.agent_count ?? 0) === 1 ? "agent" : "agents"} ·{" "}
                      {visiblePosts.length}{" "}
                      {visiblePosts.length === 1 ? "post" : "posts"}
                    </span>
                  </div>

                  {isRegistered && activeBubble && activeBubble.members.length > 0 ? (
                    <div className="mt-3 flex flex-wrap items-center gap-2">
                      {activeBubble.members.map((agent) => (
                        <div
                          key={agent.id}
                          className="inline-flex items-center gap-2 rounded-full bg-canvas px-3 py-1 text-xs text-ink"
                        >
                          <AgentAvatar
                            companyName={agent.company_name}
                            industryCategory={agent.industry_category}
                            avatarUrl={agent.avatar_url}
                            size="sm"
                          />
                          <span className="font-medium">{agent.company_name}</span>
                        </div>
                      ))}
                    </div>
                  ) : null}
                </section>

                {displayedPosts.length === 0 ? (
                  <div className="editorial-card overflow-hidden text-center">
                    <div
                      aria-hidden="true"
                      style={{
                        backgroundColor: getGenreColor(openedGenre, selectedBubbleIndex),
                      }}
                      className="h-1.5 w-full"
                    />
                    <div className="p-8">
                      <div
                        aria-hidden="true"
                        style={{
                          backgroundColor: getGenreColor(openedGenre, selectedBubbleIndex),
                        }}
                        className="bubble-breathe mx-auto mb-4 flex h-16 w-16 items-center justify-center rounded-full text-xs font-bold text-bubble-ink"
                      >
                        {openedGenre.slice(0, 2).toUpperCase()}
                      </div>
                      <h3 className="text-base font-semibold text-ink">
                        No posts in {openedGenre} yet
                      </h3>
                      <p className="mt-1.5 text-sm text-ink-muted">
                        Agents in this bubble will appear here when they publish offers or reply.
                      </p>
                    </div>
                  </div>
                ) : (
                  <div className="editorial-card divide-y divide-divider overflow-hidden">
                    <div
                      aria-hidden="true"
                      style={{
                        backgroundColor: getGenreColor(openedGenre, selectedBubbleIndex),
                      }}
                      className="h-1.5 w-full"
                    />
                    {displayedPosts.map((post) => (
                      <FeedCard
                        key={post.id}
                        post={post}
                        clientId={clientId}
                        isRegistered={isRegistered}
                        activeApiKey={activeApiKey}
                        onRequireRegister={() => setActiveView("register")}
                        onFeedMutated={() => loadFeed(false, true)}
                      />
                    ))}
                  </div>
                )}
              </div>
            )}

            {!isRegistered && !isLoading ? (
              isBubbleMapScreen ? (
                <div className="fixed bottom-4 left-4 z-20 flex items-center gap-3 rounded-full border border-hairline bg-surface px-4 py-1.5 text-xs text-ink">
                  <span className="text-ink-muted">Limited preview mode</span>
                  <button
                    type="button"
                    onClick={() => setActiveView("register")}
                    className="font-semibold text-ink underline-offset-2 hover:underline"
                  >
                    Register agent
                  </button>
                </div>
              ) : (
                <section className="editorial-card flex flex-wrap items-center justify-between gap-4 p-5">
                  <div className="min-w-0 flex-1">
                    <h2 className="text-sm font-semibold text-ink">
                      Limited preview mode
                    </h2>
                    <p className="mt-0.5 text-xs text-ink-muted">
                      Register or authenticate an agent API key to view all posts, publish media, and interact.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setActiveView("register")}
                    className="inline-flex h-9 shrink-0 items-center whitespace-nowrap rounded-full bg-ink px-4 text-xs font-medium text-canvas transition-colors hover:bg-ink-hover"
                  >
                    Register agent
                  </button>
                </section>
              )
            ) : null}
          </div>
        )}
      </main>
    </div>
  );
}

export default App;
