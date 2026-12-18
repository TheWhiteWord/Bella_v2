# Branch: ribbon-work — merge obligation

This branch carries our own visualizer fixes (the ribbon as a selectable
theme plus its general issues — visual weight of the settings sliders,
etc.). It forked from main at commit 44cb0f7 (external patch 0004,
choreographed transitions).

The external UI specialist keeps delivering patches against an image of
**main**, not this branch. Expected sequence:

1. A patch with four new concentric-waveform-only implementations
   (speaking included) lands and is applied on **main**.
2. This branch must then be merged into main **after** that:
   `git checkout main && git merge ribbon-work`
3. Resolve the discrepancies between the two — expected conflict areas:
   `Bella/src/ui/` (wave_math.py, bubble widget, theme/state rendering,
   panel sliders) and `Bella/tests/ui/`. The settings-weight fix built
   here will need to be re-mapped onto whatever theme structure the new
   patch introduces (the four sliders: hue_speed, saturation,
   wave_offset, screen_glow — currently near-invisible in idle/listening).
4. Delete this file as part of the merge — it is a reminder, not a
   permanent document.
