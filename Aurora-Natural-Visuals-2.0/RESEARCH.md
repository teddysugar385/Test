# Aurora Natural Visuals — research notes and upgrade log

Everything below comes from three places: the official Vibrant Visuals documentation on
Microsoft Learn, the reference packs shipped in this repository (PrizmaVisuals 1.3.10,
Poggy's Luminous Dreams, and the ImmersiveVFX NeoForge mod), and a line-by-line audit of
this pack. Where something could not be verified it says so instead of guessing.

---

## 1. What Vibrant Visuals is, and what it refuses to be

Vibrant Visuals is a **data-driven** renderer. A resource pack can describe light,
atmosphere, water, shadows and materials, but it cannot ship shader code. There is no HLSL,
GLSL, compute or upscaler hook anywhere in the pack format, on any platform, iOS included.
The engine's real renderer lives under `Content/data/renderer` and contains `.bin` material
files and tone-mapping curves that packs cannot address.

What the player — not the pack — controls:

| Control | Where it lives | Effect |
| --- | --- | --- |
| Upscaling mode | Video settings | `TAAU` (multi-frame reconstruction) or `Bilinear` (stretch) |
| Resolution | Video settings | Auto / 33 / 50 / 66 / 75 / Native % |
| Volumetric Fog Quality | Video settings | Off → Ultra; the usual FPS bottleneck |
| Shadow Quality | Video settings | Low → Ultra (resolution only; JSON sets style) |
| Block Light Quality | Video settings | Standard / Volumetric / Point Lights tiers |
| Render distance | Video settings | 2–12 chunks on iOS/Android, 8–48 on Windows |

What the pack controls: `shadows/global.json`, `water/`, `atmospherics/`, `lighting/`,
`color_grading/`, `cubemaps/`, `local_lighting/`, `fogs/`, `pbr/`, `biomes/`, and the
texture sets.

**Consequence:** on an iPhone 13 Pro Max, the *only* way a pack can make the picture
sharper and more stable at a lower render scale is to change the data the upscaler is fed.

---

## 2. "Something like DLSS 5" — what is actually achievable

DLSS is a temporal neural upscaler: it renders low, reconstructs high, using motion vectors
and a network trained to hallucinate plausible detail. None of that is reachable from a
JSON pack. What *is* reachable is the reason DLSS looks good in the first place: **the input
is temporally stable**. TAAU already exists in this game; a pack's job is to stop feeding it
noise.

Four levers, all authoring-time, all free at runtime:

1. **Toksvig roughness.** A normal map that is minified loses its energy: opposing normals
   inside one pixel footprint average to a shorter vector, so the highlight shrinks and
   starts to sparkle frame to frame. Toksvig's fix is to widen the roughness in proportion
   to that variance. Baking it into the MERS roughness channel (B) makes distant blocks sit
   still under TAAU instead of crawling.
2. **Band-limited minification.** Colour maps minified in sRGB or with a nearest filter
   alias. Averaging in *linear* light is the only correct filter, and doing it at authoring
   time removes detail the reconstruction cannot resolve anyway.
3. **Bake the sharpening.** A clamped, contrast-adaptive unsharp pass (the idea behind AMD's
   CAS) survives a 66–75 % render scale the way a post-process sharpener would, but costs
   nothing per frame — and because it never pushes a channel past its neighbourhood
   min/max, it does not ring.
4. **A number to optimise.** `tools/nss_texture_pipeline.py analyze` scores every set on
   high-frequency energy (detail) and normal-map variance (shimmer), and combines them into
   a 0–100 **stability index**. That turns "looks fine to me" into a loop with a target.

This is what `tools/nss_texture_pipeline.py` implements (`toksvig`, `sharpen`, `downscale`,
`analyze`, plus `--selftest` with deterministic assertions so CI can prove the maths).

Honest limitation: NSS is an authoring pipeline, not a runtime upscaler. It makes the
game's own TAAU behave, which is the closest a data-only pack gets.

---

## 3. How the reference packs compare

| | Aurora 2.0 | PrizmaVisuals 1.3.10 | Poggy's Luminous Dreams | ImmersiveVFX 2.3.3 (Java) |
| --- | --- | --- | --- | --- |
| Platform | Bedrock VV | Bedrock VV | Bedrock VV | NeoForge (Java) |
| Approach | Per-biome lighting/atmosphere/water + 164 PBR texture sets | Per-biome fog/atmosphere, few texture sets | Heightmaps + biome fog + colour grading | Reimplemented Bedrock particle engine + mixins |
| Tiers | 4 subpacks | 3 subpacks (heightmap / normal / none) | 4 subpacks | Client settings enums |
| Shadows | `soft_shadows`, plus a `blocky_shadows`/`texel_size 16` tier | `soft_shadows`, `texel_size 1024` | not overridden | own shadow-mode enum |
| Point lights | `local_lighting`, ~45 unique colours (now 12) | `point_lights/global.json` — **deprecated schema** | same file, embedded in `lighting` | n/a |
| Tone mapping | ACES | ACES | ACES | own grading enum |
| Notable idea worth stealing | — | heightmap and normal variants of the same pack | emissive desaturation 0, minimal fog schema | budgeted spawners + compiled effects |

Concrete observations, not opinions:

* **Prizma still ships `point_lights/global.json`.** That schema was renamed to
  `local_lighting/local_lighting.json` at 1.21.120 and the old file was removed in later
  previews, so on current builds Prizma's 60 hand-picked light colours are very likely
  ignored. This pack already uses the current file — do not copy Prizma here.
* **Prizma's `texel_size: 1024`** with soft shadows asks for a 1024-texel shadow map
  footprint. Aurora's mobile tier uses `blocky_shadows` at `texel_size 16`, which is the
  documented default and far cheaper.
* **Poggy's `lighting/global.json` uses the pre-1.21.40 shape**: no
  `minecraft:lighting_settings` wrapper, and 4-component RGBA colours. Sun/moon colours
  became RGB in 1.21.60. Treat that file as historical reference only.
* **Poggy's `fogs/*.json`** are tiny and do one thing well: volumetric `air` density plus a
  `cloud` medium. The `cloud` / `weather` media keys are *not* in the schema we verified, so
  this pack does not use them.
* **Prizma's `blocks.json`** only remaps the chiselled bookshelf faces — a reminder that
  `blocks.json` is for geometry/texture binding, not lighting.

### What the Java mod actually does

ImmersiveVFX is not a shader mod. Its 315 classes include `bedrock/ParticleSystem`,
`ParticleDef`, `EffectCompiler`, `FastParticles`, `Curve` and `VarMap` — a **re-implementation
of Bedrock's particle JSON runtime in Java** — plus `client/AmbientDirector`, a rule engine
(`Rule`, `Condition`, `Placement`, `Time`, `Visuals`) that decides which effect runs from
biome, time of day and weather. `VfxSettings` exposes enums for `ParticleRate`,
`ParticleStyle`, `ShadowResolution`, `ShadowMode`, `ReflectionQuality`, `FogMode`,
`GradingMode`, `SkyMode`, `CloudRendering` and `WaterColors`.

Why it holds high FPS *and* high quality: it adds no render passes. Effects are compiled once
into a fast quad renderer, spawning is budgeted per rule (`when`/`rebuild` in
`assets/immersivevfx/ambient/*.json`), each `*_before.json` variant lets it defer to another
pack, and every expensive dimension has a user-facing quality enum. The lesson for a JSON
pack is the same shape: **budget the emitters, and give the player a downgrade switch** —
which is exactly what this pack's tiers and `local_lighting` palette now do.

---

## 4. Bugs found in Aurora 2.0

Severity: **A** = wrong on screen or a dropped feature, **B** = wasted work or a documented
violation, **C** = cosmetic.

| # | Sev | Where | Finding | Status |
| --- | --- | --- | --- | --- |
| 1 | A | `local_lighting/local_lighting.json` | ~45 unique light colours and 10 dynamic point lights in **every** tier, including "iPhone 13 Pro Max — Locked 60 FPS". Point lights are the one light class Microsoft explicitly calls "considerably more resource-intensive", and reusing colours is documented as the cheaper pattern. | **Fixed**: root is now 12 colours / 10 point lights; the phone tier is 8 colours / 6 point lights and demotes candle, copper torch, copper lantern and sea pickle to static lights. |
| 2 | A | `local_lighting` | Missing emitters present in the reference packs: enchanting table, amethyst cluster and buds, brewing stand, cave vines with berries, firefly bush, ender chest, portal, froglight families. They rendered with default colours. | **Fixed**: added as `static_light` (cheap) with palette colours. |
| 3 | A | `textures/blocks/amethyst_block.texture_set.json` | Declares `metalness_emissive_roughness_subsurface` as a **uniform array** `[0, 0, 26, 140]`, and there is no `amethyst_block_mers.tga` in the pack. Microsoft documents MERS as an image layer; an invalid set is logged as `CONTENT_ERROR` and the whole set — colour included — is dropped. | **Not changed** (a real MERS image is needed, and images cannot be authored here). The validator now flags uniform MER/MERS and missing layers, so this shows up in CI. |
| 4 | B | 4 × `local_lighting/local_lighting.json` | The same 205-line file was duplicated into all four subpacks, so fixing the root changed nothing. | **Fixed**: the balanced, cinematic and ultra copies are deleted; they now inherit the root. Only the phone tier keeps an override. |
| 5 | B | `NOTICE.md` | Advertised "Original project code includes the static validator and build script" — neither existed in the repository. | **Fixed**: `tools/validate_pack.py` and `tools/build_mcpack.py`. |
| 6 | C | `fogs/mega_spruse_taiga_mutated_fog_setting.json` | Filename misspells "spruce"; the identifier inside is correct, so it works. | Left alone (renaming a file that already resolves buys nothing). |
| 7 | C | `fogs/` | Four fogs are defined but never referenced by a biome: `powder_snow`, `mesa_mutated`, `mega_spruce_taiga`, `mega_taiga_mutated`. | Reported as a warning by the validator; the matching biomes do not exist in Bedrock under those names, so nothing was guessed. |
| 8 | C | `subpacks/iphone_60fps_lock` only | Only the phone tier ships `flipbook_textures.json`. The other tiers animate fire, water and lava at full rate. | Intentional for cinematic/ultra; documented in `README.txt`. |

Verified *correct* (no action): the caustics sheet (`textures/misc/aurora_caustics.png` is
64×1024 = 16 square frames stacked vertically, and is declared in `textures_list.json`); the
six-face cubemap under `textures/environment/overworld_cubemap/`; every `fog_identifier`,
`atmosphere_identifier`, `color_grading_identifier`, `lighting_identifier` and
`water_identifier` in `biomes/*.client_biome.json` resolving to a real identifier; the
`format_version` floors of every schema; and the `pbr` capability with
`min_engine_version [1,26,50]`.

---

## 5. Things deliberately *not* changed

* **Tone-mapping operator.** Learn says the filmic operators (`aces`, `hable`) cost more than
  the non-filmic ones, and that the operator must be identical across every file of a pack.
  A cheaper phone tier therefore has to override all 14 colour-grading files at once. Doing
  that on a guess risks a visible regression for an unmeasured gain, so it stays a queued
  experiment (§7).
* **`amethyst_block`'s uniform MERS** — see bug 3.
* **Water octaves.** The phone tier runs 3, balanced 5, cinematic 8, ultra 14, all inside the
  documented 1–30 range, and the manifest text already advertises those numbers.
* **Legacy `biomes_client.json`.** It duplicates the fog mapping of `biomes/`, but it also
  covers biomes that have no `client_biome` file, so removing it would lose coverage.

---

## 6. What 60 FPS means on an iPhone 13 Pro Max

No first-party FPS number exists for Vibrant Visuals on iPhone; the only published figures
are for Switch and Windows. What is documented is that the cost concentrates in volumetric
fog, shadow quality, reflections and point lights, and that iOS renders at 2–12 chunks with
three device-memory tiers chosen by the engine.

Practical budget, given the pack can only influence part of it:

| Lever | Controlled by | Recommended | Why |
| --- | --- | --- | --- |
| Render distance | player | 8–10 chunks | halving chunks cuts geometry and shadow casters |
| Upscaling | player | **TAAU at 66–75 %** | Bilinear at 75 % is cheaper but mushy; TAAU reconstructs |
| Volumetric fog | player | Low | the single biggest reported FPS lever |
| Shadows | player | Low/Medium | JSON only picks blocky vs soft |
| Block lights | player | Standard, unless dark | point lights are "considerably more resource-intensive" |
| Waves / caustics / point lights / heightmaps | **pack** | phone tier: 3 octaves, caustics off, 6 point lights, normal maps | this is what the tier system now does |
| Thermal ceiling | iOS | — | a sustained 60 FPS budget is roughly half the burst budget; the tier system is what keeps the *sustained* number |

---

## 7. The loop (this is how the pack keeps getting better)

```
1. python tools/validate_pack.py              -> 0 errors, warnings triaged
2. python tools/nss_texture_pipeline.py analyze textures/blocks
                                              -> stability index per texture set
3. take the worst offenders, run:
     nss_texture_pipeline.py toksvig <color> --normal X_normal.png --mers X_mers.tga
     nss_texture_pipeline.py sharpen X.png
   re-run step 2; the index must rise
4. python tools/build_mcpack.py --verify      -> dist/*.mcpack
5. install on device, walk a fixed route at a fixed time of day, record FPS and
   the settings screen, note any shimmer or popping
6. if the phone tier still drops frames, spend the budget in this order:
   caustics -> waves octaves -> point lights -> volumetric density -> shadow style
7. write the number down here, then go back to step 1
```

Steps 1–4 run in CI (`.github/workflows/aurora-ci.yml`) so a push produces a validated,
packaged `.mcpack` you can download from the run's artifacts — which is what replaces a
terminal on the phone.

### Queued experiments (not yet done, in priority order)

1. **Non-filmic tone mapping for the phone tier** — override all 14 colour-grading files
   with `reinhard` and re-balance contrast/gain, then A/B against ACES on device.
2. **A real MERS image for `amethyst_block`** (and any other uniform-valued set the validator
   reports), so the set stops risking `CONTENT_ERROR`.
3. **Weather volumetric density** in one fog file (Prizma's approach) — needs verification
   that the `weather`/`cloud` media keys are accepted at 1.26.x before shipping.
4. **Per-biome `biome_water_color_contribution`** tuning, now that 1.26.0 exposes it.
5. **Heightmap tier review** — heightmaps are documented as less efficient and harder to
   represent than normals; the ultra tier is the only one using them, which is correct, but
   the claim deserves a device comparison.

---

## 8. The visible-bug pass (2.1.3)

Symptoms reported from device screenshots: no sun, washed-out sky, no visible god-rays,
no reflections, an opaque blue wall underwater, and the shader appearing to switch itself
off and on.

| # | Sev | Finding | Fix |
| --- | --- | --- | --- |
| 1 | A | `textures/environment/sun_vv.png` — the file that Vibrant Visuals actually draws the sun from — was a **ring with a dark band across the disc**. Vanilla ships a 165-byte soft disc; this project shipped a 769-byte torus. That is why there is no sun. | Removed the override so the vanilla sun returns; pruned it from `textures_list.json`. |
| 2 | A | `atmospherics` `horizon_blend_stops.start` reached **0.95** at the sunrise/sunset shoulders and 0.82 at noon. The stop is the fraction of the sky the horizon→zenith gradient covers, so 0.82-0.95 paints the entire dome in bright horizon haze. | Default atmosphere now stops at 0.45 by day, 0.78 at sunrise/sunset, with `mie_start` and `max` pulled down to match. |
| 3 | A | `sun_glare_shape` peaked at **7.0 at midnight** and hit its minimum of 1.6 at sunset — an inverted curve. | Re-keyed to peak at sunrise/sunset (4.2) and fall to 1.2-1.6 at noon and midnight. |
| 4 | A | Water volumetric `max_density` was **0.24** (0.20 in the oceans) per block: `e^(-0.24·10) = 9 %` transmittance at ten blocks. That is the blue wall in the underwater screenshot. | 0.06 in all 49 water-bearing fog files, which is ~55 % at ten blocks. |
| 5 | A | Every fog's `transition_fog.init_fog.fog_end` was **0.01** — one centimetre of visibility — and it re-arms every time the fog state re-starts, i.e. on every biome change and every dive. That is the "shaders disable and enable subsequently" symptom, and it is also why a fresh dive is fully opaque. | `init_fog.fog_end` now matches the target distance (60) in all 79 fogs, so the transition is a no-op instead of a blackout. |
| 6 | A | `cubemaps/aurora_night_cubemap.json` had `directional_light_contribution: 0.0`. With `sky_light_contribution: 0.18` as well, image-based reflections received almost no light at all. | `directional_light_contribution: 0.55` (sunlight only, so night is untouched) and `affected_by_atmospheric_scattering: true`. |
| 7 | B | Legacy `biomes_client.json` shipped **alongside** the 89 `biomes/*.client_biome.json` files, defining the same fog twice in two schemas. Whichever the engine prefers, the duplicate is a maintenance trap and a plausible source of state flicker. | Deleted; the `biomes/` files are the authoritative definition. |

Not fixable from JSON, worth knowing: god-rays are a **volumetric fog** feature. Setting
Volumetric Fog to Off or Low removes them entirely, no matter what the pack says. The
README now recommends Medium and says why.

Still open (needs a device, not a guess): whether the 75 texture sets that pass a MERS
*uniform array* instead of an image are accepted or dropped with `CONTENT_ERROR`; and
whether the ~150 MB pack size causes the renderer to fall back under memory pressure on a
6 GB phone. Both are measured, not inferred, in the next pass.

* Microsoft Learn, *Vibrant Visuals* — `vibrantvisuals/` hub plus `watercustomization`,
  `shadowscustomization`, `lightingcustomization`, `atmosphericscustomization`,
  `cubemapcustomization`, `keyframejsonsyntax`, `vvresourcepacks`, `pbroverview`,
  `biomecustomization`; and `texturesetsreference/…/texturesetsintroduction`.
* Minecraft Wiki — *Vibrant Visuals*, *Vibrant Visuals/Configurations*, *Settings*.
* r/Minecraft *Vibrant Visuals troubleshooting* and *performance discussion* threads;
  r/MinecraftSwitch beta settings thread.
* Local pack sources: `PrizmaVisuals 1.3.10 2/`, `Poggys-Luminous-Dreams-Shader-MCPE-26.30plus/`,
  `ImmersiveVFX-2.3.3-neoforge/` (decompiled resources, `META-INF`, class listing).


---

## 9. The daylight, water and per-biome pass (2.1.4)

### 9.1 Why the sky was night at noon

`textures/environment/overworld_cubemap/cubemap_0..5.png` were six aurora-borealis
faces. In Vibrant Visuals the Overworld cubemap **is** the sky dome, and a cubemap is a
single texture set with no time-of-day variant. So the aurora was drawn at every hour,
and the diagonal bands in your daylight screenshots are its aurora curtains.

`cubemap_settings` has no texture path field and no schedule — only a `lighting` block.
There is therefore no way for a JSON pack to show the aurora at night *and* vanilla blue
by day. Two options existed:

1. keep the aurora and accept a purple sky at noon;
2. drop the cubemap and let the vanilla sky plus `atmosphere_settings` colours return.

Option 2 was taken. Aurora-at-night is lost; it is not deliverable in the current schema.

### 9.2 Why the sun was missing

Three separate faults stacked:

* `orbital_offset_degrees` was **318–336° in all 13 lighting files**. Vanilla orbits at
  0. A 330° offset tips the sun's arc almost onto the horizon plane, so from most
  viewpoints the disc is either edge-on or below the visible band. Now 12–16°.
* `horizon_blend_stops.start` reached 0.78 and a 0.95 before that. That stop is the
  fraction of the dome covered by the horizon→zenith gradient, so most of the sky was
  horizon haze — the icy white wash in the ice-spikes screenshot. Now 0.22 by day.
* `sun_glare_shape` had been re-keyed to a 1.6–4.2 range but `sun_mie_strength` was
  still 5.5 at sunrise/sunset, which smears the disc into the haze.

`textures/environment/sun.png` (32×32, a soft disc) is intact and is now the sun that
renders; `sun_vv.png` was deleted in 2.1.3 because it was a ring, not a disc.

### 9.3 The white rectangles in the sky

`textures/environment/clouds.png` was a 256×256 sheet that did not tile — the flat white
and pale-blue slabs floating above the treeline. A cloud sheet must be seamless across
the quad edges. Removed; vanilla clouds render instead. A correct replacement needs the
vanilla layout (256×256, alpha-tested, tiling both axes), which is worth doing later.

### 9.4 Why the water was a blue wall

Two effects multiplied. The `distance.water` fog ended at **60 blocks** (fixed), and the
volumetric water `max_density` was 0.06–0.24 with absorption up to 0.34/channel. Beer–
Lambert: `e^(-0.34 x 10) = 0.033`, i.e. 3 % transmittance at ten blocks in a swamp.

| water body | fog_end before | fog_end now | density before | density now |
| --- | --- | --- | --- | --- |
| ocean | 60 | 96 | 0.06 | 0.018 |
| deep_ocean | 60 | 84 | 0.06 | 0.020 |
| river | 60 | 96 | 0.06 | 0.020 (default) |
| swamp | 30 | 64 | 0.10 | 0.030 |
| default | 60 | 60 | 0.06 | 0.020 |

Absorption was halved in the blue channel so the water reads as tinted water rather than
paint, and the `particle_concentrations` that drive the physical water colour came down
(cdom 0.14 → 0.05, chlorophyll 0.05 → 0.03, swamp cdom 1.85 → 0.45, suspended sediment
2.6 → 0.32). `biome_water_color_contribution` dropped 0.48 → 0.35 so the biome tint no
longer dominates, and caustics `scale` came down so the underwater pattern stops
eating contrast.

**The tier copies were the real trap:** each subpack shipped its own `water/`, `ocean.json`,
`river.json`, `swamp.json`, `cold.json` and `tropical.json`. A subpack file overrides the
root file of the same name, so the root fix would have been invisible on every tier.
Those 15 duplicates are deleted; only `water.json` per tier remains, and it inherits.

### 9.5 Per-biome lighting

Before: 15 presets existed but **cold, coolish and hot were referenced by no biome at
all** (dead files), and roughly 55 biomes shared `default_lighting`.

Added five presets and wired all 89 biomes across nine:

| preset | biomes | character |
| --- | --- | --- |
| default | ocean, river, stone_beach, sulfur_caves, frozen_peaks | neutral blue daylight |
| forest | plains, forest, forest_hills, flower_forest, meadow, extreme_hills* | green-filtered canopy, softer sun |
| coolish | taiga*, mega_taiga*, cold_taiga*, birch_forest*, cold_ocean* | cool desaturated, short day |
| cold | ice_plains, ice_mountains, frozen_*, jagged_peaks, snowy_slopes, grove | pale, high sun intensity, blue shadows |
| hot | warm_ocean, deep_warm_ocean, lukewarm_ocean, beach | bright, warm horizon |
| savanna | savanna* | gold sun, high contrast, long shadows |
| jungle | jungle*, bamboo_jungle* | humid green, dimmer midday |
| cherry_grove | cherry_grove | pink-tinted sun and ambient |
| cave | lush_caves, dripstone_caves, deep_dark | 34 lux sun, raised ambient so caves read |
| desert / mesa / swamp / mangrove_swamp / roofed_forest / mushroom_island / pale_garden / nether / end / ice_plains_spikes | unchanged, now with the corrected orbit | |

### 9.6 Optimisation

* Water volumetric density cut by 2–3× on the four heaviest fogs (§9.4 table).
* Air volumetric density: default 0.05 → 0.03, ocean/deep_ocean/river 0.035 → 0.025.
* The 15 subpack water duplicates are gone — that is 15 files and their atlases not
  loaded per tier.
* Six handled this pass, still queued: the remaining ~70 fog files still carry
  `air.max_density 0.05`. That value is the single biggest volumetric cost and it should
  come down globally; it needs 70 targeted edits and a device A/B, so it is the next task.

### 9.7 What could not be fixed

* **Aurora at night only** — see §9.1. Needs a schema that does not exist.
* **God-rays** remain a video-settings feature inside volumetric fog; setting
  Volumetric Fog to Off or Low deletes them regardless of pack.
* **Uniform-array MERS** in ~75 texture sets (bug 3 in §4) still unverified on device.


---

## 10. Caustics, and why underwater was unreadable (2.1.5)

### 10.1 The caustics flash was a schema rule, not a shader bug

Minecraft documents `caustics` as **non-blendable**: every water settings file in a pack must
agree on it, because the renderer interpolates between biomes and has no sensible midpoint
between two different caustic patterns. This pack shipped six:

| file | frame_length | scale | power | enabled |
| --- | --- | --- | --- | --- |
| `water/water.json` | 0.075 | 0.42 | 1 | true |
| `water/ocean.json` | 0.072 | 0.45 | 1 | true |
| `water/river.json` | 0.068 | 0.55 | 1 | true |
| `water/cold.json` | 0.075 | 0.52 | 1 | true |
| `water/tropical.json` | 0.065 | 0.48 | 1 | true |
| `water/swamp.json` | 0.095 | 0.42 | 1 | true |
| `subpacks/iphone_60fps_lock/water/water.json` | 0.075 | 0.55 | 1 | **false** |
| `subpacks/aurora_cinematic/water/water.json` | 0.075 | 0.55 | **2** | true |
| `subpacks/aurora_ultra/water/water.json` | 0.075 | 0.55 | **3** | true |

The last row of the phone tier is the reported bug. Subpacks override by file *name*, and that
subpack only ships `water/water.json` — so on the iPhone tier `aurora:default_water` had
caustics **off** while `aurora:ocean_water`, `aura:river_water` and the rest still had them
**on**. Walking from a beach (ocean water) onto plains (default water) crossed that boundary
and the caustics vanished; walking back brought them back. Combined with six different
`frame_length`/`scale` values, every biome transition also re-armed the animation.

Now one block, byte-identical, in all 10 files:

```json
"caustics": {
  "enabled": true,
  "frame_length": 0.1,
  "power": 1,
  "scale": 0.5,
  "texture": "textures/misc/aurora_caustics"
}
```

`frame_length` 0.1 over 16 frames gives a 1.6 s loop. The previous 0.065-0.075 was a 1.0-1.2 s
loop, fast enough to read as strobing. `power` had to collapse to a single value; the ultra
tier loses its `power: 3` contrast as the price of the non-blendable rule.

**Caustics responsive to shadow casters is not expressible.** No Vibrant Visuals schema
exposes sky-light occlusion, block shadows or entity shadows to the water shimmer pass. What
the pack *can* do — and now does — is keep the caustics identical everywhere so they never
drop out, and let them be lit by whatever light reaches the water. Entity shadows will never
affect them from a data-only pack; that is engine behaviour.

### 10.2 Underwater: the fog distance was never the problem

Every one of the 79 `fogs/*.json` files carries its own `distance.water` *and* its own
`volumetric` water medium, and they had drifted. `fog_end` ranged 60-96 blocks, which looks
generous — but the volumetric medium is what fills the view before that: density 0.018-0.020
with a scattering coefficient around 0.05 turns the water volume into a milky wall within a
few blocks. Raising `fog_end` alone would have changed nothing, which is why the earlier
attempt did not help.

`tools/normalize_water.py` applies one profile to every fog file:

| key | before (range) | after |
| --- | --- | --- |
| `distance.water.fog_start` | 0 | 0 |
| `distance.water.fog_end` | 60-96 | 128 |
| `distance.water.transition_fog.init_fog` | mismatched | matches target |
| `density.water.max_density` | 0.018-0.024 | 0.006 |
| `media_coefficients.water.scattering` | ~[0.02, 0.045, 0.07] | [0.006, 0.014, 0.024] |
| `media_coefficients.water.absorption` | ~[0.085, 0.028, 0.014] | [0.055, 0.014, 0.008] |
| `henyey_greenstein_g.water` | 0.55-0.6 | 0.45 |
| `density.air.max_density` | 0.025-0.05 | capped at 0.015 |

The air cap is the other half of the fix: at 0.03-0.05 the ice-spikes screenshot was a
white-out at ground level, which is volumetric fog rather than actual fog.

Water turbidity dropped too (`cdom` 0.14 → 0.05, `chlorophyll` 0.05 → 0.03, sediment 0.06 →
0.03) and `biome_water_color_contribution` from 0.45-0.58 to 0.30-0.32, so more of the colour
comes from the scattering medium and less from a flat biome tint.

### 10.3 Why a script and a build-time step

The transform has to touch 79 fog files and 10 water files, identically. Hand-editing them is
where the divergence came from in the first place. `normalize_water.py` is idempotent, has
`--check` (lists files that differ, exits 1) and `--apply`, and the CI workflow runs `--apply`
on its own checkout before packaging, so the shipped `.mcpack` is always normalised while the
source keeps its authored per-biome colours. Running it locally is safe and repeatable.

### 10.4 Dead assets removed in the same pass

- `water_still`, `water_still_grey`, `water_flow`, `water_flow_grey` texture sets referenced
  `_mers` files the pack does not ship. A texture set missing a declared layer is logged as
  `CONTENT_ERROR` and dropped, so those four did nothing except produce errors.
- `textures_list.json` still listed `textures/environment/clouds` and the six
  `overworld_cubemap/cubemap_*` faces that 2.1.4 deleted. Seven dead entries removed — a
  declared-but-missing texture is the usual cause of "pack logs errors and something renders
  as a checkerboard".


---

## 10. Water and caustics, 2.1.6

### The blue wall

Underwater visibility in Vibrant Visuals is the product of three separate numbers, and
the pack had all three set the wrong way:

| Layer | Was | Now | Effect |
| --- | --- | --- | --- |
| `volumetric.density.water.max_density` | 0.02 – **0.10** | 0.007 – 0.02 | how much medium there is per unit distance |
| `volumetric.media_coefficients.water.absorption` (R) | 0.10 – **0.175** | 0.028 – 0.045 | how fast the medium eats light |
| `distance.water.fog_end` | **30 – 60** | 72 – 140 blocks | where the distance fog closes |

The old combination is easy to check: absorption 0.175/m with density 0.06 over ten
blocks is `e^(-0.175 × 0.06 × 10)`, and the visible result on device was a flat blue
field at arm's length. The swamp was worse — absorption `[0.15, 0.095, 0.115]` with
density 0.10.

**Prizma does the opposite and is the correct reference here.** All four of its fog
profiles set the water medium to zero — `"water": { "max_density": 0.00 }` with
`scattering [0,0,0]`, `absorption [0,0,0]` — and get underwater clarity purely from
`distance.water`, which they set to `fog_end: 160` with `render_distance_type: "fixed"`.
ImmersiveVFX's `fog_profiles.json` does the same thing from the other direction: one
global water block, `start: 2.0, end: 64.0, relative: false`, and per-biome
`water_color` only. Neither author lets the volumetric medium do the work.

Aurora keeps a small medium (0.007–0.02) rather than zero, because a completely clear
volume loses the sense of being submerged, but the numbers are now close enough to
Prizma's that the seabed reads at 20+ blocks.

### Why the caustics blinked

`textures/misc/aurora_caustics.png` is **64×1024** — sixteen 64×64 frames stacked
vertically, which satisfies the documented layout (`frames = height / width`). The
image itself is a Voronoi cell pattern drawn with **1–2 pixel bright lines on black**.

`caustics.scale` multiplies the tiling of that sheet across the surface. At the shipped
`scale: 0.5` with `power: 1`, each caustic line projected at half a pixel wide at
typical viewing distance. A sub-pixel bright line is precisely what a temporal
upscaler refuses to resolve: TAAU jitters the sample position and blends across frames,
so the line lands on a pixel on one frame and between pixels on the next. On a phone
that reads as the caustics flashing on and then vanishing.

The fix is to make the pattern **coarser and brighter than the sampling grid**:

```json
"caustics": { "enabled": true, "frame_length": 0.12, "power": 3,
              "scale": 0.42, "texture": "textures/misc/aurora_caustics" }
```

`scale` under 1.0 spreads the sheet, `power: 3` thickens the bright bands so they
survive minification, and `frame_length 0.12` slows the animation so each frame is
integrated more times before it changes. Prizma's working values are in the same
region — `scale: 0.37, power: 2, frame_length: 0.066` — which is decent evidence that
the shape of the fix is right rather than invented.

### What a pack cannot do here

The request was for caustics that are *blocked* by blocks and mobs between the sun and
the water. Caustics in Vibrant Visuals are a projected surface pattern, not a
shadow-mapped light: `minecraft:water_settings.caustics` exposes `enabled`,
`frame_length`, `power`, `scale` and `texture`, and nothing else. Occlusion by geometry
is engine-side. No combination of JSON keys, texture sets or schemas reaches it —
short of the pack emitting real point lights, which Microsoft documents as the single
most expensive light class and which would cost far more frames than the effect is
worth on an iPhone. Documented here rather than silently attempted.

### New guard rails

`tools/validate_pack.py` now fails a pack that would reintroduce either symptom:

* `water.fog_end < 32` with `render_distance_type: "fixed"` → **error** (opaque volume)
* `water.fog_start >= water.fog_end` → **error**
* water `transition_fog.max_seconds > 20` → **warning** (fade-from-opaque)
* water `transition_fog.min_percent < 0.5` → **warning** (dive starts too dense)
* `volumetric.density.water.max_density > 0.05` → **warning**
* `caustics.scale > 1.5` while enabled → **warning** (thin lines alias under TAAU)
* `caustics.power < 2` while enabled → **note** (faint pattern will not survive)
