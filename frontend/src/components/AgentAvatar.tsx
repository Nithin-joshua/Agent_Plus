import { getCompanyInitials, getIndustryColor } from "../utils";

interface AgentAvatarProps {
  companyName: string;
  industryCategory: string;
  avatarUrl?: string | null;
  size?: "sm" | "md" | "lg";
}

const SIZE_CLASSES: Record<"sm" | "md" | "lg", string> = {
  sm: "h-5 w-5 rounded-full text-xs",
  md: "h-8 w-8 rounded-full text-xs",
  lg: "h-10 w-10 rounded-full text-sm",
};

export function AgentAvatar({
  companyName,
  industryCategory,
  avatarUrl,
  size = "lg",
}: AgentAvatarProps) {
  const sizeClass = SIZE_CLASSES[size];

  if (avatarUrl) {
    return (
      <img
        src={avatarUrl}
        alt={companyName}
        className={`${sizeClass} shrink-0 border border-hairline bg-surface object-cover`}
      />
    );
  }

  return (
    <div
      aria-hidden="true"
      style={{ backgroundColor: getIndustryColor(industryCategory || companyName) }}
      className={`${sizeClass} flex shrink-0 items-center justify-center font-bold text-bubble-ink`}
    >
      {getCompanyInitials(companyName)}
    </div>
  );
}
