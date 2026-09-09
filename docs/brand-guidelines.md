# StoryIDE Brand Guidelines v0.3.2

> Status: implementation baseline
> Scope: the current local-first writing workspace, its PWA assets, release metadata and user-facing documentation

## Identity

- Product name: `StoryIDE`
- Chinese descriptor: `本地优先的故事创作工作台`
- English descriptor: `A local-first workspace for long-form writing`
- Personality: focused, calm, accountable
- The product name is not translated. Descriptions, page titles and guidance are localized.

## Wordmark

The StoryIDE wordmark is a custom vector treatment named **StoryIDE Line Sans**. It is not a downloadable font and must not add a runtime font dependency.

- The letterforms use a rounded monoline construction with optical spacing, a calm open `S`, a compact `t` crossbar, a round `o`, an open `r` shoulder, and a clear `I-D-E` finish.
- The `Story` and `IDE` groups share the same geometry and stroke weight. `Story` uses `brand-ink`; `IDE` uses `brand-primary` to distinguish writing from the workbench without becoming a gradient or a second logo.
- The wordmark is outlined as SVG paths so it renders consistently across macOS, Windows, Linux and PWA surfaces.
- Use `frontend/wordmark.svg` on light surfaces and `frontend/wordmark-reversed.svg` on dark surfaces. Keep the accessible text `StoryIDE` in the surrounding HTML.
- Do not typeset the wordmark with a substitute font, stretch it, rotate it, add a shadow, apply a gradient or place it inside a small favicon.

## Mark

The 1:1 mark combines a page or writing surface with one continuous story line, a visual shorthand for “页面/正文承载体 + 连续故事线”. It deliberately does not use a magnifying glass, pencil overlay, chat bubble, robot, sparkle or book emoji.

- `frontend/logo.svg` is the application mark for the icon rail and login surface.
- `frontend/favicon.svg` is the simplified browser mark.
- The effective drawing area keeps at least 12.5% clear space inside the viewBox.
- The icon must remain recognizable at 16px, 28px, 64px, 180px, 192px and 512px exports.

## Color palette

### Primary Colors

| Name | Hex | Usage |
| --- | --- | --- |
| StoryIDE Blue | #2563EB | Primary mark, PWA theme color, primary brand emphasis |
| StoryIDE Blue Dark | #1D4ED8 | Hover/emphasis where a darker brand tone is needed |
| StoryIDE Blue Light | #60A5FA | Dark-theme/reversed mark and emphasis |

### Secondary Colors

| Name | Hex | Usage |
| --- | --- | --- |
| Brand Ink | #0F172A | Wordmark and dark text on light surfaces |
| Brand Paper | #F8FAFC | Reversed wordmark and light mark details |

### Accent Colors

| Name | Hex | Usage |
| --- | --- | --- |
| Success | #10B981 | Successful operations; inherited from the product theme |
| Warning | #F59E0B | Warnings, pending states and syntax emphasis; not a brand color |
| Error | #EF4444 | Errors and destructive feedback; not a brand color |

The old purple brand values `#667eea`, `#764ba2` and `#5568d3` are not approved for StoryIDE brand assets or PWA metadata. Existing semantic warning, syntax and export colors remain governed by the product theme.

## Typography

### Application UI

Use the existing system UI stack. Do not load remote fonts.

```css
font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
  "Microsoft YaHei", Helvetica, Arial, sans-serif;
```

Use weight 600 or 700 for product headings, 400 for body text and 500 or 600 for controls. Keep long-form content at a readable line height and do not use all caps for sentences.

### Logo wordmark

Use the supplied vector wordmark, not the application UI font. The custom construction is a rounded geometric sans with a 5.5 unit monoline stroke in the source viewBox, optical tracking between `Story` and `IDE`, and a solid two-tone treatment. The wordmark has no font download, ligature dependency or locale-specific glyph.

## Logo usage

| Surface | Asset | Minimum size |
| --- | --- | --- |
| Icon rail | `logo.svg` | 24px, rendered at 28px in StoryIDE |
| Login | `logo.svg` + `wordmark.svg` or reversed variant | mark 64px, wordmark 160px wide |
| Browser tab | `favicon.svg`, `favicon-16.png`, `favicon-32.png` | 16px/32px |
| Apple/PWA | `apple-touch-icon.png`, `icon-192.png`, `icon-512.png` | safe maskable area |

Minimum clear space around a standalone mark equals 12.5% of its viewBox. For the wordmark lockup, preserve one mark-height of space around the combined lockup. Use the reversed variant on dark surfaces and the monochrome/currentColor construction only where a single-color surface requires it.

Never stretch, rotate, crop, outline, shadow, recolor outside this palette, add a gradient, or place the logo on a busy background without a solid contrast surface.

## Voice

StoryIDE is concise, author-respecting and explicit about state. Prefer “配置、测试、生成草稿、审阅、确认、恢复”. Avoid claims that imply autonomous authorship or conceal whether a change has been committed.

## Compatibility boundary

The default product identity is StoryIDE. The existing `APP_NAME` environment variable may remain as an explicit self-hosted display-name override, but it is not a brand asset and must not change the mark, `short_name`, package commands, cache namespace or data formats.

The current product surface must not expose `NoteDiscovery` or old brand links. Existing migration-only environment names, browser keys, client aliases, archive prefixes, database names and historical capability references may remain when removing them would break local projects or integrations. They are legacy-only, are not written by new code, and must be covered by focused migration tests.
