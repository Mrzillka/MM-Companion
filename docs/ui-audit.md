# MM-Companion UI review

20–21 December 2026 · Desktop application · Review and implementation notes

[Implemented changes](#implemented-changes) · [Scope](#approved-scope) · [Measurements](#what-the-sheet-actually-gets) · [Coverage](#coverage) · [Repairs](#repair-log) · [Proposals](#proposed-changes) · [Validation](#validation-plan-for-approved-work)

**All 33 review items are addressed.** Batch 3 covers the remaining 22 proposals. Batch 2 covered A5, B3–B5, F3 and the A4 verification and window repair. Batch 1 covered A1, A2, B1, B2 and C1. The [repair log](#repair-log) records the first round of bug fixes.

The default layout is unchanged. On the original 650 × 560 sheet the pinned roller took 320 pixels and Conditions got 76. Players can now try a layout with fewer columns, reclaim the strip's space for a moment, or combine both options. All three batches preserve game rules.

## Implemented changes

### Follow-up · Icon alignment

The conditional outcome warning now uses a triangle drawn to fit the round help button. Clicking or hovering still shows the caveat. The dice on Attack and Area buttons are centered vertically on both sheet views. The shared gear buttons use the same alignment.

[Compare the Simple Sheet and regular buttons at 125%](ui-audit/icon-alignment-125.png). These are the actual Qt widgets in a test window using Crimson Gold. Also checked Windows renders at 100%, 150% and 200%.

### Batch 3 · Remaining 22 proposals

The examples use temporary characters and sessions. The screen captures use Slate Dark unless otherwise indicated. The print samples use the paper palette. The proposal tables below retain the original findings and suggested acceptance checks.

#### Layout and play

| ID | What changed | How to check it |
| --- | --- | --- |
| A3 | **View → Gather floating blocks** lists open windows on the sheet and GM board. Select a name to raise it, or use **Stagger overlapping titles** followed by **Undo gather**. | Float three overlapping blocks. The gather command uses the available space on each window’s own screen and leaves separated titles in place. If there is no space to stagger, the list still raises individual windows. |
| B6 | In [Notes](ui-audit/b3-notes-demo.png), **Info** shows the file, saved, unsaved or missing state and how autosave relates to character undo. **Close note** and **Hide Notes block** have separate accessible names. | Switch between two files, then use Edit and Preview in the same position. Info follows the selected file. |
| C2 | [General](ui-audit/b3-settings0-520.png) diagrams the layout choices and explains the mini window separately. **Preview roller at current width** opens an inert copy with the proposed layout and modifier controls. | Compare [the live roller](ui-audit/b3-roller-ready.png) with [split sliders](ui-audit/b3-prevextendedTrue1.png). All 12 combinations of three layouts, two input styles and split or combined fields kept the live 316 × 546 roller’s Dodge save, +3 and DC 16. The preview uses sample history. |
| C3 | A staged follow-up says **Ready** and names the check and target next to the die. The empty history hint is shorter. | Load a follow-up. The declaration waits for a deliberate roll. |
| C4 | Simple Sheet balances the last two rows of equal stat boxes when wrapping would leave one box alone. | Narrow the sheet while following the ability order, then widen it until the boxes fit across. |
| C5 | Print preview flags a final page that uses less than a quarter of its height. The print copy omits live buttons and substitutes values for interactive counters. | The short sample fit [one A4 page](ui-audit/b3-shortA40.png). Letter needed two pages and flagged the [equipment-only last page](ui-audit/b3-shortLetter1.png). With 13 more powers both formats needed three pages. Only A4 flagged the last page. Reviewed all nine rendered grayscale pages. |

#### Powers and equipment

| ID | What changed | How to check it |
| --- | --- | --- |
| D1 | The [power constructor](ui-audit/b3-constructor-extended.png) keeps name, cost and Save in view. At narrow widths, switch between Palette, Build and Game terms. [Add](ui-audit/b3-constructor-extendedpal.png) works without a drag. | At 800 × 580 add two effects, switch panels, then widen. The same draft stays open. |
| D2 | The [gear constructor](ui-audit/b3-equipment-constructor.png) shares those panels, labels the item and shows EP. Advanced options scroll inside the body. | After dragging the dividers at 1,240 pixels, both constructors restored widths of 380, 476 and 358 after a trip down to 800 and back. A temporary resize had been overwriting those choices. |
| D3 | Select a catalog entry and press Enter, double-click or use **Add selected**. The catalog stays open. Filtered entries provide match details. | Use [Clear filter](ui-audit/b3-catalog-clear.png) to recover from no matches. Add stays disabled until a valid selection exists. |
| D4 | A narrow power or gear card keeps its state and moves secondary commands to **…**. Budget and item warnings have separate details. | The [equipment example](ui-audit/b3-eq240.png) shows an over-budget build and a sword at risk of breaking. Fixed a clipping bug that could put the warning and menu beyond the right edge. |
| D5 | The edit menu distinguishes vehicle or installation traits from effects and weapons. The vehicle speed value stays with its control. | Open each edit route and check the category before changing a value. |

#### GM and session windows

| ID | What changed | How to check it |
| --- | --- | --- |
| E1 | The [session launcher](ui-audit/b3-GMSessionLaunchDialog.png) identifies location and New or Resume. Operator and connection options expand separately. | At 520 × 360 scroll the settings. **Start local session** or **Open server session** stays at the bottom. |
| E2 | Empty Players reduces to one line. The GM can collapse the pinned strip, see the number of waiting decisions and jump to the oldest from Rolls or Session. | Use [Show oldest](ui-audit/b3-gm-fold.png) with a waiting decision. The Session command can also reveal a folded, hidden or tabbed Rolls block. |
| E3 | Repeated status notices share a card. Window notices prefer the configured corner and look for space clear of the die, compact toggle and connection indicator. A fresh offline board skips the duplicate “Not hosting” pop-up. | Checked two notices and a repeated message in all four corners. Muting roll notifications leaves the request in history. Connection errors and outcomes remain available. |
| E4 | Quick NPC states the quantity on Create. [Squad rows](ui-audit/b3-gm-squad.png) have a labelled Actions menu and named icons. Collapse keeps the up/down summary. | The regression check shrinks the GM board from 1,200 to 800 pixels, checks both header buttons and expands the group again. Fixed a width calculation that could hide both buttons. |
| E5 | [Area targeting](ui-audit/b3-area-dialog.png) and Impress support scene selection without dragging. Use **Include** and, where applicable, **Set primary**. | Tab through the controls and remove a target. Check the count, who rolls and the reason given when sending is unavailable. |
| E6 | **Later · Keep in roll history** names the return path. The [team outcome](ui-audit/b3-gm-team.png) leads with the result, followed by the primary attacker and contributions. | Reopen a deferred request from history. Team resolution remains one history entry. |

#### Settings, launcher and contrast

| ID | What changed | How to check it |
| --- | --- | --- |
| F1 | [Themes](ui-audit/b3-settings1-520.png) labels immediate selection and unsaved preview edits. The footer separates edits affected by Cancel from pages awaiting restart. | Pick a preset, edit a copy and compare the banner and footer before and after Apply. |
| F2 | Narrow settings use a page picker and [stacked GM lists](ui-audit/b3-settings2-520.png). Offline session settings explain why editing is unavailable. | General, Themes and GM Mode fit at widths of 520, 768 and 1,024 without horizontal scrolling. Changing width retains the open page and edits. |
| F4 | Inactive cards retain more contrast. Stat changes use up/down triangles as well as color. Cards say On or Off, and warnings have text. | Compare Parchment Light [before](ui-audit/b3-parchment-lightbefore.png) and [after](ui-audit/b3-parchment-lightafter.png) the token change, particularly the Crossbow. |
| F5 | Search both hero and character names. Switch between artwork cards and a [compact list](ui-audit/b3-library-list.png). **Recent saves** sorts by file modification time. | The 520 × 360 test library had 12 characters. Cards allow two name lines and use initials for missing portraits. The empty library has one creation action. |
| F6 | [Manage Mods](ui-audit/b3-ModsWindow.png) distinguishes a folder with a manifest from a ZIP archive. | The installed list shows status and the empty state says when nothing is installed. |

#### F4 measurements

Ratios use relative luminance after compositing the foreground over the window surface. Hover includes a 10% accent wash. The default inactive opacity rose from 0.50 to 0.78. Each hex pair gives the final foreground and background. Ratios compare the same states before and after the change.

| Preset | Inactive pair | Ratio | Hover pair | Ratio |
| --- | --- | --- | --- | --- |
| Classic, test palette | #353535 / #efefef | 3.84 → 10.67 | #353535 / #e2e7ed | 3.65 → 9.86 |
| Slate Dark | #b5b9c2 / #1e222b | 4.18 → 8.10 | #b5b9c2 / #232b39 | 3.89 → 7.24 |
| Crimson Gold | #c0b5ac / #17100f | 4.49 → 9.35 | #c0b5ac / #261511 | 4.32 → 8.72 |
| Parchment Light | #5b5145 / #e8e1d3 | 2.79 → 5.96 | #5b5145 / #e1d7c6 | 2.63 → 5.44 |

| Preset | Hint | Disabled on field | Increase / decrease | Warning | Focus on field |
| --- | --- | --- | --- | --- | --- |
| Classic, test palette | 3.89 | 1.86 | 3.26 / 3.41 | 3.45 | 3.70 |
| Slate Dark | 5.40 | 5.67 | 6.86 / 5.54 | 8.17 | 5.89 |
| Crimson Gold | 6.45 | 6.56 | 8.10 / 6.54 | 9.64 | 4.52 |
| Parchment Light | 4.89 | 6.26 | 4.91 / 5.28 | 5.15 | 5.77 |

Parchment Light’s hint, disabled and warning ratios started at 3.97, 5.08 and 4.08. A saved Slate copy retained its custom muted color #b0c0d0 and opacity 0.64 after reload. Its inactive ratios were 5.93 and 5.38 on hover. Classic retains system palette roles, including low contrast on some disabled fields. Windows High Contrast was off and was left unchanged. These measurements cover selected states only.

#### Batch 3 verification

The full suite ran in nine groups covering 5,385 collected tests. **5,384 passed and 1 was skipped**. Windows denied a temporary settings file replacement during one theme test. All 603 theme and widget tests passed on a fresh run. The skipped mod-manager test requires symlink creation. The Windows printer diagnostic recurred during the successful Simple Sheet tests. A final run of 386 GM and NPC tests after the icon changes overlaps the totals above. Ruff, Black, the Git whitespace check and all 79 local file links passed.

The PDF checks used Qt’s printer and PDF renderer. Physical printing, moving between displays with different scaling, disconnecting a second monitor and Windows High Contrast remain unverified. The measurements and images document the tested cases. The final validation plan is a checklist for future runs.

### Batch 2 · Block headers, play controls and window sizing

Compare the [800 × 580 sheet](ui-audit/controls-sheet.png) with the [550 × 455 sheet](ui-audit/controls-narrow-sheet.png). These are Slate Dark captures with the offscreen test font. The icons come from bundled drawings, so the controls no longer depend on this font having lock, pin or die symbols.

| ID | How to use it | Checks |
| --- | --- | --- |
| **A5** | Use **…** on a narrow header for the same commands as right-click. **Hide block** keeps the block available in View. On a group, use the list button to choose a tab by its full name. | The [160-pixel group](ui-audit/controls-tabs160.png) shows its active title. The [tab list](ui-audit/controls-list.png) marks the active tab. The menu and tab selection are keyboard accessible. |
| **B3** | Tab to Abilities or Resistances and use the arrow keys to browse. Hover or press **Space** to inspect the current row. **Enter** rolls once. | At [125 pixels](ui-audit/controls-resistances125.png), [details](ui-audit/controls-tip.png) still show the full name, rank, underlying ability and total. They include existing modifier sources where applicable. Reading a row leaves the roller alone. |
| **B4** | System stacks its fields and wraps the point controls. Use the existing speed toggle to change units. The [Image menu](ui-audit/controls-image-menu.png) lets you choose or remove a portrait. Removal clears the character reference and preserves the file. | Compare [240 pixels](ui-audit/controls-system_info240.png), [180 pixels](ui-audit/controls-system_info180.png) and [metric units](ui-audit/controls-speed.png). An empty portrait gets less space on a fresh Small screen layout. Floating, re-docking and locking the block preserve its image actions. |
| **B5** | When both direct actions would no longer fit side by side, use **Turn**. Opening it does nothing until you choose Start turn or End turn. | Compare [direct actions](ui-audit/controls-conditions240.png) and the [125-pixel block](ui-audit/controls-conditions125.png). The edit and Simple Sheet views share the same control. The damage row stays separate. |
| **F3** | A pushpin attaches a block to the sheet. A crossed pin sends it back. Double chevrons control whether a floating window stays on top. Tab to an icon for its action and press Enter to activate it. **Ctrl+E** still toggles the sheet lock. | Checked the four built-in themes with the same test font. Controls use the active palette and have accessible names. The mini roller, block menus, condition dice and power or gear roll lines also support keyboard input. |

#### A4 · Windows verification and repair

At native 125% scaling the desktop work area measured 1,536 × 816 logical pixels. A fresh sheet reached **58 pixels below** the usable area. Restoring a saved large sheet also placed its top edge four pixels above the work area. The first show now fits the decorated frame within the selected monitor's work area. This check runs once, skips maximized and full-screen windows, and leaves later moves and resizes alone.

| Effective scale | Usable area | New sheet frame | Restored sheet frame | GM frame | Power Constructor frame |
| --- | --- | --- | --- | --- | --- |
| 100% | 1,920 × 1,020 | 1,000 × 898 | 1,900 × 1,020 | 760 × 718 | 1,240 × 698 |
| 125% | 1,536 × 816 | 1,000 × 816 | 1,534 × 816 | 760 × 710 | 1,240 × 690 |
| 150% | 1,280 × 680 | 1,000 × 680 | 1,000 × 680 | 760 × 680 | 1,240 × 680 |
| 200% | 960 × 510 | 960 × 510 | 960 × 510 | 760 × 510 | 960 × 510 |

All 16 native frames fit. These checks used one 1,920 × 1,080 Windows monitor with its taskbar and process-level Qt scale factors. No system display settings were changed. Physically disconnecting a second monitor and moving between mixed-DPI displays remain unverified. Batch 3 adds the constructor panels and floating-window controls.

#### Batch 2 verification

The full suite ran in nine groups covering all 5,371 collected tests. **5,370 passed and 1 was skipped**. The mod manager symlink test still requires permissions unavailable here. A separate 247-test run checked the final portrait sizing, movement labels, menus and keyboard changes. That count overlaps the full suite. Ruff, Black, Git's whitespace check and 57 local file links passed. The Windows printer diagnostic described below recurred during testing. The Simple Sheet and window tests completed successfully.

### Batch 1 · Small screen layout, Skills, Advantages and quick rolls

The screenshots in this table show the same populated test sheet in Slate Dark. The dimensions refer to the outside of each window in Qt logical pixels.

| ID | How to use it | What to check |
| --- | --- | --- |
| **A1** | Choose **View → Small screen**. A fresh cramped sheet also offers **Try small screen** on the menu bar. This opens a live preview. Choose **Previous layout** or uncheck the View option to return. | At [800 × 580](ui-audit/after-small800.png) System has its own row. [Scroll down](ui-audit/after-scrolled.png) for the paired stats and both turn buttons. At [550 × 455](ui-audit/after-small550.png) the pairs stack. Saving in this mode keeps the previous page, including its tabs. A custom rearrangement stops automatic regrouping. |
| **A2** | Right-click the strip divider or open **View → Pinned Strip → Collapse pinned strip**. Click [Pins](ui-audit/after-fold.png) or use the same menu to expand. | The original widgets stay alive, including the loaded roll and history. Tests cover all four edges, keyboard focus, a scrolled block, two unequal pins, and reopening a deliberately narrow collapsed strip. |
| **B1** | In a narrow Skills block open **Add** beside a skill, then choose **Add focus** or **Add specialization**. | Compare [240](ui-audit/after-skills240.png) and [440](ui-audit/after-skills440.png). The indented name wraps while the total stays visible. The roll keeps the full skill and focus name. The selected row follows the change in column count. |
| **B2** | Search, fill in a [subject if required](ui-audit/after-subject.png), and set the rank next to Add. Select an advantage to read or copy its description. Right-click a purchased row to remove it in edit mode. | At [240](ui-audit/after-advantages240.png) the description sits below the list. At [440](ui-audit/after-advantages440.png) the column and Remove button return. A pending search, selection and available uses survive resizing. |
| **C1** | Hover or tab to a saved roll for its full label. When names would be cut short, open **Quick rolls** at [320](ui-audit/after-dice320.png) or **…** at [208](ui-audit/after-dice208.png). | Pick a [full name and modifier](ui-audit/after-quickmenu.png), then **Load**, **Roll now** or **Remove**. Load stages the check without rolling. Clicking a saved roll directly still rolls immediately. |

#### Batch 1 checks

- Resized the edit sheet from 1,020 to 820, 650, 550, 720 and back to 1,020 pixels, then crossed the pairing threshold in both directions. The original arrangement returned with its active tab, two unequal pins and a 268-pixel strip. Undo and redo worked for both the layout switch and the strip. A switch into Simple Sheet and back retained the folded state and pending modifier.
- Repeated the sheet, floated tables and compact roller checks with Classic, Slate Dark, Crimson Gold and Parchment Light. Two saved checks with the same +5 modifier showed different full names on Tab. These were Qt offscreen checks. Physical monitors with different scaling remain outside this verification.
- The full test suite ran in nine groups. **5,362 passed and 1 was skipped** across 5,363 collected tests. The skipped mod manager test requires symlink creation. Windows again logged the printer diagnostic described in the [original verification results](#verification-results). All groups exited successfully.
- After the keyboard tooltip fix, all 547 dice tests passed again, including a check that the full name remains visible after the Tab event finishes. This rerun overlaps the suite above. Ruff, Black, Git's whitespace check and all 45 local file links passed.

## Approved scope

The original review grouped changes by impact during play and how often the issue appeared.

| Order | Area | What changes for the user | Scope |
| --- | --- | --- | --- |
| 1 | **A · Small windows and screen changes** | A readable starting layout, a safe way to switch and a way to recover scattered windows | Larger. Touches the sheet, layout persistence and window placement |
| 2 | **B · Narrow blocks** | Essential numbers and actions stay readable longer as blocks shrink | Medium. Can proceed one block at a time |
| 3 | **C · Roller and play view** | Quick rolls remain distinguishable, roll settings are easier to choose and the simple sheet reads more evenly | Medium. Keep print changes separate |
| 4 | **D · Powers and equipment** | Constructors prioritize the work area, selection and costs on smaller displays | Larger for constructors, small for catalog feedback |
| 5 | **E · GM and session windows** | Easier to find waiting decisions, join a session and manage a crowded scene | Medium. No networking or rules changes needed |
| 6 | **F · Settings, launcher and accessibility** | Clearer save behavior, easier character selection and reliable icon labels | Mostly independent small changes. Keyboard and contrast checks span the app |

## Evidence and scope

These are captures of the actual PySide6 widgets with sample characters in temporary workspaces. Sizes below are Qt logical pixels unless identified as physical. Click an image link to inspect the full capture. A few symbols appear as hollow boxes with the test font. See F3 for the limits of that evidence.

![A 650-pixel-wide sheet with a pinned roller, narrow character columns and clipped labels](ui-audit/narrow-sheet.png)

### What the sheet actually gets

I resized the same populated Classic sheet in both directions at a height of 560. The roller stayed pinned on the right. The measurements are block widths, including their frames. Rows use different split ratios, so the numbers across a line do not add up to the window width.

| Window width in test order | System | Abilities | Skills | Advantages | Conditions |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 960 | 239 | 204 | 343 | 249 | 163 |
| 820 | 181 | 155 | 262 | 190 | 124 |
| 650 | 111 | 95 | 164 | 118 | 76 |
| 550 | 70 | 60 | 106 | 76 | 48 |
| 720 | 140 | 120 | 204 | 148 | 96 |
| 1,020 | 263 | 225 | 378 | 274 | 180 |

The [recommended block sizes](../src/mm_companion/ui/block_sizes.json) give Skills 300, Advantages 330 and Conditions 340. At 1,020 even the widest window in this sequence gives Conditions only 180. Moving the strip to the top or bottom trades that width pressure for height pressure. At 980 × 620, a 320-pixel strip takes just over half the height before the menu and frame.

A recommendation is a useful starting point. Players can deliberately drag below it. I treated a lost draft, a blank block, a stranded window, an overlap or a failure of existing reflow as a bug. Where the current design runs out of space after shedding secondary information, the choice of what to prioritize appears in the proposals below.

### Coverage

| Area | What I exercised |
| --- | --- |
| Displays | Qt offscreen surfaces at 1,024 × 600, 1,280 × 720, 1,366 × 768 and 1,920 × 1,080. A separate 150% run made 1,920 × 1,080 behave like 1,280 × 720. A simulated second display had negative X coordinates. |
| Windows | Fresh and populated sheets, editing and locked, simple view, compact roller, native-size requests and resizes including 550 × 455, 800 × 580, 1,260 × 666 and 1,900 × 1,026. Saved positions on a larger screen were reopened against a smaller one. |
| Blocks | Right, left, top and bottom pins, an empty strip, tab groups and floating windows. Requested 420 × 320 → 240 × 190 → 160 × 130 → 420 × 320 for System, Abilities, Resistances, Skills, Advantages, Conditions, Notes, Powers, Equipment and Dice. Some floating windows stopped at a 200-pixel frame minimum. |
| Settings | Classic, Slate Dark, Crimson Gold and Parchment Light, plus a custom theme draft. Applied all 12 combinations of the three roller layouts, two modifier inputs and combined or separate bonus and penalty rows. Also checked notification controls, simple view on open, theme preview, switching, Apply, Cancel and refused saves. |
| Tasks | Empty and populated launcher, mod manager, character editing, note tabs and preview, roll history and follow-ups, power and gear construction, equipment search, GM startup, hosting and joining dialogs, scene and squads, quick NPCs, targeting, roll requests and team results. Used a local simulated peer for the table roll. |

I also rendered the [Windows sheet](ui-audit/windows-sheet.png) and Settings using Qt’s Windows platform and Segoe UI. The host reported 125% scaling. Additional process scaling produced effective ratios of 156.25% and 250% without changing desktop settings. At 250%, Qt reported a 768 × 408 work area. These widgets were kept off the visible desktop. The Windows captures show the symbols that appeared as boxes under the test font.

This review sampled combinations across the UI. It does not certify native frame placement, physical monitor removal, mixed-DPI dragging, assistive technology or physical printing. I inspected both original PDF pages and the full corrected export. I did not exercise a live public session, install a mod or change a personal workspace.

## Repair log

| Reproduction and impact | Repair and verification |
| --- | --- |
| Float the only pinned block. Dice or Conditions could leave a blank floating window. Restore the empty strip and it could still occupy 320 pixels. | The pinned panel releases only frames it still owns and rebuilds an invalidated empty strip. The block stays in its window. At 520 × 440 the reopened empty strip took just its 34-pixel handle. [Before](ui-audit/strip-before.png) · [After](ui-audit/strip-after.png) |
| Float a large block near the bottom edge or restore a layout from a missing screen. The drag bar or resize grip could be unreachable. A saved 208 × 862 compact roller also ran past the bottom. | Floating blocks on open and restore, and the roller on entry to compact mode, now use the available screen rectangle. A saved 650 × 930 block at (2,100, 120) reopened at (630, 0), 650 × 720 on a 1,280 × 720 screen. The compact roller fit heights of 720 and 600. A valid left-screen X of −1,850 was preserved. |
| Shrink a sheet containing a group of powers. In Slate Dark a group header held **all** cards at a section width of 707 inside a 404-pixel viewport, even cards outside the group. | The title, mode segments, pool and cost can wrap. The section followed both the 404- and 224-pixel viewports. The existing card terms reflow again. Rechecked a wide window and the locked mode control. [Before](ui-audit/powers.png) · [After](ui-audit/powers-after.png) |
| At 800 × 580 End turn disappeared on the standard sheet. Narrow simple layouts could overlap the damage and turn controls. | Both control rows wrap inside the block. The test checks the actual button bounds. [Before](ui-audit/turn-before.png) · [After](ui-audit/turn-after.png) |
| At the 320-pixel Notes recommendation, only 50 pixels of an 80-pixel Close button fit in one case. Preview or Edit could be pushed out of reach. | The toolbar and empty hint wrap. Checked one and two open notes, including preview. [Before](ui-audit/notes-before.png) · [After](ui-audit/notes-after.png) |
| In the compact quick-roll strip a long pill could take 108 pixels on a 34-pixel line, placing Remove outside it. Near 180 pixels the Modifier caption got 43 of the 54 pixels it needed. | A lone roll can shrink and elide its caption. Outer step buttons withdraw as soon as the full row stops fitting and return after a small width margin. |
| The simple sheet gave Toughness 60 pixels of usable caption space when it needed 68. | Stat boxes now treat the theme width as a preference and allow a longer caption to wrap the row sooner. Checked the resistance labels and a PDF sample. |
| Edit a custom theme, choose another preset, then refuse to discard the changes. The picker returned to the old preset but reloaded it from disk, losing the draft. A pending preview could also run after Apply. | Restore only the picker selection when the user keeps the draft. Cancel the pending preview and reset status when loading a saved preset. The banner now names the actual Apply and OK buttons. |
| Change a Classic-derived draft to styled dark surfaces. Muted text inherited a system placeholder color that could disappear against the new surface. | Borrow the styled preset’s muted color when the old value is a system role. Preserve explicitly chosen colors. |
| Close Settings with the title-bar X and choose to save. A page that refused to save could still lose its draft when the window closed. | The window stays open on the first page still reporting unsaved changes. Apply and OK also reveal that page. Tested with a simulated refusal. Earlier successful saves remain committed. |
| At 250% effective scaling the Settings minimum measured 804 × 592 in a 768 × 408 work area. Some actions could never fit. | Bound the initial window to available space. The active settings page can scroll while navigation and the save bar stay in place. Swapping pages resets the outer scroll position. Verified the three standard pages with Windows fonts and a separate 720 × 400 test. [Short Settings window](ui-audit/settings-short.png) |
| The A4 export had a second sheet containing only a footer and a strip of background. The last visible box ended at pixel 1,088 of a 1,094-pixel layout. | Pagination now stops at the last visible box. The [corrected sample](ui-audit/pdf.png) exports as one A4 page. Letter portrait produced two pages and Letter landscape three, all with character content. A boundary test verifies that one pixel of actual content beyond the limit still causes a page break. |

The screenshot driver also needed two repairs. Its theme example assumed Themes was the first settings page, and the simulated peer roll had not finished when the follow-up was captured. The examples now open the intended page and complete the staged roll. The timing change is confined to the driver.

### Verification results

The full suite reported **5,341 passed and 1 skipped**. Symlink creation was unavailable for one mod manager test. That run began while fixes were in progress. Follow-up runs covered the changed areas, including 489 checks for powers, equipment, simple view, widgets and window visibility, then 468 for themes, settings, simple view and window visibility after the final changes. All 18 focused regression cases passed on the final code. These sets overlap. Ruff, Black and Git’s whitespace check passed.

Windows logged `0x80040155` during Qt printer initialization under pytest. The test processes finished successfully and the separate PDF checks could open, render and extract character text on every page. The cause of the Windows diagnostic remains unverified. A physical printer check is still outstanding.

### What changed at the same window size

| Before restoring an empty pinned strip correctly | After the fix |
| --- | --- |
| ![A blank pinned panel takes most of a small sheet](ui-audit/strip-before.png) | ![Only the small pin handle remains and the sheet uses the released space](ui-audit/strip-after.png) |

| Before wrapping grouped power controls | After the fix |
| --- | --- |
| ![Right-hand details and edit buttons extend beyond the block](ui-audit/powers.png) | ![The two cards now show costs, actions and values inside the block](ui-audit/powers-after.png) |

## Proposed changes

**Priority key** · P1 affects frequent actions or basic readability at common window sizes. P2 removes friction or helps users recover. P3 is polish. See [implemented changes](#implemented-changes) for all three batches.

### A · Small windows and screen changes

| ID | What feels wrong | How I would change it | What would prove it works |
| --- | --- | --- | --- |
| A1 · P1 · [Done](#implemented-changes) | The same three-column arrangement is used when the character area has space for barely one or two columns. An image placeholder stays prominent while System fields lose their values. | Add a **Small screen** arrangement next to the existing arrangements. Put identity and portrait together, give System a full row, keep Abilities and Resistances together while they fit, and put Conditions, Skills and Advantages on separate rows. Use the existing layout tree and vertical page scrolling. Offer it on a fresh cramped sheet with a preview and a way back. | At 800 × 580 with the roller open, read initiative, hero points, a resistance and both turn buttons without dragging a divider. At 550 × 455 a single-column fallback can scroll vertically. A saved custom arrangement round-trips exactly. |
| A2 · P1 · [Done](#implemented-changes) | A fixed-size pin takes almost half of a 650-wide window. Top and bottom pins create the same problem vertically. Moving or closing a block just to gain editing space interrupts a roll. | Add a reversible **Collapse pinned strip** command on its handle and in View. Store the expanded extent separately. Show a short label or pending-roll count while collapsed. Reuse the same live widgets and preserve the selected roll, history, scroll position and split ratios. | Collapse and expand on all four edges while a roll is loaded. Keyboard focus can return to the same field. Closing and reopening restores the chosen extent. An empty strip still reduces to its handle. |
| A3 · P2 · [Done](#implemented-changes) | After a large-to-small screen restore, three deliberately overlapping 350 × 320 floats all landed at (674, 280) on 1,024 × 600. Their titles hid each other. | Offer **Gather floating blocks** in View. List the open blocks so one can be raised directly. On request, stagger title bars within the current work area with an undo option. Leave valid multi-monitor positions alone. | A player can recover each of three stacked windows without closing any of them. A valid left-hand monitor remains usable. |
| A4 · P1 verification · [Checked and fixed](#implemented-changes) | The main window requested 1,000 × 860 after a 1,920 × 1,080 → 1,024 × 600 restore. GM and constructor requests can also exceed short screens. Native Windows may adjust the requests itself. | First check the actual decorated windows on Windows with the taskbar visible. If controls are stranded, bound initial and restored geometry to the selected screen’s available work area, taking frame margins into account. Preserve the normal rectangle when maximized. | Test 100%, 125%, 150% and 200%, unplug a secondary display, then reopen. Title, footer and dismiss actions remain reachable. No window snaps back while being dragged. |
| A5 · P2 · [Done](#implemented-changes) | On a narrow block, only an ellipsis and a series of small controls may remain. Tab groups add navigation arrows. A block pin and keeping a floating window above others are easy to confuse. | Give the actions distinct icons and names such as **Pin to sheet**, **Float block**, **Keep on top** and **Hide block**. Add a list of tabs with full titles. Move secondary commands into an overflow menu when the title has no useful space. | Identify and reopen a hidden block or select a long-named tab using only the keyboard. Hover and focus expose the full title and the action’s current state. |

Implementation starting points for A are the [sheet and layout notes](notes/sheet-and-blocks.md), [block canvas](../src/mm_companion/ui/block_canvas.py) and [pinned panel](../src/mm_companion/ui/pinned_panel.py). Use available space after the rail, padding and scrollbar. A screen resolution alone cannot tell the app what a block can display.

### B · Narrow blocks

| ID | What feels wrong | How I would change it | What would prove it works |
| --- | --- | --- | --- |
| B1 · P1 · [Done](#implemented-changes) | In [Skills at 240](ui-audit/skills.png), Close Combat and the focus and specialization actions compete for the same line. The total column survives, which is useful. | Keep the name and total as the stable pair. Put **Add focus** and **Specialize** in a row menu when both labels would be cut. Show existing focus names on an indented second line. Retain the current full-width buttons on wide rows. | At 240 and 300, select a long focus, add or edit it and roll the correct total. The same row stays selected across a resize. Locked rows only offer available play actions. |
| B2 · P1 · [Done](#implemented-changes) | In [Advantages at 240](ui-audit/advantages.png), Add and Remove fall off the edge and the description breaks into tiny fragments. | Put search on its own line, then rank and Add together. Move Remove to the selected row menu when space is tight. Collapse the description column into a selectable detail area below the list. Keep the name, rank and available uses visible first. | Find, add and remove an advantage at 240. Read a long description without horizontal scrolling. Widening restores the columns without losing the search or selection. |
| B3 · P2 · [Done](#implemented-changes) | Abilities and Resistances already shed columns well. At the smallest widths, abbreviated labels give little indication of what has been hidden or how a total was derived. | Keep the current column order. Expose the full trait name and existing breakdown on focus and hover. Give the total a keyboard action to open detail. | With two columns left, identify a stat, inspect its breakdown and roll it. Widening reveals the unchanged values and order. |
| B4 · P1 · [Done](#implemented-changes) | In the narrow System block, speed, point totals and the hero point controls lose their right side. The portrait’s Load Image control also clips. | Put label and value on separate lines when needed. Wrap hero point controls and give long movement summaries a second line. Put image commands in the portrait menu and keep the empty image compact in the small-screen arrangement. | At 180 and 240, change a point total and read movement in both unit systems. Test a long character name and both empty and loaded portraits. |
| B5 · P2 · [Done](#implemented-changes) | Wrapping restored both turn buttons, but at very small widths they consume much of the visible Conditions area. A long condition list can push the relevant chip out of sight. | Keep the two actions together when the available width permits. Consider a single **Turn** menu only at widths where both buttons cannot share a line. Keep the current direct actions at normal sizes. | Start and end a turn and inspect the changed conditions with the block pinned, floating and on the simple sheet. No accidental action when opening the menu. |
| B6 · P2 · [Done](#implemented-changes) | Two Notes blocks can show different tabs or views of shared text. It is easy to confuse closing a tab, hiding the block and deleting content. | Show the active note’s location and save state on demand. Use separate accessible names for **Close note** and **Hide Notes block**. Explain that note text saves independently of character undo. Keep Preview and Edit in the same position. | Open the same note in two blocks, preview one, edit the other and close a tab. It should be clear where the text was saved and what reopening will show. |

### C · Roller and play view

| ID | What feels wrong | How I would change it | What would prove it works |
| --- | --- | --- | --- |
| C1 · P1 · [Done](#implemented-changes) | In [Compact layout](ui-audit/quick-rolls.png) Perception loses its modifier. Near 208 pixels a quick roll can be reduced to an ellipsis. Removing it is now possible, but picking the intended roll is still guesswork. | Reserve the signed value, shorten only the name and show the full expression on keyboard focus as well as hover. If several buttons would be indistinguishable, provide a **Quick rolls** menu with full labels. | Store two similarly named rolls with different bonuses, shrink to 208, and load or remove the correct one without a trial roll. |
| C2 · P2 · [Done](#implemented-changes) | Normal and Extended were hard to distinguish at a pinned width of 320. The Compact layout option and the separate mini window also sound similar. | Show a small diagram for each layout in General settings and label the mini window separately. Preview the actual roller width, step buttons or slider, and combined or split rows. Explain which options change the arrangement and which change the window. | A user can predict the effect of each choice before applying it. Repeat all 12 combinations with a loaded roll and preserve its inputs. |
| C3 · P2 · [Done](#implemented-changes) | The die and empty history take the most space while setting up a character. A follow-up check can be mistaken for an immediate roll when the first click only loads it. | Shorten the empty history hint. After a follow-up is loaded, show the selected check and an explicit **Roll** instruction near the die. Keep rolled results and pending actions visually distinct. | Follow an attack through its save in solo and table history. One deliberate roll per stage, with the target and current check visible. |
| C4 · P2 · [Done](#implemented-changes) | In the [800 × 580 simple sheet](ui-audit/simple.png), six ability boxes occupy the first line and ATK is alone below them. The unused space makes the next section harder to scan. | Balance the last two lines of equal stat boxes when a single item would be left over. Preserve reading order and each caption’s preferred width. Leave a single line alone when it fits. | Seven boxes can form 4 + 3 at intermediate widths. Check all resistance captions, long values, theme changes and the transition back to one line. |
| C5 · P3 · [Done](#implemented-changes) | The corrected sample fits on one A4 page. On Letter only Equipment occupies the last page. Small interactive-looking symbols, including the pool reset button, remain on paper. | Use the existing print preview to flag a nearly empty last page. Replace controls that have no printed meaning with plain values. Preserve the existing keep-together logic for headings and cards and avoid shrinking type to force a single page. | Inspect every page of short and long sample characters on A4 and Letter. Compare totals to the live sheet. Check grayscale output and the last row on each page. |

### D · Powers and equipment

| ID | What feels wrong | How I would change it | What would prove it works |
| --- | --- | --- | --- |
| D1 · P1 · [Done](#implemented-changes) | The Power Constructor requests 1,240 × 660. At 800 × 580 the palette took about 322 pixels, the working column about 167 and Game terms about 280. In the [expanded example](ui-audit/constructor.png) the right-hand values need horizontal scrolling. | Give the working column first claim on width. Keep name, total cost and Save Changes visible. Offer palette and Game terms as collapsible side panels or tabs when the middle can no longer display an effect card. Make adding a selected effect possible without dragging across tabs. | Build, modify, reorder and save a two-effect power at 800 × 580. Switch panels with a draft open. At desktop width the three panels return and remember the user’s split. |
| D2 · P1 · [Done](#implemented-changes) | The [gear constructor](ui-audit/equipment-builder.png) stayed about 892 pixels wide on an 800-pixel request. That makes a side-by-side comparison with the character sheet difficult. | Apply D1 to the shared constructor. Keep the currency visible beside the total and say which item is being edited. Let advanced settings scroll inside their panel with Save reachable outside it. | Do the same edit once for a power and once for gear. Read the correct currency before saving. Close a modified draft and get the existing save choices. |
| D3 · P2 · [Done](#implemented-changes) | The catalog’s only obvious bottom action is Close. Double-click to add is easy to miss. Searching for `hea arm` can match via category or description, while `qqxz` produces an [empty table](ui-audit/catalog-empty.png). | Add **Add selected** beside Close. Retain double-click, support Enter and keep the catalog open for repeated additions. Show the matched category or description for indirect hits. Give zero results an explicit message and a clear-filter action. | Keyboard-only search and add works. Zero results never look like an unloaded catalog and cannot add a stale selection. |
| D4 · P2 · [Done](#implemented-changes) | At 240 pixels a [group header](ui-audit/group.png) now wraps, but card names may reduce to an ellipsis beside edit controls. The sample gear sheet also showed a 27 / 15 EP warning alongside a separate weapon warning. A dimmed card can look unavailable even if clicking it turns it back on. | Offer secondary edit commands in a card menu at narrow widths. Keep the name, roll and a short text state visible. Distinguish the group’s budget warning from the item’s own warning with text and a link to the relevant detail. Keep dials and hand-back actions operable. | At 240, 320 and 420, distinguish two items with similar names, toggle one, inspect both warnings and roll. Warnings stay advisory. No change to point calculations or activation gates. |
| D5 · P3 · [Done](#implemented-changes) | Vehicles and installations share the card language of ordinary equipment but have separate traits and effects. The edit icon alone does little to explain that distinction. | Name the two choices explicitly in the edit menu and preview which category is being changed. For a vehicle, keep current speed and its available control adjacent as the card narrows. | A player can find the traits of an installation and the effects of a vehicle from their cards, without opening both editors to find the right one. |

### E · GM and session windows

| ID | What feels wrong | How I would change it | What would prove it works |
| --- | --- | --- | --- |
| E1 · P1 · [Done](#implemented-changes) | The GM launch dialog combines server connection, local sessions, a new session name, player connection choices and two Advanced groups. A 520 × 360 request remained around 700 × 562. **Connect** and **Open** refer to different operations. | Lead with the selected location and **New** or **Resume**. Name the final action **Start local session** or **Open server session** as appropriate. Separate operator options from player connection options and collapse both until needed. Make the body scroll with actions outside it. | A first-time GM can start locally with no server account. A returning GM can tell where an existing session lives before opening it. Short displays keep the final action reachable. |
| E2 · P1 · [Done](#implemented-changes) | At [800 × 580](ui-audit/gm.png) an empty Players section uses space above a partly visible NPC list. Rolls takes a full side column. Pending decisions can appear below the visible history. | Allow empty Players to reduce to a one-line invite row. Show a count of waiting decisions in the Rolls title with a jump to the oldest. Reuse A2 for the GM strip. Keep the Scene visible when working through requests. | At 800 × 580 find an aimed attack request while viewing NPCs, accept or decline it, and return to the same board position. Joining a player restores the list. |
| E3 · P2 · [Done](#implemented-changes) | The offline indicator, “Not hosting” and scene updates can occupy the same corner as the compact control. Two stacked notifications already consume much of the lower-right roll area. | Reserve space around the active controls. Combine repeated status messages, keep actionable requests in the queue, and place transient messages in the configured corner. Respect disabled notifications. | Try all corners with two rapid results and a pending roll. Roll, compact and dismiss remain clickable. Disabling notifications never loses a request. |
| E4 · P2 · [Done](#implemented-changes) | Squad totals such as “2 up, 2 down” are useful. Individual NPC cards, pins, tiny status markers and the numeric Quick NPC creation field are harder to scan at a glance. | Keep that squad summary when collapsed. Put identity, initiative and status first on each row. Group secondary commands in a labeled menu. Include the quantity in the creation button, such as **Create 4 NPCs**. | Create a squad, collapse it, find a down member, open one NPC and return. Confirm exactly how many NPCs will be created before clicking. |
| E5 · P2 · [Done](#implemented-changes) | Area targeting distinguishes the primary target and creatures caught in the area. Several identical question marks carry instructions, including who handles saves. Dragging a scene card is more obvious than the alternate path. | Give selectable scene rows explicit **Set primary** and **Include** actions alongside drag and right-click. Show target counts, who will roll, and a short reason when sending is unavailable. Reuse the same assignment controls for Impress where applicable. | Select and remove targets with keyboard alone. Verify the count, primary target and GM versus player responsibilities before sending. |
| E6 · P2 · [Done](#implemented-changes) | A roll prompt offers Later without showing where it will return. In the [team result](ui-audit/team.png) the sentence about contributions wraps tightly and competes with the outcome. | Link Later to the pending list by name. Give a resolved team roll a short outcome line, then show the primary attacker and contributions below. Keep the group history as one record. | Defer and recover a request, resolve it once, and identify the target, outcome and contributing members at compact width. |

### F · Settings, launcher and accessibility

| ID | What feels wrong | How I would change it | What would prove it works |
| --- | --- | --- | --- |
| F1 · P1 · [Done](#implemented-changes) | Selecting a preset persists immediately, even after Cancel. Editing tokens uses Apply or OK. The two save models share one page. | Preserve immediate picking for now. Label the picker **Active theme · changes immediately** and the editor **Unsaved preview** while dirty. Show what Cancel will discard. Distinguish pages with unsaved edits from pages awaiting restart. | Pick a preset, edit a copy, switch pages, refuse a discard, Apply and Cancel in separate runs. The visible status predicts what is present on reopen. |
| F2 · P2 · [Done](#implemented-changes) | Settings now scrolls on short screens. At 768 pixels wide, the GM page still needs 48 pixels of horizontal scrolling to see the last action. | Offer a page picker in place of the navigation column when width is scarce. Stack the two GM pin lists if the row still cannot fit. Preserve the active page and its draft across resizing. Explain why offline session settings are unavailable. | On a 1,024 × 600 work area reach every field and the action row by keyboard. Check theme search, notification corner disabled when notifications are off, and GM/session controls offline. |
| F3 · P1 verification · [Done](#implemented-changes) | The test font showed empty squares for some symbols. Windows rendered the lock, pin and compact symbols correctly. The small pin and float actions can still be hard to tell apart. | Use theme assets for essential controls where fallback is unreliable. Give each icon an accessible action name, keyboard focus indicator and state-specific tooltip. Increase the clickable area independently of the glyph. | With symbol fonts unavailable, identify lock, float, pin, roll and close by appearance or accessible name. Traverse the same controls using Tab and Enter. |
| F4 · P2 · [Done](#implemented-changes) | Faded equipment, disabled fields, hint text and red/green status changes can be hard to distinguish across light and dark presets. Visual inspection alone does not establish a contrast failure. | Measure foreground against the composited background, including opacity and hover. Tune shared theme tokens only where needed. Pair color with text or shape for active, inactive, warning and changed states. Preserve deliberately chosen custom colors. | Check all four presets, a custom copy, Windows high contrast and keyboard focus. Record the measured pairs and compare screenshots before changing shared tokens. |
| F5 · P2 · [Done](#implemented-changes) | On an empty launcher, Create New Character and the first-character prompt repeat the same action. In a [12-character library at 520 × 360](ui-audit/library.png), identical empty portraits dominate and names take little space. | Use one prominent creation action. Offer search by character or hero name, recent sorting and a compact list. Use initials for empty portraits and allow a long name to wrap to a second line. Retain the card view for artwork. | With no images and similar power levels, find the longest name among 12 characters using only the keyboard. An empty library still has an obvious first action. |
| F6 · P3 · [Done](#implemented-changes) | The empty mod manager shows an empty list and an empty-state message. Add Mod and Add from Zip do not describe the expected inputs equally well. | Name the actions by input type, show a short explanation of each, and keep installed entries and their status prominent once present. | A first-time user can tell which option accepts a folder and which accepts an archive before browsing. Cancelling leaves the list unchanged. |

## Validation plan for approved work

1. **Keep a baseline.** Save a fresh sheet, a hand-arranged sheet with tab groups and notes, and a GM board with a squad. Record the current tab, pin edge and extent, loaded roll, lock state and floating positions. After each experiment, reopen the saved layouts and compare.
2. **Resize in both directions.** Repeat 1,020 → 820 → 650 → 550 → 720 → 1,020 and 420 → 240 → 160 → 420. Hold just above and below each layout change with enough rows to toggle the vertical scrollbar. Reject flicker, recursive resizing, growing minimum widths and lost controls.
3. **Check content and state.** Use a long name, a custom focus, a group of powers with a split pool, over-budget equipment, two notes, a loaded quick roll and a pending GM decision. Repeat while locked and unlocked. Keep model values, undo history and current selection intact.
4. **Check settings in context.** Repeat roller combinations at a narrow and a wide width. Test all four presets, a custom theme with larger type, notifications off and on, simple-on-open and editing after switching views. Change the theme while a dialog is open.
5. **Verify on Windows and paper.** Check actual decorated work areas and two physical displays at different scaling settings. Move the app, disconnect a display, restart, then reconnect. Check keyboard navigation, font fallback and every page of the print sample.

For implementation, reuse the [shared UI utilities](notes/ui-utilities.md), [theme tokens](notes/theme.md) and existing responsive containers. Keep a margin between shrinking and expanding thresholds where a scrollbar can change the decision. Put new preferences behind storage accessors with defaults for existing workspaces. Avoid rewriting saved layouts during a temporary resize. Any UI that reports a game value should continue reading the existing core result.
