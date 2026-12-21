# The theme layer

Matters whenever you write a colour or a size.

Working notes for MM-Companion, split out of [AGENTS.md](../../AGENTS.md).

**Never hardcode a colour, radius, border width, column minimum or font size in
widget code.** All of them are named **tokens** read from the active theme
preset — the same rule for the *look* that "no game rules in Python" is for the
*content*. The shape:

- `src/mm_companion/ui/theme/` — `tokens.py` (the `Theme`/`Chrome` records, plus
  `rgba`/`contrast_ratio`/`measurement_backdrops`; pure data, no Qt), `loader.py`
  (discovery, `extends` resolution, caching, *and* the workspace store —
  `theme_to_dict`/`save_workspace_theme`/`delete_workspace_theme`/
  `unique_theme_id`/`is_workspace_theme`/`shadows_bundled`), `qss.py` (builds the
  app stylesheet), `palette.py` (builds the `QPalette`), `token_meta.py` +
  `token_meta.json` (friendly labels/hints/grouping for the editor — presentation
  only, never a gate on which tokens exist), and `__init__.py` (the API).
- **Read a token where you use it**: `theme.color("tint.worse")`,
  `theme.metric("radius.card")`, `theme.font_size("size.card-name")`,
  `theme.wash("accent", 0.10)` (a translucent fill of the same hue),
  `theme.box("card.margins")` (a 4-tuple), `theme.asset("die")` (which bundled
  drawing — see `ui/svg_assets.py`). Never cache one in a module constant
  — a preset switch would not reach it. An unknown name raises `UnknownToken`
  with a did-you-mean.
- Repeated snippets live in `ui/widgets.py`: `muted_style(italic=…)`,
  `tinted_style(token, bold=…)`, `BOLD_STYLE`.
- **Presets** are JSON: bundled in `ui/theme/themes/*.json`, plus anything in the
  workspace `themes/` dir (which wins on an id clash, and whose parse failure is
  skipped, never fatal). A preset may `extends` another and restate only what it
  changes. `classic` is the default and reproduces the historical native look;
  `slate-dark`, `parchment-light` and `crimson-gold` (built around the medallion
  artwork) are `chrome.mode: "styled"`. A `_`-prefixed
  key inside a token map is an inline comment and is dropped, not parsed as a
  token. A preset the Settings window writes is a **full snapshot** (every
  resolved token, no `extends`) so it stays portable; the price is that it cannot
  inherit a token added later, which `theme._lookup` pays by falling back to the
  default preset's value before raising. **`qss.build` reads the preset directly,
  not through `_lookup`, so it carries the same fallback itself** (`qss._color` /
  `qss._metric`). It did not until v0.9.2, the first release whose sheet read a
  token (`space.indent`) newer than some saved snapshots: the sheet is built at
  startup, so that one missing token was an unhandled exception before the window
  opened. Anything else that reads `theme.colors`/`theme.metrics` off a `Theme`
  rather than through the module API owes the same fallback;
  `test_a_snapshot_older_than_a_token_still_builds` guards the sheet's.
- **Three mechanisms, and which does what.** `theme.apply(app)` installs all
  three, and mixing them up is the main way to break this:
  1. **Palette** (`styled` only) — colour for ordinary widgets, reaching them
     through Qt's own inheritance. It is also what any `palette(role)` token
     value resolves against. A `system` preset installs none, so the app keeps
     following the OS light/dark setting.
  2. **Application font** — the family only. Sizes never go here.
  3. **Stylesheet** — geometry, the object-named block chrome, and the menu/tab
     classes the native Windows style paints from the *system* theme and which
     therefore ignore the palette.
- **Four rules, each guarded by a test in `tests/ui/theme/test_theme_qss.py`:**
  1. Never select a bare `QFrame`/`QLabel`/`QGroupBox`/`QScrollArea` — every
     nested separator and label inherits it. Use an object name or a class that
     names a whole component. The same goes for a widget's **own** inline sheet: a
     bare `border: …; background: …` on a widget reaches every child, a
     right-click `QMenu` parented to it included. Scope it (`#pinChip { … }`,
     `#specChip { … }`). Not test-guarded: an inline sheet is not in the built
     stylesheet `tests/ui/theme/test_theme_qss.py` reads.
  2. Never set `font-size` in a stylesheet. It outranks the widget's `QFont`,
     which is what the powers cards animate through; use
     `QFont.setPointSizeF(theme.font_size(...))`.
  3. A semantic tint must clear **3.0:1** against its background — for a
     `system` preset that means against *both* a light and a dark window, since
     it cannot know which it is on. `tests/ui/theme/test_theme.py` enforces it per preset.
  4. **State a complex widget's box, give its arrow column back.** One
     `border`/`padding`/`background` on a `QSpinBox` or a `QComboBox` makes
     `QStyleSheetStyle` compute `SC_SpinBoxEditField` from the box's own padding
     rect, which knows nothing about the arrows — so the edit field spanned the
     whole widget and the `QLineEdit` was laid over both arrow buttons. The arrows
     still painted, still looked right, and the child under the cursor was the
     line edit, which took every click and ignored it. `qss._arrow_column_rules`
     restores a `padding-right` and is emitted for **every** preset, because the
     focus ring alone is box enough to trigger it (Classic was fine until a field
     was clicked into). Two things not to redo: placing the buttons yourself stops
     the platform drawing its indicator inside them (working arrows nobody can
     see), and Qt renders each border edge as a rectangle rather than mitring
     them, so the CSS-triangle substitute comes out square. **How wide that column
     is belongs to the style, not the theme** — 50px under `windows11`, 15px under
     `Fusion` — so `theme.arrow_columns(app)` measures it once and `qss.build`
     takes it; there is deliberately no token. A `make_spin_box(buttons=False)` box
     carries `theme.ARROWLESS_PROPERTY` so the sheet hands the room straight back.
     `tests/ui/widgets/test_input_arrow_columns.py` clicks a real arrow, per preset, across
     every base style Qt ships.
- **A stated `QMenu` box needs a stated `QMenu::item` padding.** The styled presets
  give `QMenu` a border and background, which hands the items to `QStyleSheetStyle`,
  and it pads them by nothing: every context menu in a styled preset had items exactly
  their text's height, flush with the menu's edges and clipped at the right (a
  one-item "Remove Damage" menu was the report, 2026-10-17). `_chrome_rules` now pads
  the menu and its items; `test_a_stated_menu_box_pads_its_items` guards it.
- A plain `QWidget` ignores a stylesheet `background` unless it sets
  `WA_StyledBackground` (a `QFrame` honours it natively). If a wash you applied
  doesn't paint, that is why.
- **A checkable `QPushButton` must say what "checked" looks like itself.** The
  sheet states a push button's box (`_chrome_rules`) but emits no
  `QPushButton:checked` — and once a box is stated, `QStyleSheetStyle` stops
  painting the platform's sunken panel, so a lit segment paints exactly like an
  unlit one. Adding the rule app-side would not fix it either, since Classic emits
  no widget chrome at all. So a segmented control carries its own widget-level
  stylesheet from tokens *every* preset defines — `_mode_toggle_style` in
  `ui/sections/power_parts/widgets.py` is the worked example, the same bargain `ui/lock.py` and
  `CompactOverlayButton` strike. `QToolButton:checked` *is* in the sheet; push
  buttons are the gap.
- **Two more of the same trap, both found by a *text* tool button.** The Notes
  toolbar's Preview toggle is the app's first text-only `QToolButton`, and it showed
  that `QToolButton` stated **no `color` in either state**: Qt fell back to white, which
  was invisible on Parchment — where the block title bars had all but lost their
  `🖈 ↗ ✕` — and a *checked* one painted no label at all on the dark presets. Both
  states state `color` now. And the **focus ring must give back as padding whatever it
  takes as border**: a widget's size hint comes from its *resting* rule, so a 2px ring
  replacing a 1px border stole two pixels from the caption ("Open…" came out "Open..").
  `_focus_padding` subtracts the difference, styled presets only — Classic states no
  resting padding to correct, and its buttons carry the platform's 80px minimum so they
  had tens of pixels of slack to lose. `QToolButton`'s resting border is `focus.width`
  for the same reason, since it has no padding to give back. Guarded as rules in
  `tests/ui/theme/test_theme_qss.py`; the *label* half is guarded again as paint in
  `tests/ui/theme/test_button_paint.py`, which must build a **real** Notes block (a standalone
  button reads fine even with the rule gone — the cascade it sits in is what matters)
  and is style-dependent, so it only bites on a real style, not under `offscreen`. The
  *ring* half has no paint test on purpose: two pixels is below what counting ink can
  tell apart, and one written for it passed with the bug present.
- **The same trap, one level up: state a colour and you own its states.** The
  menus block states a flat `color` on `QMenuBar`/`QMenu` (it has to — the native
  Windows style paints menu chrome from the *system* theme and ignores the
  palette), and that alone stopped `QStyleSheetStyle` painting a **disabled**
  entry any differently. It went unnoticed until the bar carried an action that is
  routinely disabled — Undo and Redo on an empty history — which is a button that
  looks live and does nothing. So the block also emits
  `QMenuBar::item:disabled` / `QMenu::item:disabled` in `text.muted`. Classic
  states no colour and keeps the platform's own painting, which is why the rule
  test skips a preset that states nothing rather than requiring it everywhere.
  Guarded twice, on the `test_input_arrow_columns` precedent: the *rule* in
  `tests/ui/theme/test_theme_qss.py`, the *consequence* in `tests/ui/theme/test_menu_disabled_paint.py`,
  which paints the bar and measures the glyph's ink.
  `QToolButton:disabled` is restated (rule test only) for the same reason: the Actions popup's tiles are
  tool buttons, and a greyed-out tile painted exactly like a live one on every styled
  preset until it was (`test_a_stated_tool_button_colour_restates_the_disabled_one`).
- `ui/drop_feedback.py` — `DropFeedback` gives one drop target its idle / accept
  / **reject** styling from tokens. Use it in a `dragEnterEvent` instead of
  open-coding a highlight, and call `show_reject()` on the else branch: a bare
  `event.ignore()` is invisible whenever an ancestor accepts the drag. Its
  counterpart `DropIndicator` (same module) is the thin accent insert line —
  dress the *target* with the first, mark the *place* with the second.
- **A set of colours that only mean something together belongs in a bucket
  together.** `scene.enemy` / `.friendly` / `.neutral` / `.player` are one such
  set: they say what a creature on the Scene is to the table, and their job is to
  be four colours a *glance* can tell apart, not four pleasant colours. So they get
  a `scene` bucket of their own in `token_meta.json`'s colour order, and each
  preset restates all four rather than inheriting — Parchment's accent is a brown
  and Crimson's is a red, so in both the player edge has to be a blue of its own or
  a seat and a bystander (or a seat and an enemy) look alike. They are `washed`,
  so they must stay literal `#rrggbb`.
- `ui/block_sizes.json` is the *baseline* for block bounds; a preset's `blocks`
  map overrides any bound. The GM window's blocks live there too, under `gm_`
  keys.
- The look is changed in the **Settings window** (`ui/settings/`, opened from a
  sheet's `Settings ▸ Preferences…`, the GM window's, or the launcher's Settings
  button): a `QListWidget` nav over a `QStackedWidget`, whose pages come from
  `window.PAGES` — `GeneralPage`, `ThemePage` and `GMPage`. Adding another area of
  settings is an
  entry in that tuple plus a `SettingsPage` subclass (`page.py`: `title`,
  `is_dirty`, `save`, `discard`, `needs_restart`). Which page it *opens on* is the
  caller's to say (`SettingsWindow(page=GMPage.title)`), which is how the GM window
  lands on its own rather than on the sheet's; a caller that names none gets the
  **first**, so the tuple's order is a decision and not an accident.
- **One OK / Cancel / Apply bar saves every page.** Pages have no Save button of
  their own: Apply calls `save()` on each dirty page, OK applies and closes (staying
  open if a page's save did not take — a session that refused its rules), Cancel
  closes without saving. Closing with the title bar's ✕ still asks page by page.
  Apply's enabled state is *polled* (`is_dirty` every 250 ms) rather than signalled,
  because pages change in too many ways (a pin dragged, a theme duplicated) for each
  to announce.
- The Themes page separates two things on purpose. **Picking** a preset writes
  through at once (`set_active_theme`), as the old menu did. **Editing** one is a
  draft: `TokenEditor` (`ui/settings/token_editor.py`) generates a form by walking
  the preset's token maps and choosing a widget from the *shape of each value* —
  never a hardcoded list, so a token added later or by a mod appears on its own.
  Each edit previews live through `theme.set_preview(draft, app)`, debounced;
  nothing is written until OK or Apply, and `closeEvent` always calls `discard()` so a
  preview never outlives its window. A filter box above the form
  (`TokenEditor.set_filter`) matches every word against the token's own dotted
  name *and* its label and hint, folding away any group box it empties; it
  survives a reload, so picking a preset does not silently widen the form back
  out under a filter that still reads `accent`. Then the usual relaunch offer
  (`ui/app_restart.py`) for widgets that styled themselves in their constructors —
  the same bargain the Mod Manager strikes.
- Bundled presets are shown **locked** (`ui/lock.py`) rather than hidden — they
  are the readable documentation of what each token is for — and Duplicate is how
  you get an editable one. `unique_theme_id` treats bundled ids as taken so a copy
  never accidentally shadows a built-in; a workspace file that deliberately does
  is still supported and the page labels its button "Revert to built-in".
- Two guards worth knowing before adding a token: a colour a `theme.wash(...)` is
  derived from must be a literal (mark it `"washed": true` in `token_meta.json`, or
  the editor will let a `palette(role)` through and it will raise inside a card's
  paint path), and `qss._chrome_rules` requires the `surface.*`/`text.primary`/
  `border.block` colours with no fallback, so flipping a Classic-derived draft to
  `styled` offers to borrow them from a shipped preset rather than raising.
- A whole new **token group** (`assets` is the fifth, after `colors`/`metrics`/
  `typography`/`blocks`) is five edits and **all five are load-bearing**: a field on
  `Theme`, the name in `loader._TOKEN_GROUPS` (which alone buys parse validation,
  `extends` merging and comment-stripping), passing it in `loader._build`, emitting it
  in `loader.theme_to_dict` — miss that one and the group silently vanishes the first
  time the Settings window saves a preset — and an accessor in `theme/__init__.py`. A
  top-level record like `chrome` is the wrong shape for anything inheritable: `_build`
  reads chrome from the preset's *own* raw dict, so it does **not** come down an
  `extends` chain.
- Screenshot it with `driver.py settings` / `settings-demo` (see the
  `run-mm-companion` skill).

## Bundled SVG artwork

- **Control icons** use the `assets/control-*.svg` drawings and the existing
  SVG renderer. `control_icons.IconButton` gives a target the size of
  `column.chip-button` with an inset drawing. Keep the accessible action
  name and keyboard hint in sync with the current state via `describe`.
  The menu bar's lock action has a text fallback and retains Ctrl+E.

- `ui/svg_assets.py` renders the bundled SVG artwork — the d20 and the hero-point pips —
  to pixmaps. **Eagerly**, at the screen's device pixel ratio: `QIcon` reads an SVG path
  lazily, at paint time, and `importlib.resources.as_file`'s extraction of a zipped
  install is gone by then. It also does the aspect-ratio fitting itself, since
  `QSvgRenderer` stretches to whatever rectangle it is handed and the d20 is not square.
  The **action icons** (`ui/assets/actions/<key>.svg`, the Actions popup's tiles) are
  the other shape: one drawing per `icon` key from `actions.json`, single-colour line art
  on a 24×24 grid, recoloured at render time (`tinted_svg_pixmap` fills over the alpha
  with `SourceIn`) in the tile's own palette `ButtonText`, normal and disabled — so they
  follow every preset with no file per theme. An icon key is game data a mod may write,
  so `action_icon_resource` accepts plain `[a-z0-9_-]` words only and draws
  `generic.svg` for anything else or missing. A new folder of assets needs adding to
  **both** `pyproject.toml`'s package-data and `installer/mm_companion.spec`.
  Each drawing comes in **variants**, held in the `DIE_VARIANTS` / `HERO_POINT_VARIANTS`
  registries, and **which one is a theme token** — `theme.asset("die")` /
  `theme.asset("hero-point")`, read at the call site (`d20_pixmap`,
  `HeroPointsWidget._render`) and never kept in a constant. The split is deliberate: this
  module owns *what drawings exist*, the preset owns *which*, so a hand-edited theme file
  names a variant id and can never point the renderer at an arbitrary path. An unknown id
  falls back rather than raising — this resolves inside a paint path. Adding a drawing is
  a file in `ui/assets/` plus an entry in the registry; the Settings combo lists it on its
  own (a friendly name in `token_editor._VARIANT_LABELS` is optional).
