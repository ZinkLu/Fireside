# Assets

| File | Purpose |
|---|---|
| `hero-source.png` | Lakeside campfire master for both READMEs (1671 × 941 PNG, SHA-256 `d87e9e9bda33d27447ba61c1e79638722c2624df08d24694a317a95c0997d854`). |
| `hero.webp` | Full-resolution WebP for `README.md` and `README.zh-CN.md`. |
| `hero-prompts.md` | The campfire edit prompt and the five original concepts from the `hero-candidates` branch. |

## Hero image origin

On 2026-12-13 UTC, the built-in image generation tool used the [campfire prompt](hero-prompts.md#lakeside-campfire) to edit the [original indoor illustration](https://github.com/ZinkLu/Fireside/blob/1ee3c1432101ca3dd835a425a49d11d6b39554d8/assets/hero-source.png). The new illustration shows the players in everyday clothes at a lakeside campsite, with the book and dice on a low wooden table. Both illustrations use the [project artwork license](LICENSE).

The repository owner generated the original illustration on 2026-11-27 UTC using the detailed prompt for [The ember commons](hero-prompts.md#1-the-ember-commons) without reference images and provided it for publication and redistribution in [issue #46](https://github.com/ZinkLu/Fireside/issues/46). The original PNG measured 1672 × 941 pixels and had SHA-256 `8d09cea5915c4b83846933e8bb089737b7c952b92b0d3f52d3abb20d2cbf1e8e`.

To reproduce the README image, run this command in `assets/` with libwebp 1.6.0.

```sh
cwebp -q 95 -m 6 hero-source.png -o hero.webp
```
