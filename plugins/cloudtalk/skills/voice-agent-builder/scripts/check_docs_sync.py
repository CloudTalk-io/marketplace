#!/usr/bin/env python3
"""check_docs_sync.py — CI guard that schema.md, fields.json and validate_config.py still agree.

Three sources describe the same field set and would drift apart silently: the human table in
`schema.md` §2, the machine registry in `fields.json`, and the enums hardcoded in `validate_config.py`
(kept there so the validator stays self-contained). A field added to one but not the others turns into
either a false `unknown-field` ERROR on a valid config or a silent pass on an invalid one.

Checks:
  1. schema.md §2's field set and `authoring` column == fields.json `topLevel` paths and tiers.
     `skills` is the one allowed schema-only row: it is the container key for the skills section and
     has no `topLevel` entry (the validator patches it in via EXTRA_TOPLEVEL_KEYS).
  2. fields.json's `tone` enum == validate_config.TONE_PRESETS, and the `elevenLabsSettings`
     subFields paths == ELEVENLABS_SETTING_SHAPES keys / BACKGROUND_SOUND_FIELDS, its `enum` and `range`
     values == the validator's closed lists and number ranges == §3 rule 9's `∈` lists, and the
     `openaiSettings` subFields enums == OPENAI_SETTING_ENUMS == §12's `voice` and `reasoningEffort` lists,
     and its ranged subFields == OPENAI_SETTING_RANGES.
  3. The enums schema.md spells out in prose or tables == the ones the validator mirrors in code:
     §4.2's per-provider LLM matrix == ELEVENLABS_MODELS / DEEPGRAM_MODELS / OPENAI_MODELS; §4.3's language lists ==
     ELEVENLABS_LANGS / DEEPGRAM_LANGS; §12's per-model `reasoningEffort` table ==
     OPENAI_REASONING_EFFORTS_BY_MODEL;
     §4.4's premade voice IDs == KNOWN_VOICE_IDS; §11's tone labels == TONE_PRESETS and its verbosity
     values == VERBOSITIES; §7.1's scenario actions == SCENARIO_ACTIONS (and fields.json's
     `scenarioActions` rows).
  4. The transfer destinations and the allowed-values limits: fields.json's rule `destination` enum ==
     §6.1's `destination` ∈ line == TRANSFER_RULE_DESTINATIONS; §6.5's transferConfig enum ==
     TRANSFER_DESTINATIONS; §6.3's per-property, per-skill and per-value limits == the validator's
     MAX_ALLOWED_VALUES_* constants.

Not checked (so the README must not claim it): §4.2's legacy-alias list (prose gives examples, not the
whole map), the other skills sub-schema shapes, and every other threshold that lives only in the validator.

Stdlib only. Run: python3 scripts/check_docs_sync.py   (exit 0 = in sync, 1 = a mismatch)
"""

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
SCHEMA_PATH = os.path.join(SKILL_DIR, "schema.md")
FIELDS_PATH = os.path.join(SKILL_DIR, "fields.json")

sys.path.insert(0, HERE)
import validate_config as V  # noqa: E402

# `skills` is documented in the §2 table but carries no fields.json topLevel row.
SCHEMA_ONLY_FIELDS = {"skills"}
SECTION_2_RE = re.compile(r"^##\s+2\.")
NEXT_SECTION_RE = re.compile(r"^##\s")
TIER_NOISE_RE = re.compile(r"[`*()¹²³\s]")
ANY_HEADING_RE = re.compile(r"^#{2,4}\s")
SUPPORTED_MARK = "✅"


def section_2_lines(text):
    """The lines under the §2 heading, up to the next `## ` heading."""
    out, inside = [], False
    for line in text.splitlines():
        if SECTION_2_RE.match(line):
            inside = True
            continue
        if inside and NEXT_SECTION_RE.match(line):
            break
        if inside:
            out.append(line)
    return out


def parse_toplevel_table(text):
    """{field: authoring tier} from §2's pipe table. Returns {} when the table cannot be found."""
    rows = {}
    started = False
    for line in section_2_lines(text):
        stripped = line.strip()
        if not stripped.startswith("|"):
            if started:
                break                       # the table ended; later pipe text is not it
            continue
        started = True
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) < 2:
            continue
        field = cells[0].strip("` ")
        if not field or field.lower() == "field" or set(cells[0]) <= set("-: "):
            continue                        # header row / separator row
        rows[field] = TIER_NOISE_RE.sub("", cells[1]).lower()
    return rows


def section_lines(text, heading_re):
    """The lines under the first heading matching `heading_re`, up to the next heading."""
    out, inside = [], False
    for line in text.splitlines():
        if not inside:
            if heading_re.match(line):
                inside = True
            continue
        if ANY_HEADING_RE.match(line):
            break
        out.append(line)
    return out


def diff_lines(label, schema_set, fields_set):
    problems = []
    for missing in sorted(schema_set - fields_set):
        problems.append("%s: `%s` is in schema.md §2 but not in fields.json topLevel" % (label, missing))
    for extra in sorted(fields_set - schema_set):
        problems.append("%s: `%s` is in fields.json topLevel but not in schema.md §2" % (label, extra))
    return problems


def check_field_set(schema_rows, fields):
    problems = []
    if not schema_rows:
        return ["schema.md: could not parse the §2 top-level table (heading or pipe rows changed)"]
    toplevel = {f["path"]: f for f in fields.get("topLevel", [])}
    schema_fields = set(schema_rows) - SCHEMA_ONLY_FIELDS
    problems += diff_lines("field set", schema_fields, set(toplevel))
    for path in sorted(schema_fields & set(toplevel)):
        want = schema_rows[path]
        got = str(toplevel[path].get("authoring", "")).strip().lower()
        # `generate¹` and `(per-skill)` normalize to the bare tier; a real disagreement is a typo or a
        # deliberate reclassification that only landed in one file.
        if want != got:
            problems.append("authoring tier: `%s` is %r in schema.md §2 but %r in fields.json"
                            % (path, want, got))
    for path in sorted(SCHEMA_ONLY_FIELDS - set(schema_rows)):
        problems.append("field set: `%s` row disappeared from schema.md §2 — the validator still "
                        "patches it in via EXTRA_TOPLEVEL_KEYS" % path)
    return problems


def entry(fields, path):
    for f in fields.get("topLevel", []):
        if f.get("path") == path:
            return f
    return None


def parse_openai_setting_lists(schema_text):
    """§12 spells each enum as one bullet, `- **`key`** — ... `a`, `b` ...`, wrapped over several lines."""
    bullets, key = {}, None
    for line in section_lines(schema_text, re.compile(r"^##\s+12\.")):
        match = re.match(r"^-\s+\*\*`(\w+)`\*\*", line)
        if match:
            key = match.group(1)
            bullets[key] = line
        elif key and line.startswith("  "):
            bullets[key] += " " + line.strip()
        else:
            key = None
    lists = {}
    for key, text in bullets.items():
        run = re.search(r"`[a-z]+`(?:\s*[,|]\s*`[a-z]+`)+", text)
        if run:
            lists[key] = set(re.findall(r"`([a-z]+)`", run.group(0)))
    return lists


def check_enums(fields, schema_text):
    problems = []
    tone = entry(fields, "tone")
    if tone is None:
        problems.append("fields.json: no topLevel entry for `tone`")
    else:
        declared = set(tone.get("enum") or [])
        if declared != V.TONE_PRESETS:
            problems.append("tone enum: fields.json has %s, validate_config.TONE_PRESETS has %s"
                            % (sorted(declared), sorted(V.TONE_PRESETS)))

    oas = entry(fields, "openaiSettings")
    oas_subs = (oas or {}).get("subFields") or []
    declared_oas = {sub.get("path"): set(sub["enum"]) for sub in oas_subs if "enum" in sub}
    if declared_oas != V.OPENAI_SETTING_ENUMS:
        problems.append("openaiSettings subFields: fields.json has %s, validate_config.OPENAI_SETTING_ENUMS "
                        "has %s" % (declared_oas, V.OPENAI_SETTING_ENUMS))
    declared_oas_ranges = {sub.get("path"): tuple(sub["range"]) for sub in oas_subs if "range" in sub}
    if declared_oas_ranges != V.OPENAI_SETTING_RANGES:
        problems.append("openaiSettings ranges: fields.json has %s, validate_config.OPENAI_SETTING_RANGES "
                        "has %s" % (declared_oas_ranges, V.OPENAI_SETTING_RANGES))
    unshaped = sorted(sub.get("path") for sub in oas_subs if "enum" not in sub and "range" not in sub)
    if unshaped:
        problems.append("openaiSettings subFields without an enum or a range: %s" % unshaped)
    documented_oas = parse_openai_setting_lists(schema_text)
    for key in sorted(V.OPENAI_SETTING_ENUMS):
        if key not in documented_oas:
            problems.append("schema.md: could not parse the §12 `%s` list" % key)
        else:
            problems += compare("openaiSettings.%s" % key, documented_oas[key], V.OPENAI_SETTING_ENUMS[key],
                                "schema.md §12", "validate_config.OPENAI_SETTING_ENUMS")

    els = entry(fields, "elevenLabsSettings")
    if els is None:
        problems.append("fields.json: no topLevel entry for `elevenLabsSettings`")
        return problems
    paths = [s.get("path", "") for s in els.get("subFields") or []]
    if not paths:
        problems.append("fields.json: elevenLabsSettings has no subFields")
        return problems
    declared_top = {p.split(".", 1)[0] for p in paths}
    if declared_top != set(V.ELEVENLABS_SETTING_SHAPES):
        problems.append("elevenLabsSettings subFields: fields.json has %s, "
                        "validate_config.ELEVENLABS_SETTING_SHAPES has %s"
                        % (sorted(declared_top), sorted(V.ELEVENLABS_SETTING_SHAPES)))
    declared_bg = {p.split(".", 1)[1] for p in paths if p.startswith("backgroundSound.")}
    if declared_bg != set(V.BACKGROUND_SOUND_FIELDS):
        problems.append("backgroundSound subFields: fields.json has %s, "
                        "validate_config.BACKGROUND_SOUND_FIELDS has %s"
                        % (sorted(declared_bg), sorted(V.BACKGROUND_SOUND_FIELDS)))
    declared_shapes = {}
    for sub in els.get("subFields") or []:
        if "enum" in sub:
            declared_shapes[sub.get("path")] = set(sub["enum"])
        elif "range" in sub:
            declared_shapes[sub.get("path")] = tuple(sub["range"])
    problems += compare_shapes(declared_shapes, "fields.json")
    problems += compare_shapes(parse_rule_9_shapes(schema_text), "schema.md §3 rule 9")
    return problems


def elevenlabs_code_shapes():
    """Every elevenLabsSettings sub-field the validator holds to a closed list or a number range."""
    shapes = {k: v for k, v in V.ELEVENLABS_SETTING_SHAPES.items() if isinstance(v, (set, frozenset, tuple))}
    shapes["backgroundSound.preset"] = V.BACKGROUND_SOUND_PRESETS
    shapes["backgroundSound.volume"] = V.BACKGROUND_SOUND_VOLUME_RANGE
    return shapes


def compare_shapes(documented, where):
    problems = []
    code = elevenlabs_code_shapes()
    for path in sorted(set(code) | set(documented)):
        doc_shape, code_shape = documented.get(path), code.get(path)
        if isinstance(code_shape, frozenset):
            code_shape = set(code_shape)
        if doc_shape != code_shape:
            problems.append("elevenLabsSettings.%s: %s has %s, validate_config has %s"
                            % (path, where, fmt_shape(doc_shape), fmt_shape(code_shape)))
    return problems


def fmt_shape(shape):
    if shape is None:
        return "no enum or range"
    return sorted(shape) if isinstance(shape, set) else list(shape)


RULE_9_ENUM_RE = re.compile(r"`(?:elevenLabsSettings)?\.([\w.]+)` ∈ \{([^}]*)\}")
RULE_9_RANGE_RE = re.compile(r"`(?:elevenLabsSettings)?\.([\w.]+)` ∈ `\[([\d.]+),\s*([\d.]+)\]`")


def parse_rule_9_shapes(schema_text):
    """§3 rule 9 spells each elevenLabsSettings enum as `.key` ∈ {`a`,`b`} and each range as `.key` ∈ `[lo,hi]`."""
    rule = next((l for l in section_lines(schema_text, re.compile(r"^##\s+3\."))
                 if l.startswith("9. `elevenLabsSettings.")), "")
    shapes = {m.group(1): set(re.findall(r"`([^`]+)`", m.group(2))) for m in RULE_9_ENUM_RE.finditer(rule)}
    for m in RULE_9_RANGE_RE.finditer(rule):
        shapes[m.group(1)] = tuple(float(v) if "." in v else int(v) for v in m.group(2, 3))
    return shapes


def check_effort_table(schema_text):
    """§12's per-model `reasoningEffort` table == validate_config.OPENAI_REASONING_EFFORTS_BY_MODEL."""
    lines = schema_text.splitlines()
    start = next((i for i, l in enumerate(lines) if l.strip().startswith("| `llm` | Accepted `reasoningEffort`")), None)
    if start is None:
        return ["schema.md: could not find the §12 per-model reasoningEffort table"]
    every = V.OPENAI_SETTING_ENUMS["reasoningEffort"]
    documented, problems = {}, []
    for line in lines[start + 2:]:
        if not line.strip().startswith("|"):
            break
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        values = set(re.findall(r"`([^`]+)`", cells[1]))
        accepted = every - values if cells[1].startswith("every value but") else values
        for model in re.findall(r"`([^`]+)`", cells[0]):
            if not model.startswith("openai - "):
                problems.append("schema.md §12: `%s` is not an `openai - ` model" % model)
                continue
            name = model[len("openai - "):]
            if name in documented:
                problems.append("schema.md §12: `%s` is listed in more than one row" % model)
            documented[name] = accepted
    code = {m: set(a) for m, a in V.OPENAI_REASONING_EFFORTS_BY_MODEL.items()}
    problems += compare("reasoningEffort table models", set(documented), set(code),
                       "schema.md §12", "validate_config.OPENAI_REASONING_EFFORTS_BY_MODEL")
    for model in sorted(set(documented) & set(code)):
        problems += compare("reasoningEffort for %s" % model, documented[model], code[model],
                            "schema.md §12", "validate_config.OPENAI_REASONING_EFFORTS_BY_MODEL")
    return problems


def compare(label, doc_set, code_set, doc_where, code_where):
    if doc_set == code_set:
        return []
    problems = []
    for missing in sorted(doc_set - code_set):
        problems.append("%s: `%s` is in %s but not in %s" % (label, missing, doc_where, code_where))
    for extra in sorted(code_set - doc_set):
        problems.append("%s: `%s` is in %s but not in %s" % (label, extra, code_where, doc_where))
    return problems


def check_llm_matrix(schema_text):
    """§4.2's per-provider matrix: one row per canonical ID, a ✅ in the provider column that offers it."""
    el, dg, gl, seen_rows = set(), set(), set(), 0
    for line in section_lines(schema_text, re.compile(r"^###\s+4\.2")):
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) < 3 or set(cells[0]) <= set("-: "):
            continue
        model = cells[0].strip("` ")
        if not model or model.lower().startswith("canonical id"):
            continue                        # header row
        seen_rows += 1
        if SUPPORTED_MARK in cells[1]:
            el.add(model)
        if SUPPORTED_MARK in cells[2]:
            dg.add(model)
        if len(cells) > 3 and SUPPORTED_MARK in cells[3]:
            gl.add(model)
    if not seen_rows:
        return ["schema.md: could not parse the §4.2 LLM matrix (heading or pipe rows changed)"]
    return (compare("LLM matrix (ElevenLabs)", el, V.ELEVENLABS_MODELS,
                    "schema.md §4.2", "validate_config.ELEVENLABS_MODELS")
            + compare("LLM matrix (Deepgram)", dg, V.DEEPGRAM_MODELS,
                      "schema.md §4.2", "validate_config.DEEPGRAM_MODELS")
            + compare("LLM matrix (GPT-Live)", gl, V.OPENAI_MODELS,
                      "schema.md §4.2", "validate_config.OPENAI_MODELS"))


def check_languages(schema_text):
    """§4.3: both provider lists are enumerated (mirroring voice-agent-api), so each is compared
    code-for-code; ElevenLabs lists plain codes only."""
    body = "\n".join(section_lines(schema_text, re.compile(r"^###\s+4\.3")))
    problems = []
    for label, mirrored, name in (("ElevenLabs", V.ELEVENLABS_LANGS, "ELEVENLABS_LANGS"),
                                  ("Deepgram", V.DEEPGRAM_LANGS, "DEEPGRAM_LANGS")):
        match = re.search(r"\*\*%s\*\*.*?:\s*`([^`]+)`" % label, body, re.S)
        if not match:
            problems.append("schema.md: could not parse the §4.3 %s language list" % label)
            continue
        documented = {c.strip() for c in match.group(1).split(",") if c.strip()}
        problems += compare("%s languages" % label, documented, mirrored,
                            "schema.md §4.3", "validate_config.%s" % name)
    stray = sorted(c for c in V.ELEVENLABS_LANGS if not V.PLAIN_LANG_CODE_RE.match(c))
    if stray:
        problems.append("ElevenLabs languages: %s in validate_config.ELEVENLABS_LANGS are not plain "
                        "codes — schema.md §4.3 and §5 rule 2 rely on regional codes being Deepgram's "
                        "exact territory" % stray)
    plain_exclusive = sorted(c for c in V.DEEPGRAM_EXCLUSIVE_LANGS if V.PLAIN_LANG_CODE_RE.match(c))
    if plain_exclusive:
        problems.append("Deepgram-exclusive languages: %s are plain two-letter codes, which schema.md "
                        "§4.3/§5 puts on ElevenLabs" % plain_exclusive)
    outside = sorted(V.DEEPGRAM_EXCLUSIVE_LANGS - V.DEEPGRAM_LANGS)
    if outside:
        problems.append("Deepgram-exclusive languages: %s are not in DEEPGRAM_LANGS at all" % outside)
    return problems


def check_voices(schema_text):
    ids = set()
    for line in section_lines(schema_text, re.compile(r"^###\s+4\.4")):
        match = re.match(r"^([A-Za-z0-9]{20})\s+\(", line.strip())
        if match:
            ids.add(match.group(1))
    if not ids:
        return ["schema.md: could not parse the §4.4 voice ID block"]
    return compare("voice IDs", ids, V.KNOWN_VOICE_IDS,
                   "schema.md §4.4", "validate_config.KNOWN_VOICE_IDS")


def check_identity_presets(schema_text):
    """§11 spells out both identity enums in prose: tone as a backticked label line, verbosity as one
    bullet per value."""
    problems = []
    labels = set()
    for line in section_lines(schema_text, re.compile(r"^###\s+`tone`")):
        stripped = line.strip()
        if re.fullmatch(r"(?:`[a-z]+`)(?:,\s*`[a-z]+`)+", stripped):
            labels = set(re.findall(r"`([a-z]+)`", stripped))
            break
    if not labels:
        problems.append("schema.md: could not parse the §11 tone label line")
    else:
        problems += compare("tone labels", labels, V.TONE_PRESETS,
                            "schema.md §11", "validate_config.TONE_PRESETS")
    values = set()
    for line in section_lines(schema_text, re.compile(r"^###\s+`verbosity`")):
        match = re.match(r"^-\s+`([a-z]+)`\s+—", line.strip())
        if match:
            values.add(match.group(1))
    if not values:
        problems.append("schema.md: could not parse the §11 verbosity value bullets")
    else:
        problems += compare("verbosity values", values, V.VERBOSITIES,
                            "schema.md §11", "validate_config.VERBOSITIES")
    return problems


def check_scenario_actions(schema_text, fields):
    body = "\n".join(section_lines(schema_text, re.compile(r"^###\s+7\.1")))
    documented = set(re.findall(r'action == "(\w+)"', body))
    problems = []
    if not documented:
        problems.append("schema.md: could not parse the §7.1 scenario actions")
    else:
        problems += compare("scenario actions", documented, V.SCENARIO_ACTIONS,
                            "schema.md §7.1", "validate_config.SCENARIO_ACTIONS")
    registry = set()
    for row in fields.get("scenarioActions", []):
        match = re.match(r'^scenarios\[\]\.action == "(\w+)"$', str(row.get("path", "")))
        if match:
            registry.add(match.group(1))
    if not registry:
        problems.append("fields.json: no `scenarios[].action == \"…\"` rows in scenarioActions")
    else:
        problems += compare("scenario actions", registry, V.SCENARIO_ACTIONS,
                            "fields.json scenarioActions", "validate_config.SCENARIO_ACTIONS")
    return problems


def skill_rows(fields, skill, path):
    return [row for row in (fields.get("skills") or {}).get(skill, []) if row.get("path") == path]


def check_transfer_and_allowed_values(schema_text, fields):
    """§6.1 / §6.5 destination enums and the §6.3 allowed-values limits, against the registry and the
    validator: a destination added in one place only would make the validator refuse a config the docs
    teach, or the reverse."""
    problems = []
    # A second row for the same path would go unseen by a first-match lookup, so each must be the only one.
    rows = skill_rows(fields, "transferToHuman", "skills.transferToHuman.rules[].destination")
    if len(rows) != 1 or not rows[0].get("enum"):
        problems.append("fields.json: need exactly one `skills.transferToHuman.rules[].destination` row, with "
                        "an enum; got %d" % len(rows))
    else:
        problems += compare("rule destinations", set(rows[0]["enum"]), V.TRANSFER_RULE_DESTINATIONS,
                            "fields.json", "validate_config.TRANSFER_RULE_DESTINATIONS")
    rows = skill_rows(fields, "transferToHuman", "skills.transferToHuman.rules[].externalNumber")
    if len(rows) != 1 or rows[0].get("authoring") != "reference":
        problems.append("fields.json: need exactly one `skills.transferToHuman.rules[].externalNumber` row with "
                        "authoring \"reference\" (the user gives it, the generator never makes it up); got %s"
                        % rows)
    body = "\n".join(section_lines(schema_text, re.compile(r"^###\s+6\.1")))
    match = re.search(r"`destination` ∈ `([^`]+)`", body)
    if not match:
        problems.append("schema.md: could not parse the §6.1 `destination` ∈ line")
    else:
        documented = {d.strip() for d in match.group(1).split("|") if d.strip()}
        problems += compare("rule destinations", documented, V.TRANSFER_RULE_DESTINATIONS,
                            "schema.md §6.1", "validate_config.TRANSFER_RULE_DESTINATIONS")
    body = "\n".join(section_lines(schema_text, re.compile(r"^###\s+6\.5")))
    match = re.search(r"fixed enum\*\*\s+((?:`\w+`(?:\s*\|\s*)?)+)", body)
    if not match:
        problems.append("schema.md: could not parse the §6.5 transferConfig destination enum")
    else:
        problems += compare("transferConfig destinations", set(re.findall(r"`(\w+)`", match.group(1))),
                            V.TRANSFER_DESTINATIONS, "schema.md §6.5", "validate_config.TRANSFER_DESTINATIONS")
    body = "\n".join(section_lines(schema_text, re.compile(r"^###\s+6\.3")))
    for label, pattern, constant in (
            ("per property", r"at most \*\*(\d+)\*\* values per property", "MAX_ALLOWED_VALUES_PER_PROPERTY"),
            ("per skill", r"\*\*(\d+)\*\* across the skill", "MAX_ALLOWED_VALUES_PER_SKILL"),
            ("per value", r"\*\*(\d+)\*\* characters per value", "MAX_ALLOWED_VALUE_LENGTH")):
        match = re.search(pattern, body)
        if not match:
            problems.append("schema.md: could not parse the §6.3 allowed-values limit %s" % label)
        elif int(match.group(1)) != getattr(V, constant):
            problems.append("allowed values %s: schema.md §6.3 says %s, validate_config.%s is %d"
                            % (label, match.group(1), constant, getattr(V, constant)))
    return problems


def main():
    try:
        with open(SCHEMA_PATH, "r", encoding="utf-8") as fh:
            schema_text = fh.read()
        with open(FIELDS_PATH, "r", encoding="utf-8") as fh:
            fields = json.load(fh)
    except (OSError, ValueError) as exc:
        print("Could not read the corpus: %s" % exc, file=sys.stderr)
        return 1

    problems = check_field_set(parse_toplevel_table(schema_text), fields)
    problems += check_enums(fields, schema_text)
    problems += check_effort_table(schema_text)
    problems += check_llm_matrix(schema_text)
    problems += check_languages(schema_text)
    problems += check_voices(schema_text)
    problems += check_identity_presets(schema_text)
    problems += check_scenario_actions(schema_text, fields)
    problems += check_transfer_and_allowed_values(schema_text, fields)

    if problems:
        print("OUT OF SYNC — %d mismatch(es):" % len(problems))
        for p in problems:
            print("  - %s" % p)
        print("Fix the file that is behind; fields.json is the source of truth for the field set and "
              "each field's authoring class.")
        return 1
    print("OK — schema.md, fields.json and validate_config.py agree (field set + tiers, LLM matrix, "
          "languages, voices, tone/verbosity, scenario actions, elevenLabsSettings sub-fields, openaiSettings "
          "enums, ranges and per-model efforts, elevenLabsSettings enums and ranges, transfer "
          "destinations, allowed-values limits).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
