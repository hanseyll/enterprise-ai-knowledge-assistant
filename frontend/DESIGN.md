---
name: Knowledge Assistant
colors:
  light:
    paper: "#f6f6f3"
    surface: "#ffffff"
    sunken: "#efefeb"
    line: "#e1e1dc"
    line-strong: "#cbcbc4"
    ink: "#17191c"
    ink-2: "#4d525a"
    ink-3: "#666b73"
    accent: "#1a5f7a"
    accent-hover: "#144c62"
    accent-tint: "#e5eff2"
    on-accent: "#ffffff"
    success: "#2e6b3d"
    warning: "#875600"
    danger: "#a5332b"
  dark:
    paper: "#121416"
    surface: "#1a1d20"
    sunken: "#212528"
    line: "#2d3236"
    line-strong: "#41474c"
    ink: "#e9eaeb"
    ink-2: "#b5b9be"
    ink-3: "#949aa0"
    accent: "#7ab8cd"
    accent-hover: "#96c8da"
    accent-tint: "#1c2f36"
    on-accent: "#0d1a1f"
    success: "#83c493"
    warning: "#e0b45c"
    danger: "#ee8d83"
typography:
  family: "system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif"
  mono: "ui-monospace, 'SF Mono', 'Cascadia Code', Consolas, monospace"
  scale: [13, 14, 16, 18, 22, 28]
  body: { size: 16, line: 1.6 }
spacing: [4, 8, 12, 16, 24, 32, 48, 64]
rounded: { sm: 4, md: 6, lg: 8 }
motion: { in: 150ms, out: 120ms, ease: "cubic-bezier(.2,.8,.2,1)" }
---

# Knowledge Assistant: design

Rules for the web UI in `frontend/`. Tokens live at the top of `src/styles.css`; this
file explains them. Built with the user-level `frontend-taste` skill.

## Overview
An internal tool for asking questions over company documents and checking where each
answer came from. It should feel like a well-kept reference library: quiet, legible,
exact. Sources and access rules are the product, so they get the clearest typography,
not the loudest colour.

## Colours
- Neutral first: paper, surface, sunken, two hairline greys, three inks. Greys are
  slightly warm and share one temperature.
- **One accent, petrol blue** (`accent`). It marks the primary action, links, focus,
  the active citation and selection. Nothing else is chromatic.
- Status colours appear as a small dot plus text, or as the border and text of a notice,
  never as filled pills.
- Contrast (light): ink on paper ≈ 16:1, ink-2 ≈ 7.4:1, ink-3 ≈ 5.2:1 (labels only),
  accent on surface ≈ 7:1. Dark mode uses its own values, not an inversion.

## Typography
System UI stack, no web font to load. Body 16 px / 1.6. Labels 13–14 px weight 500.
Headings weight 600 with −0.01em tracking from 22 px up. Sentence case everywhere,
including table headers. Mono only for model names, IDs and scores. Tabular numbers in
tables and metrics. Nothing below 13 px.

| Role | Size | Weight |
|---|---|---|
| Page title | 28 | 600 |
| Section / drawer title | 18 | 600 |
| Body, answers | 16 | 400 |
| Table cells, controls | 14–15 | 400–500 |
| Labels, meta, badges | 13 | 500 |

## Layout
Sidebar 240 px + content (max 1080 px; chat column 760 px). Spacing steps
4/8/12/16/24/32/48/64. Below 860 px the sidebar becomes a top bar with icon-only nav.

## Elevation
Hairlines separate everything. The one shadow (`--shadow-float`) is reserved for layers
that float: the persona menu and the document drawer.

## Shapes
4 px badges, chips and inputs' inner parts · 6 px buttons and inputs · 8 px cards,
panels and the composer.

## Components
- **Button**: primary (filled accent, one per view), secondary (surface + hairline),
  quiet (text only, for icon actions in rows). 40 px high (32 px `btn-sm` inside dense
  rows). States: hover, focus-visible ring, active press, disabled, loading spinner.
- **Input/select/textarea**: 40 px, hairline, accent border + ring on focus.
- **Badge**: 4 px radius, hairline, transparent; optional coloured dot.
- **Notice**: sunken background, hairline, icon carries the colour; danger/warning
  variants tint the border and text.
- **Citation chip** `[S1]`: accent tint, 13 px mono; pressed = filled accent.
- **Question**: plain text with a left accent rule, not a chat bubble.
- **Avatar**: neutral circle with initials; personas differ by name, not by colour.
- **Table**: sentence-case headers on sunken, hairline rows, hover = sunken.
- **Empty / loading / error / not found**: each has a written state.

## Copy
Plain and specific. Buttons are verbs ("Ask", "Compare", "Upload files"). Errors say
what happened and what to do. No arrows after links, no exclamation marks, no hype
words. Persona names (Alice, Bob, Carol) stay: they are the classic access-control cast
and the API and tests use them.

## Motion
Colour and border changes only, 150 ms in / 120 ms out, under
`(hover:hover) and (pointer:fine)`. No lifts, no pulses under
`prefers-reduced-motion`. Spinners stay (they carry meaning).

## Do / don't
- Do keep one filled button per view. Don't add a second accent for "variety".
- Do use hairlines. Don't put shadows on cards.
- Do write states. Don't leave a blank table.

## Known gaps
- No custom illustration or logo beyond the favicon mark.
- Charts on the usage page are a table, not a chart.
- Dark mode follows the OS; there is no manual toggle.
