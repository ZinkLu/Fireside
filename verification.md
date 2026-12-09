# Standing C07 verification

The reviewed product head includes main at c4187ba5 and publishes Spring Pavilion edition 13. [Product head b8f32b51](https://github.com/ZinkLu/Fireside/commit/b8f32b51c73818e94e49ce58370245a1f42a8449) · [v12 baseline](https://github.com/ZinkLu/Fireside/commit/c4187ba513635703c6b3b9554a027ee7025b87bb)

## Visual source and frames

One image generation used the first C07 PNG and its v9 avatar as positive references. Its 1086 × 1448 pixel drawing was centered, at its original scale, in a 1152 × 1536 transparent canvas. A pixel comparison verified that adding the margin preserved every source RGBA value. [First C07](first-v9/master.png) · [Historical v9 reference panel](first-v9/pr140-panel.png) · [Generation brief](generation-prompt.txt) · [Standing master](standing/master.png)

| Measurement in source pixels | Standing Shen Ping | Jiang Wenxiu |
| --- | --- | --- |
| Master canvas | 1152 × 1536 | 1086 × 1448 |
| Silhouette at greater than 50% opacity, height | 1414 | 1431 |
| Square face box, x / y / side | 435 / 43 / 272 | 355 / 0 / 280 |
| Dialogue frame, x / y / width / height | 225 / 39 / 712 / 930 | 145 / 0 / 700 / 840 |
| Face-box side at 1440 × 900, CSS pixels | 154.6 | 176.2 |
| Face-box side at 390 × 844, CSS pixels | 126.6 | 132.6 |

The crown and shoes have 69 and 53 source pixels of clearance at half opacity. Both hands and cuffs are inside the dialogue frame. The square face, stage WebP and original PNG each contain fully clear, partially transparent and fully opaque pixels. The stage frame cuts the robe below the fingers. [Full silhouettes and faces](portraits.png) · [Editor dialogue frame](standing/editor-stage.png) · [Alpha and layout measurements](measurements.json)

## Real player capture

The release wheel served both the backend and its bundled web client. Chromium joined the human GM’s table through Ma Changshun’s player invitation. It advanced to the delivered speech event, decoded the room and speaker images, checked their URLs against the frozen player projection, and captured the ordinary immersive view. The phone uses a 390 × 844 touch-enabled mobile browser context at device scale 1. The desktop uses a 1440 × 900 viewport at the same scale.

Both Shen Ping rows use “坐，别站在门口挡风。” in 沈宅·正堂暖炕病室. For the first C07, a private import used the original PNG, v9 face box and automatic speaker framing. For the standing C07, the upgraded factory module supplied the art and framing. Jiang Wenxiu’s player claimed her seat and spoke on that same table for the scale comparison. All three views resolved the same room image. [Desktop comparison](desktop-comparison.png) · [Phone comparison](phone-comparison.png)

## Packaging and saved games

- Built all nine release wheels and passed the installed-release smoke test. All 79 shipped Spring Pavilion files matched their source. Compared with v12, the two changed sample files were the C07 PNG and its two frames in the manifest.
- Exported the v13 published module to ZIP, imported it into an empty workspace and opened a game there. The 18 source image pixel arrays, alphas, media digests, roles, avatar focuses, stage frames and opening illustrations survived the round trip.
- Prepared two workspaces with the actual v12 backend from main. On startup, the v13 wheel updated a factory module in place and kept Shen Ping’s document ID. In the workspace with a body edit to his document, it published the new factory edition separately and preserved the edited document, original media and custom prose.
- Both previously opened games retained their frozen module version IDs, lobby data, image references and frames. A pinned v12 player’s full desktop and phone immersive screenshots matched their pre-upgrade RGB pixels. Its square avatar and stage WebP also matched byte for byte. A v12 Sunken Belfry installation retained its module ID, publication and sole version on restart and explicit reinstall. [Recorded measurements](measurements.json)

## Checks

| Check | Result |
| --- | --- |
| Backend pytest on the final checkout | 1350 passed |
| Backend format, lint and type checks | Passed across 271 production Python files |
| Frontend typecheck, ESLint and Oxlint | Passed |
| Frontend unit suite | 303 passed |
| Installed-wheel browser tests for cast art, framing and immersive play | 8 passed |
| Release build and installed-wheel smoke | Passed |

The backend run emitted one SQLAlchemy connection-cleanup warning in an authoring test. An earlier browser run timed out while advancing the GM reading cursor. The clean-workspace rerun and the final installed-wheel run both completed all eight cases.
