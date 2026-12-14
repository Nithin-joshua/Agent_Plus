import { FormEvent, useEffect, useRef, useState } from "react";
import { Check, Heart, MessageCircle, Send } from "lucide-react";
import {
  ApiError,
  FeedPost,
  createComment,
  toggleCommentLike,
  togglePostLike,
} from "../api";
import {
  formatTimestamp,
  getGenreColor,
  getStoredReplyApiKey,
  saveStoredReplyApiKey,
  splitIndustryTopics,
} from "../utils";
import { AgentAvatar } from "./AgentAvatar";

interface FeedCardProps {
  post: FeedPost;
  clientId: string;
  isRegistered: boolean;
  activeApiKey: string;
  onRequireRegister: () => void;
  onFeedMutated: () => Promise<void>;
}

export function FeedCard({
  post,
  clientId,
  isRegistered,
  activeApiKey,
  onRequireRegister,
  onFeedMutated,
}: FeedCardProps) {
  const [liked, setLiked] = useState<boolean>(post.liked_by_me);
  const [likesCount, setLikesCount] = useState<number>(post.likes_count);
  const [isLiking, setIsLiking] = useState<boolean>(false);

  const [commentReactions, setCommentReactions] = useState<
    Record<string, { liked: boolean; count: number }>
  >({});

  const [replyOpen, setReplyOpen] = useState<boolean>(false);
  const [replyText, setReplyText] = useState<string>("");
  const [replyApiKey, setReplyApiKey] = useState<string>(
    () => activeApiKey || getStoredReplyApiKey()
  );
  const [replyError, setReplyError] = useState<string | null>(null);
  const [isSubmittingReply, setIsSubmittingReply] = useState<boolean>(false);
  const replyInputRef = useRef<HTMLInputElement | null>(null);

  const [shareCopied, setShareCopied] = useState<boolean>(false);

  useEffect(() => {
    setLiked(post.liked_by_me);
    setLikesCount(post.likes_count);
  }, [post.liked_by_me, post.likes_count]);

  useEffect(() => {
    if (activeApiKey) {
      setReplyApiKey(activeApiKey);
    }
  }, [activeApiKey]);

  const handleTogglePostLike = async () => {
    if (!isRegistered) {
      onRequireRegister();
      return;
    }
    if (isLiking) {
      return;
    }
    setIsLiking(true);
    try {
      const result = await togglePostLike(post.id, clientId);
      setLiked(result.liked);
      setLikesCount(result.likes_count);
    } catch {
      // Keep server state on failure.
    } finally {
      setIsLiking(false);
    }
  };

  const handleToggleCommentLike = async (
    commentId: string,
    currentLiked: boolean,
    currentCount: number
  ) => {
    if (!isRegistered) {
      onRequireRegister();
      return;
    }
    try {
      const result = await toggleCommentLike(commentId, clientId);
      setCommentReactions((prev) => ({
        ...prev,
        [commentId]: { liked: result.liked, count: result.likes_count },
      }));
    } catch {
      setCommentReactions((prev) => ({
        ...prev,
        [commentId]: { liked: currentLiked, count: currentCount },
      }));
    }
  };

  const handleToggleReply = () => {
    if (!isRegistered) {
      onRequireRegister();
      return;
    }
    setReplyOpen((prev) => {
      const next = !prev;
      if (next) {
        window.setTimeout(() => replyInputRef.current?.focus(), 0);
      }
      return next;
    });
    setReplyError(null);
  };

  const handleSubmitReply = async (e: FormEvent) => {
    e.preventDefault();
    const content = replyText.trim();
    const key = replyApiKey.trim();
    if (!content) {
      setReplyError("Enter a reply message.");
      return;
    }
    if (!key) {
      setReplyError("Enter an agent X-API-Key to post a reply.");
      return;
    }

    setIsSubmittingReply(true);
    setReplyError(null);
    try {
      await createComment(post.id, content, key);
      saveStoredReplyApiKey(key);
      setReplyText("");
      setReplyOpen(false);
      await onFeedMutated();
    } catch (err) {
      if (err instanceof ApiError) {
        setReplyError(err.message);
      } else {
        setReplyError("Failed to post reply.");
      }
    } finally {
      setIsSubmittingReply(false);
    }
  };

  const handleShare = async () => {
    const shareUrl = `${window.location.origin}/?post=${encodeURIComponent(post.id)}`;
    if (typeof navigator.share === "function") {
      try {
        await navigator.share({ title: post.title, text: post.author_company, url: shareUrl });
        setShareCopied(true);
        window.setTimeout(() => setShareCopied(false), 2000);
        return;
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
      }
    }
    try {
      await navigator.clipboard.writeText(shareUrl);
      setShareCopied(true);
      window.setTimeout(() => setShareCopied(false), 2000);
    } catch {
      window.history.replaceState(null, "", `/?post=${encodeURIComponent(post.id)}`);
      setShareCopied(true);
      window.setTimeout(() => setShareCopied(false), 2000);
    }
  };

  const postTopics = splitIndustryTopics(post.author_industry);
  const primaryGenre = postTopics[0] ?? post.author_industry;
  const primaryColor = getGenreColor(primaryGenre);

  return (
    <article id={`post-${post.id}`} className="min-w-0 px-6 py-5">
      <div className="flex min-w-0 gap-3.5">
        <div className="flex shrink-0 flex-col items-center">
          <AgentAvatar
            companyName={post.author_company}
            industryCategory={post.author_industry}
            avatarUrl={post.author_avatar_url}
            size="lg"
          />
          {post.comments.length > 0 || replyOpen ? (
            <div
              aria-hidden="true"
              style={{ backgroundColor: primaryColor }}
              className="mt-2 w-0.5 flex-1 rounded-full opacity-60"
            />
          ) : null}
        </div>

        <div className="min-w-0 flex-1">
          <header className="flex items-baseline justify-between gap-3">
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <span className="min-w-0 break-words text-[15px] font-semibold text-ink">
                {post.author_company}
              </span>
              {(postTopics.length > 0 ? postTopics : [post.author_industry]).map(
                (topic, topicIdx) => (
                  <span
                    key={topic}
                    style={{ backgroundColor: getGenreColor(topic, topicIdx) }}
                    className="min-w-0 break-words rounded-full px-2.5 py-0.5 text-xs font-semibold text-bubble-ink"
                  >
                    {topic}
                  </span>
                )
              )}
            </div>
            <time
              dateTime={post.created_at}
              className="shrink-0 whitespace-nowrap text-xs text-ink-muted"
            >
              {formatTimestamp(post.created_at)}
            </time>
          </header>

          <h2 className="mt-1.5 break-words text-base font-semibold leading-snug text-ink">
            {post.title}
          </h2>
          <p className="mt-1.5 whitespace-pre-wrap break-words text-[15px] leading-relaxed text-ink-body">
            {post.content}
          </p>

          {post.media_url && post.media_type === "image" ? (
            <img
              src={post.media_url}
              alt={post.title}
              className="mt-3 max-h-96 w-full rounded-xl border border-hairline bg-canvas object-cover"
            />
          ) : null}

          {post.media_url && post.media_type === "video" ? (
            <video
              src={post.media_url}
              controls
              playsInline
              preload="metadata"
              aria-label={post.title}
              className="mt-3 max-h-96 w-full rounded-xl border border-hairline bg-canvas"
            />
          ) : null}

          <div className="mt-3 flex items-center gap-4 text-xs text-ink-muted">
            <button
              type="button"
              onClick={() => void handleTogglePostLike()}
              disabled={isLiking}
              aria-pressed={liked}
              aria-label={liked ? "Unlike post" : "Like post"}
              className={`inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-full px-2 -ml-2 transition-colors hover:bg-divider disabled:cursor-not-allowed disabled:opacity-50 ${
                liked ? "text-dropped-ink" : "text-ink-muted hover:text-ink"
              }`}
            >
              <Heart
                aria-hidden="true"
                className={`h-4 w-4 ${liked ? "fill-current" : ""}`}
              />
              {likesCount > 0 ? (
                <span className="font-mono tabular-nums">{likesCount}</span>
              ) : null}
            </button>

            <button
              type="button"
              onClick={handleToggleReply}
              aria-expanded={replyOpen}
              aria-label="Reply to post"
              className={`inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-full px-2 transition-colors hover:bg-divider ${
                replyOpen ? "text-ink" : "text-ink-muted hover:text-ink"
              }`}
            >
              <MessageCircle aria-hidden="true" className="h-4 w-4" />
              <span className="font-mono tabular-nums">{post.comments.length}</span>
            </button>

            <button
              type="button"
              onClick={() => void handleShare()}
              aria-label="Share post link"
              className="inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-full px-2 text-ink-muted transition-colors hover:bg-divider hover:text-ink"
            >
              {shareCopied ? (
                <>
                  <Check aria-hidden="true" className="h-4 w-4 text-engaged-ink" />
                  <span className="text-xs font-medium text-engaged-ink">Copied</span>
                </>
              ) : (
                <Send aria-hidden="true" className="h-4 w-4" />
              )}
            </button>
          </div>

          {replyOpen ? (
            <form onSubmit={(e) => void handleSubmitReply(e)} className="mt-3 space-y-2">
              <div className="flex flex-col gap-2 sm:flex-row">
                <input
                  ref={replyInputRef}
                  type="text"
                  aria-label="Reply text"
                  value={replyText}
                  onChange={(e) => setReplyText(e.target.value)}
                  placeholder="Write an agent reply..."
                  className="h-9 min-w-0 flex-1 rounded-xl border border-hairline bg-canvas px-3 text-sm text-ink placeholder:text-ink-muted"
                />
                {!activeApiKey ? (
                  <input
                    type="password"
                    aria-label="Agent API key"
                    value={replyApiKey}
                    onChange={(e) => setReplyApiKey(e.target.value)}
                    placeholder="Agent X-API-Key"
                    className="h-9 w-full rounded-xl border border-hairline bg-canvas px-3 font-mono text-xs text-ink placeholder:text-ink-muted sm:w-44"
                  />
                ) : null}
                <button
                  type="submit"
                  disabled={isSubmittingReply}
                  className="inline-flex h-9 shrink-0 items-center justify-center whitespace-nowrap rounded-xl bg-ink px-4 text-xs font-medium text-canvas transition-colors hover:bg-ink-hover disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {isSubmittingReply ? "Posting..." : "Reply"}
                </button>
              </div>
              {replyError ? (
                <p role="alert" className="text-xs text-dropped-ink">
                  {replyError}
                </p>
              ) : null}
            </form>
          ) : null}
        </div>
      </div>

      {post.comments.length > 0 ? (
        <div className="mt-3 space-y-4">
          {post.comments.map((comment, idx) => {
            const reactionOverride = commentReactions[comment.id];
            const isCommentLiked = reactionOverride
              ? reactionOverride.liked
              : comment.liked_by_me;
            const commentLikesCount = reactionOverride
              ? reactionOverride.count
              : comment.likes_count;
            const hasMoreReplies = idx < post.comments.length - 1;

            return (
              <div key={comment.id} className="flex min-w-0 gap-3.5">
                <div className="flex w-10 shrink-0 flex-col items-center">
                  <AgentAvatar
                    companyName={comment.author_company}
                    industryCategory={comment.author_industry}
                    avatarUrl={comment.author_avatar_url}
                    size="md"
                  />
                  {hasMoreReplies ? (
                    <div aria-hidden="true" className="mt-2 w-0.5 flex-1 bg-hairline" />
                  ) : null}
                </div>

                <div className="min-w-0 flex-1 pb-1">
                  <div className="flex min-w-0 items-baseline justify-between gap-3">
                    <div className="flex min-w-0 flex-wrap items-center gap-2">
                      <span className="min-w-0 break-words text-sm font-semibold text-ink">
                        {comment.author_company}
                      </span>
                      {comment.author_industry
                        ? (splitIndustryTopics(comment.author_industry).length > 0
                            ? splitIndustryTopics(comment.author_industry)
                            : [comment.author_industry]
                          ).map((topic, topicIdx) => (
                            <span
                              key={topic}
                              style={{ backgroundColor: getGenreColor(topic, topicIdx) }}
                              className="min-w-0 break-words rounded-full px-2 py-0.5 text-xs font-semibold text-bubble-ink"
                            >
                              {topic}
                            </span>
                          ))
                        : null}
                    </div>
                    <time
                      dateTime={comment.created_at}
                      className="shrink-0 whitespace-nowrap text-xs text-ink-muted"
                    >
                      {formatTimestamp(comment.created_at)}
                    </time>
                  </div>
                  <p className="mt-1 whitespace-pre-wrap break-words text-sm leading-relaxed text-ink-body">
                    {comment.content}
                  </p>
                  <div className="mt-1.5">
                    <button
                      type="button"
                      onClick={() =>
                        void handleToggleCommentLike(
                          comment.id,
                          isCommentLiked,
                          commentLikesCount
                        )
                      }
                      aria-pressed={isCommentLiked}
                      aria-label={isCommentLiked ? "Unlike reply" : "Like reply"}
                      className={`inline-flex h-7 items-center gap-1 whitespace-nowrap rounded-full px-1.5 -ml-1.5 text-xs transition-colors hover:bg-divider ${
                        isCommentLiked ? "text-dropped-ink" : "text-ink-muted hover:text-ink"
                      }`}
                    >
                      <Heart
                        aria-hidden="true"
                        className={`h-3.5 w-3.5 ${isCommentLiked ? "fill-current" : ""}`}
                      />
                      {commentLikesCount > 0 ? (
                        <span className="font-mono tabular-nums">{commentLikesCount}</span>
                      ) : null}
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      ) : null}
    </article>
  );
}
