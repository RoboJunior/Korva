# KOVA Brand Identity Guidelines

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="kova-lockup-horizontal-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="kova-lockup-horizontal.svg" />
    <img alt="KOVA Primary Logo" src="kova-lockup-horizontal.svg" width="240" />
  </picture>
</p>

## 1. Brand Symbol *The Negative-Space Keystone K*

Constructed on a strict **64 × 64** Swiss grid (`48 × 48` optical bounding box) from **three disjoint geometric planes** locked exclusively to **0° / 45° / 90°** axes:

- **Left Monolith (`13u × 48u`):** Deterministic foundation (AST truth, Git history, engineering standards).
- **Upper 45° Plane (`12.73u` perpendicular weight):** Connected knowledge graph & on-demand context.
- **Lower 45° Plane (`12.73u` perpendicular weight):** Executable policies & causal memory converging at a `90°` negative-space vertex.
- **Negative-Space Channels (`4u` vertical, `4.24u` diagonal):** Form a crisp convergence chevron (`<`) pointing into the spine, remaining legible down to `16 × 16 px`.

## 2. Vector Assets (`assets/brand/`)

| Asset | File | Use Case |
| :--- | :--- | :--- |
| Primary Horizontal (Light) | `kova-lockup-horizontal.svg` | Light docs, README, slides, white papers |
| Primary Horizontal (Dark) | `kova-lockup-horizontal-dark.svg` | Dark dashboards, GitHub dark mode, CLI web views |
| Vertical Stacked | `kova-lockup-vertical.svg` | Social preview cards, splash screens, square layouts |
| Standalone Symbol | `kova-symbol.svg` | Single-ink `currentColor` UI marks, badges, watermarks |
| Compact App Icon (Dark) | `kova-app-icon.svg` | GitHub org avatar, OS icons, 16×16 favicons (`rx=14`) |
| Compact App Icon (Light) | `kova-app-icon-light.svg` | Light-mode docks and monochrome badges |

## 3. Color System

| Token | Hex | Role |
| :--- | :--- | :--- |
| **Obsidian Carbon** | `#0B0D11` | Primary dark ink & dark canvas |
| **Alabaster White** | `#F7F8FA` | Primary light ink on dark surfaces |
| **Precision Slate** | `#64748B` | Secondary technical metadata & captions |
| **Signal Cobalt** | `#2563EB` / `#3B82F6` | Single surgical UI accent (active controls, focus rings) |

## 4. Clear Space & Minimum Sizes

- **Clear-Space Rule:** Maintain at least **`1x`** (equal to the width of the vertical Spine, `13u`) of unobstructed space on all four sides.
- **Minimum Sizes:**
  - Standalone Symbol / App Icon: **`16 × 16 px`** digital (`5 mm` print)
  - Horizontal Lockup: **`88 px`** wide digital (`22 mm` print)
  - Vertical Lockup: **`64 px`** wide digital (`18 mm` print)
- **Integrity Rules:** Never apply gradients, drop shadows, outlines, rotated orientations, or alter the `4u` negative-space channel ratio.
