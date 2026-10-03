# Figma visual parity findings

## Sources and scope

- Connected Figma file: `storyIDE`; page: `StoryIDE · 界面重建` (`0:1`).
- Main frames reviewed: 101–103, dark 101–103, narrow 201–203, story data 204, delivery 205, preview 207, failure states 208, settings 209–213, graph 214–216 (light/dark), context preview 217, summary 218, and portrait slots 219.
- Live frontend was inspected at 820×1113 and at the Figma 202 viewport 768×1024. The original browser state was restored.
- No Figma or production-source edits have been made during this audit.

## Confirmed visual mismatches

1. **Frame-specific canvas colors are not represented in the current shell.** Frontend `--canvas` is `#F1F2F3`. Figma frames 101/102/201/202/203, 204, 207–209, 211–213, 216, 218 and 219 use Theme v2 canvas `#E3E7EB`; 103 and several earlier workbench frames use legacy canvas `#F1F2F3`; 205, 210, 214 and 215 use legacy page `#FAFAFB`. Figma therefore does not have one canvas color for every page.
2. **Figma's color system is mixed.** The legacy Light/Dark semantic colors map to the frontend's CSS values (for example light text `#1F2124`, field `#F2F2F3`, accent `#0285FF`). Theme v2 adds canvas/page and border/ring values: light canvas `#E3E7EB`, page `#F1F3F5`, default/ring `#E5E9EC`, strong border `#D5DADE`; dark canvas `#121315`, page `#1D1F22`, default border `#33363A`, strong `#43464B`. The app currently maps the legacy palette. Dark status/accent tints are semi-transparent in CSS but solid in Figma.
3. **Conversation card metrics/effects differ.** Figma 202 node `17:5208`: white, radius 14, padding 12, gap 8, bound ring `#E5E9EC` and subtle 0/2/6 shadow. Live implementation is white and radius 14 but uses padding 16/gap 12 and has no ring or shadow.
4. **Conversation typography and reading width differ.** Figma task title is 17px Noto Sans SC bold; implementation title is 15px semibold and the CSS stack is OS-dependent. Figma summary board 218 states a 640px answer width; CSS `--answer-max` is 576px.
5. **Narrow frame 202 rail placement differs.** At 768×1024 Figma places the main conversation at x=0 and the collapsed 36px rail on the right; current frontend keeps the rail on the left. Frame 203 at 390×844 does place the rail on the left, so this is a tablet-frame-specific layout change, not a global reversal.
6. **Graph shell spacing/background differ.** Figma graph 214 uses page `#FAFAFB` and 12px main padding. Current graph inherits the shell canvas and uses 16px padding. Current code now hides the selected-node detail pane when nothing is selected, which matches the design and earlier user feedback.
7. **Story data and delivery spacing/surfaces differ.** Figma 204's content pane is white with 12px padding/8px gap; `StoryPanel` uses 16px padding/16px gap. Figma 205's middle work surface is `#FAFAFB` with 12px padding/12px gap; the current shared workspace shell is white and `DeliveryPanel` adds a second white card.
8. **Settings layout differs at the supplied wide frame.** Figma 210's settings work surface is `#FAFAFB` with 12px padding/12px gap. Figma 213 places model/connection, project, and appearance as three side-by-side groups. Current `SettingsPage` is a white bordered card with 16px padding and a 160px group nav that shows one selected group at a time.
9. **Routine connection status is shown in the frontend base conversation.** Figma 101/102/202 have no normal-state `已连接` row; the implementation renders one. Figma 208 does show reconnect/failure/exception states, so those states must remain available.
10. **Markdown preview heading rule remains unresolved.** Figma's summary board says h1/h2 have a horizontal rule; current `.markdown-preview` CSS has no border rule. The full frame tree did not expose the line as a distinct node, so confirm against the stored frame screenshot before implementing.

## Figma-internal geometry conflict

- Detailed frame 102 sets conversation node `17:3121` to 492px wide; frame 217 also sets conversation node `18:8876` to 492px. Summary frame 218's text says 500px. Current frontend layout computes about 500px at 1440×900. The implementation plan uses the two detailed frame trees as the measurable reference and retains the summary-board contradiction in this audit.

## Coverage notes

- Existing `docs/implementation/figma-proposal-status.md` marks most feature frames implemented. Current source contains the graph, story data, delivery, settings, preview, context-reference, and exception-state implementations; these functional checkmarks do not prove exact visual parity.
- Figma 213 (`18:7195`) explicitly composes model/connection, project, and appearance as three side-by-side groups at 3000px. Current `SettingsPage` uses a fixed 160px group navigation and shows one selected group at a time; this is a confirmed structural difference at the supplied Figma viewport.
- Earlier single-page statuses should be rechecked at their exact frames during implementation; color-token differences affect multiple otherwise-complete frames.

## Follow-up: story data English enum labels

- Browser evidence showed `World Rule`, `located_in_active`, and English relation-type options. `/story/entity-types` title-cases canonical IDs; `/story/relation-types` supplies Chinese aliases alongside canonical IDs and English descriptions.
- The frontend had rendered server labels/IDs directly and dropped relation aliases. Story data now uses Chinese labels for built-in entity/relation types and relation, fact, and thread status/confidence values, while preserving API option values. Old suffixed relation IDs such as `located_in_active` resolve to the base Chinese relation label only in the view.
- Refreshed the 8765 story-data page and confirmed “世界规则”, “示例世界 · 位于 · 有效”, and 18 Chinese relationship options in the accessible tree; option values remain canonical IDs. `npm --prefix frontend run build` passed. No automated tests were run.

## Follow-up: story selection and confirmed status colors

- Figma frame 204 node `17:5580` binds the selected-person background to legacy `accent/tint #E9F3FF`; its check node `17:5586` binds to `accent/default #0285FF`.
- Confirmed badge frame `17:5630` is 49×22, radius 6, horizontal padding 8, fill `status/success-tint #E8F5ED`; text node `17:5631` uses `status/success #00702D`.
- Existing light tokens already resolve to these exact Figma values. The source mismatch was the use of `bg-hover-2`/gray check and neutral badge classes in the story components.
- Figma Theme/Dark variables specify accent tint `#27374A`, success tint `#263931`, and success text `#3CBB72`; replacing the local alpha tints now maps both modes to the source.
- After build, the live 8765 page was refreshed and checked at 1093×1109 with “示例人物” selected; the light-blue row/check and green confirmed badge were visible. Build/typecheck succeeded; no automated tests were run.

## Follow-up: detail-header kind badge

- The user clarified that “示例人物旁边的人物” meant the type badge beside the detail title, not the selected row in the left tree.
- Figma frame 204 node `17:5628` is 38×22, radius 6, fill `accent/tint #E9F3FF`; child `17:5629` uses `accent/ink #0070DD`.
- The component had remained on neutral `bg-inset` / `text-ink-2`. It now uses `bg-accent-tint` / `text-accent-ink` with matching 22px height, 6px radius, and 8px horizontal padding.
- Fresh 8765 page verification at 1093×1109 showed the kind badge blue with the confirmed status badge green. Frontend build/typecheck passed; no automated tests were run.

## Existing workspace state

- The branch is `codex/figma-frontend-proposal` and contains pre-existing modified/untracked work, including `AgentWorkspace.tsx`, `ProjectShell.tsx`, graph and settings files, docs, `.agents/`, `.scratch/`, and model-settings plan/spec files. This audit has not changed or discarded those files.

## Implementation outcome (2026-10-02)

- Implemented the frame-scoped light/dark surface and border tokens, conversation card ring/shadow and 12px/8px spacing, 17px title, 640px answer measure, routine status hiding, 768px task-only right rail, and the graph/story/delivery/settings layout corrections.
- Manual source-preview review covered 1440×900, 1032×768, 768×1024, 390×844, and 3000×800. The 768px rail moves right only for a collapsed task-only workspace; mobile and open-document split layouts keep it left. At 3000px, settings shows model/connection, project, and appearance side by side without horizontal overflow.
- Technical diagnosis remains accessible from the task More menu. Exceptional connecting/retry/failure states remain visible.
- Unresolved: the Figma file's exact dark status-tint values are unavailable in the reviewed variable evidence, so existing alpha tints remain; frame 207's source image is unavailable, so no h1/h2 underline was added. Frame 102/217's detailed 492px width and frame 218's 500px summary remain contradictory; no hard-coded width was added.
- No automated tests were run. After the user reported the running page had not changed, `npm run build` in `frontend/` completed successfully (typecheck + Vite build); 8765 served the new JS/CSS hashes with HTTP 200 without a backend restart. The temporary preview server/config were cleaned up.
