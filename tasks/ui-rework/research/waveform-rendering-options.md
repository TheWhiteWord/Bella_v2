# Real-time audio waveform rendering options for Bella

**Scope:** research only. No project files were modified, no code was built, and nothing was written to the vault.

**Date:** 2026-12-17
**Context:** Linux desktop voice assistant ("Bella"), Python 3.11, PyQt5 today, Wayland target, live scrolling waveform while the user speaks and while the assistant speaks. The goal is a lighter, modern-looking waveform with 30–60 fps redraw from NumPy float32 audio frames.

---

## 1. Bottom line

1. **Best fit for the existing app: a custom `QWidget` that paints with `QPainter`.** It adds no dependency, works with the current PyQt5 code, gives full control over a modern look, and the standard technique — draw one min/max segment per pixel column, not one segment per sample — is well documented and cheap enough for 60 fps for one or a few waveforms.
2. **Best "just give me a fast plot" option: pyqtgraph.** It is the standard lightweight recommendation for realtime plotting in Python/Qt, with strong measured performance and built-in downsampling/clipping. Costs: an extra dependency, a ~13-month gap before 0.14.0 (2025-11-16), and some Qt/OpenGL/Wayland caveats. It is the easier choice if you also want axes, pan/zoom, multiple traces, and less rendering code.
3. **Best if the whole UI is being reworked: Qt Quick/QML on Qt 6.12 LTS with PySide6 6.12.1.** Best long-term for a modern look and GPU rendering, but the highest migration cost. `QQuickWidget` adds an offscreen render pass and disables Qt Quick's threaded render loop, so embedding a QML waveform inside an existing `QWidget` can be slower than plain `QPainter` for a simple 2D waveform. Qt 6.12's `Canvas2D` is still a technology preview.
4. **matplotlib: keep it for static/calibrated plots, not the live waveform.** It is publication-oriented, full-redraws axes/ticks/labels/legends, and its own documentation recommends blitting only for changing artists on a static background. Blitting helps, but a continuously scrolling waveform moves every point, so it is not a 60 fps scroll solution by design. The dependency is already present, so the marginal install cost is low; the runtime and visual mismatch are the issue.
5. **pygame/SDL: well-known, but a poor fit inside a Qt app.** It is common for standalone audio visualizers and has fast NumPy pixel blitting (`pygame.surfarray.blit_array`), but it owns its SDL window and event loop and is not a Qt widget. Use it only if you want a detached fullscreen visualizer, not an in-app waveform.

This ranking assumes the task is to replace the waveform widget in the existing Qt app, not rewrite the entire UI.

---

## 2. Options at a glance

| Option | What it is | How well known | Integration with PyQt5/PySide6 | Realtime reputation | Last release / maintenance | Wayland notes |
|---|---|---|---|---|---|---|
| **QPainter custom QWidget** | Qt immediate-mode 2D painting inside a `QWidget.paintEvent`; no extra library | Standard Qt technique; Qt's own oscilloscope/plot example | Direct: subclass `QWidget`, override `paintEvent`, feed NumPy from a ring buffer; current PyQt5 works | Cheap when downsampled to ~1 segment/pixel column; min/max envelope; cost scales with drawn segments, not raw samples | Part of Qt, no separate release. Qt 6.12 LTS (2026-09-30), 6.12.1 (2026-11-24), support to 2031-09-30. PyQt5 5.15.11 (2024-07-19) is stale; PySide6 6.12.1 (2026-12-01) is current | Raster QPainter works through Qt's platform plugin; no X11-only code. Avoid QOpenGLWidget for a 2D waveform if you want Wayland simplicity |
| **pyqtgraph** | Pure-Python Qt + NumPy plotting library (`PlotWidget`, `PlotCurveItem`, `PlotDataItem`, `GraphicsView`) | Standard recommendation for realtime scientific/EDA plotting; used in EEG/ECG/live-data work | `pg.PlotWidget()` into a layout; auto-selects PyQt6/PySide6/PyQt5/PySide2; 0.14.0 supports PyQt5/PyQt6/PySide6 | Strong: 10k points <10 ms; ~60 Hz to ~30k points; ~200 ns/point near 100k total; maintainer quotes ~250 ns/line segment | 0.14.0 (2025-11-16), first release in ~18 months; active master, but slow release cadence; PySide2 removal planned, PyQt5 5.15.x still supported | Qt-based, so inherits Qt Wayland support. Caveats: conda PyQt5/PySide6 may lack the Wayland plugin; PyOpenGL/wayland mismatch can force `PYOPENGL_PLATFORM=glx`; PyPI wheels include the plugin. 0.14.0 fixed a Qt 6.10 segfault in older versions |
| **matplotlib** | Comprehensive publication-oriented 2D/3D plotting library; Figure/Axes/artists; Qt backends; `FuncAnimation`/blitting | Ubiquitous, but not a realtime scope library | `FigureCanvasQTAgg` in a `QWidget`; `FuncAnimation(..., blit=True)`; already a project dependency | Weak for continuous scrolling: full redraws; blitting helps when most of the figure is static; a moving scroll defeats much of that | 3.11.0 (2026-06-11), 3.11.2 (2026-09-10); active | Qt backends work through Qt's platform plugin; no X11-only code. The Qt widget/timer behavior is Qt's, not matplotlib's |
| **Qt Quick/QML** | Declarative UI + scene graph; QML items, `Canvas`/`Canvas2D`, `ShaderEffect`; Qt 6.12 LTS | Qt's native modern UI stack; well known in Qt/embedded/commercial apps | PySide6 `QQmlApplicationEngine` + `QQuickWidget` to embed QML in a `QWidget`, or `QQuickView` for a standalone QML window; PyQt6/PySide6 current, PyQt5 is Qt 5-era | Scene graph designed for 60 fps (~16 ms budget); `ShaderEffect` per-pixel; `ShaderEffectSource` causes an FBO prerender (expensive); `Canvas2D` is GPU-backed but tech preview | Qt 6.12 LTS (2026-09-30), 6.12.1 (2026-11-24), support to 2031-09-30; PySide6 6.12.1 (2026-12-01); PyQt6 6.12.1 (2026-11-14). PyQt5 5.15.11 is stale | Qt 6 Wayland supported. `QQuickWidget` works with all 3D APIs and software backend, but adds an offscreen pass and disables the threaded render loop. `ShaderEffect` needs OpenGL and is not rendered with the software backend |
| **pygame + SDL** | Cross-platform multimedia/game library built on SDL; `surfarray` for NumPy pixel access; `display.flip()` | Very well known for games and standalone audio visualizers | Own SDL window/event loop; not a Qt widget. Separate window/process or a shared-texture hack; rendering to a `QImage` and blitting adds a copy | Fast for full-surface NumPy blits, but per-frame full-surface copies are costly; one 1920×1080 benchmark was ~31–41 fps for `blit_array`+`flip` on random pixels; a narrow waveform strip is cheaper | pygame-ce 2.5.8 (2026-08-09), active; classic pygame is less active | SDL2 Wayland support exists; manylinux wheels gained Wayland/kmsdrm support; there have been Wayland crashes/rough edges. Test on the target compositor |

---

## 3. QPainter-based custom waveform painting (no extra dependency)

### What it is
`QPainter` is Qt's immediate-mode 2D painting API. A `QWidget` subclass receives `paintEvent`, and you draw the waveform there with `drawLine`, `drawPolyline`, `drawPolygon`, or a `QPainterPath`. There is no plotting library, no axes framework, and no extra dependency beyond the Qt already in the app. This is the standard technique for real-time scopes and oscilloscopes in Qt, not a niche hack: Qt's own "Plot" example is explicitly for an oscilloscope/medical-patient-monitor-style graph that is continuously updated.

### How well known
Very well known inside the Qt/C++ and Qt/Python world. It appears in Qt's official examples, Qt Forum threads on audio waveform widgets, and StackOverflow answers about plotting audio waveforms in Qt. It is also the conceptual basis for what pyqtgraph does internally: pyqtgraph converts NumPy arrays into `QPainterPath` objects and draws those with `QGraphicsView` [2].

### Integration with PyQt5/PySide6
- Subclass `QWidget`, override `paintEvent`, and keep a fixed-size ring buffer of the visible window (or a rolling NumPy array).
- The Qt example uses a `QPointList` — an opaque container wrapping `QList<QPoint>` — so the point list lives in C++ and `QPainter.drawPolyline` can consume it without converting a Python list to `QList<QPoint>` on every call. It appends one point, pops the front, calls `update()`, and draws in `paintEvent` [3].
- Feed the widget from the audio thread/producer via a queue or lock-protected buffer; paint on the GUI thread. Do not do heavy DSP in `paintEvent`.
- PySide6 works the same way (`QPainter`, `QPaintEvent`, `QTimer`); the Qt example is written for PySide6 [3].

### Realtime performance reputation
The cost is dominated by how many segments/vertices you ask Qt to rasterize, not by how many samples you stored.

- The key optimization is **min/max downsampling per pixel column**: for each screen x column, find the minimum and maximum sample in that column and draw one vertical segment (or a two-point envelope). KDAB's article on charting large data sets describes exactly this: with more than 500,000 samples in the buffer, visualizing 300,000 points naively took more than 2 seconds on embedded hardware; min/max queries took about 3 ms and line rendering about 6 ms, bringing the work under a 16 ms frame budget [10].
- Qt Forum guidance on an audio waveform widget: don't draw rectangles that are a hundredth of a pixel wide; compute max/min per half-pixel by looping over the contiguous samples that make up that half-pixel, and measure before parallelizing [11].
- StackOverflow's Qt audio-waveform answer contrasts two strategies: picking one sample per pixel is fast but inaccurate; computing the maximum and minimum for each pixel and drawing a vertical line is the correct approach [12].
- For NumPy specifically, `QPainter` has no direct NumPy fast path. Converting a float32 array to `QPointF`/`QPoint` objects in Python per frame is the main overhead. Pyqtgraph's `arrayToQPath` does this conversion in C++ as part of its performance design [2]. For a waveform of roughly one point per pixel column (often 1,000–3,000 points), a Python-side conversion is small; at 60 fps it is normally fine. The failure mode is feeding tens of thousands of raw samples to `drawPolyline` every frame.
- Practical rules: preallocate the point/path objects; reuse them; use a 1 px solid pen; consider disabling antialiasing on the waveform line (or use it only for the modern look and measure); draw the whole waveform in one path/polyline where possible; clip to the visible x range; avoid per-frame list comprehensions that build thousands of `QPointF` objects.

The Qt example itself runs on a 20 ms timer (50 fps) and uses a fixed-size `QPointList`, which is a good starting point for a scrolling scope [3].

### Maintenance status
`QPainter` is part of Qt, not a separately released library, so "last release" means the Qt release you link against.

- Qt 6.12 is an LTS release published 2026-09-30 with five years of maintenance; 6.12.1 (2026-11-24) is the first patch; support runs to 2031-09-30 [30][31].
- PyQt5 5.15.11, the version the project pins (`PyQt5>=5.15.11`), is from 2024-07-19 and is widely described as stale; PySide6 6.12.1 (2026-12-01) is the actively maintained binding [29][32][33]. PyQt6 6.12.1 (2026-11-14) is also current [33].
- This is a project-level maintenance consideration, not a `QPainter` limitation: the painting technique itself is stable across Qt 5 and Qt 6.

### Wayland notes
- `QPainter` raster painting is part of Qt and works through the platform plugin; nothing about it requires X11. A normal `QWidget` + `QPainter` is Wayland-safe.
- `QOpenGLWidget`/OpenGL-based widgets have more Wayland/context caveats; for a 2D waveform there is no reason to use them. If you later add GPU effects, test on the target compositor and with software rendering.
- HiDPI/scaling is handled by Qt; use logical coordinates and let Qt map to device pixels.

### Verdict
**Best overall for this task.** It is the lightest option, matches the existing PyQt5 codebase, gives complete visual control (modern line weights, gradients, glow, rounded caps, background), and the min/max-per-column technique is proven. The work is in the drawing/downsample code, not in integrating a new framework. If the waveform later needs axes, zoom, pan, or many traces, pyqtgraph becomes the better incremental choice.

---

## 4. pyqtgraph

### What it is
pyqtgraph is a pure-Python graphics and GUI library built on Qt and NumPy. It provides `PlotWidget`, `PlotItem`, `PlotCurveItem`, `PlotDataItem`, `GraphicsView`, and related items, backed by Qt's `QGraphicsView`/`QGraphicsScene`. Its performance comes from optimized NumPy-to-`QPainterPath` conversion (`arrayToQPath`) and Qt's graphics view, not from a custom GPU renderer by default [1][2][6].

### How well known
It is a standard, widely used recommendation for realtime plotting in Python/Qt, especially in scientific, EEG/ECG, oscilloscope, and live-data applications. The pyqtgraph examples include scrolling plots and line-speed benchmarks, and its issue tracker contains realtime ECG/streaming use cases [7][28].

### Integration with PyQt5/PySide6
- `pg.PlotWidget()` can be dropped into an existing `QGridLayout`/`QVBoxLayout` like any `QWidget` [28].
- pyqtgraph auto-selects the Qt binding: PyQt6, then PySide6, then PyQt5, then PySide2, unless `PYQTGRAPH_QT_LIB` is set [28]. 0.14.0 supports PyQt5, PyQt6, and PySide6; PySide2 support is planned for removal [1][5].
- You can use `PlotCurveItem` directly for a single scrolling curve (less overhead than `PlotDataItem`), or `PlotDataItem` if you want downsampling/clipping/transform helpers [6][7].
- It can be embedded in an existing PyQt5 window without replacing the rest of the UI.

### Realtime performance reputation
Strong, with published numbers and maintainer guidance:

- The SciPy Proceedings paper reports: a 10,000-point curve can be drawn in under 10 ms; 60 Hz is maintainable up to roughly 30,000 points; 100 curves of 10,000 points each take just under 40 ms per update; a single curve can display 200,000 points at 10 fps; near 100,000 total points the cost converges to about 200 ns per point, while a single curve above 100,000 points is 500–600 ns per point [2].
- A maintainer states that with suitable data format, a line segment can be plotted in about 250 ns, and 600 points should be feasible at 30 Hz; the data must be NumPy arrays, `PlotCurveItem` is faster than `PlotDataItem`, and wide lines are slow [7].
- The `PlotDataItem` API docs are explicit: a 1 px pen is fastest; wider pens fall back to `QLine`/`drawLines` and require solid line, alpha 1.0, and antialias off for the faster path; pass NumPy arrays, not Python lists; use `setClipToView(True)` for significant gains; downsampling methods include `peak` (best visual, slower), `mean`, and `subsample` (fastest, least accurate); `antialias=False` and `alphaF=1.0` improve performance [6].
- For a scrolling waveform, expect a full redraw each frame if the view scrolls; pyqtgraph's maintainer notes that scrolling generally cannot avoid a complete redraw, whereas rolling (appending at the right and shifting the view) can be cheaper [7]. Use a preallocated NumPy buffer and pass the whole visible window to `setData`, rather than concatenating/allocating new arrays every frame [7].
- Practical configuration for a modern look: 1 px line (or accept the wider-pen fallback), solid color, `alphaF=1.0`, `antialias=False` for the waveform if performance matters, `clipToView=True`, and downsampling only if the visible sample count is much larger than the pixel width. The default look is functional/plotly-ish; styling is possible but is not automatically "modern".

### Maintenance status
- 0.14.0 was released 2025-11-16 — the first release in roughly 18 months — with about 185 PRs and 21 new contributors. Biggest change: extensive OpenGL modernization (OpenGL 3.1+ with programmable shaders) across 2D plotting, including a shader-based `PlotCurveItem` path and OpenGL for `PColorMeshItem`; `MetaArray`, `MultiPlotItem`, and `MultiPlotWidget` were removed after deprecation; PySide2 support removal is upcoming; PyQt5 5.15.x support continues [5].
- PyPI's latest release is 0.14.0 (2025-11-16); it requires Python >=3.10 and NumPy >=1.25.0 [4]. The repository's current support policy (SPEC 0) is stricter: Python 3.12+, Qt 5.15 or 6.8+, PyQt5/PyQt6/PySide6, NumPy 2.2+ [1]. Pin to 0.14.0 if you need the older Python/NumPy floor; the policy page reflects current master, not necessarily the 0.14.0 metadata.
- Assessment: actively developed, but with a slow release cadence (a ~18-month gap before 0.14.0). Master has recent activity, so this is not abandoned. For a production app, pinning 0.14.0 and tracking the release notes is reasonable.

### Wayland notes
- pyqtgraph is Qt-based, so it inherits Qt's Wayland support. The known issue is mainly the OpenGL/PyOpenGL path: conda builds of PyQt5/PySide6 may not ship the `wayland` platform plugin, while PyOpenGL prefers Wayland when available, causing an "Unrecognized OpenGL version" mismatch; a workaround is `PYOPENGL_PLATFORM=glx`, and PySide6 with `qt6-wayland` installed generally works. PyPI wheels include the Wayland plugin [8].
- 0.14.0 expanded OpenGL 3.1+ paths and removed the `enableExperimental` gating for some of them; not all plot options work with OpenGL, and there can be subtle visual differences. If a simple waveform misbehaves on a given compositor, check whether the OpenGL path is active and fall back to the raster/QPainter path [5].
- An older compatibility issue: pyqtgraph <0.14 with Qt 6.10 and `enableExperimental=True` could segfault; this was fixed in 0.14.0 [9]. Another reason to be on 0.14.0 rather than 0.13.7 with new Qt.
- For a 2D waveform, the non-OpenGL raster path avoids most of the PyOpenGL/Wayland friction. Test on the target compositor, especially if the system uses software rendering.

### Verdict
**Second choice, and the better choice if you want plot features.** pyqtgraph is the standard "fast realtime plot" recommendation, and its measured numbers are strong for a handful of curves. It gives you axes, clipping, downsampling, and less code. Costs: a dependency, a slower release cadence, styling work to match a modern UI, and Qt/OpenGL/Wayland caveats that mostly affect the OpenGL path. For one or two simple scrolling waveforms, a custom `QPainter` widget may be simpler and lighter.

---

## 5. matplotlib (current)

### What it is
matplotlib is a comprehensive plotting library for static and publication figures, with Figure/Axes/artist abstractions and Qt backends (`QtAgg`/`Qt5Agg`) that can be embedded in a PyQt5/Qt widget. `FuncAnimation` drives frame updates, and blitting is the documented optimization for redrawing only changing artists [13][14].

### How well known
Extremely well known — arguably the default Python plotting library. But it is not positioned as a realtime scope/oscilloscope library; its design target is publication-quality figures with static or slowly changing data.

### Integration with PyQt5/PySide6
- Embed a `FigureCanvasQTAgg` (or the Qt5-compatible canvas) in a `QWidget`; connect a `QTimer` or audio callback to `FuncAnimation`/`set_data` and call `draw_idle()`/`blit()` as appropriate.
- The project already depends on matplotlib (`matplotlib>=3.10.0`), so the marginal install cost is zero. The repo contains a matplotlib-based intensity monitor using `FuncAnimation(..., blit=True)` (`voice_intensity_meter.py`), which is a reasonable use case for a static/calibrated plot.
- For an embedded live waveform, the usual pattern is a fixed axes/limits, a single `Line2D`, `set_data`, and a blit-backed animation. That works well when the background (axes, ticks, labels, grid) is truly static. If the x-axis scrolls, the y-limits auto-scale, or the legend/labels change, more of the figure becomes "changing" and the blit advantage shrinks.

### Realtime performance reputation
Weak for continuous 60 fps scrolling, though not universally slow:

- matplotlib's own performance documentation focuses on reducing render time for large/static plots: path simplification, marker subsampling (`markevery`), splitting lines into chunks, and the `fast` style. These trade some visual fidelity for speed; they are not a realtime frame-rate guarantee [14].
- The blitting documentation says blitting can "drastically" improve interactive performance by rendering static elements once and redrawing only changing artists, but not all backends support it (`FigureCanvasBase.supports_blit`) and the approach has caveats when the figure size/DPI changes [13].
- The canonical community benchmark is blunt: matplotlib "may not be a great choice. It's oriented towards publication-quality figures, not real-time display." In a simple six-subplot example, `fig.canvas.draw()` gave about 10 fps; blitting gave about 200 fps. That is a 2013 benchmark on a favorable static-axes case, not a 60 fps scrolling waveform, but it illustrates the gap between full redraw and incremental drawing [15].
- A scrolling waveform moves every sample and usually changes the x-range (and possibly y-limits), so the "static background" that blitting relies on is smaller or absent. Full redraws of axes, ticks, tick labels, grid, and legend are significant fixed costs. The result is typically tens of fps at best for a simple line, with worse behavior as the number of artists/labels grows, and it is easy to make much worse by adding grid/legend/annotation artists.
- matplotlib 3.11.2 (2026-09-10) is current and actively maintained [16], but recency does not change the library's design target or the fixed cost of full-figure rendering.

### Maintenance status
- 3.11.0 released 2026-06-11; 3.11.2 released 2026-09-10; active [16].
- Maintenance is not a concern; the concern is fit for continuous realtime scrolling.

### Wayland notes
- Qt backends run through Qt's platform plugin, so they work under Wayland without X11-only code. The behavior is Qt's; matplotlib is just the drawing/artist layer.
- If the app uses a non-Qt backend (e.g. TkAgg), Wayland is irrelevant but the integration would no longer match the Qt UI. Keep the Qt backend for a Qt-embedded canvas.
- The Qt canvas plus `FuncAnimation` adds a Qt widget and timer; on Wayland, compositor vsync and Qt's event loop determine the observed frame rate, not matplotlib's drawing code alone.

### Verdict
**Not recommended for the live waveform.** Keep matplotlib for static/calibrated plots (the existing intensity monitor is a good example) or for offline analysis. If the live waveform must stay matplotlib for some reason, the minimum viable improvement is: fixed axes/limits, one line, no legend/grid/animation churn, blitting with a pre-captured background, and a hard cap on the number of points; expect to tune heavily and still not match QPainter/pyqtgraph for 60 fps scrolling.

---

## 6. Qt Quick/QML (Qt 6.12 LTS)

### What it is
Qt Quick is Qt's declarative UI framework with a scene graph and GPU-oriented rendering. QML describes items and animations; `Canvas`/`Canvas2D` provides 2D drawing, and `ShaderEffect` applies GLSL/SPIR-V shaders to a rectangle. Qt 6.12 is an LTS release (five years of maintenance) and includes Qt Canvas Painter/Canvas2D work [19][30][31].

### How well known
Very well known in the Qt/embedded/commercial-app world; QML is Qt's modern UI stack. It is less common in small Python desktop tools than Qt Widgets, but it is a first-class, widely used option, not a niche library.

### Integration with PyQt5/PySide6
- PySide6 provides `QQmlApplicationEngine` and `QQuickWidget`; `QQuickWidget` is a `QWidget` that loads and displays a QML scene, so a QML waveform can be embedded in an existing Qt Widgets layout [17]. `QQuickView` is for a standalone QML window/`QWindow`.
- PyQt6 has the equivalent QtQml/QtQuick bindings; PyQt5 also has QtQml/QtQuick bindings but is tied to Qt 5.15-era QML. If the goal is a modern Qt 6 UI, plan to move to PySide6 6.12.1 or PyQt6 6.12.1 rather than staying on PyQt5 [29][32][33].
- Data bridging: keep the audio ring buffer in Python, downsample to the visible pixel columns, and expose the result to QML as a property/array (or paint via a `QQuickPaintedItem`/`QPainter` hybrid). The exact bridging mechanism depends on the QML/Qt version; the important architectural point is that QML should receive a small downsampled array, not raw multi-thousand-sample float32 frames.
- `QQuickWidget` is convenient for embedding but has documented costs: at least one extra render pass to an offscreen color buffer/texture followed by a texture quad, increased fragment-processing load, and the threaded render loop is disabled (so vsync-driven animations/animators are less available). Avoid calling `winId()` on it [17].
- If the whole window becomes QML/`QQuickView`, you avoid the widget-embedding pass and can use the scene graph directly. That is a bigger UI migration.

### Realtime performance reputation
Qt Quick is designed for fluid 60 fps UI, with a ~16 ms per-frame budget; the guidance is to use asynchronous/event-driven programming, worker threads for significant work, never spin the event loop, and never block for more than a couple of milliseconds per frame [18].

- `ShaderEffect` runs its fragment program for every pixel of the shaped rect; keep the shader to a few instructions on low-end hardware. `ShaderEffectSource` causes a scene to be prerendered into an FBO before drawing, which is expensive; a standalone `ShaderEffect` that generates content has little overhead and can be batched, but the shader complexity is the bottleneck; it requires OpenGL, and a fallback may be needed for the Qt Quick 2D renderer [18][21].
- `ShaderEffect` docs note that support depends on the scene graph backend; with the `software` backend, effects are not rendered at all [20]. This matters on Wayland systems/software rendering.
- Qt's Canvas2D blog (Qt 6.12) explains that the old Qt Quick `Canvas` paints with QPainter on the CPU into a `QImage`, which is uploaded as a texture; the documentation warns against animated/large canvases because of per-update texture uploads. `Canvas2D` (new in Qt 6.12) renders through Qt Canvas Painter/QRhi directly into the scene graph, with no intermediate QImage/texture upload per frame; the same JavaScript benchmark ran at 4 FPS with Quick Canvas vs 165 FPS with Canvas2D on the author's laptop. Canvas2D is a technology preview: the API may change, and performance will likely improve [19].
- A waveform is mostly geometry (a polyline), so `Canvas2D` or a scene-graph item is a plausible fit; a `ShaderEffect` is better for per-pixel effects (glow, distortion) than for the waveform geometry itself. `Canvas2D` is not ready for production yet; a plain `QQuickPaintedItem`/QPainter inside QML, or a custom `QQuickItem`, are the safer production paths.

### Maintenance status
- Qt 6.12 LTS released 2026-09-30; 6.12.1 released 2026-11-24; support until 2031-09-30 [30][31].
- PySide6 6.12.1 released 2026-12-01 [29]; PyQt6 6.12.1 released 2026-11-14 [33]. PyQt5 5.15.11 (2024-07-19) is stale [33].
- Qt Quick itself is maintained as part of Qt; the relevant question is which Qt/Qt-for-Python version you pin. Qt 6.12 LTS is the stable choice; Qt 6.12's Canvas2D is explicitly a tech preview [19].

### Wayland notes
- Qt 6 Wayland is supported; `QQuickWidget` works with all 3D graphics APIs supported by Qt Quick as well as the `software` backend [17].
- `QQuickWidget` adds an offscreen render pass and disables the threaded render loop, which can affect vsync/animator smoothness; `QQuickView`/a full QML window avoids that [17].
- `ShaderEffect` requires OpenGL and is not rendered with the `software` backend [20]; test on the target compositor and with software rendering if applicable.
- Canvas2D renders directly into the scene graph via QRhi, avoiding the QImage/texture upload path of the old Canvas [19]. This is an advantage on Wayland/hybrid GPUs, but it is a tech preview.

### Verdict
**Best if the whole UI is being modernized; overkill for one waveform.** Qt 6.12 LTS + PySide6 6.12.1 is a well-supported, current stack, and QML gives the most modern visual language. But embedding QML in an existing QWidget via `QQuickWidget` adds an offscreen pass and loses the threaded render loop; for a simple 2D waveform, plain `QPainter` is likely faster and simpler. If you go QML, use `QQuickView`/full-window QML for the waveform, or a custom scene-graph item, rather than a `QQuickWidget` embedded in a Widgets UI. Treat `Canvas2D` as a future option, not a production dependency today.

---

## 7. pygame + SDL (standalone visualizer only)

### What it is
pygame (now pygame-ce, the community edition) is a cross-platform multimedia/game library built on SDL. It provides windows, event loops, drawing primitives, surfaces, and `pygame.surfarray` for NumPy pixel access. It is well known for games and standalone audio visualizers, not as a Qt widget toolkit [22][23][27].

### How well known
Very well known, especially in game/hobby/visualization contexts. There are many Pygame + PyAudio + NumPy audio-visualizer tutorials and spectrograph examples [27]. It is not a common choice for embedding a waveform inside a Qt application.

### Integration with PyQt5/PySide6
- pygame creates its own SDL window and runs its own event loop. It is not a `QWidget`, so it cannot be dropped into a PyQt5 layout as a waveform canvas.
- Practical options: (a) run pygame as a separate window/process for a detached visualizer; (b) render a NumPy frame and copy it into a `QImage`/`QPixmap` to display in Qt (extra copy and format conversion; defeats much of the purpose); (c) share a texture/surface between SDL and Qt, which is complex and not a well-trodden path for this use case.
- For an in-app waveform, this is a poor integration fit. It is reasonable only if the product wants a separate fullscreen/visualizer window.

### Realtime performance reputation
Good for full-surface NumPy blits, with a caveat about full-screen cost:

- `pygame.surfarray.blit_array` copies a NumPy array directly into a surface and is faster than converting the array to a Surface and blitting; float arrays are rounded to integers first and are about 2× slower than integer arrays [23].
- One StackOverflow benchmark measured 20 iterations of `blit_array` + `display.flip()` at 1920×1080 in 0.48–0.63 s, i.e. roughly 31–41 fps for a full-screen random-pixel update. That is an upper-bound-ish illustration, not a waveform benchmark; a narrow waveform strip or a smaller surface is much cheaper. It does show that full-screen per-frame pixel copies can cap you in the low tens of fps [34].
- Drawing a waveform with `pygame.draw` primitives per frame is cheaper than a full-screen `surfarray` update if you only update a strip, but you still pay the SDL present/copy per frame.

### Maintenance status
- pygame-ce 2.5.8 was released 2026-08-09; it supports Python 3.10+ and is LGPL 2.1; the project is active [22][24]. Classic pygame is less active; pygame-ce is the maintained community fork.
- 2.5.8 notes new SIMD work, Python 3.15 support, and ongoing SDL3/mixer work; it is not a stalled project [24].

### Wayland notes
- SDL2 has a Wayland backend, and pygame-ce manylinux wheels gained Wayland/kmsdrm support in a 2023/2024 build PR [25].
- There have been Wayland-specific issues, including a segfault in `pygame.examples.video` when running directly under Wayland (reported 2023, closed 2025) and known limitations such as `mouse.set_pos()` not working under Wayland [26][35]. A simple waveform window is likely fine, but Wayland/SDL behavior is more fragile than Qt's and should be tested on the target compositor.
- pygame's event loop/input handling is separate from Qt's; mixing them in one process can complicate input focus, scaling, and window management.

### Verdict
**Not recommended for the in-app waveform.** It is well known and fast for standalone full-screen visualizers, but the separate SDL window/event loop and the extra copy make it a poor fit inside a Qt app. Consider it only if Bella wants a detached fullscreen visualizer window, and even then Qt/QML would likely be the more integrated choice.

---

## 8. Shared implementation guidance (applies to any option)

1. **Producer/consumer split.** Audio acquisition/DSP in a worker thread; GUI painting on the Qt main thread. Use a ring buffer or a bounded queue. Do not call Qt GUI functions from the audio thread, and do not do heavy FFT/array work in `paintEvent`.
2. **Fixed visible window.** Keep a rolling buffer of the last N samples (e.g. 2–5 seconds) and a fixed pixel width. The visible window size should be tied to the widget width and samples-per-pixel, not to wall-clock time alone, so the waveform scrolls at a constant rate.
3. **Min/max envelope per pixel column.** For each screen x column, compute the min and max of the samples in that column and draw a vertical segment. This preserves peaks and keeps the drawn geometry proportional to the canvas width, not the sample count. For audio, min/max is the standard envelope; naive decimation (every Nth sample) aliases and loses transients.
4. **Do the reduction in NumPy, not Python loops.** Use slicing/reduction over contiguous float32 arrays, preallocate output arrays, and avoid creating millions of Python objects per frame. For a 1,000–3,000 column waveform, the reduction is trivial; the risk is a naive loop over 48,000 samples at 48 kHz.
5. **Draw efficiently.** One `QPainterPath`/polyline for the waveform where possible; 1 px solid pen; consider `antialias=False` for the line and re-enable it only if the modern look requires it; wide pens are significantly slower in Qt/pyqtgraph [6][10]. Avoid per-column `drawLine` calls if a single path can include the vertical segments; if you do use vertical segments, batch them.
6. **Frame pacing.** Use a `QTimer` at ~16 ms for a 60 Hz cap or ~33 ms for 30 Hz, but treat it as a cap, not the audio clock. For scroll synchronization, advance the view by the samples that elapsed since the last frame (or use the audio buffer timestamp), not a fixed sample count that drifts. Respect vsync where the platform/compositor provides it; do not spin the event loop.
7. **Allocation discipline.** Reuse `QPainterPath`/`QPolygonF`/NumPy buffers where possible; avoid rebuilding the path from scratch if only a few points change. Qt's opaque containers (`QPointList`) can avoid Python-list-to-C++ list conversion [3]. pyqtgraph's docs similarly recommend NumPy arrays and direct `PlotCurveItem` for lower overhead [6][7].
8. **Measure the right thing.** Measure end-to-end frame time and dropped frames on the target Wayland compositor, with the audio stream active and the UI otherwise idle. CPU time in the audio thread is not the whole story; compositing, scaling, and GPU/raster load matter. Test with software rendering if that is a supported configuration.
9. **Keep the old code path for non-live plots.** If matplotlib is used for calibration/static plots, leave it there; do not force it through the realtime path.

---

## 9. Final recommendation (ranked)

Assuming the goal is to replace the live waveform widget in the existing Qt app, keep the rest of the UI, and target Wayland:

1. **QPainter custom `QWidget` (recommended).** Lowest dependency risk, direct PyQt5 compatibility, full visual control, and a proven min/max-per-pixel-column technique. Start from Qt's plot example, use a fixed ring buffer, downsample to one min/max segment per pixel column, and measure at 60 fps. This is the best match for "lighter implementation, better performance, same aesthetic."
2. **pyqtgraph (recommended if you want axes/interaction/less code).** The standard fast-plotting choice, strong published numbers, built-in clipping/downsampling. Pin 0.14.0, use a preallocated NumPy buffer and a 1 px pen, prefer the raster path unless you need OpenGL, and verify the Wayland/OpenGL behavior on the target compositor. Choose this over QPainter if the waveform will grow into a multi-trace, zoomable plot.
3. **Qt Quick/QML with Qt 6.12 LTS + PySide6 6.12.1 (conditional).** Best for a full UI modernization and a modern visual language; use `QQuickView`/full-window QML rather than embedding a `QQuickWidget` in Widgets if the waveform is performance-critical. `Canvas2D` is a tech preview, and `ShaderEffect` needs OpenGL; do not make them required for the first release.
4. **matplotlib (not for the live waveform).** Keep it for static/calibration plots. If it must drive the live widget, use fixed limits, one line, blitting, and a strict point budget, and expect to tune heavily; it is not the best tool for continuous 60 fps scrolling.
5. **pygame + SDL (standalone only).** Well known and fast for detached fullscreen visualizers, but a poor integration fit inside Qt. Not recommended for the in-app waveform.

---

## 10. Confidence, gaps, and a project note

**Confidence**
- High: the QPainter min/max-per-column technique and its performance logic; pyqtgraph 0.14.0's release date/features and its performance guidance; matplotlib's blitting/performance documentation and the publication-vs-realtime characterization; Qt 6.12 LTS/PySide6/PyQt5/PyQt6 release dates; pygame-ce 2.5.8 and surfarray behavior.
- Moderate: exact frame rates on Bella's hardware/compositor; whether pyqtgraph's default path in 0.14.0 is raster or OpenGL for a simple `PlotWidget`; the best QML data-bridging pattern for this app; pygame/SDL behavior on the user's specific Wayland compositor.
- Not measured: no local benchmark on Bella's machine, no code written, no widget prototyped. The performance numbers quoted are from the cited projects' benchmarks/maintainer statements and may not transfer exactly.

**Project note (read-only check):** while verifying the integration assumptions, I found that the main `Bella/src/ui/voice_visualizer.py` renders pre-rendered PNG frames (a `QPixmap`/label animation), while `voice_intensity_meter.py` is the matplotlib-based monitor using `FuncAnimation(..., blit=True)`. The "matplotlib embedded in Qt" description therefore may not match the current branch for the main waveform. Worth confirming which widget is actually live before implementation; if the main visualizer is already frame-based, the QPainter/pyqtgraph comparison applies to the planned live waveform, not to the current code path.

**Sources** are listed at the end. Claims about project files (`pyproject.toml`, `voice_visualizer.py`, `voice_intensity_meter.py`) come from reading the repository on 2026-12-17; no files were changed.

---

## Sources

[1] https://github.com/pyqtgraph/pyqtgraph — pyqtgraph GitHub
[2] https://proceedings.scipy.org/articles/gerudo-f2bc6f59-00e — PyQtGraph SciPy paper
[3] https://doc.qt.io/qtforpython-6/examples/example_widgets_painting_plot.html — Qt for Python plot example
[4] https://pypi.org/project/pyqtgraph — pyqtgraph PyPI
[5] https://groups.google.com/g/pyqtgraph/c/QrYqRV7SAb8 — PyQtGraph 0.14.0 release announcement
[6] https://pyqtgraph.readthedocs.io/en/latest/api_reference/graphicsItems/plotdataitem.html — pyqtgraph PlotDataItem docs
[7] https://github.com/pyqtgraph/pyqtgraph/issues/1737 — pyqtgraph issue 1737 realtime ECG
[8] https://github.com/pyqtgraph/pyqtgraph/issues/3334 — pyqtgraph issue 3334 Wayland PyOpenGL mismatch
[9] https://github.com/pyqtgraph/pyqtgraph/issues/3390 — pyqtgraph issue 3390 Qt 6.10 segfault
[10] https://www.kdab.com/a-speed-up-for-charting-on-embedded — KDAB min-max tree
[11] https://forum.qt.io/topic/141224/help-improving-drawing-function-of-audio-peaks-in-an-waveform-widget — Qt Forum audio peaks waveform
[12] https://stackoverflow.com/questions/41814166/plot-an-audio-waveform-in-c-qt — StackOverflow audio waveform Qt
[13] https://matplotlib.org/stable/users/explain/animations/blitting.html — Matplotlib blitting docs
[14] https://matplotlib.org/stable/users/explain/artists/performance.html — Matplotlib performance docs
[15] https://stackoverflow.com/questions/8955869/why-is-plotting-with-matplotlib-so-slow — StackOverflow matplotlib slow
[16] https://matplotlib.org/stable/release/release_notes.html — Matplotlib release notes
[17] https://doc.qt.io/qtforpython-6/PySide6/QtQuickWidgets/QQuickWidget.html — PySide6 QQuickWidget docs
[18] https://doc.qt.io/qt-6/qtquick-performance.html — Qt Quick performance guidelines
[19] https://www.qt.io/blog/canvas2d-new-qml-canvas-element-using-qt-canvas-painter — Qt blog Canvas2D
[20] https://doc.qt.io/qt-6/qml-qtquick-shadereffect.html — Qt ShaderEffect QML docs
[21] https://woboq.com/blog/gpu-drawing-using-shadereffects-in-qtquick.html — Woboq ShaderEffects article
[22] https://pypi.org/project/pygame-ce — pygame-ce PyPI
[23] https://pyga.me/docs/ref/surfarray.html — pygame surfarray docs
[24] https://github.com/pygame-community/pygame-ce/releases/tag/2.5.8 — pygame-ce 2.5.8 release
[25] https://github.com/pygame-community/pygame-ce/pull/1997 — pygame-ce Wayland wheels PR
[26] https://github.com/pygame-community/pygame-ce/issues/2621 — pygame-ce Wayland segfault issue
[27] https://www.henryschmale.org/2021/01/07/pygame-linein-audio-viz.html — Pygame FFT audio visualization tutorial
[28] https://pyqtgraph.readthedocs.io/en/pyqtgraph-0.14.0/getting_started/qtcrashcourse.html — pyqtgraph Qt crash course (binding integration)
[29] https://pypi.org/project/PySide6 — PySide6 PyPI
[30] https://www.qt.io/blog/qt-6.12-released — Qt 6.12 LTS release blog
[31] https://doc.qt.io/qt-6.12/qt-releases.html — Qt releases and support table
[32] https://pypi.org/project/PyQt5 — PyQt5 PyPI
[33] https://pythie.dev/packages/pyside6 — PySide6/PyQt5 release status
[34] https://stackoverflow.com/questions/7117143/setting-pixels-quickly — StackOverflow setting pixels quickly (pygame)
[35] https://github.com/pygame-community/pygame-ce/issues/2799 — pygame-ce Wayland mouse.set_pos issue
