# Local dependencies, references and images

## Choose the version deliberately

Look up `system` and `id` with `catalog`. Use the selected home on all calls. `query --rules SYSTEM` lists rule chapters with core chapters first. `schema --rules SYSTEM` includes the allowed document types. Add `--type character` to inspect attribute keys, kinds, choices and defaults. Write real YAML numbers, booleans, arrays and objects for those types. Check core mechanics, then read the particular chapter before setting a target. A freeform module can use fictional stakes and simple odds.

These are optional `module.md` front matter fields. Replace every example identifier with the result of a lookup.

```yaml
rules: system_key
source_world_id: wld_STORY
library_world_ids:
  - wld_REFERENCE
```

`init` accepts the same choices as `--rules SYSTEM --world STORY_ID --library REFERENCE_ID`. The story world is optional. Omitting `rules` inherits that world's rule system. An explicit `rules: ""` selects freeform. Extra library worlds do not choose the rule system. The script turns the selected current editions into native pinned snapshots and embeds them in the output. A new build can pick up workshop edits. Compare the returned identifiers before sharing an update. A `rule_snapshot_id` can select an already installed edition of the same system.

## Link or adapt a world entry

Use `query --world WORLD_ID --search TERM`, then `query --world WORLD_ID --doc DOCUMENT_ID`. The entire selected world is available to the host. For a local, linkable name, create a Markdown note such as `River horn.md` with the exact world type. Keep a plain reference body empty.

```yaml
---
name: River horn
type: item
source:
  world_id: wld_REFERENCE
  document_id: ent_ORIGINAL
---
```

The helper substitutes the bound snapshot ID. Reference each original at most once. For a local adaptation set `overridden: true` inside `source` and supply the full local version, including attributes and body to keep. Use a different type only if allowed by the rule schema. A local invention needs no source. An existing native export uses `world_sources`, `source.snapshot_id` and hidden `.fireside/worlds.json` or `.fireside/rule.json`. Keep the exact bindings and files together. Do not hand-edit the snapshots or mix these pins with `library_world_ids`.

## Media

Store illustrations inside the project, for example `assets/bridge.webp`. In a note use a standalone paragraph surrounded by blank lines.

```markdown
![[assets/bridge.webp|The bridge at dusk]]
```

The helper also accepts `![[bridge.webp]]` for files directly under `assets/` and ordinary Fireside `![Bridge](assets/bridge.webp)` with simple ASCII filenames. Use PNG, JPEG or WebP. Give the public page an `avatar_ref: assets/cover.webp` to make a cover. Optional `assets` metadata in `module.md` can set the visible region and credits. Use the actual pixel dimensions of the source.

```yaml
assets:
  assets/cover.webp:
    name: cover.webp
    mime: image/webp
    stage_frame: {x: 0, y: 0, width: 800, height: 450}
    focus: {x: 50, y: 20, s: 300}
    license_note: Original artwork
```

Only referenced files are needed. A declared file must be used. When an image already has an explicit manifest entry use the native Markdown form or its avatar path. Inspect the media count after packing. Keep ordinary Markdown text in the host premise and put illustrations on actual notes.
