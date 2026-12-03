---
name: Knowledge Assistant
direction: editorial, "a well-kept reference library"
colors:
  light:
    paper: "#f4f1e9"
    leaf: "#fbfaf6"
    sunken: "#ece7db"
    rule: "#ddd7c9"
    rule-strong: "#c4bca9"
    ink: "#1e1c18"
    ink-2: "#4f4a40"
    ink-3: "#6b6558"
    accent: "#2d5a45"
    accent-hover: "#234837"
    accent-tint: "#e3ebe4"
    success: "#2e6b3d"
    warning: "#875600"
    danger: "#9e2f25"
  dark:
    paper: "#171613"
    leaf: "#1e1c19"
    sunken: "#26241f"
    rule: "#34312b"
    rule-strong: "#4a463d"
    ink: "#ece7dc"
    ink-2: "#bdb6a7"
    ink-3: "#9a9385"
    accent: "#8fc1a5"
    accent-hover: "#a9d1ba"
    accent-tint: "#22302a"
    success: "#8cc79a"
    warning: "#ddb15f"
    danger: "#ec8e82"
typography:
  serif: "Newsreader Variable (OFL, self-hosted via @fontsource), Georgia fallback"
  sans: "Inter Variable (OFL), system-ui fallback"
  mono: "JetBrains Mono Variable (OFL), ui-monospace fallback"
  reading: { size: 20, line: 1.6, family: serif }
  ui: { size: 15, family: sans }
spacing: [4, 8, 12, 16, 24, 32, 48, 64]
rounded: { xs: 2, sm: 4, md: 6 }
motion: { in: 150ms, out: 120ms, ease: "cubic-bezier(.2,.8,.2,1)" }
---

# Knowledge Assistant: design

Rules for the web UI in `frontend/`. Tokens are at the top of `src/styles.css`.
Written with the user-level `frontend-taste` skill.

## Point of view
The product is about answers you can **check**. So it looks like a reference library or a
well-edited book, not a chat app: questions are headlines, answers are set as text, and
sources sit in the margin as numbered notes. Paper and ink, one bookcloth-green accent.

## Signature elements
1. **Margin notes.** Each answer has its sources in a right-hand column, numbered like
   footnotes; the superscript marker in the text and the note highlight each other.
   Below 900 px the notes move under the answer.
2. **The access stamp.** A restricted document carries a small, slightly rotated
   "Restricted · group" stamp, like a library card (catalogue, document panel).
3. **Title page and access table.** Sign-in opens like a book's title page and shows who
   can read what before you choose a persona.

## Vocabulary
Ask · Catalogue (documents) · Search lab · Ledger (usage and cost). The reader card in
the spine says who you are reading as.

## Colour
Warm paper neutrals; one accent, bookcloth green, for the primary action, links, focus,
footnote markers and stamps. Status colours only as a dot plus text. No gradients, no
violet. Dark mode is its own palette (dark paper, light green accent), not an inversion.

## Typography
| Role | Family | Size |
|---|---|---|
| Title page h1 | serif 500 | 52 |
| Page title / welcome | serif 500 | 36–44 |
| Question (entry headline) | serif 500 | 34 (28 on mobile) |
| Answer and passages | serif 400 | 20 / 18 |
| Note titles, document titles | serif italic / roman | 17–18 |
| UI, controls, tables | sans | 15 |
| Labels, meta, colophon | sans / mono | 13 |
Sentence case everywhere. Mono only for models, IDs, numbers in tables and the
colophon. Nothing under 13 px.

## Layout
Spine 232 px + page (max 1000 px; Ask column 960 px with a 270 px notes column).
Rules (1 px lines) separate sections; cards only for persona cards and the upload panel.
Below 860 px the spine becomes a top bar with icon links (each has an accessible name).

## Components
- **Buttons**: one filled primary per view (Ask, Compare, Sign in); secondary bordered;
  quiet text buttons for row actions. 40–44 px.
- **Composer and lab query**: a ruled line, serif 21 px, accent underline on focus.
- **Footnote marker**: superscript number in the accent; pressed = filled.
- **Persona card**: double rule on top, name in serif, a mono "call number" line.
- **Status**: coloured dot + word. **Access**: icon + word, or the stamp if restricted.
- **Empty / loading / error / not found**: written states in serif.

## Motion
Colour and border transitions only, 150 ms in / 120 ms out, under
`(hover:hover) and (pointer:fine)`. Reduced motion: no transitions, no pulse.

## Do / don't
- Do keep sources beside the claim. Don't move them back into cards under the answer.
- Do use rules and whitespace. Don't add shadows to cards.
- Do keep one accent. Don't colour personas.

## Known gaps
- The access table on sign-in names the one restricted sample document; it mirrors
  `RESTRICTED_SEED_DOCUMENTS` in `app/demo.py` and must change with it.
- The ledger is a table, not a chart. Dark mode follows the OS; no manual toggle.
- The sample corpus still uses "Acme" as the company name.
