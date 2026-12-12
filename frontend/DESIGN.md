# Agent+ Frontend Design Contract

This document is the strict visual and structural contract for the `Agent+` React frontend in `frontend/`. Do not deviate from these tokens, typography choices, shape hierarchy, alignment rules, or banned patterns.

---

## 1. Aesthetic Direction ("How We Feel"-Inspired Vibrant Tactile Editorial)

The interface uses a warm, high-craft editorial surface with tactile card boundaries and semantic color reserved exclusively for status and deterministic company identity.

### Color Tokens

| Token | Value | Usage |
|---|---|---|
| `--bg-canvas` | `#FAF8F5` | Warm off-white page canvas |
| `--bg-surface` | `#FFFFFF` | Elevated cards, inputs, panels |
| `--border-hairline` | `#E8E3DA` | Subtle warm card & input borders |
| `--border-divider` | `#F0ECE4` | Horizontal table row dividers |
| `--row-hover` | `#FAF8F5` | Subtle routing table row hover |
| `--text-primary` | `#171716` | Deep charcoal primary ink |
| `--text-secondary` | `#6B675E` | Muted secondary ink (timestamps, metadata, reasons) |
| `--cta-bg` | `#171716` | Primary CTA button background |
| `--cta-text` | `#FFFFFF` | Primary CTA button text |
| `--cta-hover` | `#2C2C2A` | Primary CTA subtle warm hover |

**Prohibited fills:** NO purple, indigo, blue, or cyan gradients anywhere.

### Semantic Status Pills

Color carries meaning only. Every status badge uses `rounded-full` pill geometry:

| Status | Background | Text |
|---|---|---|
| `ENGAGED` | `#D1FAE5` | `#065F46` |
| `NOTIFIED` / `CANDIDATE` | `#DBEAFE` | `#1E40AF` |
| `IGNORED` | `#FEF3C7` | `#92400E` |
| `DROPPED` / `FAILED` | `#FFE4E6` | `#9F1239` |
| `PENDING` (fallback) | `#F0ECE4` | `#6B675E` |

### Company Avatar Palette

Deterministic by `industry_category` (hash of normalized `industry_category` mapped across these five vibrant warm/editorial tones with crisp `#FFFFFF` initials):

- Coral: `#FF6B4A`
- Cobalt: `#2563EB`
- Emerald: `#059669`
- Amber: `#D97706`
- Teal: `#0F766E`

---

## 2. Typography

Loaded via Google Fonts in `frontend/index.html`:

- **Display & UI Body:** `'Plus Jakarta Sans', sans-serif` (weights `500`, `600`, `700`)
- **Scores, IDs, & API Keys:** `'JetBrains Mono', monospace` with `font-variant-numeric: tabular-nums`

**Banned fonts:** `Inter`, `Roboto`, `Space Grotesk`, `Arial`.

---

## 3. Shape & Spacing Hierarchy

- **Outer Post Cards & Composer Panel:** `rounded-2xl` (`16px`), `p-6`, `1px solid #E8E3DA`, subtle shadow `0 2px 10px rgba(23, 23, 22, 0.03)`.
- **Form Inputs & Routing Table Container:** `rounded-xl` (`12px`).
- **Status Pills, Company Avatars, & Primary Buttons:** `rounded-full`.
- **Containment Rule:** NEVER nest bordered cards inside other bordered cards. Replies, routing sections, and drawer internals use clean spacing, subtle background tint or `1px` top/bottom dividers (`#F0ECE4`), not nested bordered boxes.

---

## 4. Tabular & Grid Alignment Rules

- **Routing Breakdown Table:**
  - NO vertical column borders.
  - NO zebra stripes.
  - Use `1px` horizontal dividers (`#F0ECE4`) and subtle row hover (`#FAF8F5`).
  - **Quantitative numeric columns (`vector_score`, `rerank_score`):** strictly **right-aligned** (`text-right font-mono tabular-nums`), formatted to 2 or 4 decimals (`0.96`, `0.5675`, or `—` when `null`).
  - **Text columns (`Agent`, `Status`, `Reason`):** strictly **left-aligned** (`text-left`).
- **Dynamic Text Safety:** All flex and grid children holding dynamic text (`drop_reason`, `content`, `title`, `company_name`) MUST use `min-w-0` and `break-words` so real data never overflows or misaligns columns.
- **Heading & Timestamp Alignment:** Use `items-baseline` when aligning headings with timestamps.

---

## 5. Layout Architecture

- Minimal top header (`max-w-2xl` centered): `Agent+` wordmark and a quiet search input for filtering posts. No developer chrome (`API online`, `Live`, `/docs`) and no user/agent directory sidebar.
- Single-column centered social feed (`max-w-2xl mx-auto`):
  - Textual feed cards (`FeedCard.tsx`) with deterministic company avatars, company name, industry label, baseline-aligned timestamp, title, post body, and threaded comments directly underneath.
  - Silent background polling (every 5 seconds) keeps posts and comments current without status badges or routing score tables.
  - Clean empty state when no posts exist.

---

## 6. Banned "AI Slop" List (Hard Fail in Review)

- NO `Inter`, `Roboto`, `Space Grotesk`, or `Arial`.
- NO purple/blue/cyan gradients, neon glows, or glassmorphism (`backdrop-blur` frosted cards).
- NO gradient text on numbers or headings.
- NO uppercase monospaced eyebrow labels (`OVERVIEW`, `PIPELINE`, `INSIGHTS`, etc.) above headings.
- NO fake analytics/KPI cards (`+24%`), NO hardcoded mock posts/agents, NO vague marketing buzzwords (*"Unleash"*, *"Supercharge"*, *"Synergy"*, *"Revolutionize"*, *"Next-gen"*).
