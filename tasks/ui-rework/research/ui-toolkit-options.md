# Bella — UI toolkit options (research report)

Date: 2026-12-17
Scope: Linux, Wayland-primary (GNOME-class compositor), Python 3.11, existing PyQt5 app.
Status: research only. No project files were modified and no code was built.

Sources were checked on 2026-12-17 against PyPI project pages, Qt 6.12 documentation,
Qt for Python release notes, Riverbank Computing release notes, the Qt 6.12 "what's new"
pages, endoflife.date, and (for maintenance activity only) secondary aggregator pages.
Primary sources are used for version/license/support facts; aggregator pages are labelled
where they are the only evidence for commit activity.

---

## 0. Bottom line

Ranked for Bella's actual constraints (CPU-light UI, Wayland, existing PyQt5, well-known
and actively maintained only):

1. **PySide6 6.12 + Qt Widgets** — best risk-adjusted choice. LGPL, actively released,
   Qt 6.12, mature Wayland support, CPU raster painting (no GPU dependency for widget
   painting), and a mostly mechanical PyQt5 -> PySide6 migration. Styling can be done
   with Fusion + QPalette/Qt Style Sheets now, or Qt Labs StyleKit (Qt 6.12, technology
   preview) for a QML-defined design.
2. **PySide6 6.12 + Qt Quick/QML** — the better choice only if the redesign is being
   written from scratch and animation/design is the core deliverable. Best fit for the
   waveform (ShaderEffect / scene-graph painting) and declarative animation. Cost is a
   UI rewrite plus QML skills; the scene graph is GPU-oriented, so keep effects simple
   and provide a software-rendering fallback if the shared GPU becomes contended.
3. **Stay on PyQt5 5.15.11** — not recommended for a new look. It is the final PyQt5
   release (July 2024), Qt 5.15 is end-of-life (May 2025; subscription ESM only), and
   Qt 5 lacks Qt 6 Wayland fractional scaling. Acceptable only as a deliberate freeze.

Theming libraries (qt-material, QDarkStyle, pyqtdarktheme) are styling layers, not
toolkit alternatives. They can make Qt Widgets look modern quickly, but they do not
fix typography, spacing, layout, or animation by themselves, and two of the three are
stale. "QuantumStyleSheet" does not appear to exist as a Python package; QSvgStyle
(formerly "QuantumStyle") is a Qt 5 C++ SVG style engine, not a Qt 6/Python theme library.

---

## 1. Scope check: what the current UI actually is

Code-verified in this checkout (see `tasks/ui-rework/spec.md` and the UI sources):

- The UI is a **separate process**: `Bella/main.py` launches
  `Bella/src/ui/bella_visualizer.py`; the two share no IPC. The engine only watches
  the visualizer's lifetime.
- The window is a **frameless, translucent, always-on-top, fixed-size circular bubble**
  (`VoiceVisualizerWindow` in `Bella/src/ui/voice_visualizer.py`, ~746 lines), with a
  right-click context menu (size, opacity, always-on-top, Settings, Exit) and a
  settings dialog with four sliders.
- The "wave" is **not** a live painted waveform: `FrameManager` caches 276 pre-rendered
  PNG frames (7.5 MB), a 30 FPS `QTimer` picks a frame by audio intensity + phase, and
  each frame goes through a `QPixmap -> QImage -> numpy -> PIL` hue shift, a smooth
  rescale, and a `QLabel.setPixmap` blit. That per-frame pipeline is the performance
  problem, not the toolkit.
- There is no chat text widget, menu bar, or toolbar anywhere in `Bella/src`; the
  current UI is the bubble plus the settings dialog. If a chat/main-window UI is added
  as part of the rework, the toolkit assessment below still applies, but the migration
  and design scope grow accordingly.

This matters for adoption effort: a PySide6 port of the existing code is small; a
QML rewrite of a bubble + expandable panel is a UI project, not a package swap.

---

## 2. Option A — PyQt5 5.15.11 (status quo)

| Field | Finding |
|---|---|
| Status | Final PyQt5 release: **5.15.11, 2024-07-19** (bug-fix release; fixes an undefined-symbol problem on Linux). Riverbank treats PyQt5 as maintenance-only; all new work is on Qt 6 / PyQt6. |
| Licensing | **GPL-3.0-only or commercial** from Riverbank. Proprietary/closed-source distribution therefore needs a commercial license, or compliance with GPL-3.0 for the combined work. |
| Qt version | Qt **5.15 LTS** series. PyQt5 5.15.11 depends on `PyQt5-Qt5 >= 5.15.2`; the wheel carries the Qt 5.15 runtime. Qt 5.15's last OSS release was **5.15.17 (2024-05-22)**; the last commercial release was **5.15.19 (2025-05-19)**. |
| Python 3.11 | Supported: PyQt5 requires Python >= 3.8 and ships cp311 wheels. |
| Wayland | Qt 5.15 has a Wayland platform plugin, but it is less complete than Qt 6. Critically, **Qt 5 does not implement `wp-fractional-scale-v1`**; KDE developers state this is Qt 6 only and that backports are possible but not upstream. Fractional scaling therefore goes through compositor downscaling (blurry/aliased) or XWayland. Other Qt 6 Wayland improvements (modern protocol/portal integration, etc.) are unavailable. |
| Adoption effort for this codebase | Zero changes — it is the current stack. The cost is frozen: no Qt 6 APIs, no new security/bugfix support after the ESM period, and no Qt 6 Wayland features. |
| Recommendation | **Fallback only.** Keep only if the project is deliberately frozen or must stay on a shipped OS Qt 5 build. For a modern UI on Wayland, it is the wrong base. |

Support timeline: Qt 5.15 standard support ended **2025-05-26**; commercial subscribers
can buy Extended Security Maintenance (ESM). Qt 5.15.19 is the final Qt 5.15 release.

Sources: PyPI PyQt5 page; Riverbank news (5.15.11, 2024-07-19); Qt blog "Commercial LTS
Qt 5.15.19 Released"; endoflife.date/qt; KDE bug 466373 (fractional scaling is Qt 6 only).

---

## 3. Option B — PySide6 6.12 + Qt Widgets (recommended default)

| Field | Finding |
|---|---|
| Status | **PySide6 6.12.1, released 2026-12-01**; 6.12.0 on 2026-10-08, shipped alongside the Qt 6.12 LTS announcement. Release cadence is steady (6.11.3 on 2026-10-26, 6.11.2 on 2026-08-18, 6.11.1 on 2026-05-13). Qt for Python 6.12 adds `QtQmlFeatures` (reactive properties, technical preview), iOS support, deployment changes, and a security review. |
| Licensing | **LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only** (PyPI metadata). LGPLv3 generally permits proprietary/closed-source applications that dynamically link, with license/notices and library-source/relinking obligations; this is normally the practical advantage over PyQt5/PyQt6. Not legal advice — have counsel review the LGPL obligations for your distribution. |
| Qt version | **Qt 6.12** (LTS, released 2026-09-30; Qt 6.12.1 on 2026-11-23). PySide6 6.12.x is built against the Qt 6.12 series. Qt 6.12 is an LTS for commercial support (5 years, to 2031); open-source users do not get the 5-year LTS benefits and are expected to move to each new minor (~6 months). endoflife.date lists Qt 6.12 OSS support as ending around **2027-04-01**. Plan an upgrade path to 6.13+ or budget commercial support. |
| Python 3.11 | Supported: PySide6 requires Python >= 3.10 and < 3.16; wheels are cp310-abi3, so 3.11 works. |
| Wayland | Qt 6 Wayland is the mature path: fractional scaling via `wp-fractional-scale-v1`, current protocol/portal integration, and the Qt 6.12 `QtQuick.Controls.Native` style for platform-appropriate QML controls. Frameless/translucent windows work, but Wayland restricts programmatic positioning and some always-on-top/compositor behavior; test on GNOME (mutter) with `QT_QPA_PLATFORM=wayland`. The existing code's drag-to-move and context menu remain valid; absolute `move()` positioning is not reliable. |
| Adoption effort for this codebase | **Low to moderate, mostly mechanical.** The live UI imports only `PyQt5.QtCore`, `QtGui`, and `QtWidgets`; there is no sip/C++ extension, Qt WebEngine, or Qt 5-only graphics code in the UI path. Expect: package/uv lock change, import changes (`PyQt5` -> `PySide6`), `pyqtSignal` -> `Signal`, `pyqtSlot` -> `Slot`, `exec_()` -> `exec()`, scoped-enum access (`QMessageBox.StandardButton.Yes` style rather than the old unscoped form), removal/ignore of Qt5 high-DPI attributes, and regeneration of any `.ui` files with `pyside6-uic`. For roughly 2k lines of UI code plus dialogs, estimate **1-3 days** including test/QA; the main risks are enum usage and any PyQt5-specific API. `Bella/main.py` and the engine stay untouched. |
| Recommendation | **Rank 1.** Smallest migration, best license position for proprietary distribution, current Qt 6.12, real Wayland support, and Qt Widgets painting is CPU raster — no GPU round-trip for widget painting, which suits a GPU busy with LLM inference. Use Qt Style Sheets/QPalette for the modern look; consider Qt Labs StyleKit (Qt 6.12) if you want a QML-authored design that also drives Qt Quick Controls. |

Supporting detail: PySide6-Essentials includes `QtQml`, `QtQuick`, `QtQuickControls2`,
`QtQuickWidgets`, `QtQmlFeatures`, and `QtSvg`, so the same wheel supports a later
QML experiment without adding a separate binding package. PySide6 6.12 is the official
Qt for Python module; PySide2 is the Qt 5 binding and is not a route forward.

Sources: PyPI PySide6 / PySide6-Essentials; Qt for Python 6.12 release blog; PySide6
release notes; Qt 6.12 "what's new"; endoflife.date/qt; PyPI PyQt6/PyQt5 for the
binding comparison.

---

## 4. Option C — PySide6 + Qt Quick / QML

| Field | Finding |
|---|---|
| Status | Same PySide6 6.12.1 / Qt 6.12 baseline. Qt Quick and Qt Quick Controls are first-class, essential modules (`QtQuick`, `QtQuick.Controls`, `QtQuick.Layouts`, `QtQuick.Controls` styles). Qt 6.12 adds the `QtQuick.Controls.Native` style (selects the best style for the compiled platform at compile time) and Qt Labs StyleKit. Qt Quick Controls remains the current controls module (the "2.x" lineage is reflected in import versions); no separate "Controls 3" is documented in Qt 6.12. PySide6 6.12 adds `QtQmlFeatures` (technical preview) to reduce Python<->QML property/signal boilerplate. |
| Licensing | Same PySide6 LGPL-3.0/GPL-2.0/GPL-3.0 position. Qt Quick Controls is available under LGPLv3 or GPLv2 (and commercial), per Qt's licensing page; Qt Quick itself follows Qt's OSS licensing. |
| Qt version | Qt 6.12; QML runtime and controls bundled with the PySide6 wheel. Qt 6.12 also advertises QML hot reload. |
| Python 3.11 | Supported (same >=3.10,<3.16 constraint). |
| Wayland | Qt Quick on Wayland is mature. The scene graph renders through the graphics stack (OpenGL/EGL by default, with other QRhi backends depending on build/platform); a software backend (`QT_QUICK_BACKEND=software`) is available if the GPU path is undesirable, at a CPU cost. Frameless/translucent windows and compositor-dependent behavior apply as with Widgets. If the GPU is saturated by LLM inference, simple QML UI is still light, but avoid heavy effects (blur/multi-effect/particle systems) and measure; software rendering shifts the cost to CPU. |
| Adoption effort for this codebase | **High for the existing widget UI; low for a new bubble/panel.** Rebuilding the bubble, settings dialog, and any panel in QML is a UI rewrite, not a migration: layout/animations become QML, Python logic is exposed as properties/signals or via `QQuickWidget`/QML component loading, and the audio/intensity signal must cross the Python-QML boundary without blocking the GUI thread. For a fresh bubble + expandable panel, estimate **1-2+ weeks** including QML design, Python binding, and QA; the existing 276-frame/PIL path should be replaced by procedural drawing, not ported. Mixing QML and widgets (e.g. `QQuickWidget`) is possible but adds a second layout/rendering model and should be a deliberate choice, not a default. |
| Recommendation | **Rank 2**, or rank 1 if the design/animation is the point and the UI is being rewritten anyway. It gives the most modern, declarative look and the best waveform primitive (shader/scene-graph drawing) and first-class animations. It is the worst fit if the goal is only "restyle the existing bubble quickly" or if the team has no QML experience. |

Integration notes: Python logic stays in Python; expose state as QML-visible properties
with signals, or use the newer `QtQmlFeatures` decorators (technical preview in 6.12).
For a live waveform, prefer a `ShaderEffect`, a custom `QQuickItem` with a `QSGGeometryNode`,
or `Canvas` only if simplicity beats performance; a per-frame `Canvas`/JavaScript path
is usually the most expensive of these. Keep the audio thread (parec callback) off the
GUI thread and emit at the existing ~30 ms cadence. `QtQuickWidgets` is in PySide6-
Essentials if you want to embed a QML view inside an existing widget window.

Sources: PyPI PySide6-Essentials (module list); Qt 6.12 Qt Quick / Qt Quick Controls docs;
Qt 6.12 "what's new" (Controls.Native, StyleKit); Qt for Python 6.12 blog (`QtQmlFeatures`);
Qt Quick Controls licensing page.

---

## 5. Option D — Theming libraries (styling layer, not a toolkit choice)

These libraries apply prebuilt Qt Style Sheets or palettes to Qt Widgets. They are
useful for a quick modern look, but they do not provide layout, typography systems,
spacing, or animation, and complex QSS can be brittle across Qt 6 styles.

| Library | Latest / date | License | Binding support | Python 3.11 | Maintenance notes | Fit for Bella |
|---|---|---|---|---|---|---|
| **qt-material** | 2.17, 2025-04-21 | BSD-2-Clause | **PySide6 and PyQt6** (2.17 description; older 2.14 supported PyQt5/PySide2) | Yes (requires Python >= 3.7) | Current release, but secondary trackers report low commit activity after the 2025 release; treat as "stable but not fast-moving" | Good for a ready Material-Design look on PySide6. Not usable on PyQt5 at 2.17; would need an older release or the PySide6 route. |
| **QDarkStyle** (`qdarkstyle`) | 3.2.3, 2023-11-28 | MIT | PyQt5, PyQt6, PySide2, PySide6 via `qtpy` | Yes | No release since late 2023; repo activity reported into mid-2025 by a secondary aggregator. Broad binding support and a large stylesheet, but "most complete" QSS can be fragile with Qt 6 style changes. | Practical if you need dark/light across bindings and want a known stylesheet now; test every widget, especially combo boxes, item views, and menus. |
| **pyqtdarktheme** (import `qdarktheme`) | 2.1.0, 2022-12-25 | MIT | PyQt5, PyQt6, PySide2, PySide6 | **Only Python < 3.12** (so 3.11 works, but it is frozen for 3.12+) | Effectively frozen (last release Dec 2022). `setup_theme()` applies palette + stylesheet + icon overrides; `auto` theme detection. | Not recommended for new work; only if you already depend on it and need 3.11. |
| **"QuantumStyleSheet"** | No PyPI package of that name | — | — | — | The name appears to conflate **QSvgStyle** (formerly "QuantumStyle"), a Qt 5 C++ SVG-based style engine. It is not a Python/Qt 6 theme library. | Not applicable to this project. Do not add a dependency on a name that does not exist. |

### Qt 6 "native look" options

- **Fusion + QPalette / Qt Style Sheets** — built-in, portable, no dependency. Fusion is
  Qt's own platform-independent style; it is the usual baseline when no platform style
  plugin is installed. You can drive light/dark variants with `QPalette` and restyle with
  QSS. QSS is described by Qt as a tool for prototyping/small local adjustments, not
  the production look for a whole app; complex selectors and offscreen/unknown widgets
  can behave unexpectedly.
- **Breeze / Adwaita / Kvantum** — Linux widget styles shipped as separate packages
  (e.g. `kde-style-breeze`, `adwaita-qt6`, Kvantum). Qt does not ship a KDE Breeze Qt 6
  style inside the core toolkit; KDE's Breeze Qt 5 plugin is not a drop-in Qt 6 plugin.
  These give a distro/DE-native look but add packaging and theme dependencies.
- **Platform themes** (GTK3/GNOME/qt6ct) supply fonts, color scheme, dialogs, and some
  style defaults, separately from the widget style. Useful for consistency with the
  desktop; not a substitute for a designed app look.
- **Qt Quick Controls.Native** (Qt 6.12) — QML controls choose the best style for the
  compiled platform at compile time. Good for QML apps wanting platform-native controls;
  compile-time selection, not a runtime theme switcher.
- **Qt Labs StyleKit / `QStyleKitStyle`** (Qt 6.12) — a QML `Style` file declares colors,
  sizes, radii, borders, and states; `QStyleKitStyle` (a `QCommonStyle`) paints Qt
  Widgets with QPainter, so the scene graph is not involved, and the same Style file can
  also drive Qt Quick Controls. It is **technology preview** and API may change; known
  limitations include no shadows, no delegate scale >1, no widget-level Variations, no
  custom `CustomControl`/custom delegates. This is the most interesting "modern design
  for Widgets without QML UI" option in 6.12, but it is not yet a production-stable API.

### Adoption effort and limits

- Low effort for a quick theme: load the stylesheet/palette after `QApplication`
  creation, before windows are shown (order matters), then test at multiple font sizes,
  high-contrast settings, and Wayland scaling.
- They do not solve: custom-drawn waveform, typography beyond font selection, consistent
  spacing/layout, animations, or navigation. The current bubble's frame pipeline also
  remains unless the rendering is replaced.
- QSS limitations: no CSS box-shadow/blur, limited gradient/border support, and styles
  can be expensive if over-broad; prefer targeted selectors and test on the target
  Qt 6.12/Fusion or StyleKit path.

Sources: PyPI qt-material / QDarkStyle / pyqtdarktheme; GitHub repos for
UN-GCPDS/qt-material, ColinDuquesnoy/QDarkStyleSheet, 5yutan5/PyQtDarkTheme;
qsvgstyle.readthedocs.io (QSvgStyle formerly QuantumStyle); Qt 6.12 styling-approaches
and QStyleKitStyle docs; Qt 6.12 QStyleFactory docs; Nicolas Fella's platform-integration
post; Choreonoid Qt settings docs (Breeze/Adwaita/Kvantum package names); KDE Discuss
thread on building a Breeze Qt 6 style; secondary aggregator pages for commit activity
(pythie.dev/packages/qt-material, skillfed.io/packages/qdarkstyle).

---

## 6. Option E — Modern menu / navigation patterns in Qt

This is a pattern survey, not a separate toolkit. The same choice applies to either
Qt Widgets or Qt Quick.

### Qt Widgets

- **QMenuBar + QMenu/QAction** — application-level menus, keyboard shortcuts, checkable
  actions. Fine for a desktop app, but can feel dated if overused.
- **QToolBar + QToolButton** — primary actions; `setMenu()` gives a button with a popup
  menu (the usual "hamburger"/overflow pattern); `QToolBar` can be movable/customizable.
- **QListView/QListWidget + QStackedWidget/QStackedLayout** — the standard sidebar:
  a list of destinations on the left, a stacked page area on the right. `QStackedLayout`
  swaps pages without dialogs; `QSplitter` makes the sidebar resizable.
- **QDockWidget** — persistent/floatable panels (good for inspector/settings panels,
  less ideal for a primary navigation rail).
- **QTabWidget / QTabBar** — top-level sections that are equally important and switched
  often; not a substitute for a sidebar when destinations are deep.
- **QMenu context menus** — right-click actions; appropriate for the bubble's current
  context (size/opacity/always-on-top/settings/exit).

### Qt Quick / QML

- **ApplicationWindow header/footer/menuBar + ToolBar** — app chrome; `ToolBar` can hold
  a row of `ToolButton`s, including a hamburger that toggles a `Drawer`.
- **Drawer** — swipe/edge side panel (`edge`, `position`, `interactive`, `dragMargin`);
  can be modal/overlay or non-modal persistent. Qt's own gallery uses a side drawer in
  portrait and a side-by-side layout in landscape.
- **StackView** — page stack with `push`/`pop`/`replace`; the canonical way to navigate
  between screens and animate transitions. Pair with a hamburger/back button in the
  toolbar.
- **SplitView + Pane + ListView/ItemDelegate** — sidebar + resizable content; the
  "sidebar and content" starter layout.
- **TabBar + StackLayout** — top-level tabs; good for equal-weight sections.
- **ListView + ItemDelegate** — navigation lists and chat/conversation lists; models
  connect to Python data.

### Examples and references

- Qt's "Starter layouts for Qt Quick desktop applications" page gives paste-ready
  layouts: sidebar + content (`SplitView` + `ListView` + `ItemDelegate`), tabs
  (`TabBar` + `StackLayout`), and drawer navigation (hamburger/back `ToolButton` +
  `Drawer` + `StackView`).
- Qt Quick Controls Gallery demonstrates a side drawer that becomes side-by-side in
  landscape, across built-in styles.
- Qt's QML book "Common Patterns" covers nested screens (`StackView` + `Drawer`) and
  side-by-side screens (`SwipeView`).
- Established Qt desktop apps: Qt Creator (Qt Widgets: project/sidebar plus top toolbars),
  Krita (dockable panels), and KDE applications (Qt Widgets with KXmlGui toolbars and
  side lists). These show the Widgets patterns in production, though their exact layouts
  vary by version.
- For Bella's bubble + expandable panel: the closest pattern is a compact toolbar/panel
  attached to the bubble, with an overflow menu for settings — not a full hamburger app
  shell. In Widgets, a popout `QWidget`/`QDockWidget` or a dialog with a slide/fade
  animation (`QPropertyAnimation`) works; in QML, a `Drawer`/`Popup` anchored to the
  bubble, or a `Pane` in a `SplitView`, is natural. Keep the bubble always-available and
  make the panel the place for status, profile/model/voice pickers, and visual settings.

### Recommendation

- Use explicit, labeled controls and a menu/toolbar rather than a hamburger-only
  interface on desktop; users expect discoverability. A hamburger/overflow menu is fine
  for secondary settings.
- Prefer a sidebar only if there are multiple real top-level views (e.g. Conversations,
  Settings, About). For a single-bubble companion, a left rail may be dead weight.
- Preserve keyboard shortcuts and accessible labels; Wayland means no global-shortcut
  assumptions, and context menus should not be the only way to reach important actions.
- Effort: low inside the existing Qt app (menus/toolbar/stack); moderate in QML
  (navigation model + transitions).

Sources: Qt 6.12 Drawer docs; Qt Quick Controls Gallery; Qt QML book "Common Patterns";
Qt Bridges "Starter layouts for Qt Quick desktop applications"; Qt Widgets menu/toolbar/
dock/stack documentation.

---

## 7. Wayland and performance notes that affect the choice

- **Wayland first.** Qt 6 is the right baseline for a Wayland-primary app. Qt 5.15 works
  but lacks Qt 6's fractional-scaling protocol support and newer Wayland integration;
  the existing frameless/translucent/always-on-top bubble is compositor-dependent, and
  programmatic positioning is restricted. Test the final UI on GNOME/mutter with
  `QT_QPA_PLATFORM=wayland`; do not design X11-only workarounds.
- **CPU-light.** Qt Widgets paint on the CPU (raster); that avoids a GPU round-trip for
  widget painting and is predictable while the GPU runs LLM inference. Qt Quick uses
  the scene graph (GPU-oriented); simple UI is cheap, but heavy effects and software
  fallback move cost to GPU/CPU. Either way, keep per-frame work small and cap the
  animation rate when idle.
- **Waveform.** The current per-frame PIL/numpy/QPixmap pipeline and smooth rescale are
  the wrong cost profile. A procedural waveform (QPainter paths in Widgets, or a
  ShaderEffect/custom QQuickItem in QML) fed by the existing `intensity_updated`
  signal (30 ms cadence) removes the 276-frame cache, the PIL dependency from the live
  path, and the per-frame rescale. Keep the same visual feel (continuous ribbon,
  amplitude tracking, hue/glow accents) with simple, cheap drawing.
- **Animations.** Qt Widgets has `QPropertyAnimation`/`QVariantAnimation`; they are
  adequate for small fades/moves/panel slides but can trigger layout/paint churn if
  used on geometry of complex layouts. QML has first-state/transition animations and
  is better for many animated elements. "Cheap" means short durations, few properties,
  and no per-frame allocations.
- **Separate process.** PySide6/QML does not change the UI/engine split. If the UI stays
  a subprocess, it still needs IPC for status/profile/model/voice control; a localhost
  control endpoint or socket is the low-dependency option. If the UI is integrated into
  one process, Qt hosts the asyncio engine; that is an architecture decision separate
  from the toolkit choice, and it must preserve headless `--no-visualizer` operation.

---

## 8. PyQt5 -> PySide6 migration: what changes and how much

Mechanical changes for this codebase (imports are limited to QtCore/QtGui/QtWidgets):

1. Dependency/lock: replace `PyQt5` with `PySide6` (and adjust `uv.lock`); no sip
   dependency in the UI path.
2. Imports: `PyQt5.QtCore/QtGui/QtWidgets` -> `PySide6.*`.
3. Signals/slots: `pyqtSignal` -> `Signal`, `pyqtSlot` -> `Slot`, `pyqtProperty` ->
   `Property` (from `PySide6.QtCore`). Connect/disconnect semantics are broadly the same.
4. Entry point: `app.exec_()` -> `app.exec()` (the underscore form is gone in Qt 6).
5. Enums: Qt 6 scoping. Old unscoped constants (e.g. `QMessageBox.Yes`,
   `Qt.AlignCenter` in some contexts) generally need scoped access
   (`QMessageBox.StandardButton.Yes`, `Qt.AlignmentFlag.AlignCenter`). PySide6 may
   tolerate some shortcuts, but assume scoping and fix compile/runtime warnings.
6. High-DPI: Qt5 `AA_EnableHighDpiScaling`/`AA_UseHighDpiPixmaps` are obsolete in Qt 6
   (scaling is automatic); remove them rather than setting them.
7. `.ui` files: if any are used, regenerate with `pyside6-uic` (Qt Designer `.ui`
   format is compatible). None are referenced in the current UI path per the spec.
8. API removals/deprecations: Qt 5-only classes/APIs (e.g. `QDesktopWidget`,
   `QApplication.desktop()`, `QVariant` usage) must be replaced; grep for them. The
   current UI does not appear to use them.
9. Packaging/deployment: `pyside6-deploy`/PyInstaller hooks differ; the project currently
   runs in place with `uv`, so this only matters when the future install path is built.
10. Tests: keep the 463-test suite green; UI logic that is testable offline (frame math,
    IPC protocol, settings mapping) should stay testable. The engine outside `src/ui/`
    should not need changes for a binding swap.

Estimated effort: **1-3 days** for the current ~2k UI lines (window, frame manager,
audio processor, settings dialog, entry point), plus QA on Wayland. The risk is not
conceptual; it is enum/API churn and any PyQt5-only behavior in the frame pipeline.
If the UI is also redesigned in QML, the migration is no longer the main cost — the
rewrite is.

Caveat: exact Qt patch bundled inside each PyQt5/PySide6 wheel varies by release; the
decision here is based on the binding version and its Qt 6.12/5.15 base, not on a wheel
inventory.

---

## 9. Ranked recommendation and reasoning

**Rank 1 — PySide6 6.12 + Qt Widgets.**
Why: it is the smallest change from the working PyQt5 app (imports/signals/enums only),
it is LGPL-friendly for proprietary distribution while staying actively released, it
ships Qt 6.12 with mature Wayland and fractional scaling, and Qt Widgets painting is
CPU raster — appropriate when the GPU is busy with LLM inference. Style it with Fusion
+ QPalette/Qt Style Sheets for a quick modern pass, or Qt Labs StyleKit (6.12, tech
preview) if a QML-authored design is wanted without moving the UI to QML. Keep the
waveform as procedural QPainter drawing driven by the existing intensity signal. This
is the conservative, well-known option the brief asks for.

**Rank 2 — PySide6 6.12 + Qt Quick/QML.**
Why: best design/animation ceiling and the best waveform primitive (shader/scene-graph
drawing), and Qt 6.12 adds `Controls.Native` and StyleKit. Why not rank 1: it is a UI
rewrite, requires QML skills and Python-QML binding work, and the scene graph is
GPU-oriented; for a small bubble with a cheap animation, that is more risk and cost
than the benefit. Choose it if the expanded panel and motion are the core product, or
if the team already knows QML. Use simple effects, cap rates, and keep a software
fallback path in mind if GPU contention shows up.

**Rank 3 — Stay on PyQt5 5.15.11.**
Why not: final release (July 2024), Qt 5.15 end-of-life (May 2025; ESM only), no Qt 6
Wayland fractional scaling, and no path to modern Qt 6 features. It is defensible only
as a frozen maintenance state, not as the basis for a modern rework.

**Theming libraries are complementary, not alternatives.** If a quick theme is wanted
on PySide6, qt-material 2.17 is the most current Material option (BSD-2, PySide6/PyQt6
only). QDarkStyle 3.2.3 is the broadest-binding, dark/light stylesheet but has had no
release since 2023. pyqtdarktheme 2.1.0 is frozen and capped at Python < 3.12. None
should be the foundation of the design; use one as a starting point and own the final
QSS/palette/typography. "QuantumStyleSheet" should not be added: it is not a Python
package, and the similarly named QSvgStyle is a Qt 5 C++ engine.

**Menu/navigation:** prefer a clear toolbar/panel plus an overflow menu, with a sidebar
only if there are multiple top-level views. In Widgets, QMenuBar/QToolBar/QToolButton+menu
and QListView+QStackedWidget are the well-worn patterns; in QML, ToolBar+ToolButton,
Drawer, StackView, SplitView, and TabBar/StackLayout are the documented equivalents.
For a bubble, a popout panel with a slide/fade animation is more natural than a full
app shell.

---

## 10. Unknowns / verify before committing

- **Qt 6.12 OSS support window**: endoflife.date lists OSS support ending around
  2027-04-01; commercial LTS runs to 2031. Decide whether the project accepts being on
  a moving minor or buys support. This is a planning fact, not a code blocker.
- **StyleKit stability**: Qt 6.12 labels `QStyleKitStyle` technology preview; its API
  and limitations (no shadows, no delegate scaling >1, no Variations/custom delegates)
  may change. Prototype it before depending on it.
- **GNOME Wayland behavior**: always-on-top, frameless translucency, positioning, and
  panel placement must be tested on the target compositor; do not assume X11 semantics.
- **Theme library activity**: qt-material and QDarkStyle maintenance was checked partly
  through secondary aggregators (commit activity, last commits). Their PyPI release
  dates and licenses are primary; the "low activity" labels are secondary.
- **No performance benchmark was run** (research only). The CPU/GPU claims are based on
  Qt architecture (raster widgets vs scene-graph QML) and the existing per-frame code
  path, not on measured FPS on Bella's target hardware.
- **Chat UI**: the checkout has no chat widget; if the rework adds one, re-scope effort
  and test text input/selection/accessibility on Wayland.

---

## 11. Sources

Primary / project documentation:

- PyPI PySide6 6.12.1 — https://pypi.org/project/PySide6/
- PyPI PySide6-Essentials 6.12.1 (module list) — https://pypi.org/project/PySide6-Essentials/
- PyPI PyQt6 6.12.1 — https://pypi.org/project/PyQt6/
- PyPI PyQt5 5.15.11 — https://pypi.org/project/PyQt5/
- Riverbank Computing news (PyQt 6.12.1, 5.15.11) — https://www.riverbankcomputing.com/news
- "PyQt v5.15.11 Released" (2024-07-19) — https://riverbankcomputing.com/news/PyQt_v5.15.11_Released
- Qt for Python 6.12 release blog — https://www.qt.io/blog/qt-for-python-release-6.12-is-here
- PySide6 release notes (6.12.0) — https://doc.qt.io/qtforpython-6/release_notes/pyside6_release_notes.html
- Qt 6.12 "What's New" (Controls.Native, StyleKit, LabsStyleKit) — https://doc.qt.io/qt-6.12/whatsnew612.html
- Qt 6.12 Styling Approaches for Qt Widgets — https://doc.qt.io/qt-6.12/qtwidgets-styling-approaches.html
- Qt 6.12 QStyleKitStyle — https://doc.qt.io/qt-6.12/qstylekitstyle.html
- Qt 6.12 QStyleFactory — https://doc.qt.io/qt-6.12/qstylefactory.html
- Qt 6.12 Qt Quick Controls — https://doc.qt.io/qt-6.12/qtquickcontrols-index.html
- Qt 6.12 Drawer — https://doc.qt.io/qt-6.12/qml-qtquick-controls-drawer.html
- Qt Quick Controls Gallery — https://doc.qt.io/Qt-6.12/qtquickcontrols-gallery-example.html
- Qt QML book, Common Patterns — https://www.qt.io/product/qt6/qml-book/ch06-controls-common-patterns
- Qt Bridges, starter layouts (sidebar, tabs, drawer) — https://doc.qt.io/qtbridges/qtbridges-qml-layouts.html
- Qt 6.12 Qt Quick overview — https://doc.qt.io/qt-6.12/qtquick-index.html
- endoflife.date, Qt — https://endoflife.date/qt
- Qt blog, commercial LTS Qt 5.15.19 (final Qt 5.15) — https://www.qt.io/blog/commercial-lts-qt-5.15.19-released
- KDE bug 466373 (wp-fractional-scale-v1 is Qt 6 only) — https://bugs.kde.org/show_bug.cgi?id=466373
- Phoronix, KDE Lands Wayland Fractional Scaling Support — https://www.phoronix.com/news/KDE-Lands-Wayland-Frac-Scaling

Theming / styles:

- PyPI qt-material 2.17 — https://pypi.org/project/qt-material/
- UN-GCPDS/qt-material — https://github.com/UN-GCPDS/qt-material
- PyPI QDarkStyle 3.2.3 — https://pypi.org/project/QDarkStyle/
- ColinDuquesnoy/QDarkStyleSheet — https://github.com/ColinDuquesnoy/QDarkStyleSheet
- PyPI pyqtdarktheme 2.1.0 — https://pypi.org/project/pyqtdarktheme/
- 5yutan5/PyQtDarkTheme — https://github.com/5yutan5/PyQtDarkTheme
- QSvgStyle (formerly QuantumStyle) — https://qsvgstyle.readthedocs.io/en/latest/
- Nicolas Fella, How platform integration in Qt/KDE apps works — https://nicolasfella.de/posts/how-platform-integration-works/
- Choreonoid Qt settings (Breeze/Adwaita/Kvantum packages, platform themes) — https://choreonoid.org/en/documents/latest/install/setup-qt.html
- KDE Discuss, Building breeze Qt6 style — https://discuss.kde.org/t/building-breeze-qt6-style/5601
- Secondary, qt-material activity — https://pythie.dev/packages/qt-material
- Secondary, QDarkStyle activity — https://skillfed.io/packages/qdarkstyle

Repository context (not modified):

- `tasks/ui-rework/spec.md`
- `Bella/src/ui/voice_visualizer.py`
- `Bella/src/ui/bella_visualizer.py`
- `Bella/src/ui/audio_processor.py`
