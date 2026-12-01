#!/usr/bin/env python3
"""Static validator and performance-budget report for Aurora Natural Visuals.

This is the "static validator" that NOTICE.md refers to. It has no third-party
dependencies (Python 3.8+ standard library only) so it runs in CI on every push.

What it checks
--------------
 1. manifest.json: 3-part versions, UUID shape, `pbr` capability, the engine
    floor that capability needs, subpack folders that actually exist, and
    unique memory tiers.
 2. Every .json file in the pack parses.
 3. Every schema file carries a `format_version` at or above the floor
    Microsoft ships for that schema, and a namespaced `description.identifier`.
 4. Identifiers are unique inside each quality tier (root and every subpack).
 5. Every identifier a client biome points at resolves to a file in the pack
    (fog, atmosphere, colour grading, lighting, water, cubemap).
 6. Texture sets: exactly one of normal|heightmap, exactly one of
    metalness_emissive_roughness|..._subsurface, and each referenced layer
    exists on disk with a supported extension.
 7. The caustics sheet is a vertically stacked strip of square frames and is
    declared in textures_list.json.
 8. Numeric ranges published for minecraft:water_settings.
 9. Lighting: RGB triple / six-digit hex colours only (RGBA was dropped in
    1.21.60), ambient illuminance 0-5 lux, sky intensity 0.1-1.0.
10. Empty mip levels and "empty" TGA companions are flagged (a zero-byte
    MERS layer makes Minecraft drop the whole texture set with CONTENT_ERROR).
11. Values that must be identical across every file of a pack (tone mapping
    operator, orbital_offset_degrees, caustics parameters, waves.enabled) -
    mixing them breaks biome transitions.
12. Keyframes: every anchor parses as a float inside 0..1.
13. A per-tier performance budget: wave octaves, caustics, shadow style/texel,
    dynamic point-light count, unique light colours, normal vs heightmap maps.

Usage
-----
    python tools/validate_pack.py                 # human summary + build/validation-report.md
    python tools/validate_pack.py --strict        # warnings also fail the run
    python tools/validate_pack.py --quiet         # only the exit code
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict

UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                     r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
HEX6_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
HEX8_RE = re.compile(r"^#[0-9a-fA-F]{8}$")
NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?$")

TEXTURE_EXTS = (".tga", ".png", ".jpg", ".jpeg")

# schema -> (root object key, documented format_version floor)
SCHEMAS = {
    "shadows": ("minecraft:shadow_settings", (1, 21, 80)),
    "water": ("minecraft:water_settings", (1, 26, 0)),
    "cubemap": ("minecraft:cubemap_settings", (1, 21, 130)),
    "atmosphere": ("minecraft:atmosphere_settings", (1, 21, 40)),
    "lighting": ("minecraft:lighting_settings", (1, 21, 40)),
    "color_grading": ("minecraft:color_grading_settings", (1, 21, 90)),
    "local_lighting": ("minecraft:local_light_settings", (1, 21, 120)),
    "fog": ("minecraft:fog_settings", (1, 21, 0)),
    "client_biome": ("minecraft:client_biome", (1, 21, 40)),
    "pbr": ("minecraft:pbr_fallback_settings", (1, 21, 40)),
    "texture_set": ("minecraft:texture_set", (1, 16, 100)),
}

# Root objects whose documented schema carries no description/identifier:
# shadows and the pbr fallbacks are a single global block, and local lighting
# is a flat map of emitters whose keys are the block identifiers themselves.
DESCRIPTIONLESS = {"shadows", "pbr", "local_lighting"}

# The engine floor that a pack claiming the pbr capability must meet.
PBR_ENGINE_FLOOR = (1, 21, 120)

WATER_RANGES = {
    ("particle_concentrations", "cdom"): (0.0, 15.0),
    ("particle_concentrations", "chlorophyll"): (0.0, 10.0),
    ("particle_concentrations", "suspended_sediment"): (0.0, 300.0),
    ("waves", "depth"): (0.0, 3.0),
    ("waves", "direction_increment"): (0.0, 360.0),
    ("waves", "frequency"): (0.01, 3.0),
    ("waves", "frequency_scaling"): (0.0, 2.0),
    ("waves", "mix"): (0.0, 1.0),
    ("waves", "octaves"): (1, 30),
    ("waves", "pull"): (-1.0, 1.0),
    ("waves", "sampleWidth"): (0.01, 1.0),
    ("waves", "shape"): (1.0, 10.0),
    ("waves", "speed"): (0.01, 10.0),
    ("waves", "speed_scaling"): (0.0, 2.0),
    ("caustics", "frame_length"): (0.01, 5.0),
    ("caustics", "power"): (1, 6),
    ("caustics", "scale"): (0.1, 5.0),
}

LIGHT_TYPES = {"static_light", "point_light"}

# Documentation guidance: reusing a handful of light colours is cheaper than
# giving every emitter its own colour.
LIGHT_PALETTE_SOFT_LIMIT = 12


def vtuple(value):
    """Normalise any Bedrock version form to a 3-tuple, or None."""
    if isinstance(value, str):
        parts = re.findall(r"\d+", value)
    elif isinstance(value, (list, tuple)):
        parts = [str(p) for p in value]
    elif isinstance(value, (int, float)):
        parts = [str(int(value))]
    else:
        return None
    if not parts:
        return None
    try:
        nums = [int(p) for p in parts[:3]]
    except ValueError:
        return None
    return tuple(nums) + (0,) * (3 - len(nums))


def fmt_v(v):
    return ".".join(str(n) for n in v)


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def keyframe_keys(node):
    """Return the float keys if `node` looks like a keyframed object."""
    if not isinstance(node, dict) or not node:
        return None
    keys = []
    for raw in node.keys():
        if not NUMBER_RE.match(str(raw)):
            return None
        keys.append(float(raw))
    return keys


class Report(object):
    def __init__(self):
        self.errors = []
        self.warnings = []
        self.notes = []

    def error(self, where, message):
        self.errors.append((where, message))

    def warn(self, where, message):
        self.warnings.append((where, message))

    def note(self, where, message):
        self.notes.append((where, message))

    def ok(self):
        return not self.errors


class Validator(object):
    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.report = Report()
        self.files = []                 # every path relative to root, '/'-separated
        self.json_cache = {}
        self.types = defaultdict(dict)  # schema type -> {tier: {identifier: path}}
        self.texture_index = defaultdict(list)
        self.tiers = ["root"]
        self.manifest = None

    # -- loading ---------------------------------------------------------
    def walk(self):
        skip = {"build", "dist", ".git", ".github", "tools", "__pycache__"}
        for base, dirs, names in os.walk(self.root):
            dirs[:] = sorted(d for d in dirs if d not in skip)
            for name in sorted(names):
                full = os.path.join(base, name)
                rel = os.path.relpath(full, self.root).replace(os.sep, "/")
                self.files.append(rel)
        for rel in self.files:
            lower = rel.lower()
            for ext in TEXTURE_EXTS:
                if lower.endswith(ext):
                    self.texture_index[os.path.splitext(lower)[0]].append(rel)
                    break

    def load(self, rel):
        if rel in self.json_cache:
            return self.json_cache[rel]
        full = os.path.join(self.root, rel)
        try:
            with open(full, "r", encoding="utf-8-sig") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as exc:
            self.report.error(rel, "not valid JSON: %s" % exc)
            data = None
        self.json_cache[rel] = data
        return data

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def tier_of(rel):
        """root or the subpack a path belongs to."""
        parts = rel.split("/")
        if len(parts) > 2 and parts[0] == "subpacks":
            return parts[1]
        return "root"

    @staticmethod
    def kind_of(rel):
        """Which schema a path uses (None when it is not a schema file)."""
        parts = rel.split("/")
        if len(parts) > 2 and parts[0] == "subpacks":
            parts = parts[2:]
        if not parts:
            return None
        head = parts[0]
        if head == "shadows":
            return "shadows"
        if head == "water":
            return "water"
        if head == "cubemaps":
            return "cubemap"
        if head == "atmospherics":
            return "atmosphere"
        if head == "lighting":
            return "lighting"
        if head == "color_grading":
            return "color_grading"
        if head == "local_lighting":
            return "local_lighting"
        if head == "fogs":
            return "fog"
        if head == "biomes":
            return "client_biome"
        if head == "pbr":
            return "pbr"
        if head == "textures" and rel.endswith(".texture_set.json"):
            return "texture_set"
        return None

    def resolve_texture(self, ref, anchor_dir):
        """Find a texture layer by base name.

        A subpack overrides only the texture *set*, not the images, so a set
        under `subpacks/<tier>/textures/blocks/` legitimately points at layers
        that live in the root `textures/blocks/`. Both anchors are tried before
        a last-resort search by file name.
        """
        name = str(ref).replace("\\", "/").strip("/")
        name = re.sub(r"\.(png|tga|jpe?g)$", "", name, flags=re.I)
        if name.lower().startswith("textures/"):
            name = name[len("textures/"):]

        anchors = []
        if anchor_dir:
            anchors.append(anchor_dir)
            parts = anchor_dir.split("/")
            if len(parts) > 2 and parts[0] == "subpacks":
                anchors.append("/".join(parts[2:]))
            root_anchor = anchor_dir.split("textures/")[-1]
            if root_anchor and root_anchor != anchor_dir:
                anchors.append("textures/" + root_anchor)
        anchors.append("")
        anchors.append("textures")
        anchors.append("textures/blocks")

        for anchor in anchors:
            prefix = (anchor.rstrip("/") + "/") if anchor else ""
            candidate = (prefix + name).lower()
            if candidate in self.texture_index:
                return self.texture_index[candidate][0]

        base = name.split("/")[-1].lower()
        for stem in sorted(self.texture_index):
            if stem.split("/")[-1] == base:
                return self.texture_index[stem][0]
        return None

    # -- checks ----------------------------------------------------------
    def check_manifest(self):
        rel = "manifest.json"
        if rel not in self.files:
            self.report.error(rel, "missing")
            return
        data = self.load(rel)
        if not isinstance(data, dict):
            return
        self.manifest = data

        header = data.get("header") or {}
        for field in ("name", "description", "uuid"):
            if not header.get(field):
                self.report.error(rel, "header.%s is missing" % field)
        if header.get("uuid") and not UUID_RE.match(str(header["uuid"])):
            self.report.error(rel, "header.uuid is not a UUID")
        header_version = vtuple(header.get("version"))
        if header_version is None:
            self.report.error(rel, "header.version must be a 3-part version")
        engine_floor = vtuple(header.get("min_engine_version"))
        if engine_floor is None:
            self.report.error(rel, "header.min_engine_version is missing")

        modules = data.get("modules") or []
        if not modules:
            self.report.error(rel, "no modules declared")
        for index, module in enumerate(modules):
            if module.get("type") != "resources":
                self.report.error(rel, "module %d is not a resources module" % index)
            if not UUID_RE.match(str(module.get("uuid", ""))):
                self.report.error(rel, "module %d uuid is not a UUID" % index)

        capabilities = data.get("capabilities") or []
        if "pbr" not in capabilities:
            self.report.warn(rel, "capabilities does not list 'pbr': Vibrant "
                                   "Visuals will not load the PBR layers")
        elif engine_floor and engine_floor < PBR_ENGINE_FLOOR:
            self.report.error(rel, "min_engine_version %s is below %s, the floor "
                                   "for the pbr capability"
                              % (fmt_v(engine_floor), fmt_v(PBR_ENGINE_FLOOR)))

        tiers = set()
        for pack in data.get("subpacks") or []:
            folder = pack.get("folder_name")
            if not folder:
                self.report.error(rel, "subpack without folder_name")
                continue
            tiers.add(folder)
            if not os.path.isdir(os.path.join(self.root, "subpacks", folder)):
                self.report.error(rel, "subpack folder 'subpacks/%s' does not exist" % folder)
            tier = pack.get("memory_tier")
            if not isinstance(tier, int):
                self.report.error(rel, "subpack '%s' memory_tier must be an integer" % folder)
        seen = {}
        for pack in data.get("subpacks") or []:
            tier = pack.get("memory_tier")
            if not isinstance(tier, int):
                continue
            if tier in seen:
                self.report.error(rel, "memory_tier %d used by both '%s' and '%s'"
                                  % (tier, seen[tier], pack.get("folder_name")))
            seen[tier] = pack.get("folder_name")
        self.tiers = ["root"] + sorted(tiers)

    def check_schemas(self):
        for rel in self.files:
            if not rel.lower().endswith(".json"):
                continue
            kind = self.kind_of(rel)
            if kind is None:
                self.load(rel)  # still catches JSON that does not parse
                continue
            data = self.load(rel)
            if not isinstance(data, dict):
                if data is not None:
                    self.report.error(rel, "root value is not an object")
                continue
            root_key, floor = SCHEMAS[kind]
            if root_key not in data:
                self.report.error(rel, "missing root object '%s'" % root_key)
                continue
            version = vtuple(data.get("format_version"))
            if version is None:
                self.report.error(rel, "format_version is missing or unparsable")
            elif version < floor:
                self.report.error(rel, "format_version %s is below the %s floor %s"
                                  % (fmt_v(version), kind, fmt_v(floor)))

            body = data.get(root_key)
            if not isinstance(body, dict):
                self.report.error(rel, "'%s' is not an object" % root_key)
                continue

            identifier = None
            description = body.get("description")
            if isinstance(description, dict):
                identifier = description.get("identifier")
            if kind in DESCRIPTIONLESS:
                identifier = None
            elif kind != "texture_set":
                if not identifier:
                    self.report.error(rel, "description.identifier is missing")
                elif ":" not in str(identifier):
                    self.report.error(rel, "identifier '%s' has no namespace" % identifier)
                elif not re.match(r"^[a-z0-9_.-]+:[a-z0-9_.-]+$", str(identifier)):
                    self.report.warn(rel, "identifier '%s' uses unexpected characters"
                                     % identifier)
            if identifier:
                tier = self.tier_of(rel)
                bucket = self.types[kind].setdefault(tier, {})
                key = str(identifier).lower()
                if key in bucket:
                    self.report.error(rel, "identifier '%s' already defined by %s "
                                           "(same tier '%s')"
                                      % (identifier, bucket[key], tier))
                else:
                    bucket[key] = rel

    def check_references(self):
        key_map = {
            "minecraft:fog_appearance": ("fog_identifier", "fog"),
            "minecraft:atmosphere_identifier": ("atmosphere_identifier", "atmosphere"),
            "minecraft:color_grading_identifier": ("color_grading_identifier", "color_grading"),
            "minecraft:lighting_identifier": ("lighting_identifier", "lighting"),
            "minecraft:water_identifier": ("water_identifier", "water"),
            "minecraft:cubemap_identifier": ("cubemap_identifier", "cubemap"),
        }
        available = {}
        for kind, tiers in self.types.items():
            ids = set()
            for bucket in tiers.values():
                ids.update(bucket.keys())
            available[kind] = ids

        for rel in self.files:
            if self.kind_of(rel) != "client_biome":
                continue
            data = self.load(rel)
            if not isinstance(data, dict):
                continue
            body = data.get("minecraft:client_biome") or {}
            components = body.get("components") or {}
            for component, (field, kind) in key_map.items():
                block = components.get(component)
                if not isinstance(block, dict):
                    continue
                ref = block.get(field)
                if not ref:
                    self.report.warn(rel, "%s has no %s" % (component, field))
                    continue
                if str(ref).lower() not in available.get(kind, set()):
                    self.report.error(rel, "%s points at '%s', which this pack does "
                                           "not define" % (component, ref))

        # legacy biomes_client.json
        if "biomes_client.json" in self.files:
            data = self.load("biomes_client.json")
            if isinstance(data, dict):
                for biome, block in (data.get("biomes") or {}).items():
                    if not isinstance(block, dict):
                        continue
                    ref = block.get("fog_identifier")
                    if ref and str(ref).lower() not in available.get("fog", set()):
                        self.report.error("biomes_client.json",
                                          "biome '%s' points at '%s', which this "
                                          "pack does not define" % (biome, ref))

        # orphans are dead weight, not breakage
        referenced = set()
        for rel in self.files:
            if self.kind_of(rel) != "client_biome" and rel != "biomes_client.json":
                continue
            data = self.load(rel)
            if not isinstance(data, dict):
                continue
            text = json.dumps(data)
            for ref in set(re.findall(r'"aurora:[a-z0-9_]+"', text)):
                referenced.add(ref.strip('"').lower())
        for rel in self.files:
            if self.kind_of(rel) != "fog":
                continue
            data = self.load(rel)
            ident = (((data or {}).get("minecraft:fog_settings") or {})
                     .get("description") or {}).get("identifier")
            if ident and str(ident).lower() not in referenced:
                self.report.warn(rel, "fog '%s' is defined but no biome uses it" % ident)

    def check_texture_sets(self):
        for rel in self.files:
            if self.kind_of(rel) != "texture_set":
                continue
            data = self.load(rel)
            if not isinstance(data, dict):
                continue
            body = data.get("minecraft:texture_set") or {}
            anchor = os.path.dirname(rel)
            layers = {}
            for layer in ("color", "normal", "heightmap",
                          "metalness_emissive_roughness",
                          "metalness_emissive_roughness_subsurface"):
                if layer in body:
                    layers[layer] = body[layer]

            if "color" not in layers:
                self.report.error(rel, "no 'color' layer: Minecraft logs "
                                       "CONTENT_ERROR and drops the set")
            if "normal" in layers and "heightmap" in layers:
                self.report.error(rel, "defines both 'normal' and 'heightmap'; "
                                       "they are mutually exclusive")
            if ("metalness_emissive_roughness" in layers
                    and "metalness_emissive_roughness_subsurface" in layers):
                self.report.error(rel, "defines both MER and MERS; they are "
                                       "mutually exclusive")
            for layer, value in layers.items():
                if layer == "color" and isinstance(value, list):
                    continue
                if isinstance(value, list):
                    if layer.startswith("metalness"):
                        self.report.warn(rel, "'%s' is a uniform value: one "
                                              "metal/rough pair for the whole block. "
                                              "Acceptable for painted metal and glass, "
                                              "but an image is what keeps highlights "
                                              "stable under TAAU" % layer)
                    else:
                        self.report.error(rel, "'%s' must be a texture reference, "
                                               "not an array" % layer)
                    continue
                if not isinstance(value, str):
                    self.report.error(rel, "'%s' must be a string" % layer)
                    continue
                found = self.resolve_texture(value, anchor)
                if found is None:
                    self.report.error(rel, "'%s' references '%s', which does not "
                                           "exist next to the set" % (layer, value))
                    continue
                full = os.path.join(self.root, found)
                is_error, detail = image_problem(full)
                if detail:
                    message = "'%s' resolves to '%s' (%d bytes) %s" % (
                        layer, found, os.path.getsize(full), detail)
                    if is_error:
                        self.report.error(rel, message)
                    else:
                        self.report.warn(rel, message)
                if layer == "metalness_emissive_roughness_subsurface" and \
                        found.lower().endswith(".tga") is False:
                    self.report.warn(rel, "MERS layer '%s' is not a .tga; 4-channel "
                                          "PNG is accepted but .tga is the documented "
                                          "format" % found)

    def check_caustics(self):
        declared = []
        if "textures/textures_list.json" in self.files:
            data = self.load("textures/textures_list.json")
            if isinstance(data, list):
                declared = [str(entry).lower() for entry in data]
        elif os.path.isdir(os.path.join(self.root, "textures")):
            self.report.warn("textures/textures_list.json",
                             "missing: caustics and atlas textures must be declared")

        for rel in self.files:
            if self.kind_of(rel) != "water":
                continue
            data = self.load(rel)
            if not isinstance(data, dict):
                continue
            caustics = ((data.get("minecraft:water_settings") or {})
                        .get("caustics") or {})
            texture = caustics.get("texture")
            if not texture:
                continue
            ref = str(texture).lower().rstrip("/")
            ref = re.sub(r"\.(png|tga|jpe?g)$", "", ref)
            found = None
            for candidate in (ref, "textures/" + ref):
                if candidate in self.texture_index:
                    found = self.texture_index[candidate][0]
                    break
            if found is None:
                self.report.error(rel, "caustics texture '%s' does not exist" % texture)
                continue
            if ref not in declared and ("textures/" + ref) not in declared:
                self.report.error(rel, "caustics texture '%s' is not declared in "
                                       "textures/textures_list.json" % texture)
            size = png_size(os.path.join(self.root, found))
            if size is None:
                self.report.warn(rel, "caustics texture '%s' is not a readable PNG; "
                                      "frames/width layout could not be verified" % found)
            else:
                width, height = size
                if width <= 0 or height % width != 0:
                    self.report.error(rel, "caustics '%s' is %dx%d: height must be a "
                                           "multiple of width (frames stack "
                                           "vertically)" % (found, width, height))
                elif height // width < 2:
                    self.report.warn(rel, "caustics '%s' holds a single frame (%dx%d)"
                                     % (found, width, height))

    def check_water_ranges(self):
        for rel in self.files:
            if self.kind_of(rel) != "water":
                continue
            data = self.load(rel)
            if not isinstance(data, dict):
                continue
            body = data.get("minecraft:water_settings") or {}
            for (section, field), (low, high) in WATER_RANGES.items():
                block = body.get(section)
                if not isinstance(block, dict) or field not in block:
                    continue
                value = block[field]
                if not is_number(value):
                    self.report.error(rel, "%s.%s is not a number" % (section, field))
                    continue
                if value < low or value > high:
                    self.report.error(rel, "%s.%s = %s is outside the documented "
                                           "range %s-%s"
                                      % (section, field, value, low, high))
                if field == "octaves" and float(value) != int(value):
                    self.report.error(rel, "waves.octaves must be an integer")

    def check_water_clarity(self):
        """The two failure modes seen on device: a blue wall and vanishing caustics.

        1. A short `water.fog_end` (or the volumetric water medium being dense)
           turns the volume opaque within a few blocks, so the player sees a flat
           colour rather than the seabed. 32 blocks is the floor for legibility.
        2. `caustics.scale` multiplies the tiling of the caustic sheet. The higher
           it goes the finer the pattern, and a fine pattern of thin bright lines
           is exactly what a temporal upscaler averages away, which reads on
           screen as caustics that flash once and disappear.
        """
        MIN_WATER_FOG_END = 32.0
        COARSE_CAUSTICS_SCALE = 1.5

        for rel in self.files:
            if self.kind_of(rel) != "fog":
                continue
            data = self.load(rel)
            if not isinstance(data, dict):
                continue
            body = data.get("minecraft:fog_settings") or {}
            water = (body.get("distance") or {}).get("water")
            if isinstance(water, dict):
                end = water.get("fog_end")
                start = water.get("fog_start")
                if is_number(end) and water.get("render_distance_type") == "fixed":
                    if float(end) < MIN_WATER_FOG_END:
                        self.report.error(
                            rel, "water fog_end %.1f is under %.0f blocks: the volume "
                                 "goes opaque at arm's length" % (float(end), MIN_WATER_FOG_END))
                if is_number(start) and is_number(end) and float(start) >= float(end):
                    self.report.error(rel, "water fog_start %.1f is not below fog_end %.1f"
                                      % (float(start), float(end)))
                transition = water.get("transition_fog")
                if isinstance(transition, dict):
                    slowest = transition.get("max_seconds")
                    lowest = transition.get("min_percent")
                    if is_number(slowest) and float(slowest) > 20:
                        self.report.warn(
                            rel, "water transition max_seconds %.0f is long enough that "
                                 "entering water reads as a fade from opaque"
                                 % float(slowest))
                    if is_number(lowest) and float(lowest) < 0.5:
                        self.report.warn(
                            rel, "water transition starts at %.2f of target, so a dive "
                                 "begins far denser than the biome's own water"
                                 % float(lowest))

            density = ((body.get("volumetric") or {}).get("density") or {}).get("water")
            if isinstance(density, dict):
                max_density = density.get("max_density")
                if is_number(max_density) and float(max_density) > 0.05:
                    self.report.warn(
                        rel, "volumetric water max_density %.3f is high; with the media "
                             "absorption in this file the volume closes within a few "
                             "blocks" % float(max_density))

        for rel in self.files:
            if self.kind_of(rel) != "water":
                continue
            data = self.load(rel)
            if not isinstance(data, dict):
                continue
            caustics = ((data.get("minecraft:water_settings") or {})
                        .get("caustics") or {})
            if not caustics.get("enabled"):
                continue
            scale = caustics.get("scale")
            power = caustics.get("power")
            if is_number(scale) and float(scale) > COARSE_CAUSTICS_SCALE:
                self.report.warn(
                    rel, "caustics scale %.2f tiles the sheet finely; thin bright lines "
                         "alias away under TAAU and the caustics appear to blink"
                         % float(scale))
            if is_number(power) and float(power) < 2:
                self.report.note(
                    rel, "caustics power %.0f is faint; raise it so the pattern survives "
                         "minification" % float(power))

    def check_lighting(self):
        for rel in self.files:
            kind = self.kind_of(rel)
            if kind not in ("lighting", "local_lighting"):
                continue
            data = self.load(rel)
            if not isinstance(data, dict):
                continue
            if kind == "lighting":
                body = data.get("minecraft:lighting_settings") or {}
                self._check_colors(rel, body.get("directional_lights") or {}, "directional_lights")
                ambient = body.get("ambient") or {}
                self._check_range(rel, ambient.get("illuminance"), 0.0, 5.0,
                                  "ambient.illuminance")
                self._check_colors(rel, ambient.get("color") or {}, "ambient.color")
                sky = body.get("sky") or {}
                self._check_range(rel, sky.get("intensity"), 0.1, 1.0, "sky.intensity")
                flashing = (body.get("directional_lights") or {}).get("flash")
                if isinstance(flashing, dict):
                    self._check_colors(rel, {"flash": flashing.get("color")}, "flash.color")
            else:
                body = data.get("minecraft:local_light_settings") or {}
                colours = {}
                point_lights = 0
                for block, block_data in body.items():
                    if not isinstance(block_data, dict):
                        continue
                    light_type = block_data.get("light_type")
                    if light_type is not None and light_type not in LIGHT_TYPES:
                        self.report.error(rel, "%s.light_type '%s' is not one of %s"
                                          % (block, light_type, sorted(LIGHT_TYPES)))
                    if light_type == "point_light":
                        point_lights += 1
                    colour = block_data.get("light_color")
                    if colour is None:
                        continue
                    if not isinstance(colour, str):
                        self.report.error(rel, "%s.light_color must be a hex string" % block)
                        continue
                    if HEX8_RE.match(colour):
                        self.report.error(rel, "%s.light_color '%s' is 8 digits; "
                                               "RGBA was removed in 1.21.60, use "
                                               "6 digits" % (block, colour))
                    elif not HEX6_RE.match(colour):
                        self.report.error(rel, "%s.light_color '%s' is not #RRGGBB"
                                          % (block, colour))
                    else:
                        colours.setdefault(colour.lower(), []).append(block)
                unique = len(colours)
                if unique > LIGHT_PALETTE_SOFT_LIMIT:
                    self.report.warn(rel, "%d unique light colours across %d emitters; "
                                          "Microsoft recommends reusing a few colours "
                                          "for performance"
                                     % (unique, len(body)))
                self.report.note(rel, "%d emitters, %d point lights, %d unique colours"
                                 % (len(body), point_lights, unique))

        if any(rel.endswith("point_lights/global.json") for rel in self.files):
            self.report.warn("point_lights/global.json",
                             "deprecated at 1.21.120 and removed in later previews; "
                             "use local_lighting/local_lighting.json")

    def _check_colors(self, rel, node, label):
        if not isinstance(node, dict):
            return
        for key, value in node.items():
            if isinstance(value, str) and value.startswith("#"):
                if HEX8_RE.match(value):
                    self.report.error(rel, "%s['%s'] is 8-digit hex; RGBA was removed "
                                           "in 1.21.60" % (label, key))
                elif not HEX6_RE.match(value):
                    self.report.error(rel, "%s['%s'] '%s' is not #RRGGBB" % (label, key, value))
            elif isinstance(value, dict):
                self._check_colors(rel, value, label + "." + str(key))
            elif isinstance(value, list):
                if len(value) == 4:
                    self.report.error(rel, "%s['%s'] has 4 components; sun/moon colours "
                                           "became RGB in 1.21.60" % (label, key))
                elif len(value) != 3:
                    self.report.error(rel, "%s['%s'] must be an RGB triple" % (label, key))
                elif not all(is_number(c) for c in value):
                    self.report.error(rel, "%s['%s'] must contain numbers" % (label, key))
                else:
                    for component in value:
                        if component < 0 or component > 255:
                            self.report.error(rel, "%s['%s'] colour component %s is "
                                                   "outside 0-255" % (label, key, component))

    def _check_range(self, rel, value, low, high, label):
        if value is None:
            return
        if is_number(value):
            if value < low or value > high:
                self.report.error(rel, "%s = %s is outside the documented range %s-%s"
                                  % (label, value, low, high))
            return
        if isinstance(value, dict):
            for key, item in value.items():
                if is_number(item) and (item < low or item > high):
                    self.report.error(rel, "%s['%s'] = %s is outside the documented "
                                           "range %s-%s" % (label, key, item, low, high))
            return
        self.report.error(rel, "%s must be a number or a keyframed object" % label)

    def check_keyframes(self):
        for rel in self.files:
            if not rel.lower().endswith(".json"):
                continue
            data = self.load(rel)
            if data is None:
                continue
            stack = [("", data)]
            while stack:
                path, node = stack.pop()
                keys = keyframe_keys(node)
                if keys is not None:
                    for key in keys:
                        if key < 0.0 or key > 1.0:
                            self.report.error(rel, "keyframe '%s' at %s is outside 0..1"
                                              % (key, path or "<root>"))
                    if len(keys) < 2:
                        self.report.warn(rel, "keyframed block at %s has a single anchor"
                                         % (path or "<root>"))
                    continue
                if isinstance(node, dict):
                    for key, value in node.items():
                        if isinstance(value, (dict, list)):
                            stack.append((path + "/" + str(key), value))
                elif isinstance(node, list):
                    for index, value in enumerate(node):
                        if isinstance(value, dict):
                            stack.append((path + "/%d" % index, value))

    def check_blendables(self):
        def per_tier(kind, extract, label, severity="error"):
            seen = {}
            for rel in self.files:
                if self.kind_of(rel) != kind:
                    continue
                data = self.load(rel)
                if not isinstance(data, dict):
                    continue
                value = extract(data)
                if value is None:
                    continue
                tier = self.tier_of(rel)
                key = json.dumps(value, sort_keys=True)
                seen.setdefault(tier, {}).setdefault(key, []).append(rel)
            for tier, groups in seen.items():
                if len(groups) > 1:
                    detail = "; ".join("%s in %d files" % (k, len(v))
                                       for k, v in groups.items())
                    getattr(self.report, severity)(
                        "tier '%s'" % tier,
                        "%s is not identical across the pack (%s). Minecraft "
                        "documents it as non-blendable, so biome transitions "
                        "break when it differs." % (label, detail))

        per_tier("color_grading",
                 lambda d: ((d.get("minecraft:color_grading_settings") or {})
                            .get("tone_mapping") or {}).get("operator"),
                 "tone_mapping.operator")
        per_tier("lighting",
                 lambda d: ((d.get("minecraft:lighting_settings") or {})
                            .get("directional_lights") or {})
                           .get("orbital_offset_degrees"),
                 "orbital_offset_degrees", severity="warn")
        per_tier("water",
                 lambda d: ((d.get("minecraft:water_settings") or {}).get("caustics") or {}),
                 "caustics parameters", severity="warn")
        per_tier("water",
                 lambda d: (((d.get("minecraft:water_settings") or {}).get("waves") or {})
                            .get("enabled")),
                 "waves.enabled", severity="warn")

    def check_junk(self):
        for rel in self.files:
            base = os.path.basename(rel).lower()
            if base in (".ds_store", "thumbs.db") or base.endswith("~"):
                self.report.warn(rel, "editor/OS junk file is shipped in the pack")
            if base.endswith(".mcpack") or base.endswith(".jar"):
                self.report.warn(rel, "archive is shipped inside the pack source tree")

    # -- budget ----------------------------------------------------------
    def effective(self, tier, kind):
        """Files of a kind that actually load for a tier (subpack wins)."""
        chosen = {}
        for rel in self.files:
            if self.kind_of(rel) != kind:
                continue
            owner = self.tier_of(rel)
            if owner not in ("root", tier):
                continue
            name = rel.split("subpacks/")[-1] if owner != "root" else rel
            name = name.split("/", 1)[-1] if owner != "root" else rel
            key = os.path.basename(name)
            if owner == tier or key not in chosen:
                chosen[key] = rel
        return list(chosen.values())

    def budget_row(self, tier):
        row = {"tier": tier}

        waves = caustics = None
        for rel in self.effective(tier, "water"):
            data = self.load(rel)
            if not isinstance(data, dict):
                continue
            body = data.get("minecraft:water_settings") or {}
            block = body.get("waves") or {}
            if isinstance(block.get("octaves"), int):
                waves = max(waves or 0, block["octaves"])
            caust = (body.get("caustics") or {}).get("enabled")
            caustics = bool(caustics) or bool(caust)
        row["waves_octaves"] = waves
        row["caustics"] = caustics

        style = texel = None
        for rel in self.effective(tier, "shadows"):
            data = self.load(rel)
            if not isinstance(data, dict):
                continue
            body = data.get("minecraft:shadow_settings") or {}
            style = body.get("shadow_style", style)
            texel = body.get("texel_size", texel)
        row["shadow_style"] = style
        row["texel_size"] = texel

        point = unique = 0
        for rel in self.effective(tier, "local_lighting"):
            data = self.load(rel)
            if not isinstance(data, dict):
                continue
            body = data.get("minecraft:local_light_settings") or {}
            colours = set()
            for block in body.values():
                if not isinstance(block, dict):
                    continue
                if block.get("light_type") == "point_light":
                    point += 1
                if isinstance(block.get("light_color"), str):
                    colours.add(block["light_color"].lower())
            unique = max(unique, len(colours))
        row["point_lights"] = point
        row["unique_light_colours"] = unique

        maps = {"normal": 0, "heightmap": 0}
        for rel in self.effective(tier, "texture_set"):
            data = self.load(rel)
            if not isinstance(data, dict):
                continue
            body = data.get("minecraft:texture_set") or {}
            if "normal" in body:
                maps["normal"] += 1
            if "heightmap" in body:
                maps["heightmap"] += 1
        row["maps_normal"] = maps["normal"]
        row["maps_heightmap"] = maps["heightmap"]
        return row

    # -- driver ----------------------------------------------------------
    def run(self):
        self.walk()
        self.check_manifest()
        self.check_schemas()
        self.check_references()
        self.check_texture_sets()
        self.check_caustics()
        self.check_water_ranges()
        self.check_water_clarity()
        self.check_lighting()
        self.check_keyframes()
        self.check_blendables()
        self.check_junk()
        return self.report


def png_size(path):
    try:
        with open(path, "rb") as handle:
            head = handle.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[1:4] != b"PNG":
        return None
    width = int.from_bytes(head[16:20], "big")
    height = int.from_bytes(head[20:24], "big")
    return width, height


def image_problem(path):
    """Return (is_error, message) for an image that cannot carry a layer.

    A blanket byte-count used to flag 1x1 layers that are perfectly valid
    (a 1x1 RGBA TGA is 18 header bytes + 4 pixels + a 26-byte footer = 48
    bytes), so the size test is per format and the header is read when it can
    be: an empty or truncated companion image is what makes Minecraft drop a
    whole texture set, and a header that names no pixels is worth a warning.
    """
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as handle:
            head = handle.read(26)
    except OSError as exc:
        return True, "cannot be read: %s" % exc

    lower = path.lower()
    if lower.endswith(".png"):
        if size < 33:
            return True, "is smaller than a 1x1 PNG, so the layer is empty"
        if head[1:4] != b"PNG":
            return False, "does not start with a PNG signature"
        width = int.from_bytes(head[16:20], "big")
        height = int.from_bytes(head[20:24], "big")
        if width == 0 or height == 0:
            return False, "declares a %dx%d image" % (width, height)
        return False, None

    if lower.endswith(".tga"):
        if size < 22:
            return True, "is smaller than a 1x1 TGA, so the layer is empty"
        image_type = head[2]
        if image_type not in (2, 3, 10, 11):
            return False, ("is not a TGA image (header type %d); the engine may "
                           "log CONTENT_ERROR for this set" % image_type)
        width = int.from_bytes(head[12:14], "little")
        height = int.from_bytes(head[14:16], "little")
        if width == 0 or height == 0:
            return False, "declares a %dx%d image" % (width, height)
        return False, None

    if size < 64:
        return True, "is too small to be a texture layer"
    return False, None


def render(report, validator, strict):
    lines = []
    lines.append("# Aurora Natural Visuals - validation report")
    lines.append("")
    lines.append("Generated by `tools/validate_pack.py`.")
    lines.append("")
    lines.append("| result | count |")
    lines.append("| --- | --- |")
    lines.append("| errors | %d |" % len(report.errors))
    lines.append("| warnings | %d |" % len(report.warnings))
    lines.append("| notes | %d |" % len(report.notes))
    lines.append("")

    for title, bucket in (("Errors", report.errors),
                          ("Warnings", report.warnings),
                          ("Notes", report.notes)):
        if not bucket:
            continue
        lines.append("## %s" % title)
        lines.append("")
        for where, message in bucket:
            lines.append("- `%s` - %s" % (where, message))
        lines.append("")

    if validator.manifest is not None:
        lines.append("## Performance budget")
        lines.append("")
        lines.append("| tier | waves | caustics | shadows | texel | point lights | "
                     "unique colours | normal maps | heightmaps |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for tier in validator.tiers:
            row = validator.budget_row(tier)
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                row["tier"],
                row["waves_octaves"] if row["waves_octaves"] is not None else "-",
                "on" if row["caustics"] else "off",
                row["shadow_style"] or "-",
                row["texel_size"] if row["texel_size"] is not None else "-",
                row["point_lights"],
                row["unique_light_colours"],
                row["maps_normal"],
                row["maps_heightmap"],
            ))
        lines.append("")
    lines.append("_strict mode: %s_" % ("on" if strict else "off"))
    lines.append("")
    return "\n".join(lines)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        help="path to the pack root (default: parent of tools/)")
    parser.add_argument("--out", default=None,
                        help="write the markdown report here (default: <pack>/build/validation-report.md)")
    parser.add_argument("--strict", action="store_true", help="treat warnings as failures")
    parser.add_argument("--quiet", action="store_true", help="print nothing but the exit code")
    args = parser.parse_args(argv)

    validator = Validator(args.pack)
    report = validator.run()

    markdown = render(report, validator, args.strict)
    out_path = args.out or os.path.join(validator.root, "build", "validation-report.md")
    try:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as handle:
            handle.write(markdown)
    except OSError as exc:
        if not args.quiet:
            print("could not write %s: %s" % (out_path, exc))

    if not args.quiet:
        for where, message in report.errors:
            print("ERROR   %-46s %s" % (where, message))
        for where, message in report.warnings:
            print("warning %-46s %s" % (where, message))
        for where, message in report.notes:
            print("note    %-46s %s" % (where, message))
        print("")
        # Repeat the errors as a block at the very end: in CI the log tail is
        # what a reader sees first, and the detailed lines scroll far above it.
        if report.errors:
            print("FAILED with %d error(s):" % len(report.errors))
            for where, message in report.errors:
                print("  %s - %s" % (where, message))
            print("")
        print("%d error(s), %d warning(s), %d file(s) scanned -> %s"
              % (len(report.errors), len(report.warnings), len(validator.files), out_path))

    if report.errors:
        return 1
    if args.strict and report.warnings:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
