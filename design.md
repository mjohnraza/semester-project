# Design System Specification — Archival Paper & Antique Gold

> Derived directly from the attached `index.html` editorial artifact and adapted for the **Agentic Digital Product Recommender** React application and OAuth 2.0 authorization workspace.

---

## 1. Design Philosophy & Aesthetic Direction

- **Theme**: *Warm Editorial Instrument / Archival Paper & Antique Gold*
- **Mood**: Authoritative, readable, calm, tactile, and transparent — evoking printed monographs and precision brass laboratory instruments rather than glossy dark-mode SaaS templates.
- **Core Visual Principles**:
  1. **Ink on Warm Paper**: High-contrast espresso ink (`#211a0f`) on cream parchment (`#faf6ec`) with warm ivory surface cards (`#fffdf8`) and warm sand instrument chrome (`#f3ead2`).
  2. **Hairline Architecture**: Structure is defined by delicate `1px` warm gold-brown rules (`rgba(139, 101, 20, 0.24)`) and generous whitespace rather than drop shadows, rounded pill clutter, or gradient glows.
  3. **Editorial Ornamentation**: Sparing, intentional classical accents — rotated 45° gold diamond rule dividers, italicized Roman numerals (`I`, `II`, `III`, `IV`, `V`), centered top/bottom hairline blockquotes, and crisp inverted ink-to-gold hover buttons.
  4. **Instrument Precision**: Telemetry readouts, token expiry countdowns, confidence percentages, and evaluation benchmarks use `tabular-nums` alignment and dedicated instrument panels.

---

## 2. Color Tokens

### 2.1 Core Surface, Ink & Gold Palette (Exact Match to `index.html`)

| Token | Hex / Value | Role |
| :--- | :--- | :--- |
| `--bg` | `#faf6ec` | Primary page canvas (warm cream parchment) |
| `--surface` | `#fffdf8` | Elevated instrument panels, recommendation cards, modals (warm ivory) |
| `--surface-alt` | `#f3ead2` | Sticky instrument top bar, secondary headers, table headers (warm sand) |
| `--rule` | `rgba(139, 101, 20, 0.24)` | All hairline dividers, panel borders, control borders, dot indicators |
| `--ink` | `#211a0f` | Primary headings, body copy, active button fills (deep espresso) |
| `--ink-soft` | `#786646` | Muted metadata, labels, intros, secondary captions (warm bronze) |
| `--gold` | `#93630f` | Primary interactive accent, timer readout, labels, hover ink (antique gold) |
| `--gold-bright` | `#b9860f` | List markers, left accent border on callouts, Roman numerals, active dots |
| `--gold-wash` | `rgba(185, 134, 15, 0.09)` | Highlight callout fill for grounded rationales and scope explanations |

### 2.2 Semantic Status Tokens (Harmonized with Archival Paper)

| Token | Value | Background Wash | Usage |
| :--- | :--- | :--- | :--- |
| `--status-success` | `#2e6041` | `rgba(46, 96, 65, 0.09)` | Verified evidence, passed checks, active OAuth session, OSS badge |
| `--status-warning` | `#93630f` | `rgba(185, 134, 15, 0.10)` | Medium confidence, considerations, expiring session warning |
| `--status-error` | `#9a3426` | `rgba(154, 52, 38, 0.09)` | `401 Unauthorized`, `403 Insufficient Scope`, revoked token, errors |

---

## 3. Typography System

### 3.1 Font Families

```css
@import url('https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@0,9..144,300..700;1,9..144,400..600&family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');
```

- **Display & Editorial Serif (`Fraunces`)**:
  - `h1` page titles (`font-weight: 480`, `2.7rem` desktop / `2.15rem` mobile, `line-height: 1.1`, `letter-spacing: -0.01em`, `font-optical-sizing: auto`)
  - `h2` section headings (`font-weight: 480`, `1.55rem`, `line-height: 1.28`, `letter-spacing: -0.003em`)
  - Roman numeral indices (`.need-num`: `italic`, `font-weight: 400`, `1.5rem`, `--gold-bright`)
  - Instrument numeric counters (`#time`: `1.65rem`, `font-weight: 500`, `font-variant-numeric: tabular-nums`, `--gold`)
  - Blockquotes (`italic`, `font-weight: 420`, `1.4rem`, `line-height: 1.5`)
  - Card prompts & section labels (`italic`, `0.95rem`, `--gold`)
- **UI & Body Sans (`Inter`)**:
  - Default body text (`line-height: 1.7`, `-webkit-font-smoothing: antialiased`)
  - Subheadings (`h3`: `font-weight: 600`, `1.02rem`)
  - Form inputs, selects, buttons (`0.88rem`, `font-weight: 500`), muted labels (`.small`: `0.92rem`, `--ink-soft`)
- **Technical Monospace (`JetBrains Mono`)**:
  - Trace IDs, OAuth 2.0 PKCE `code_challenge` hashes, JWT header/payload inspection, OAuth scopes (`read:audit`, `write:crawl`), and CLI commands.

---

## 4. Signature Components & Layout Motifs

### 4.1 Page Container & Editorial Rhythm
- Centered column architecture (`max-width: 1080px` for workspace views, `760px` for editorial focus views such as OAuth Consent and Documentation).
- Generous outer padding (`36px 24px 100px`) with sections separated by `1px solid var(--rule)` and `36px–40px` vertical breathing room.

### 4.2 Sticky Translucent Instrument Bar (`.timer` -> `InstrumentBar`)
- `position: sticky; top: 14px; z-index: 20;`
- `background: var(--surface-alt); border: 1px solid var(--rule); backdrop-filter: blur(6px);`
- `padding: 12px 20px;`
- Houses:
  - Brand mark + workspace navigation tabs (`I. Studio`, `II. Catalog`, `III. Benchmark`, `IV. Audit`, `V. LoRA & Crawl`, `VI. OAuth & Access`)
  - Live OAuth 2.0 token countdown readout (`MM:SS` in `Fraunces` tabular numerals)
  - Authenticated user badge + role indicator (`Admin`, `Analyst`, `Viewer`) + Sign Out / Refresh controls.

### 4.3 Diamond Rule Ornament (`.rule-orn`)
- Flex row (`align-items: center; gap: 12px;`) with `::before` and `::after` `1px` rules in `--rule`, surrounding a `6px × 6px` square (`border: 1px solid var(--gold); transform: rotate(45deg);`).
- Used beneath primary page headers (`<h1>`) to anchor the editorial transition from headline to interactive instrument panels.

### 4.4 Instrument Panel (`.tool-panel`)
- `background: var(--surface); border: 1px solid var(--rule); padding: 28px 32px;`
- Sharp corners (`border-radius: 0` or `2px`), no ambient drop shadows.
- Used for search controls, recommendation cards, OAuth 2.0 login & consent dialogs, benchmark matrices, and audit log drawers.

### 4.5 Roman Numeral Process Rows (`.need`)
- Two-column CSS grid: `grid-template-columns: 40px 1fr; gap: 4px 18px;`
- Column 1 displays italic `Fraunces` gold Roman numerals (`I`, `II`, `III`, `IV`, `V`).
- Column 2 displays `h3` title + crisp `p` summary.
- Powers both the **5-Stage Multi-Agent Orchestrator Pipeline** (`Requirement Analysis` → `Web Research` → `Hybrid RAG` → `LoRA Ranking` → `Evidence Verification`) and the **OAuth 2.0 Authorization Code + PKCE Handshake Steps**.

### 4.6 Gold-Wash Callout Block (`.flashcard-answer`)
- `background: var(--gold-wash); border-left: 2px solid var(--gold-bright); padding: 18px 22px;`
- Accompanied by an italic `Fraunces` gold label (`Grounded Rationale`, `Granted Scopes`, `PKCE Verification`).
- Used for grounded recommendation explanations, agent verification notes, and decoded JWT scope claims.

### 4.7 Editorial Blockquote (`blockquote`)
- Centered `Fraunces` italic (`1.4rem`, `line-height: 1.5`) bracketed above and below by `34px × 1px` centered `--gold` hairlines.
- Used for benchmark executive summaries and architectural thesis callouts.

### 4.8 Buttons & Interactive Controls
- **Secondary Architectural Button**:
  - `border: 1px solid var(--rule); background: var(--surface); color: var(--ink); padding: 9px 15px; font-weight: 500;`
  - Hover: `border-color: var(--gold); color: var(--gold);`
- **Primary Ink Action Button** (`.btn-primary`, `.reveal-btn`, `.timer button`):
  - `background: var(--ink); border: 1px solid var(--ink); color: var(--bg); padding: 10px 20px; font-weight: 500;`
  - Hover: `background: var(--gold); border-color: var(--gold); color: var(--surface);`
- **Inputs & Selects**:
  - `background: var(--surface); border: 1px solid var(--rule); color: var(--ink); padding: 10px 14px;`
  - Focus: `outline: none; border-color: var(--gold); box-shadow: 0 0 0 2px var(--gold-wash);`

### 4.9 Dot Progress Matrix (`.card-dots`)
- Centered `6px` circles (`border-radius: 50%`) showing progress across agent stages, OAuth handshake steps, or ranked items:
  - Pending: `background: var(--rule)`
  - Active: `background: var(--surface); border: 1px solid var(--gold)`
  - Completed/Verified: `background: var(--gold-bright)`

---

## 5. Responsive Rules

- **Mobile (`<= 640px`)**:
  - `h1` scales down from `2.7rem` to `2.15rem`.
  - `.timer` sticky instrument bar stacks cleanly (`flex-direction: column; align-items: flex-start;`).
  - `.tool-panel` padding tightens from `32px` to `20px`.
  - `.need` Roman column narrows from `40px` to `32px`.
  - Multi-column comparison grids collapse to single-column stacks while preserving tabular table scrolling.
- **Accessibility & Motion**:
  - All foreground/background pairs exceed WCAG AA contrast (`#211a0f` on `#faf6ec` is > 14:1; `#786646` on `#fffdf8` is > 5.2:1).
  - Transitions stay crisp and minimal (`0.15s–0.25s ease`) with zero distracting infinite pulse loops on static reading areas.

---

## 6. Mapping Views to the Design System

| Route / View | Primary Motif Used | Purpose |
| :--- | :--- | :--- |
| `/login` | `.tool-panel` + `.rule-orn` + `.need` | OAuth 2.0 PKCE sign-in, account registration, external provider launch (`Google`, `GitHub`), and quick role testing credentials |
| `/oauth/authorize` | `.tool-panel` + `.flashcard-answer` + `.btn-primary` | Standards-compliant OAuth 2.0 Consent Screen displaying `client_id`, `S256` PKCE challenge, and interactive scope toggles |
| `/oauth/callback` | `.need` (I–III) + `.card-dots` | Live OAuth 2.0 Authorization Code exchange (`state` verification, PKCE `code_verifier`, JWT token issuance) |
| `/` (Studio) | `.timer` + `.tool-panel` + `.need` (I–V) + `.flashcard-answer` | Multi-agent recommendation studio with constraint filters, 5-stage pipeline indicator, grounded rationale callouts, and user shortlist saving |
| `/catalog` | `.tool-panel` + hairline data grid | Verified digital product catalog explorer + authenticated user's Saved Shortlist |
| `/evaluate` | `blockquote` + hairline comparison matrix | Comparative Benchmark (Baseline Zero-shot vs Hybrid RAG vs Fine-Tuned LoRA + RAG) (`read:evaluate` scope) |
| `/audit` | `.tool-panel` + monospace trace feed | OpenTelemetry Audit Trail inspector with trace filtering & latency readouts (`read:audit` scope) |
| `/admin-lab` | `.tool-panel` + `.flashcard-answer` | Live Firecrawl/Playwright Web Crawler (`write:crawl`) & LoRA Adapter Training Lab (`admin:lora`) |
| `/access` | `.tool-panel` + `.flashcard-answer` | Decoded JWT claims, OIDC discovery inspection, active sessions, token revocation, and Admin RBAC role manager (`admin:users`) |
