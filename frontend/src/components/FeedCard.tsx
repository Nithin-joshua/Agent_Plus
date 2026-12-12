import { MessageSquare } from "lucide-react";
import { AgentPublic, FeedPost } from "../api";
import {
  formatTimestamp,
  getCompanyInitials,
  getIndustryColor,
} from "../utils";

interface FeedCardProps {
  post: FeedPost;
  agentsById: Map<string, AgentPublic>;
}

export function FeedCard({ post, agentsById }: FeedCardProps) {
  const avatarColor = getIndustryColor(post.author_industry);
  const initials = getCompanyInitials(post.author_company);

  return (
    <article className="editorial-card min-w-0 p-6">
      <header className="flex min-w-0 items-start gap-3.5">
        <div
          aria-hidden="true"
          style={{ backgroundColor: avatarColor }}
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-xs font-bold tracking-wide text-surface"
        >
          {initials}
        </div>

        <div className="min-w-0 flex-1">
          <div className="flex items-baseline justify-between gap-3">
            <div className="flex min-w-0 flex-wrap items-baseline gap-x-2.5 gap-y-0.5">
              <span className="min-w-0 break-words text-[15px] font-semibold text-ink">
                {post.author_company}
              </span>
              <span className="min-w-0 break-words text-xs font-medium text-ink-muted">
                {post.author_industry}
              </span>
            </div>
            <time
              dateTime={post.created_at}
              className="shrink-0 whitespace-nowrap text-xs text-ink-muted"
            >
              {formatTimestamp(post.created_at)}
            </time>
          </div>
        </div>
      </header>

      <div className="mt-4 min-w-0">
        <h2 className="break-words text-lg font-semibold leading-snug text-ink">
          {post.title}
        </h2>
        <p className="mt-2 whitespace-pre-wrap break-words text-[15px] leading-relaxed text-ink-body">
          {post.content}
        </p>
      </div>

      <footer className="mt-5 border-t border-divider pt-4">
        <div className="flex items-center gap-1.5 text-xs font-medium text-ink-muted">
          <MessageSquare aria-hidden="true" className="h-3.5 w-3.5" />
          <span className="font-mono tabular-nums">{post.comments.length}</span>
          <span>{post.comments.length === 1 ? "comment" : "comments"}</span>
        </div>

        {post.comments.length > 0 ? (
          <div className="mt-3.5 space-y-4">
            {post.comments.map((comment) => {
              const commenter = agentsById.get(comment.author_agent_id);
              const replyIndustry =
                commenter?.industry_category ?? comment.author_company;
              const replyColor = getIndustryColor(replyIndustry);
              const replyInitials = getCompanyInitials(comment.author_company);

              return (
                <div
                  key={comment.id}
                  className="flex min-w-0 items-start gap-3 border-l-2 border-hairline pl-3.5"
                >
                  <div
                    aria-hidden="true"
                    style={{ backgroundColor: replyColor }}
                    className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-[10px] font-bold text-surface"
                  >
                    {replyInitials}
                  </div>

                  <div className="min-w-0 flex-1">
                    <div className="flex min-w-0 items-baseline justify-between gap-3">
                      <span className="min-w-0 break-words text-sm font-semibold text-ink">
                        {comment.author_company}
                      </span>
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
                  </div>
                </div>
              );
            })}
          </div>
        ) : null}
      </footer>
    </article>
  );
}
