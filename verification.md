# Artwork and release verification

The reviewed implementation is [7f24163f](https://github.com/ZinkLu/Fireside/commit/7f24163f300745448e25f78b1b679810cbde9924). The baseline is [f1468697](https://github.com/ZinkLu/Fireside/commit/f14686976fac8f00fd37add761169ab04c40521d), which includes the merged v10 cast.

## Player views

A human GM put the invited Ma Changshun seat in 沈宅, selected the location illustration 沈宅·正堂暖炕病室, and recorded “坐，别站在门口挡风。” under the public alias 沈先生. The captures use the authenticated player view in Chromium at 1440 × 900 and at 390 × 844 with mobile and touch emulation, both at device pixel ratio 1. The game, assets and dialogue went through the Fireside API and the normal player UI.

The previous edition was opened with v10. The proposed A was opened from the installed v11 release wheel. B was opened from a separately imported and published copy of the module with its alternative C07 and framing. The three views resolved the same sickroom content key and used identical scene and speaker element bounds on each device. The full-size desktop and phone images are browser screenshots. The comparison sheets place their native pixels in labeled columns.

The stage image and square face in each candidate folder were fetched from the exact image URLs displayed to the player. Both masters, both stage WebPs and both avatars have real RGBA transparency, a 0–255 alpha range and antialiased edges. The half-alpha bounds of A are (11, 20) through (1761, 885) and those of B are (10, 30) through (1765, 856), with exclusive right and bottom values. Both fit inside the 1774 × 887 source frame. A's face uses (1010, 0, 318) and B's uses (212, 18, 306), expressed as left, top and square side in source pixels. [Per-image and per-device measurements](measurements.json)

## Existing workspaces

- Started two actual v10 workspaces, took a frozen game and speaker projection from each, and edited Shen Ping's document through the body WebSocket in one workspace.
- Started the installed v11 wheel against each workspace. The untouched module kept its ID and received a new release. The edited module kept its text and v10 portrait and received a separate factory module.
- Both old games returned their original module version, lobby, image keys and frames. At each viewport the frozen game’s sickroom pixels matched its own pre-upgrade capture, and the complete viewport matched the v10 application with both reading cursors at the same line. A new game from the factory release returned A's new key, square and stage frame.
- Started an existing Sunken Belfry v10 installation under the new wheel and explicitly installed that sample again. Its installation record, module ID and single frozen version stayed identical.
- Checked both editions in distinct workspaces while tuning the artwork. Importing the same PNG twice into a scratch workspace can reuse the first import's crop. The final v10 upgrade checks began in workspaces containing the distributed v10 portrait.

## Packaging and tests

- Compared the installed distribution with the source tree. All 79 Spring Pavilion files matched. Against the v10 tree, the C07 PNG and its two framing fields in the manifest are the only sample changes.
- Built nine wheels and passed the installed-release smoke test. Exported the installed adventure to a module ZIP, imported it into an empty workspace and launched a game. All 18 distinct original images, their pixels including alpha, media digests, roles, square and stage frames, and the opening survived ID remapping.
- All 1,116 backend tests passed, including the factory, edited draft and pinned game coverage. The run reported one SQLAlchemy connection-cleanup warning. Ruff formatting, Ruff lint, Pyrefly and the frontend release typecheck and build passed.
- Eight Playwright tests passed against the installed wheel. They cover the illustrated opening on both devices, Spring Pavilion cast and location projection, stage framing and immersive table playback.
