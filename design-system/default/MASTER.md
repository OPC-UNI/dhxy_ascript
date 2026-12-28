# Design System Master File

> **LOGIC:** When building a specific page, first check `design-system/pages/[page-name].md`.
> If that file exists, its rules **override** this Master file.
> If not, strictly follow the rules below.

---

**Project:** 啄木鸟
**Generated:** 2026-11-02 21:30:28
**Category:** RPA / Automation Dashboard
**Design Dials:** Variance 4/10 (Balanced / Modern) | Motion 2/10 (Subtle) | Density 8/10 (Dense / Dashboard)

---

## Global Rules

### Color Palette

双主题以低饱和中性色阶为骨架，翠绿只作单一品牌强调色；状态色（朱红/暖金/黛蓝）
降饱和并限制在小面积文字、圆点与细描边，不做大面积彩色填充。组件只引用语义令牌，
不写裸 hex。

#### 夜间（默认）：中性石墨

| Role | Hex | CSS Variable |
|------|-----|--------------|
| Background | `#0E0F10` | `--bg` |
| Surface / Panel | `#161718` | `--panel` |
| Surface Elevated | `#1D1E21` | `--panel2` |
| Card | `#1A1B1D` | `--card-bg` |
| Border | `#2A2B2E` | `--border` |
| Border Strong | `#383A3F` | `--border2` |
| Foreground | `#ECEDEE` | `--text` |
| Muted Foreground | `#8E929A` | `--text-dim` |
| Accent (text/icon) | `#57C59A` | `--accent` |
| Solid Accent | `#1B7A5B` | `--accent-dim` / `--accent-solid` |
| On Accent | `#FFFFFF` | `--on-accent` |
| Gold / Attention | `#C9A76B` | `--gold` |
| Seal Red | `#B04336` | `--seal` |
| Danger Text | `#E28989` | `--danger-text` |
| Danger Solid | `#B54343` | `--danger` |
| Team / Info Blue | `#8AB0DD` | `--team` |

#### 日间（body.light）：暖白纸感

| Role | Hex | CSS Variable |
|------|-----|--------------|
| Background | `#F4F4F2` | `--bg` |
| Surface / Panel | `#FFFFFF` | `--panel` |
| Surface Elevated | `#F3F3F1` | `--panel2` |
| Border | `#E2E2DE` | `--border` |
| Border Strong | `#CDCEC8` | `--border2` |
| Foreground | `#17181A` | `--text` |
| Muted Foreground | `#666A72` | `--text-dim` |
| Accent (text/icon) | `#0E6B4E` | `--accent` |
| Solid Accent | `#0E6B4E` | `--accent-dim` / `--accent-solid` |
| On Accent | `#FFFFFF` | `--on-accent` |
| Gold / Attention | `#7C5F24` | `--gold` |
| Seal Red | `#B04336` | `--seal` |
| Danger Text | `#B23B3B` | `--danger-text` |
| Danger Solid | `#B23B3B` | `--danger` |
| Team / Info Blue | `#2C5D96` | `--team` |

**Color Notes:** 夜间中性石墨、日间暖白；翠绿 = 运行/主操作（仅文字/图标/描边与小圆点），
实心主按钮用深翠绿配白字；朱红/暖金/黛蓝作状态点缀；局域网控制台缩略图上的玻璃胶囊
固定深色（不随主题）保证图像上方可读性。

### Typography

- **Heading Font:** Fira Code
- **Body Font:** Fira Sans
- **Mood:** dashboard, data, analytics, code, technical, precise
- **Google Fonts:** [Fira Code + Fira Sans](https://fonts.googleapis.com/css2?family=Fira+Code:wght@400;500;600;700&family=Fira+Sans:wght@300;400;500;600;700&display=swap)

**CSS Import:**
```css
@import url('https://fonts.googleapis.com/css2?family=Fira+Code:wght@400;500;600;700&family=Fira+Sans:wght@300;400;500;600;700&display=swap');
```

### Spacing Variables

*Density: 8/10 — Dense / Dashboard*

| Token | Value | Usage |
|-------|-------|-------|
| `--space-xs` | `2px` / `0.125rem` | Tight gaps |
| `--space-sm` | `4px` / `0.25rem` | Icon gaps, inline spacing |
| `--space-md` | `8px` / `0.5rem` | Standard padding |
| `--space-lg` | `12px` / `0.75rem` | Section padding |
| `--space-xl` | `16px` / `1rem` | Large gaps |
| `--space-2xl` | `24px` / `1.5rem` | Section margins |
| `--space-3xl` | `32px` / `2rem` | Hero padding |

### Shadow Depths

| Level | Value | Usage |
|-------|-------|-------|
| `--shadow-sm` | `0 1px 2px rgba(0,0,0,0.05)` | Subtle lift |
| `--shadow-md` | `0 4px 6px rgba(0,0,0,0.1)` | Cards, buttons |
| `--shadow-lg` | `0 10px 15px rgba(0,0,0,0.1)` | Modals, dropdowns |
| `--shadow-xl` | `0 20px 25px rgba(0,0,0,0.15)` | Hero images, featured cards |

---

## Component Specs

### Buttons

```css
/* Primary Button */
.btn-primary {
  background: #16A34A;
  color: #0F172A;
  padding: 12px 24px;
  border-radius: 8px;
  font-weight: 600;
  transition: all 200ms ease;
  cursor: pointer;
}

.btn-primary:hover {
  opacity: 0.9;
  transform: translateY(-1px);
}

/* Secondary Button */
.btn-secondary {
  background: transparent;
  color: #F8FAFC;
  border: 2px solid #0F172A;
  padding: 12px 24px;
  border-radius: 8px;
  font-weight: 600;
  transition: all 200ms ease;
  cursor: pointer;
}
```

### Cards

```css
.card {
  background: #020617;
  border-radius: 12px;
  padding: 24px;
  box-shadow: var(--shadow-md);
  transition: all 200ms ease;
  cursor: pointer;
}

.card:hover {
  box-shadow: var(--shadow-lg);
  transform: translateY(-2px);
}
```

### Inputs

```css
.input {
  padding: 12px 16px;
  border: 1px solid #E2E8F0;
  border-radius: 8px;
  font-size: 16px;
  transition: border-color 200ms ease;
}

.input:focus {
  border-color: #0F172A;
  outline: none;
  box-shadow: 0 0 0 3px #0F172A20;
}
```

### Modals

```css
.modal-overlay {
  background: rgba(0, 0, 0, 0.5);
  backdrop-filter: blur(4px);
}

.modal {
  background: white;
  border-radius: 16px;
  padding: 32px;
  box-shadow: var(--shadow-xl);
  max-width: 500px;
  width: 90%;
}
```

---

## Style Guidelines

**Style:** Quiet Neutral Dark (Graphite) + Warm Daylight

**Keywords:** Dark theme, low light, neutral graphite, restrained accent, low saturation, editorial, premium tool, eye-friendly, clean day mode

**Best For:** Night-mode apps, coding platforms, entertainment, eye-strain prevention, OLED devices, low-light

**Key Effects:** Minimal glow (text-shadow: 0 0 10px), dark-to-light transitions, low white emission, high readability, visible focus

### Page Pattern

**Pattern Name:** Real-Time / Operations Landing

- **Conversion Strategy:** Offer a demo or sandbox and show trust signals. Label telemetry as live only when backed by a current source, with update time and stale state. Provide pause/hide or update-frequency controls for tickers and previews, stop offscreen/hidden work, support keyboard controls, and render a static final snapshot under reduced motion.
- **CTA Placement:** Primary CTA in nav + After metrics
- **Section Order:** Hero (product + live preview or status) > Key metrics/indicators > How it works > CTA (Start trial / Contact)

---

## Motion

**Scroll Reveal** (Subtle) — Trigger: scroll (viewport enter) | Duration: 300-400ms | Easing: `power1.out`

```js
gsap.from(el, { opacity: 0, y: 12, duration: 0.35, ease: 'power1.out', scrollTrigger: { trigger: el, start: 'top 90%', toggleActions: 'play none none reverse' } });
```

**Framework notes:** Requires the ScrollTrigger plugin registered once via gsap.registerPlugin(ScrollTrigger); Use matchMedia('(prefers-reduced-motion: reduce)') to skip non-essential motion and render the final state immediately

- ✅ Keep the y offset small (8-16px) so it reads as a fade, not a slide
- ❌ Don't reveal below-the-fold content needed for SEO/crawlers as invisible-by-default without a no-JS fallback
- ⚡ toggleActions 'play none none reverse' avoids re-triggering on every scroll direction change

---

## Anti-Patterns (Do NOT Use)

- ❌ Slow dashboards
- ❌ decorative charts
- ❌ hidden error states

### Additional Forbidden Patterns

- ❌ **Emojis as icons** — Use SVG icons (Heroicons, Lucide, Simple Icons)
- ❌ **Missing cursor:pointer** — All clickable elements must have cursor:pointer
- ❌ **Layout-shifting hovers** — Avoid scale transforms that shift layout
- ❌ **Low contrast text** — Maintain 4.5:1 minimum contrast ratio
- ❌ **Instant state changes** — Always use transitions (150-300ms)
- ❌ **Invisible focus states** — Focus states must be visible for a11y

---

## Pre-Delivery Checklist

Before delivering any UI code, verify:

- [ ] No emojis used as icons (use SVG instead)
- [ ] All icons from consistent icon set (Heroicons/Lucide)
- [ ] `cursor-pointer` on all clickable elements
- [ ] Hover states with smooth transitions (150-300ms)
- [ ] Light mode: text contrast 4.5:1 minimum
- [ ] Focus states visible for keyboard navigation
- [ ] `prefers-reduced-motion` respected
- [ ] Responsive: 375px, 768px, 1024px, 1440px
- [ ] No content hidden behind fixed navbars
- [ ] No horizontal scroll on mobile
