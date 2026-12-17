# Yanxu Story Brand Guidelines v0.6.3a2

> Status: current baseline (2026-12-17)
> Scope: the current local-first writing workspace, its PWA assets, release metadata and user-facing documentation
> 2026-09-21: the mark was redrawn for the React workspace. Locations and the
> regeneration command moved; the concept ("页面/正文承载体 + 连续故事线"), the palette and
> the flat-fill rule did not. See "Where the assets live" below.

## Where the assets live

| Asset | Path | Notes |
| --- | --- | --- |
| Mark master | `frontend/brand/icon-master.svg` | Square full-bleed tile; the only source for the raster ladder |
| Small-size mark | `frontend/public/favicon.svg` | One text line, 10-11 unit strokes; source for the 16/32 PNGs |
| Application lockup | `frontend/public/logo.svg` | Transparent lockup with 砚叙故事台 / Yanxu; used on the home / login surface |
| Dark lockup | `frontend/public/logo-dark.svg` | Dark-surface variant of the lockup |
| PWA manifest | `frontend/public/manifest.json` | Served at `/static/manifest.json` |
| Raster sizes | `frontend/public/{favicon-16,favicon-32,apple-touch-icon,icon-192,icon-512}.png` | Generated, never hand-edited |

Regenerate the PNGs with `node scripts/render_brand_icons.mjs` (uses the Chromium that
the browser gate already installs, so no new dependency and no network). The renderer
checks its own output pixel-wise, and `tests/test_032_branding.py` re-checks it: correct
dimensions were previously satisfied by five PNGs of a broken-image placeholder, so the
gate now requires the brand tile colour, the paper area and the story line drawn
*outside* the page edge.

## Identity

- Product name: `Yanxu Story`
- Chinese descriptor: `本地优先的故事创作工作台`
- English descriptor: `A local-first workspace for long-form writing`
- Personality: focused, calm, accountable
- The product name is not translated. Descriptions, page titles and guidance are localized.

## Wordmark

The current brand lockup is `frontend/public/logo.svg` (transparent, 480×558) with the Chinese name 砚叙故事台 and the Latin "Yanxu"; `frontend/public/logo-dark.svg` is the dark-surface variant. It is a vector lockup, not a downloadable font and must not add a runtime font dependency.

- Use the supplied vector lockup; do not typeset it with a substitute font, stretch it, rotate it, add a shadow or gradient, or place it inside a small favicon.
- Keep the accessible text `砚叙故事台 · Yanxu Story` in the surrounding HTML.
- The old StoryIDE Line Sans wordmark and `frontend/wordmark*.svg` are retired; they are not shipped and must not be reintroduced.

## Mark

The 1:1 mark is the inkstone/scroll emblem: an inkstone with a brush and the character 砚, a visual shorthand for writing and story. It deliberately does not use a magnifying glass, pencil overlay, chat bubble, robot, sparkle or book emoji.

- `frontend/public/logo.svg` is the transparent lockup used on the home / login surface; `frontend/public/logo-dark.svg` is the dark-surface variant.
- `frontend/public/favicon.svg` is the simplified browser mark, and the source for the 16px/32px PNGs.
- `frontend/brand/icon-master.svg` is the full-detail master behind the 180/192/512 rasters.
- The mark sits on a **paper tile** with an ink drawing: the tile is `#F8F4E9`, the mark is `#21201C`, and the PWA chrome uses the 墨青 canvas `#E9EDED` with theme colour `#70868B`.
- The effective drawing area keeps at least 12.5% clear space inside the viewBox.
- The icon must remain recognizable at 16px, 28px, 64px, 180px, 192px and 512px exports.

## Color palette

### Primary Colors

| Name | Hex | Usage |
| --- | --- | --- |
| Ink Green (墨青) | #70868B | PWA `theme_color`, primary brand emphasis |
| Ink Green Deep | #5A6E73 | Hover/emphasis where a darker brand tone is needed |
| Ink Green Light | #93A6AA | Dark-theme/reversed emphasis |

### Secondary Colors

| Name | Hex | Usage |
| --- | --- | --- |
| Brand Ink | #21201C | Wordmark, mark drawing and dark text on light surfaces |
| Icon Paper | #F8F4E9 | Icon tile behind the mark |
| Canvas | #E9EDED | PWA `background_color` and the workspace canvas |

> The pre-2026-11 palette (StoryIDE Blue `#2563EB` / `#1D4ED8` / `#60A5FA`, paper `#F8FAFC`)
> is retired. Blue survives only in third-party UI chrome, never in brand assets or PWA metadata.

### Accent Colors

| Name | Hex | Usage |
| --- | --- | --- |
| Success | #10B981 | Successful operations; inherited from the product theme |
| Warning | #F59E0B | Warnings, pending states and syntax emphasis; not a brand color |
| Error | #EF4444 | Errors and destructive feedback; not a brand color |

The old purple brand values `#667eea`, `#764ba2` and `#5568d3` are not approved for Yanxu Story brand assets or PWA metadata. Existing semantic warning, syntax and export colors remain governed by the product theme.

## Typography

### Application UI

Use the existing system UI stack. Do not load remote fonts.

```css
font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
  "Microsoft YaHei", Helvetica, Arial, sans-serif;
```

Use weight 600 or 700 for product headings, 400 for body text and 500 or 600 for controls. Keep long-form content at a readable line height and do not use all caps for sentences.

### Logo lockup

Use the supplied vector lockup, not the application UI font. The lockup is outlined as SVG paths so it renders consistently across macOS, Windows, Linux and PWA surfaces; it has no font download, ligature dependency or locale-specific glyph.

## Logo usage

| Surface | Asset | Minimum size |
| --- | --- | --- |
| Home / login | `logo.svg` (light) / `logo-dark.svg` (dark) | lockup 96px wide |
| Browser tab | `favicon.svg`, `favicon-16.png`, `favicon-32.png` | 16px/32px |
| Apple/PWA | `apple-touch-icon.png`, `icon-192.png`, `icon-512.png` | safe maskable area |
| Desktop app | `desktop/assets/icon.png`, `icon.ico`, `icon.icns` | 512px / multi-size |

Minimum clear space around a standalone mark equals 12.5% of its viewBox. For the wordmark lockup, preserve one mark-height of space around the combined lockup. Use the reversed variant on dark surfaces and the monochrome/currentColor construction only where a single-color surface requires it.

Never stretch, rotate, crop, outline, shadow, recolor outside this palette, add a gradient, or place the logo on a busy background without a solid contrast surface.

## Voice

Yanxu Story is concise, author-respecting and explicit about state. Prefer “配置、测试、生成草稿、审阅、确认、恢复”. Avoid claims that imply autonomous authorship or conceal whether a change has been committed.

## Compatibility boundary

The default product identity is Yanxu Story. The existing `APP_NAME` environment variable may remain as an explicit self-hosted display-name override, but it is not a brand asset and must not change the mark, package commands, cache namespace or data formats.

The current product surface must not expose `NoteDiscovery` or old brand links. Existing migration-only environment names, browser keys, client aliases, archive prefixes, database names and historical capability references may remain when removing them would break local projects or integrations. They are legacy-only, are not written by new code, and must be covered by focused migration tests.

## Desktop application icon (2026-11-04)

The native desktop app uses the current Yanxu inkstone/scroll emblem already shipped
as `frontend/public/icon-512.png`. Export the same artwork with
`node scripts/render_desktop_icons.mjs`; this creates `desktop/assets/icon.png`
(byte-identical to that launcher image), multi-size `icon.ico`, and `icon.icns`
(including a 1024px representation for macOS). This is a format conversion and size
ladder, not a logo redesign. Do not substitute Electron's default app icon.

Forge embeds the ICNS/ICO into application bundles and uses the matching maker icons
for macOS DMG and Windows Setup.exe. BrowserWindow loads the PNG for native window
and Linux dock icons. The Linux portable ZIP does not install a system menu entry.
