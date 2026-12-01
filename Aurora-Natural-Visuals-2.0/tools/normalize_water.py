#!/usr/bin/env python3
"""Normalise underwater visibility and caustics across the whole pack.

Two problems this fixes, and why they need a script rather than hand edits:

1. **Underwater you cannot see.** Every one of the 79 per-biome fog files carries
   its own `distance.water` and `volumetric` water medium. They drifted apart:
   water fog ended anywhere from 60 to 96 blocks while the volumetric water
   density sat at 0.018-0.020 with a scattering coefficient of 0.05, which turns
   the water volume into a milky wall a few blocks out no matter what the fog
   distance says. The file that governs the biome you happen to be swimming in
   decides it, so the fix has to be applied to all of them, identically.

2. **Caustics flicker.** `caustics` is a non-blendable setting: Minecraft requires
   every water settings file in a pack to agree on it. This pack shipped six
   different caustics configurations (frame_length 0.065-0.095, scale 0.42-0.55,
   power 1-3) and the iPhone tier had them switched off entirely while the biome
   water files had them on. Crossing a biome boundary therefore toggled caustics
   on and off mid-frame - the "appears then vanishes in a flash" report. One
   canonical block everywhere removes it.

Usage
-----
    python tools/normalize_water.py --check    # list files that differ, exit 1 if any
    python tools/normalize_water.py --apply    # rewrite them in place

`build_mcpack.py` does not call this: the CI workflow runs `--apply` in its own
checkout before packaging, so the shipped .mcpack is normalised while the source
keeps its authored colours. Running `--apply` locally is idempotent and safe.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

# One caustics block for the entire pack. Keeping `frame_length` at 0.1 gives the
# 16-frame sheet a 1.6 s loop: slow enough to read as moving water rather than a
# strobe, and identical in every file so biome transitions cannot re-arm it.
CAUSTICS = {
    "enabled": True,
    "frame_length": 0.1,
    "power": 1,
    "scale": 0.5,
    "texture": "textures/misc/aurora_caustics",
}

# Underwater profile. fog_end is the hard visibility limit, the density and the
# media coefficients decide how quickly the volume fills in before that.
WATER_FOG_START = 0.0
WATER_FOG_END = 128.0
WATER_DENSITY = 0.006
WATER_SCATTERING = [0.006, 0.014, 0.024]
WATER_ABSORPTION = [0.055, 0.014, 0.008]
WATER_HG = 0.45

# Air volumetric above water was dense enough that the ice-spikes screenshot was
# a white-out at ground level.
AIR_DENSITY_CAP = 0.015


def _set(mapping, key, value, changed):
    if mapping.get(key) != value:
        mapping[key] = value
        return True
    return changed


def normalise_fog(data):
    """Rewrite the water fog + volumetric water of one fog file."""
    fog = data.get("minecraft:fog_settings")
    if not isinstance(fog, dict):
        return False
    changed = False

    distance = fog.get("distance")
    if isinstance(distance, dict):
        water = distance.get("water")
        if isinstance(water, dict):
            colour = water.get("fog_color", "#44AFF5")
            changed = _set(water, "fog_start", WATER_FOG_START, changed)
            changed = _set(water, "fog_end", WATER_FOG_END, changed)
            changed = _set(water, "render_distance_type", "fixed", changed)
            transition = water.get("transition_fog")
            if isinstance(transition, dict):
                init = transition.setdefault("init_fog", {})
                changed = _set(init, "fog_start", WATER_FOG_START, changed)
                changed = _set(init, "fog_end", WATER_FOG_END, changed)
                changed = _set(init, "fog_color", colour, changed)
                changed = _set(init, "render_distance_type", "fixed", changed)

    volumetric = fog.get("volumetric")
    if isinstance(volumetric, dict):
        density = volumetric.get("density")
        if isinstance(density, dict):
            water = density.get("water")
            if isinstance(water, dict):
                changed = _set(water, "max_density", WATER_DENSITY, changed)
                changed = _set(water, "uniform", True, changed)
            air = density.get("air")
            if isinstance(air, dict):
                current = air.get("max_density")
                if isinstance(current, (int, float)) and current > AIR_DENSITY_CAP:
                    air["max_density"] = AIR_DENSITY_CAP
                    changed = True
        media = volumetric.get("media_coefficients")
        if isinstance(media, dict):
            water = media.get("water")
            if isinstance(water, dict):
                if water.get("scattering") != WATER_SCATTERING:
                    water["scattering"] = list(WATER_SCATTERING)
                    changed = True
                if water.get("absorption") != WATER_ABSORPTION:
                    water["absorption"] = list(WATER_ABSORPTION)
                    changed = True
        phase = volumetric.get("henyey_greenstein_g")
        if isinstance(phase, dict):
            water = phase.get("water")
            if isinstance(water, dict):
                changed = _set(water, "henyey_greenstein_g", WATER_HG, changed)
    return changed


def normalise_water(data):
    """Force the canonical caustics block (and waves on) in one water file."""
    settings = data.get("minecraft:water_settings")
    if not isinstance(settings, dict):
        return False
    changed = False
    caustics = settings.get("caustics")
    if not isinstance(caustics, dict):
        settings["caustics"] = dict(CAUSTICS)
        changed = True
    else:
        for key, value in CAUSTICS.items():
            changed = _set(caustics, key, value, changed)
    waves = settings.get("waves")
    if isinstance(waves, dict) and waves.get("enabled") is not True:
        waves["enabled"] = True
        changed = True
    return changed


def collect(root):
    """Every fog file and every water settings file in the pack."""
    fogs, waters = [], []
    fog_dir = os.path.join(root, "fogs")
    if os.path.isdir(fog_dir):
        for name in sorted(os.listdir(fog_dir)):
            if name.endswith(".json"):
                fogs.append(os.path.join(fog_dir, name))
    water_dir = os.path.join(root, "water")
    if os.path.isdir(water_dir):
        for name in sorted(os.listdir(water_dir)):
            if name.endswith(".json"):
                waters.append(os.path.join(water_dir, name))
    subpacks = os.path.join(root, "subpacks")
    if os.path.isdir(subpacks):
        for tier in sorted(os.listdir(subpacks)):
            tier_water = os.path.join(subpacks, tier, "water")
            if not os.path.isdir(tier_water):
                continue
            for name in sorted(os.listdir(tier_water)):
                if name.endswith(".json"):
                    waters.append(os.path.join(tier_water, name))
    return fogs, waters


def run(root, apply):
    fogs, waters = collect(root)
    touched = []
    for path, handler in [(p, normalise_fog) for p in fogs] + \
                         [(p, normalise_water) for p in waters]:
        try:
            with open(path, "r", encoding="utf-8-sig") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as exc:
            print("skip %s: %s" % (path, exc))
            continue
        if not handler(data):
            continue
        touched.append(path)
        if apply:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2)
                handle.write("\n")
    return touched, len(fogs), len(waters)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pack", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    parser.add_argument("--apply", action="store_true", help="rewrite the files")
    parser.add_argument("--check", action="store_true", help="report only (default)")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    root = os.path.abspath(args.pack)
    touched, fog_count, water_count = run(root, args.apply)

    if args.verbose or not args.apply:
        for path in touched:
            print("  differs: %s" % os.path.relpath(path, root))
    verb = "normalised" if args.apply else "would normalise"
    print("%s %d of %d fog file(s) and %d water setting(s)"
          % (verb, len(touched), fog_count, water_count))
    if not args.apply and touched:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
