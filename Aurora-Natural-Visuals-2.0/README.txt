AURORA NATURAL VISUALS 2.1.5
Official Vibrant Visuals resource pack for Bedrock 1.26.50+ / 26.x.

WHAT IS NEW IN 2.1.5 (stable caustics and clear water - see RESEARCH.md section 10)
- THE CAUSTICS FLICKERED because the setting is non-blendable and the pack disagreed with
  itself. Six root water files carried six different caustics configurations (frame_length
  0.065-0.095, scale 0.42-0.55, power 1-3), and the iPhone tier switched caustics OFF while
  every biome water file had them ON. On the phone tier, crossing a biome boundary toggled
  caustics off and on mid-frame - the "appears, then vanishes in a flash" you saw. All 10
  water files now carry one identical block (frame_length 0.1 for a 1.6 s loop, scale 0.5,
  power 1). They are permanent, and a boundary can no longer re-arm them.
- What a pack cannot do: gate caustics on whether a block or mob is blocking the sun. No
  Vibrant Visuals schema exposes light occlusion to water shimmer. They do dim with the
  light that actually reaches the water, because that is what lights them; entity shadows
  do not touch them.
- UNDERWATER YOU COULD NOT SEE because of the volumetric medium, not the fog distance.
  fog_end was 60-96 blocks, but water density 0.018-0.020 with scattering 0.05 filled the
  volume within a few blocks regardless. tools/normalize_water.py now puts one profile over
  all 79 fog files: fog_end 128, density 0.006, scattering [0.006, 0.014, 0.024],
  absorption [0.055, 0.014, 0.008], HG 0.45 - and caps air density at 0.015, which is what
  turned the ice-spikes view into a white-out. CI applies it before packaging.
- Water turbidity cut to cdom 0.05 / chlorophyll 0.03 / sediment 0.03, and
  biome_water_color_contribution lowered from 0.45-0.58 to 0.30-0.32, so the ocean reads as
  lit water instead of a flat navy tint. Swamp keeps its murk on purpose.
- Four dangling water texture sets (water_still, water_still_grey, water_flow,
  water_flow_grey) pointed at _mers images the pack never shipped - one CONTENT_ERROR each.
  Deleted.
- textures_list.json still declared clouds.png and the six cubemap faces that 2.1.4 removed.
  Seven dead entries deleted.

WHAT IS NEW IN 2.1.4 (daylight, water and per-biome pass - see RESEARCH.md section 9)
- THE NIGHT SKY IS GONE FROM THE DAY. The pack shipped six aurora-borealis cubemap faces
  as the Overworld skybox. A cubemap is one texture set used at every time of day, so the
  aurora was painted over the daytime sky as well - that is the "sky is night even though
  it is daytime" symptom, and the diagonal bands in your screenshots. Removed. The sun and
  atmosphere now drive the sky again. Trade-off: there is no custom aurora any more,
  because a JSON pack cannot swap the cubemap at night only.
- THE SUN WAS OFF ITS ARC. orbital_offset_degrees was 318-336 degrees in ALL 13 lighting
  files, which tips the orbital plane far past the vanilla 0. It is now 12-16 degrees.
- The sun and moon were also too dim: sun illuminance 112 vs the ~128 the atmosphere
  expects for a white-hot disc, and the sky intensity was 0.28-0.48 (a dim, grey dome).
  Now 128 and 0.46-0.85.
- THE WHITE RECTANGLES IN THE SKY were textures/environment/clouds.png, a 256x256 cloud
  sheet that did not tile. Removed; vanilla clouds are used.
- THE OPAQUE BLUE WALL UNDERWATER: the water fog ended at 60 blocks with a density that
  left ~3% visibility at ten blocks. Ocean is now 96 blocks, deep ocean 84, river 96,
  swamp 64, with lighter absorption, and particle concentrations cut (cdom 0.14 -> 0.05,
  swamp 1.85 -> 0.45) so the water tint stops absorbing light. Caustics scale down.
- The four subpacks each shipped their own water/ocean/river/swamp/cold/tropical files,
  which overrode the root fix per tier. Those copies are deleted; every tier inherits root.
- PER-BIOME LIGHTING: three lighting presets (cold, coolish, hot) were shipped but no biome
  referenced them, and ~55 biomes shared one default. Added forest, jungle, savanna,
  cherry_grove and cave presets and wired all 89 biomes across nine presets.
- Optimisation: volumetric air density trimmed on the default/ocean/deep-ocean/river/swamp
  fogs, water density to 0.018-0.03, and the phone tier keeps 6 point lights.

WHAT IS NEW IN 2.1.2
- Fixed two false positives in the shipped validator: shadows/, pbr/ and
  local_lighting/ carry no description.identifier in the documented schema, and
  a 1x1 RGBA MERS .tga is 48 bytes (18 header + 4 pixels + 26 footer), which the
  old blanket 64-byte minimum rejected. Both are now correct.
- Every push that changes the pack publishes a GitHub Release tagged
  v<version> carrying Aurora-Natural-Visuals-<version>.mcpack and the same
  archive as .zip. Nothing is built by hand any more.

WHAT IS NEW IN 2.1.3 (visible-bug pass - see RESEARCH.md section 8)
- Sky no longer washes out. The horizon blend band was reaching 95% of the sky, which
  painted the whole dome in horizon haze and swallowed the sun; it now stops at 22% by
  day and reaches 55% only at sunrise/sunset.
- sun_glare_shape peaked at MIDNIGHT (7.0) and was lowest at sunset (1.6). Inverted; it
  now peaks at sunrise/sunset, where a sun glare belongs.
- The bundled sun_vv.png was a broken ring with a dark band where the disc belongs.
  Removed, so Vibrant Visuals falls back to the vanilla sun.
- Flicker fix: every fog's transition_fog started at fog_end 0.01 (one centimetre of
  visibility) and re-triggered on each biome or water change, which is the "shader
  turning itself off and on" symptom. The initial fog now matches the target.
- Reflections: the cubemap had directional_light_contribution 0.0, so sunlight never
  reached image-based reflections. Now 0.55, with atmospheric scattering enabled.
- Removed the legacy biomes_client.json, which duplicated every biome's fog definition
  alongside biomes/*.client_biome.json.

WHAT IS NEW IN 2.0
- Fixed subpacks/ directory structure so all 4 quality tiers load properly in Bedrock.
- Pre-baked 164 heightmaps into tile-seamless Scharr tangent normals + Toksvig TAAU variance roughness.
- Calibrated ACES Filmic tone mapping with subtle OLED shadow lift & 13 differentiated Overworld biomes.
- Fixed 49 collapsed volumetric fog height gradients + 14 zero-density biome fogs + repaired dappled_forest & mangrove_swamp biome refs.
- Fixed dielectric MERS metalness bugs (grass, water, wood, coal, amethyst, quartz, crying obsidian) + chroma-masked glowing ores.

WHAT IS NEW IN 2.1 (TAAU / thermal pass - see RESEARCH.md)
- Local light palette consolidated from ~45 unique colours to 12, and the 60 FPS tier no
  longer inherits 10 dynamic point lights: it keeps 6 hero emitters and demotes the rest
  to static lights. Microsoft documents point lights as the most expensive light class.
- Missing emitters added (enchanting table, amethyst buds and cluster, brewing stand, cave
  vines with berries, firefly bush, ender chest, portal, froglight families).
- Redundant per-subpack local_lighting copies removed so every tier inherits one file.
- tools/ now holds the validator, the .mcpack builder and the NSS texture pipeline that
  NOTICE.md has been referring to since 1.0.1 but which was never shipped.
- .github/workflows/aurora-ci.yml validates, self-tests and packages the pack on every push.

INSTALL FROM THE RELEASE (no terminal needed)
1. Open github.com/teddysugar385/Test/releases and pick the newest v* release.
2. Download Aurora-Natural-Visuals-<version>.mcpack and open it: Minecraft
   imports the pack, then activate it under Settings > Global Resources and
   choose a subpack.
3. The .zip is the same archive for anyone who prefers to unzip it into
   com.mojang/resource_packs/ by hand. Do not install both.

RECOMMENDED VIDEO SETTINGS ON IPHONE 13 PRO MAX (60 FPS LOCK)
1. Subpack: "iPhone 13 Pro Max - Locked 60 FPS"
2. Graphics Mode: Vibrant Visuals | Render Distance: 8-10 chunks
3. Reflections: Medium | Shadows: Low/Medium | Volumetric Fog: Medium
   (Volumetric Fog: Off or Low removes the god-rays completely - the shafts are a
   volumetric-fog feature, not a separate one. Use Medium and accept the cost.)
4. Upscaling: TAAU at 66-75% resolution (not Bilinear; see RESEARCH.md for why)
5. Block Light Quality: Standard unless the scene is dark - point lights are the
   single most expensive light class in Vibrant Visuals.

TOOLS (Python 3.8+; numpy and Pillow only for the texture pipeline)
  python tools/validate_pack.py            # schema floors, cross-references, budget report
  python tools/build_mcpack.py --verify    # deterministic .mcpack in dist/
  python tools/nss_texture_pipeline.py --selftest
  python tools/nss_texture_pipeline.py analyze textures/blocks --out build/nss-report.md

On iPhone there is no terminal: push the repo and let GitHub Actions build the .mcpack
for you, then download it from the run's Artifacts.


WHAT CHANGED IN 2.1.6 - WATER AND CAUSTICS
- Caustics no longer blink. The sheet is 64x1024 with 1-2 px bright lines; at scale
  0.5 those lines were thinner than a screen pixel and the temporal upscaler averaged
  them to nothing on alternate frames. Scale is now 0.42 with power 3 and a slower
  0.12 s frame, so the pattern is large, bright and holds still.
- The blue wall is gone. Underwater absorption was up to 0.175/m in red, which at ten
  blocks leaves ~17% light; it is now 0.032-0.045/m, and volumetric water density fell
  from 0.02-0.1 to 0.007-0.02. You can read the seabed.
- Water fog now starts at 4-10 blocks instead of 0 and reaches 72-140 blocks instead of
  30-60, so a dive no longer begins fully opaque.
- Water transition shortened from 30 s / 25% to 12 s / 60%, which removes the
  fade-from-solid that read as the shader switching itself on and off.

CAUSTICS AND SUNLIGHT
Caustics in Vibrant Visuals are a projected water-surface pattern, not a shadow-mapped
light. Whether they are occluded by blocks or mobs between the surface and the seabed is
decided by the engine, and no JSON key exposes it. What a pack can control is the
pattern's size, power and animation rate - which is what changed here.

RECOMMENDED VIDEO SETTINGS ON IPHONE 13 PRO MAX (60 FPS LOCK)
1. Subpack: "iPhone 13 Pro Max - Locked 60 FPS"
2. Graphics Mode: Vibrant Visuals | Render Distance: 8-10 chunks
3. Reflections: Medium | Shadows: Low/Medium
4. Volumetric Fog: Medium if you want god-rays (Low/Off removes them entirely)
5. Upscaling: TAAU at 66-75% resolution
6. Block Light Quality: Standard unless the scene is dark
