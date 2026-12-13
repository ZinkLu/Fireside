# Fireside hero image-generation prompts

## Lakeside campfire

The built-in image generation tool edited the [indoor master](https://github.com/ZinkLu/Fireside/blob/1ee3c1432101ca3dd835a425a49d11d6b39554d8/assets/hero-source.png) on 2026-12-13 UTC. The following excerpt records the illustration brief.

```text
Edit the attached Fireside hero illustration, a full-bleed 16:9 horizontal image. Keep its distinctive textured gouache and layered cut-paper style, the intimate composition, the four adults in exactly the same poses, and their relative size and placement.

Move the whole gathering outdoors to a present-day lakeside campsite after dusk. Repaint the entire indoor background. A real small amber campfire burns on crossed split logs inside a low circle of stones on the ground just beyond the far edge of the low camp table, centered in the space between the two inner figures, behind the book. Show distinct glowing logs, lively golden flame tips, tiny embers rising into a spacious deep petrol blue night sky. Through the opening between dark framing pine trees, a glimmer of calm lake, layered distant mountain silhouettes and a few tiny stars. A small low modern dome tent glowing softly in the middle distance off to one side, partially visible. Keep the background quiet, cooler and less bright than the cast. Keep the single golden four-point star high at center, and fine understated brass arcs at the two crystalline companions. Dark charcoal outer edges.

Dress both human players in unmistakable ordinary contemporary casual clothes. Replace the left woman's ENTIRE cloak, brooch and period outfit with just a plain washed terracotta cotton crewneck sweatshirt with ribbed neckline and sleeves pushed up to her elbows, plain dark pants. Keep her hair bun and leaning pose. Replace the man's waistcoat and old shirt with a modern muted dark teal unbuttoned casual overshirt with patch pocket and rolled-up sleeves over a plain ivory crew-neck T-shirt. No cloaks, hoods, capes, tunics, fantasy costume, jewelry or logos. Preserve the softly simplified faceless human profiles and the two translucent faceted icy blue crystalline AI companions unchanged, one speaking palm-up, one listening.

Replace the ornate heavy indoor table with a low portable camping table of warm horizontal wooden slats. Preserve the big open unlettered cream book at bottom center. Keep the five separate unmarked amber polyhedral game dice EXACTLY as in the reference in front of the book, same shapes, sizes and positions, clearly silhouetted against a simple dark rust felt rolling mat. Soft reflected firelight on paper, dice and faces. Keep the fire visibly separate from the tabletop. No fireplace, masonry arch, interior, extra people or clutter. Keep the beautiful visible paper grain, angular planes and luminous warm-cool contrast. No text, writing, numbers, UI, border, watermark or typography.
```

## Original concepts

These prompts translate the five existing vector concepts into a coherent family of raster illustrations. Prepend the shared style block to a detailed prompt or its painterly variant; use a compact prompt by itself when the model has a short input limit. Apply the corresponding negative prompt and composition settings separately where supported. Hex values describe colors and must never appear as lettering in the image.

The palette comes from the existing candidates and the repository's theme tokens, as recorded in [NOTES.md](NOTES.md). These are prompts for the owner to run; no image-generation service was called and no generated raster results are claimed here.

## Shared style block

```text
Create a cohesive family of tactile editorial illustrations for Fireside, a locally hosted TRPG app where humans and AI share one table. Use simplified human silhouettes and translucent faceted AI forms, combining rounded organic shapes, delicate geometric linework, and restrained gouache shading. Carry paper fibres, barely visible monochrome grain, brushed brass, and localized ember glow through every image, with charcoal grounds and one intentional warm-paper variation. Keep the mood intimate, collaborative, and curious, with a compact central gathering and quiet outer margins; interpret hex values only as color instructions.
```

## 1. The ember commons

**Detailed prompt**

```text
Illustrate exactly two adult human players and two humanoid AI companions, interleaved around one oval table, for a README hero banner for Fireside, a locally hosted TRPG app where humans and AI share one table. View the gathering from slightly above the near table edge, with all four heads visible and comfortable space around them. Centre an open, unlettered book and unmarked polyhedral dice in the foreground; a small hearth behind the book casts soft amber light outward and upward. Use charcoal #090807 and #14110f, amber #e8a45c, ember orange #f27c38, brushed brass #d9b07a, paper #ece3cf and #e2d6bc, and a restrained cyan #78cbe2 AI highlight. Render organic human silhouettes and translucent geometric AI bodies in layered gouache and cut-paper illustration, with paper fibres, subtle grain, and gentle ember haze. Convey welcome, trust, and shared curiosity.
```

**Compact prompt**

```text
Across an oval table, exactly two humans and two faceted AI companions share firelight, an open book and unmarked dice; charcoal #090807, amber #e8a45c, ember #f27c38, paper #ece3cf, cyan #78cbe2; tactile gouache hero illustration.
```

**Negative prompt:** no application UI, no window chrome, no screens, no text/letters/words/numbers in the image, no watermark, no logo, no signature, no photorealistic human faces, no extra characters beyond those specified, no cropped or malformed hands, no border/frame.

**Aspect ratio and size:** Request 20:9 at 1600 x 720, or 3200 x 1440 for a larger master; for fixed ratios, request 16:9 (for example 1600 x 900) or 21:9 (1680 x 720), then centre-crop to 1600 x 720 without stretching.

**Narrow-screen crop:** Keep all four heads, visible hands, hearth, book, and dice inside the central 70% of the width and height so a 390 x 220 centre crop retains the gathering.

**Essential vs adjustable:** Preserve exactly two humans plus two AI sharing one table, the warm hearth, and the open book with dice; clothing, individual poses, table detailing, and smoke may vary.

## 2. Five worlds, one table

**Detailed prompt**

```text
Create a true overhead illustration of one oval table with exactly five seated players: three humans and two faceted AI companions, for a README hero banner for Fireside, a locally hosted TRPG app where humans and AI share one table. Clockwise from the top, assign human amber #e8a45c, AI coral #ee6b6e, human cyan #6ec2e4, AI celadon #72ccb9, and human champagne #e5bc73. Keep these accents on clothing or crystalline bodies within one continuous scene. Use ink-green #060908 and #0e1514 for the ground, candle gold #dfb469 and brass #e2c287 for details, and paper #ece3cf for an open unlettered book. A small central hearth glows #f27c38, lighting outward toward relaxed hands and unmarked dice. Combine broad gouache shapes, fine engraved lines, paper fibres, and restrained grain, creating a calm, inclusive gathering with clear silhouettes and quiet margins.
```

**Compact prompt**

```text
Overhead oval table, exactly three humans and two faceted AI, hearth, open book, unmarked dice; ink-green #0e1514, amber #e8a45c, coral #ee6b6e, cyan #6ec2e4, celadon #72ccb9, champagne #e5bc73; tactile gouache and engraved-line hero illustration.
```

**Negative prompt:** no application UI, no window chrome, no screens, no text/letters/words/numbers in the image, no watermark, no logo, no signature, no photorealistic human faces, no extra characters beyond those specified, no cropped or malformed hands, no border/frame.

**Aspect ratio and size:** Request 20:9 at 1600 x 720, or 3200 x 1440 for a larger master; for fixed ratios, request 16:9 (for example 1600 x 900) or 21:9 (1680 x 720), then centre-crop to 1600 x 720 without stretching.

**Narrow-screen crop:** Keep all five players and the hearth/book/dice cluster inside the central 70% of the width and height so a 390 x 220 centre crop preserves the complete table community.

**Essential vs adjustable:** Preserve exactly three humans plus two AI, all five theme accents, and one shared table with hearth, open book, and dice; gestures, color placement, and camera elevation in the variant may vary.

**Raster translation note:** The concept should work as an overhead illustration, but exact radial spacing and five separate accent colors may become a diagram or become muddy in a painterly or photographic treatment. For a painterly model, use the following elevated-camera variant to give the figures more readable bodies while retaining the five-theme gathering.

**Painterly variant prompt**

```text
Paint an intimate gathering from a high three-quarter viewpoint, showing exactly three humans and two translucent faceted AI seated around one oval table. This is a README hero for Fireside, a locally hosted TRPG app where humans and AI share one table. Give the five participants distinct accents of amber #e8a45c, coral #ee6b6e, cyan #6ec2e4, celadon #72ccb9, and champagne #e5bc73, carried naturally by clothing and crystalline surfaces. Set them against ink-green #0e1514. A low central hearth casts candle-gold #dfb469 light across brushed brass #e2c287, an open paper #ece3cf book, and unmarked dice. Use soft gouache volume, visible paper fibres, fine grain, generous separation between heads, and relaxed complete hands. Keep the gathering compact, collaborative, and quietly welcoming.
```

Use this variant with the same negative prompt, ratio, crop note, and essential elements above.

## 3. Hands in the story

**Detailed prompt**

```text
Create a close overhead tabletop illustration for a README hero banner for Fireside, a locally hosted TRPG app where humans and AI share one table. Represent exactly four participants, two humans and two AI, through one visible hand and wrist apiece: two organic hands and two translucent faceted hands, entering diagonally on sleeved forearms. Show each complete palm and all five fingers, relaxed beside an open unlettered book and unmarked polyhedral dice. Centre the group on an ink-green #0e1514 oval tabletop surrounded by warm paper #ece3cf and #e2d6bc, with paper-ink #2a2216 and fibre detail #c7b898. Celadon #72ccb9, candle gold #dfb469, and brushed brass #e2c287 distinguish cuffs and crystalline edges. A small hearth above the book casts soft ember #f27c38 light downward. Use tactile cut-paper shapes, gouache shadows, paper fibres, and fine grain; convey collaborative intimacy.
```

**Compact prompt**

```text
Overhead paper tabletop, exactly two complete human hands and two complete faceted AI hands around firelight, an open book and unmarked dice; paper #ece3cf, ink-green #0e1514, celadon #72ccb9, gold #dfb469; tactile cut-paper gouache.
```

**Negative prompt:** no application UI, no window chrome, no screens, no text/letters/words/numbers in the image, no watermark, no logo, no signature, no photorealistic human faces, no extra characters beyond those specified, no cropped or malformed hands, no border/frame.

**Aspect ratio and size:** Request 20:9 at 1600 x 720, or 3200 x 1440 for a larger master; for fixed ratios, request 16:9 (for example 1600 x 900) or 21:9 (1680 x 720), then centre-crop to 1600 x 720 without stretching.

**Narrow-screen crop:** Keep all four complete hands and wrists, hearth, book, and dice inside the central 70% of the width and height; only forearms may extend outward, so a 390 x 220 centre crop preserves every hand.

**Essential vs adjustable:** Preserve two human hands plus two AI hands, the warm-paper/dark-table contrast, and the shared hearth/book/dice cluster; sleeve design, relaxed finger poses, and paper shadows may vary.

## 4. Ember and electric blue

**Detailed prompt**

```text
Illustrate exactly two adult humans and two faceted humanoid AI companions around one oval table running diagonally from lower left to upper right. Use a slightly elevated three-quarter camera, keeping all four heads clear of the tabletop and the gathering centred within a wide README hero for Fireside, a locally hosted TRPG app where humans and AI share one table. A small hearth on the left casts soft ember #f27c38 and amber #e8a45c light; cool cyan #6ec2e4 and #49b6d6, indigo #708ee8, and pale blue #9ab3f2 arrive from the upper right. Ground the scene in navy #06080b and #0f151d. Centre an open paper #ece3cf book, brushed brass #d9b07a details, and unmarked dice including coral #ee6b6e. Use painterly gouache planes, translucent AI facets, paper fibres, fine grain, and restrained ember haze; convey companionable mystery.
```

**Compact prompt**

```text
Elevated diagonal table, exactly two humans and two faceted AI, open book and unmarked dice; left ember #f27c38, right cyan #6ec2e4 and indigo #708ee8, navy #06080b, paper #ece3cf; cinematic gouache with subtle grain.
```

**Negative prompt:** no application UI, no window chrome, no screens, no text/letters/words/numbers in the image, no watermark, no logo, no signature, no photorealistic human faces, no extra characters beyond those specified, no cropped or malformed hands, no border/frame.

**Aspect ratio and size:** Request 20:9 at 1600 x 720, or 3200 x 1440 for a larger master; for fixed ratios, request 16:9 (for example 1600 x 900) or 21:9 (1680 x 720), then centre-crop to 1600 x 720 without stretching.

**Narrow-screen crop:** Keep the diagonal compact, with all four heads, visible hands, hearth, book, and dice inside the central 70% of the width and height so a 390 x 220 centre crop retains both light sources and the gathering.

**Essential vs adjustable:** Preserve two humans plus two AI at one diagonal table, opposed warm and cool light, and the hearth/book/dice cluster; table rotation, garment shapes, and the strength of the ambient haze may vary.

## 5. The shared ember seal

**Detailed prompt**

```text
Compose an unframed circular tabletop tableau with exactly two human players and two crystalline AI companions facing inward from four diagonal positions. Use a shallow overhead view and a compact central arrangement for a README hero banner for Fireside, a locally hosted TRPG app where humans and AI share one table. A small central ember #f27c38 hearth and an open paper #ece3cf book form a vertical axis, with two unmarked dice beside them. Use velvet-black #0a0709 and #171015, champagne brass #e5bc73, wine-red glow #c95472, rose #e391a6, and restrained celadon #72ccb9 and blue #9ab3f2 accents. Suggest circular rhythm through broken brass inlays within the tabletop. Let warm central light and soft upper-left illumination reveal matte velvet, paper fibres, and fine grain. Render tactile engraved linework with broad gouache silhouettes, creating a quiet, ceremonial feeling of belonging.
```

**Compact prompt**

```text
Shallow overhead circular gathering, exactly two humans and two crystalline AI around an ember, open book and two unmarked dice; velvet #171015, champagne #e5bc73, rose #e391a6, paper #ece3cf; unframed tactile engraving and gouache.
```

**Negative prompt:** no application UI, no window chrome, no screens, no text/letters/words/numbers in the image, no watermark, no logo, no signature, no photorealistic human faces, no extra characters beyond those specified, no cropped or malformed hands, no border/frame.

**Aspect ratio and size:** Request 20:9 at 1600 x 720, or 3200 x 1440 for a larger master; for fixed ratios, request 16:9 (for example 1600 x 900) or 21:9 (1680 x 720), then centre-crop to 1600 x 720 without stretching.

**Narrow-screen crop:** Keep the complete circular gathering, hearth, book, and dice inside the central 70% of the width and height so a 390 x 220 centre crop reads through the large silhouettes rather than fine engraved details.

**Essential vs adjustable:** Preserve two humans plus two AI in a circular gathering, the velvet/brass/ember character, and the shared open book with dice; symmetry, engraving density, and the abstractness of the figures may vary.

**Raster translation note:** The literal medallion is the least suitable concept for a photographic treatment: it may turn into a logo, coin, or framed badge, and fine rings can overwhelm the figures. For a painterly model, use the following physical-table variant, letting the circular arrangement and materials carry the seal idea.

**Painterly variant prompt**

```text
Paint a small round gathering table on a deep velvet #171015 ground, viewed from a high three-quarter angle, with exactly two humans and two translucent crystalline AI seated around it. Create a README hero for Fireside, a locally hosted TRPG app where humans and AI share one table. A low ember #f27c38 hearth warms an open paper #ece3cf book and two unmarked dice. Introduce champagne brass #e5bc73 through small tabletop inlays, wine-red #c95472 reflected light, rose #e391a6 edges, and small celadon #72ccb9 and blue #9ab3f2 clothing or crystal accents. Let four relaxed figures and a soft circular pool of light establish the composition. Use simplified painted faces, complete natural hands, matte gouache, paper fibres, brushed brass, and subtle grain, with a warm, ceremonial sense of companionship.
```

Use this variant with the same negative prompt, ratio, crop note, and essential elements above.

## Provenance template for the chosen asset

Replace the bracketed fields with the actual generation record and verified reuse permission before committing the chosen image; leave no placeholder rights claim in the final attribution.

```text
Origin: Generated for the Fireside repository by [provider/model/version] on [UTC date], using [concept number and prompt variant] from the recorded prompt in assets/hero-candidates/PROMPTS.md; reference inputs: [none or repository-owned reference filenames]; publication and redistribution rights: [verified applicable license or permission, with source URL].
```
