# Novel Workspace Appearance

The visual prototypes are consolidated into one shared component tree at:

```text
/visual-directions
```

Appearance is a local UI preference. It does not call an API and does not alter layout, navigation, actions, component behavior, backend contracts, Runtime state, approval semantics, or Canonical Writeback.

## Composable layers

| Dimension | Profiles |
|---|---|
| Frame | Editorial Lines, Soft Cards |
| Palette | Cool Light, Neutral Light, Night Dark |
| Editor surface | White, Cool Paper, Warm Paper |

Only color, border, radius, shadow, and editor paper tokens are supplied by these layers.

## Built-in presets

| Preset | Frame | Palette | Editor surface |
|---|---|---|---|
| Editorial Studio | Editorial Lines | Neutral Light | White |
| Cool Structured Workspace | Soft Cards | Cool Light | Cool Paper |
| Night Immersive | Editorial Lines | Night Dark | Warm Paper |
| Follow System | Soft Cards by day / Editorial Lines at night | Cool Light / Night Dark | Cool Paper / Warm Paper |

`Follow System` reacts to `prefers-color-scheme`. `Custom` exposes controlled selects for all three dimensions.

## Persistence

The sanitized preference is stored in browser local storage under:

```text
novel.gui.appearance.v1
```

Invalid or obsolete values fall back to `Follow System` and known profile defaults.
