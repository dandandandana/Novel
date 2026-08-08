# GUI v0.1 theme system

Novel GUI uses one shared component tree. Appearance is a persisted UI preference and cannot affect routes, layout semantics, actions, capabilities, transport payloads, Runtime behavior, or Production effects.

## Orthogonal profiles

| Dimension | Values | Allowed effects |
|---|---|---|
| Frame Profile | Editorial Lines, Soft Cards | borders, radius, shadows, panel separation |
| Palette Profile | Cool Light, Neutral Light, Night Dark | backgrounds, text, accent and status colors |
| Editor Surface | White, Cool Paper, Warm Paper | prose paper, prose text, paper shadow and reading contrast |

## Built-in presets

- Editorial Studio: Editorial Lines + Neutral Light + White
- Cool Structured Workspace: Soft Cards + Cool Light + Cool Paper
- Night Immersive: Editorial Lines + Night Dark + Warm Paper
- Follow System: maps the system light/dark preference to approved profile combinations

Custom appearance may combine only the three controlled profile dimensions. There is no hybrid third frame profile and no arbitrary RGB editor in v0.1.

## Implementation boundary

`gui/src/themes` owns preset identities and preference mapping. CSS tokens in `gui/src/styles` implement profile effects. Feature components consume semantic tokens and contain no theme-specific business branches. Tests verify that presets retain the same routes, accessible names, actions, and transport payloads.

