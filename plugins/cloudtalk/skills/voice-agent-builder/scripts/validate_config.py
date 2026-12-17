#!/usr/bin/env python3
"""
validate_config.py — structural + dependency validator for AI Voice Agent v2 (Expert Mode) configs.

Validates the JSON body pasted into the dashboard's Advanced/code tab to edit an agent — the platform's
Expert-Mode save; the same body is valid on create. It is the programmatic companion to
the corpus: it enforces what `schema.md` §3/§6/§7 and `fields.json` say is *structurally valid*,
adds the highest-value *behavioral* lints from `behavioral-guidance.md` §8, and reports the environment
values to reuse plus anything that still needs wiring (`generator-contract.md` / `referenced-resources.md`).

Stdlib only — runs anywhere Python 3.8+ exists.

Usage:
    python scripts/validate_config.py <config.json|config.jsonc>
    cat config.json | python scripts/validate_config.py -
    python scripts/validate_config.py <file> --json     # machine-readable report
    python scripts/validate_config.py <file> --strict    # exit non-zero on warnings too

Exit codes: 0 clean (ordinary behavioral warnings allowed); 1 errors OR a blocking warning — the
save-refusing wiring (outbound-automatic-no-failover, transfer-no-rules) or a
config with no enabled hangup scenario (no-hangup, the non-negotiable end_call rule); the severity of
those stays WARN in the report; 2 unreadable/unparseable input.

Behavioral thresholds (all WARNs): temperature > 0.7; transfer-rule condition > 120 chars;
maxCallDuration <= 2 min (too tight) / > 30 min outbound / > 60 min inbound / > 120 min (a recommendation
only — there is no hard API cap); goalPrompt a one-liner (< 10 words) — length itself is not flagged, the
soft target is up to ~250 words; non-empty guardrails (accepted but inert at runtime); dialTime > 90 s
(saves, but call dispatch rejects it when the call is placed).

Accepts JSON or JSONC (// and /* */ comments and forgiving trailing commas) so it can validate the
bundled examples/ too. Enforces **paste-ready**: any non-schema top-level key (including a
`_requiredResources` block) and any placeholder/sentinel ID is an ERROR — the body must be schema-only
and run as-is.
"""

import argparse
import json
import os
import re
import sys
from urllib.parse import urlsplit

# ---------------------------------------------------------------------------
# Enumerations sourced from schema.md (kept here so the validator is self-contained).
# schema.md §4.3 — provider language sets, mirroring voice-agent-api's `ProviderSupportedLangs`. A save
# refuses a primary or secondary code the provider does not serve (422 LANGUAGE_NOT_SUPPORTED), matching
# exactly, else through the base code before the `-` (`provider_serves_language`).
ELEVENLABS_LANGS = {
    "af", "ar", "as", "az", "be", "bg", "bn", "bs", "ca", "cs", "cy", "da", "de", "el", "en", "es",
    "et", "fa", "fi", "fil", "fr", "gl", "gu", "ha", "he", "hi", "hr", "hu", "hy", "id", "is", "it",
    "ja", "jv", "ka", "kk", "kn", "ko", "ky", "lb", "lt", "lv", "mk", "ml", "mr", "ms", "ne", "nl",
    "no", "pa", "pl", "pt", "ro", "ru", "sk", "sl", "sr", "sv", "sw", "ta", "te", "th", "tr", "uk",
    "vi", "zh",
}
DEEPGRAM_LANGS = {
    "multi", "en", "en-US", "en-AU", "en-GB", "en-NZ", "en-IN", "bg", "ca", "zh", "zh-CN", "zh-Hans",
    "zh-TW", "zh-Hant", "zh-HK", "cs", "da", "da-DK", "nl", "et", "fi", "nl-BE", "fr", "fr-CA", "de",
    "de-CH", "el", "hi", "hu", "id", "it", "ja", "ko", "lv", "lt", "ms", "no", "pl", "pt", "pt-BR",
    "pt-PT", "ro", "ru", "sk", "es", "es-419", "sv", "th", "tr", "uk", "vi",
}
# schema.md §4.3/§5 — the codes only Deepgram lists exactly are the NON-plain ones (`multi` and the
# regional variants, en-US / pt-BR / es-419 / zh-Hans …); a create puts those on Deepgram. Deriving the set
# keeps the two lists from disagreeing when a code is added to either.
PLAIN_LANG_CODE_RE = re.compile(r"^[a-z]{2,3}$")
DEEPGRAM_EXCLUSIVE_LANGS = {c for c in DEEPGRAM_LANGS if c.lower() not in ELEVENLABS_LANGS}
# Regional codes that are distinct languages, never served through their base code (`zh`).
UNMAPPABLE_LANG_VARIANTS = {"zh-tw", "zh-hant", "zh-hk"}
OPENAI_PROVIDER = "openai-gpt-live-1"
# schema.md §4.3 — OpenAI publishes no language list, so GPT-Live serves `multi` plus the Deepgram and
# ElevenLabs lists, de-duplicated case-insensitively.
OPENAI_LANGS = {"multi"} | DEEPGRAM_LANGS | {
    c for c in ELEVENLABS_LANGS if c.lower() not in {d.lower() for d in DEEPGRAM_LANGS}}
PROVIDER_LANGS = {"elevenlabs": ELEVENLABS_LANGS, "deepgram": DEEPGRAM_LANGS, OPENAI_PROVIDER: OPENAI_LANGS}
# schema.md §2 — the retired GPT-Live id: a read renames it, so only an old export or a pasted config
# carries it; a save refuses it.
RETIRED_PROVIDER_IDS = {"openai": OPENAI_PROVIDER}

# schema.md §4.2 — canonical LLM IDs offered per provider (the only valid `llm` values).
ELEVENLABS_MODELS = {
    "openai - gpt-4o-mini", "openai - gpt-4o", "openai - gpt-4.1", "openai - gpt-4.1-mini",
    "openai - gpt-4.1-nano", "openai - gpt-5", "openai - gpt-5-mini", "openai - gpt-5-nano",
    "openai - gpt-5.1", "openai - gpt-5.2", "openai - gpt-5.4", "openai - gpt-5.4-mini",
    "openai - gpt-5.4-nano", "openai - gpt-5.5", "anthropic - claude-haiku-4-5",
    "anthropic - claude-sonnet-4-5", "anthropic - claude-sonnet-4-6", "anthropic - claude-sonnet-5",
    "anthropic - claude-sonnet-5-5", "google - gemini-2.5-flash",
    "google - gemini-2.5-flash-lite", "google - gemini-3-flash-preview",
    "google - gemini-3.1-flash-lite", "google - gemini-3.5-flash", "google - gemini-3.5-flash-lite",
    "google - gemini-3.6-flash", "google - gemini-3.8-flash",
    "qwen - qwen36-35b-a3b", "qwen - qwen35-397b-a17b", "deepseek - deepseek-v41-flash",
    "openai - gpt-5.6-luna", "openai - gpt-5.6-terra",
}
DEEPGRAM_MODELS = {
    "openai - gpt-4o-mini", "openai - gpt-4o", "openai - gpt-4.1", "openai - gpt-4.1-mini",
    "openai - gpt-4.1-nano", "openai - gpt-5-mini", "openai - gpt-5-nano", "openai - gpt-5.4-mini",
    "openai - gpt-5.4-nano", "anthropic - claude-haiku-4-5", "google - gemini-2.5-flash",
    "google - gemini-3-flash-preview", "google - gemini-3.1-flash-lite", "google - gemini-3.5-flash",
    "openai - gpt-5.6-luna",
}
OPENAI_MODELS = {
    "openai - gpt-5.4", "openai - gpt-5.4-mini", "openai - gpt-5.5", "openai - gpt-5.6-luna",
    "openai - gpt-5.6-terra", "openai - gpt-6-astra",
}
PROVIDER_MODELS = {"elevenlabs": ELEVENLABS_MODELS, "deepgram": DEEPGRAM_MODELS, OPENAI_PROVIDER: OPENAI_MODELS}
# schema.md §4.2 — legacy aliases: accepted on input but normalized to a canonical ID on save.
LEGACY_LLM_ALIASES = {
    "open_ai - gpt-4.1-2025-04-14": "openai - gpt-4.1",
    "open_ai - gpt-4.1-mini-2025-04-14": "openai - gpt-4.1-mini",
    "open_ai - gpt-4.1-nano-2025-04-14": "openai - gpt-4.1-nano",
    "open_ai - gpt-4o-2024-08-06": "openai - gpt-4o",
    "open_ai - gpt-5-mini-2025-08-07": "openai - gpt-5-mini",
    "open_ai - gpt-5-nano-2025-08-07": "openai - gpt-5-nano",
    "anthropic - claude-4-5-haiku-latest": "anthropic - claude-haiku-4-5",
    "anthropic - claude-3-haiku": "anthropic - claude-haiku-4-5",
    "anthropic - claude-3-haiku-20240307": "anthropic - claude-haiku-4-5",
    "anthropic - claude-3-7-sonnet": "anthropic - claude-sonnet-4-5",
    "google - gemini-2.0-flash-lite": "google - gemini-2.5-flash-lite",
    "google - gemini-1.5-pro": "google - gemini-2.5-flash",
}
# schema.md §4.2 — Deepgram's native masks spell OpenAI `open_ai - <model>`; the API maps each back to the
# canonical `openai - <model>`. Derived from DEEPGRAM_MODELS, so only a model Deepgram offers has one.
NATIVE_LLM_MASKS = {
    "open_ai - " + m[len("openai - "):]: m for m in DEEPGRAM_MODELS if m.startswith("openai - ")
}

# schema.md §4.4 — built-in premade voice IDs (global, self-contained). These four are usable on BOTH
# providers (CloudTalk serves ElevenLabs voices for every provider); the full catalog lives in the
# dashboard voice picker.
KNOWN_VOICE_IDS = {
    "cgSgspJ2msm6clMCkdW9", "IKne3meq5aSn9XLyUdCD", "cjVigY5qzO86Huf0OWal", "iP95p4xoKVk53GoZ742B",
}
# schema.md §12 — GPT-Live's own voices and reasoning efforts (openaiSettings). A GPT-Live voice is a name,
# never a voice-library ID.
OPENAI_VOICES = {
    "alloy", "ash", "ballad", "beacon", "bossa", "brise", "cedar", "cinder", "coral", "delta", "echo",
    "flitz", "gleam", "harema", "juni", "marin", "meridian", "nira", "noeul", "nuri", "quartz", "ripple",
    "sage", "shida", "shimmer", "sillage", "stone", "tempo", "verse", "vesper", "willow",
}
OPENAI_REASONING_EFFORTS = {"none", "minimal", "low", "medium", "high", "xhigh"}
OPENAI_SETTING_ENUMS = {"voice": OPENAI_VOICES, "reasoningEffort": OPENAI_REASONING_EFFORTS}

PROPERTY_TYPES = {"STRING", "NUMBER", "BOOLEAN", "ARRAY"}      # schema.md §6.3 (UPPERCASE)
# schema.md §6.3 — allowed values of an extractData property, mirroring voice-agent-api's limits. The
# extraction sends every list to the model in one strict schema, hence the per-skill total too.
ALLOWED_VALUE_TYPES = {"STRING", "ARRAY"}
MAX_ALLOWED_VALUES_PER_PROPERTY = 50
MAX_ALLOWED_VALUE_LENGTH = 100
MAX_ALLOWED_VALUES_PER_SKILL = 500
# What Go's strings.TrimSpace removes around an allowed value: Python's str.strip() also takes the
# separators U+001C-U+001F, which the save keeps.
GO_WHITESPACE = "".join(chr(c) for c in range(0x110000) if chr(c).isspace() and not 0x1C <= c <= 0x1F)
KNOWN_SKILLS = {                                               # schema.md §6 — the whole skill set
    "transferToHuman", "takeMessage", "extractData", "custom", "answerQuestions", "appointmentBooking",
}
SCENARIO_ACTIONS = {"toolCall", "sendSms", "hangup"}           # schema.md §7.1
SCENARIO_TRIGGER_TYPES = {"custom", "booking_confirmed"}       # schema.md §7.1
# schema.md §6.5 — the destinations of answerQuestions.transferConfig; a transferToHuman rule (§6.1) also
# takes "external". Both accept "" as the "target not decided yet" value on a switched-off skill.
TRANSFER_DESTINATIONS = {"agent", "group", "call_flow"}
TRANSFER_RULE_DESTINATIONS = TRANSFER_DESTINATIONS | {"external"}
# schema.md §6.1 — the shape of a rule's externalNumber: canonical E.164, "+" and the country code with up
# to 15 digits, nothing else. The save also requires a number its country's numbering plan has, which a
# stdlib script cannot check, so a well-formed number can still be refused there.
E164_RE = re.compile(r"^\+[1-9][0-9]{1,14}$")
# The examples' stand-ins for the number the user gives (E12's is from Ofcom's drama range). Well formed and
# accepted by the save, so only this list keeps a copied one from reading as finished wiring.
EXAMPLE_EXTERNAL_NUMBERS = {"+442079460123"}
TRANSFER_TARGET_KEYS = ("agentId", "agentExtension", "groupId", "groupExtension")
ANSWER_ACTIONS = {"admitUncertainty", "offerAlternative", "transferToHuman"}  # schema.md §6.5
TURN_EAGERNESS = {"patient", "normal", "eager"}                # schema.md §10
TURN_MODEL = {"turn_v2", "turn_v3"}                            # schema.md §10
BACKGROUND_SOUND_PRESETS = {                                   # schema.md §10
    "office", "office2", "restaurant", "city", "typing", "elevator", "elevator2", "elevator3", "elevator4",
}
BACKGROUND_SOUND_FIELDS = ("preset", "volume", "crossfadeLoop")  # schema.md §10 — preset required
# A read returns these as null when unset, and the save takes null as unset, so a fetched document that
# sends them back unchanged must validate.
ELEVENLABS_SETTINGS_READ_AS_NULL = frozenset({"backgroundSound"})
TONE_PRESETS = {"professional", "friendly", "casual", "calm", "empathetic", "direct"}  # schema.md §11
VERBOSITIES = {"concise", "standard", "thorough"}              # schema.md §11
# schema.md §10 — the object's documented sub-fields and the shape each one takes: "bool", "str[]",
# "object", or a set of allowed strings. Nothing downstream type-checks these, so a plausible-looking
# wrong shape (an object where a flag belongs) would otherwise reach the API unremarked.
ELEVENLABS_SETTING_SHAPES = {
    "speculativeTurn": "bool",
    "turnEagerness": TURN_EAGERNESS,
    "turnModel": TURN_MODEL,
    "vad": "bool",
    "asrKeywords": "str[]",
    "interruptionIgnoreTerms": "str[]",
    "interruptionIgnoreTermLanguages": "str[]",
    "backgroundSound": "object",
}

# schema.md §13 — country tabs (`countryOverrides`), with the save's limits and lists.
MAX_COUNTRY_OVERRIDES = 25
MAX_OVERRIDE_COUNTRIES = 250
MAX_LANGUAGE_TEXT = 2000                                       # a tab's greeting, languageInstructions at both levels
COUNTRY_OVERRIDE_FIELDS = ("countries", "language", "voice", "greeting", "languageInstructions")
# The save's whole accepted set: uppercase, from the phone-number metadata the platform resolves callers with
# (the ISO 3166-1 alpha-2 codes that have phone numbering, plus AC, TA and XK). A few of them resolve
# differently from how they read, so the save accepts them and this warns: see the sets below.
OVERRIDE_COUNTRIES = frozenset("""
    AC AD AE AF AG AI AL AM AO AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BW BY
    BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ
    FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GT GU GW GY HK HN HR HT HU ID IE IL IM IN IO IQ IR
    IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH
    MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK
    PL PM PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TA
    TC TD TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG US UY UZ VA VC VE VG VI VN VU WF WS XK YE YT ZA ZM ZW
""".split())
# No caller's number resolves to these: Western Sahara numbers count as Morocco.
COUNTRIES_NO_CALL_MATCHES = {"EH": "MA"}
# These share their numbers: every mobile counts as Guadeloupe, a landline as one of the three by its range.
SHARED_NUMBER_COUNTRIES = frozenset({"GP", "BL", "MF"})
# These match landlines only: their mobiles count as the neighbour (on the Isle of Man only those starting
# 07924).
MOBILES_COUNT_AS = {"AX": "FI", "SJ": "NO", "CC": "AU", "CX": "AU", "VA": "IT", "IM": "GB"}
# The languages the ElevenLabs turbo voices speak, by base code. A Deepgram call is voiced by them, so a
# Deepgram tab opens only in a Deepgram language whose base code is here.
TURBO_VOICE_LANGS = {
    "ar", "bg", "cs", "da", "de", "el", "en", "es", "fi", "fr", "hi", "hr", "hu", "id", "it", "ja", "ko",
    "ms", "nl", "no", "pl", "pt", "ro", "ru", "sk", "sv", "ta", "tr", "uk", "vi", "zh",
}

# `skills` is the container key for the whole skills section, so it has no fields.json topLevel row of
# its own (the section lives under the frozen top-level `skills` block); patch it in here.
EXTRA_TOPLEVEL_KEYS = {"skills"}

# fields.json `forbidden` rows the platform EMITS rather than accepts. Like the system-managed keys they
# ride along on a read, so an echoed export is a note (INFO), not an unknown-field error. (`upgradeSummary`
# is NOT here — no such field exists.)
RESPONSE_ONLY_DIAGNOSTIC_KEYS = {"warnings", "errorCodes", "optimizedSettings", "hashes"}

# schema.md §2 — retired request names the API still accepts, so they are not unknown keys, but they are
# out of the field set. key -> the field it is an alias of (the alias wins when both are sent), or None for
# a field that is accepted and ignored.
RETIRED_TOPLEVEL_KEYS = {
    "providerOverride": "provider",
    "llmOverride": "llm",
    "hasOverrides": None,
    "upgradeAvailable": None,
}

# Obvious placeholder/sentinel ID markers — these must never appear in a paste-ready body.
HEX_SENTINEL_RE = re.compile(r"^0{18,23}[0-9a-fA-F]{1,6}$")     # 24-hex starting with many zeros

# fields.json rows that name a DIRECT sub-key of a skill object: `skills.<skill>.<key>` or, for the
# list-shaped `custom` skill, `skills.custom[].<key>`. Rows that dive deeper
# (`skills.transferToHuman.rules[].condition`) describe a nested shape, not a key of the skill itself.
SKILL_SUBKEY_RE = re.compile(r"^skills\.(?P<skill>[A-Za-z]+)(?:\[\])?\.(?P<key>[A-Za-z][A-Za-z0-9]*)$")

# WARN codes where the backend refuses the save outright.
SAVE_REFUSED_CODES = {"outbound-automatic-no-failover", "transfer-no-rules", "retired-provider-id"}
# WARN codes that don't block the save on their own but keep "nothing else to wire" false until the user
# confirms: a number id of 2 saves only when the company really owns number 2.
CONFIRM_FIRST_CODES = {"outbound-leftover-default"}
# The gate for the non-zero exit and for "nothing else to wire" (CONFIRM_FIRST_CODES also holds that back):
# the save-refusing wiring above, plus
# `no-hangup` — that one saves fine, but the runtime then tells the agent it cannot end a call, which is
# never a config worth pasting. Its severity stays WARN in the report; only this gate treats it as fatal.
# `voice-needs-provider-pin` too: with neither sent, the save refuses the config unless the stored agent
# runs on GPT-Live, which this cannot see.
SAVE_BLOCKING_CODES = SAVE_REFUSED_CODES | {"no-hangup", "voice-needs-provider-pin"}

# The booking skill's event-type link and invite variable (the server's rules: an absolute https URL; a
# dotted variable name or a contact.custom.<title> reference).
def is_absolute_https_url(value):
    """The server's isAbsoluteHTTPSURL: scheme https and a non-empty host part (`https://:443/x` has one).

    Checked on the raw value, like the server does: a leading space leaves no scheme, a control character
    is a parse error, and a space inside the host is invalid. Python's urlsplit would strip some of those
    silently, so they are rejected here first.
    """
    if not isinstance(value, str) or re.search(r"[\x00-\x1f\x7f]|^\s", value):
        return False
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    hostport = parts.netloc.rsplit("@", 1)[-1]
    after_host = hostport.partition("]")[2] if hostport.startswith("[") else hostport.partition(":")[2]
    port = after_host[1:] if hostport.startswith("[") and after_host.startswith(":") else after_host
    return (parts.scheme == "https" and bool(parts.netloc) and not re.search(r"\s", parts.netloc)
            and re.fullmatch(r"[0-9]*", port) is not None)


BOOKING_PLATFORM_TYPES = ("cal_com", "calendly")

INVITE_VARIABLE_RE = re.compile(r"^(?:(?i:contact\.custom\.)[^{}\n]+|[a-zA-Z_][a-zA-Z0-9_.]*)$")

# Severity glyphs for the human report. Windows consoles default to cp1252/cp437, where printing one of
# these raises UnicodeEncodeError and the whole report is lost — hence the ASCII twin.
GLYPHS = {"ERROR": "✗", "WARN": "⚠", "INFO": "ℹ", "ok": "✅", "bullet": "•"}
GLYPHS_ASCII = {"ERROR": "x", "WARN": "!", "INFO": "i", "ok": "[ok]", "bullet": "-"}


# ---------------------------------------------------------------------------
class Issue:
    __slots__ = ("level", "code", "where", "msg")

    def __init__(self, level, code, where, msg):
        self.level = level    # ERROR | WARN | INFO
        self.code = code      # short stable code
        self.where = where    # JSON path
        self.msg = msg

    def as_dict(self):
        return {"level": self.level, "code": self.code, "where": self.where, "message": self.msg}


class Report:
    def __init__(self):
        self.issues = []
        self.references = []   # referenced company resources (KB, tool, agent/group, calendar, sms)
        self.env_refs = []     # environment values to REUSE from the agent (outbound number)

    def err(self, code, where, msg):
        self.issues.append(Issue("ERROR", code, where, msg))

    def warn(self, code, where, msg):
        self.issues.append(Issue("WARN", code, where, msg))

    def info(self, code, where, msg):
        self.issues.append(Issue("INFO", code, where, msg))

    def at(self, level, code, where, msg):
        """Emit at a caller-chosen level. Used to downgrade the *completeness* checks of a disabled unit
        to a non-blocking note — a switched-off skill's unfinished target can't reach a live call, so it
        is something to finish in the dashboard. Structural keys are a different matter and stay ERRORs
        whatever `enabled` says: a missing `enabled` or `rules` still 422s the save."""
        self.issues.append(Issue(level, code, where, msg))

    def reference(self, field_path, kind, what, pending=False):
        """Record a company-scoped resource the config points at. `pending` means the config carries no
        value yet, so someone must go create or select one; the default is a value that IS present and
        only needs to exist (and be active/owned) in the target company. Only pending work can make a
        config "not ready" — a supplied id is wiring already done, however much it still deserves a look."""
        self.references.append((field_path, kind, what, pending))

    def environment(self, field_path, kind, what):
        self.env_refs.append((field_path, kind, what))

    @property
    def n_errors(self):
        return sum(1 for i in self.issues if i.level == "ERROR")

    @property
    def n_warnings(self):
        return sum(1 for i in self.issues if i.level == "WARN")


# ---------------------------------------------------------------------------
def strip_jsonc(text):
    """Remove // line comments and /* */ block comments, respecting double-quoted JSON strings."""
    out = []
    i, n = 0, len(text)
    in_string = False
    while i < n:
        c = text[i]
        if in_string:
            out.append(c)
            if c == "\\" and i + 1 < n:          # keep escaped char verbatim
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_string = False
            i += 1
            continue
        if c == '"':
            in_string = True
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def strip_trailing_commas(text):
    """Drop a comma that directly precedes a closing `}`/`]` (whitespace between allowed), but only
    outside double-quoted strings — a comma inside a string value (a goalPrompt/reply/message ending in
    ", }" or containing ", ]") must survive untouched. Mirrors strip_jsonc's string-state tracking."""
    out = []
    i, n = 0, len(text)
    in_string = False
    while i < n:
        c = text[i]
        if in_string:
            out.append(c)
            if c == "\\" and i + 1 < n:          # keep escaped char verbatim
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_string = False
            i += 1
            continue
        if c == '"':
            in_string = True
            out.append(c)
            i += 1
            continue
        if c == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                i += 1                           # drop the comma; keep the whitespace + bracket
                continue
        out.append(c)
        i += 1
    return "".join(out)


def parse_config(raw):
    """Parse JSON or JSONC. Returns the config dict."""
    stripped = strip_jsonc(raw)
    try:
        obj = json.loads(stripped)
    except json.JSONDecodeError:
        obj = json.loads(strip_trailing_commas(stripped))   # forgiving retry
    if not isinstance(obj, dict):
        raise ValueError("Top-level JSON must be an object.")
    return obj


def load_fields(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------
def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def looks_sentinel(value):
    """True only for *unambiguous* placeholders that cannot collide with real data: a long
    all-leading-zero hex ObjectId, a REPLACE_WITH_* token, or an all-zero E.164. We deliberately do
    NOT guess from numeric values — real CloudTalk agent/group/number IDs are small integers, so a
    value like 101 or 201 is a perfectly valid real ID. Whether a real ID *exists* is the backend's
    job (the /validate endpoint), not this static check."""
    if isinstance(value, str):
        if HEX_SENTINEL_RE.match(value):
            return True
        if value.strip().upper().startswith("REPLACE_WITH"):
            return True
        if value.startswith("+") and value.replace("+", "").strip("0") == "":  # all-zero E.164, e.g. +00000000000
            return True
    return False


def flag_sentinels(cfg, rep):
    """ERROR: a placeholder/sentinel ID in the body is not paste-ready — the config will fail to import
    or won't function. Replace it with a real company ID, use a zero-touch substitute (e.g. call_flow),
    or omit the feature (generator-contract.md reference decision tree).
    """
    def check(where, value):
        if looks_sentinel(value):
            rep.err("sentinel-placeholder", where,
                    "%r is a placeholder/sentinel ID — not paste-ready. Use a real company ID, a "
                    "zero-touch substitute, or omit the feature (generator-contract.md)." % value)

    don = cfg.get("defaultOutboundNumberId")
    if don not in (1, None):                          # only 1 is a magic selector; 2 is a literal ID
        check("defaultOutboundNumberId", don)
    check("failoverOutboundNumberId", cfg.get("failoverOutboundNumberId"))
    kbs = cfg.get("knowledgeBaseIds")
    if isinstance(kbs, list):
        for i, k in enumerate(kbs):
            check("knowledgeBaseIds[%d]" % i, k)
    skills = cfg.get("skills")
    if isinstance(skills, dict):
        th = skills.get("transferToHuman")
        if isinstance(th, dict):
            for i, rule in enumerate(th.get("rules") or []):
                if isinstance(rule, dict):
                    for key in TRANSFER_TARGET_KEYS + ("externalNumber",):
                        check("skills.transferToHuman.rules[%d].%s" % (i, key), rule.get(key))
        ab = skills.get("appointmentBooking")
        if isinstance(ab, dict):
            check("skills.appointmentBooking.integrationId", ab.get("integrationId"))
            check("skills.appointmentBooking.calendarId", ab.get("calendarId"))
            check("skills.appointmentBooking.eventTypeRef", ab.get("eventTypeRef"))
    scenarios = cfg.get("scenarios")
    if isinstance(scenarios, list):
        for i, s in enumerate(scenarios):
            if isinstance(s, dict):
                check("scenarios[%d].toolReferenceId" % i, s.get("toolReferenceId"))
                params = s.get("params")
                if isinstance(params, dict):
                    check("scenarios[%d].params.senderNumber" % i, params.get("senderNumber"))


def check_background_sound(val, where, rep):
    """backgroundSound sub-object (schema §10); nothing downstream type-checks it, so a wrong shape reaches the API unremarked."""
    if not isinstance(val, dict):
        rep.err("bad-type", where, "Expected an object {preset, volume?, crossfadeLoop?} (schema §10).")
        return
    preset = val.get("preset")
    if preset is None or (isinstance(preset, str) and not preset.strip()):
        rep.err("missing-required", "%s.preset" % where,
                "Required when backgroundSound is present (schema §10).")
    elif not isinstance(preset, str):
        rep.err("bad-type", "%s.preset" % where, "Expected a preset label string (schema §10).")
    elif preset not in BACKGROUND_SOUND_PRESETS:
        rep.err("bad-enum", "%s.preset" % where,
                "Must be one of %s (schema §10)." % sorted(BACKGROUND_SOUND_PRESETS))
    if "volume" in val:
        if not is_num(val["volume"]):
            rep.err("bad-type", "%s.volume" % where, "If set, must be a number in [0, 1] (schema §10).")
        elif not (0 <= val["volume"] <= 1):
            rep.err("out-of-range", "%s.volume" % where, "Must be in [0, 1] (schema §10).")
    if "crossfadeLoop" in val and not isinstance(val["crossfadeLoop"], bool):
        rep.err("bad-type", "%s.crossfadeLoop" % where, "Expected true or false (schema §10).")
    for k in val:
        if k not in BACKGROUND_SOUND_FIELDS:
            rep.err("unknown-field", "%s.%s" % (where, k),
                    "Not a documented backgroundSound field — the /validate endpoint (and this validator) "
                    "reject unknown keys, including nested ones; the save silently drops them (schema §10).")


# ---------------------------------------------------------------------------
def validate(cfg, fields, rep):
    toplevel = {f["path"]: f for f in fields.get("topLevel", [])}
    forbidden = {f["path"]: f.get("reason", "") for f in fields.get("forbidden", [])}
    required = [p for p, f in toplevel.items() if f.get("required") is True]
    sent_provider = effective(cfg, "provider")
    provider_omitted = all(cfg.get(k) is None for k in ("provider", "providerOverride"))
    if sent_provider == OPENAI_PROVIDER or provider_omitted:
        required.remove("voice")

    # -- required fields -----------------------------------------------------
    for p in required:
        v = cfg.get(p)
        if v is None or (isinstance(v, str) and not v.strip()):
            rep.err("missing-required", p, "Required field is missing, null, or empty (schema §2).")
    voice = cfg.get("voice")
    if provider_omitted and (voice is None or (isinstance(voice, str) and not voice.strip())):
        rep.warn("voice-needs-provider-pin", "provider",
                 "No provider and no voice: a save keeps the agent's stored provider, and `voice` is required "
                 "unless that one is %s. Send provider, and voice unless it is %s (schema §2/§5)."
                 % (OPENAI_PROVIDER, OPENAI_PROVIDER))

    # -- unknown / legacy / forbidden top-level keys -------------------------
    # NOTE: an unrecognized key is an ERROR here because the /validate endpoint (and this validator, its
    # offline twin) reject unknown keys. The create/update SAVE is more lenient — it relaxes
    # additionalProperties and SILENTLY DROPS an unknown/misspelled key rather than failing — which is
    # exactly why flagging it here matters: a typo the save would swallow (losing the field, unremarked)
    # is caught before it ships. fields.json must track the live v2 schema so a genuinely new v2 field is
    # not mistaken for a typo.
    recognized = set(toplevel) | EXTRA_TOPLEVEL_KEYS | set(forbidden) | set(RETIRED_TOPLEVEL_KEYS)
    for key in cfg:
        if key in RETIRED_TOPLEVEL_KEYS:
            alias_of = RETIRED_TOPLEVEL_KEYS[key]
            if alias_of:
                rep.warn("retired-alias", key,
                         "Retired alias of `%s` — rename the key to `%s`. Still accepted, and it wins over "
                         "`%s` when both are sent. A read of an agent that still carries a pinned override "
                         "returns it: move its value to `%s`, then drop the alias (schema §2)."
                         % (alias_of, alias_of, alias_of, alias_of))
                allowed = toplevel.get(alias_of, {}).get("enum")
                if allowed and cfg[key] is not None and cfg[key] not in allowed \
                        and not is_retired_provider(cfg[key]):
                    rep.err("bad-enum", key, "Value %r not in %s (schema §2)." % (cfg[key], allowed))
            else:
                rep.info("retired-field", key,
                         "Retired field — accepted and ignored on save, never returned; remove it (schema §2).")
        elif key in forbidden:
            reason = forbidden[key]
            if key == "firstMessage":
                rep.warn("forbidden-field", key,
                         "There is no `firstMessage` field in v2 — the opening line is `greeting`. "
                         "Move the text to `greeting` (schema §2 greeting note).")
            elif key in ("companyId", "environmentName"):
                rep.info("export-tag", key,
                         "Frontend export tag — the API ignores it, but if it differs from the target "
                         "company the UI treats this as a cross-company import (strips toolCall/sendSms, "
                         "replaces number IDs). Remove for a clean paste (schema §8).")
            elif key in ("presetType", "status", "lastConfigurationStep"):
                rep.info("system-managed", key,
                         "System-managed field — the platform owns it: on Expert-Mode save the editor sets it "
                         "from the loaded agent, and the server defaults it on create. Harmless in an export; "
                         "the generator omits it (schema §2).")
            elif key == "deepgramSettings":
                rep.info("not-authored", key,
                         "Deepgram-only provider settings, empty today: a stored field the platform keeps when "
                         "you leave it out, so echoing a read's value changes nothing. The generator omits it "
                         "(schema §1).")
            elif key in RESPONSE_ONLY_DIAGNOSTIC_KEYS:
                rep.info("response-only", key,
                         "Server-emitted, response-only — the platform writes this key, you don't: it reports "
                         "what a read or a save found (a SUCCESSFUL save can carry errorCodes; "
                         "optimizedSettings lists the values the platform would pick, applied by setting "
                         "each listed path yourself). Echoing it back has no effect; the generator omits it "
                         "(schema §1/§5).")
            else:
                rep.warn("forbidden-field", key,
                         "Do not author this field (%s). It is ignored or stripped on import (schema §1/§5)." % reason)
        elif key not in recognized:
            rep.err("unknown-field", key,
                    "Not a recognized v2 field — remove it. The /validate endpoint (and this validator) "
                    "reject unknown keys; the create/update save is worse, silently DROPPING them, so a typo "
                    "or a legacy v1 field (voiceAgentPrompt/extractionPrompt/transferEnabled/hangupEnabled/"
                    "resultsEndpoint) or a `_requiredResources` block would vanish unremarked (schema §1/§9).")

    # -- top-level enums -----------------------------------------------------
    for p, f in toplevel.items():
        if "enum" not in f or cfg.get(p) is None:
            continue
        # On an array field the enum constrains each ELEMENT, not the list itself (tone); those are
        # checked per element below, so a scalar membership test here would reject every valid list.
        if str(f.get("type", "")).endswith("[]"):
            continue
        if cfg[p] not in f["enum"] and not (p == "provider" and is_retired_provider(cfg[p])):
            rep.err("bad-enum", p, "Value %r not in %s (schema §2)." % (cfg[p], f["enum"]))
    for key in ("provider", "providerOverride"):
        retired = cfg.get(key)
        if is_retired_provider(retired):
            rep.warn("retired-provider-id", key,
                     "%r is the retired id of %r: read as that here, but a save that sends it is refused. "
                     "Emit %r (schema §2)." % (retired, RETIRED_PROVIDER_IDS[retired], RETIRED_PROVIDER_IDS[retired]))

    # -- numeric ranges ------------------------------------------------------
    for p, f in toplevel.items():
        if "range" in f and cfg.get(p) is not None:
            v = cfg[p]
            lo, hi = f["range"]
            if not is_num(v):
                rep.err("bad-type", p, "Expected a number in [%s, %s] (schema §3)." % (lo, hi))
            else:
                if f.get("type") == "int" and not float(v).is_integer():
                    rep.err("bad-type", p, "Must be an integer (schema §3).")
                if v < lo or v > hi:
                    rep.err("out-of-range", p, "%s out of range [%s, %s] (schema §3)." % (v, lo, hi))

    # -- types the enum/range loops above cannot reach ------------------------
    # A JSON string where a number belongs ("20") passes the required-field check and skips every range
    # check, which only runs on values that are already numbers — so it would reach the API unremarked.
    if cfg.get("agentName") is not None and not isinstance(cfg["agentName"], str):
        rep.err("bad-type", "agentName", "Expected a string (schema §2).")
    # The two outbound number ids are here too: a quoted id ("101") is not a number, so it skips the
    # integer check below, the sentinel check and the 0/1 comparisons in the outbound rules, and would
    # otherwise read as a real number id that the save then rejects as a type error.
    for p in ("maxCallDuration", "dialTime", "defaultOutboundNumberId", "failoverOutboundNumberId"):
        if cfg.get(p) is not None and not is_num(cfg[p]):
            rep.err("bad-type", p, "Expected a number, not %s (schema §2)." % type(cfg[p]).__name__)
    # The integer check in the range loop above only runs on fields that declare a `range`, so an
    # int-typed field without one (maxCallDuration, dialTime, the number IDs) would accept 30.5.
    for p, f in toplevel.items():
        if f.get("type") != "int" or "range" in f or cfg.get(p) is None:
            continue
        if is_num(cfg[p]) and not float(cfg[p]).is_integer():
            rep.err("bad-type", p, "Must be an integer (schema §3).")

    # -- outbound number dependency rules (schema §3.1-3.2) ------------------
    # Only 1 is magic (Automatic). Every other value -- including 2 -- is a literal company-owned
    # number ID; there is no backend "Random". Automatic (1) requires a real owned failover in BOTH
    # directions -- there is no inbound carve-out and no self-heal (schema §3, §8).
    direction = cfg.get("direction")
    don = cfg.get("defaultOutboundNumberId")
    if "failoverOutboundNumberId" in cfg and cfg["failoverOutboundNumberId"] is None:
        rep.err("null-failover", "failoverOutboundNumberId",
                "Omit the key instead of sending null — an explicit null is not a supported value, and on "
                "import it means exactly what an absent key means (referenced-resources.md#environment).")
    if don is not None:
        if don == 0:
            rep.err("number-zero", "defaultOutboundNumberId", "Must not be 0 (schema §3.1).")
        elif don == 1:
            if "failoverOutboundNumberId" not in cfg:
                rep.warn("outbound-automatic-no-failover", "failoverOutboundNumberId",
                         "Automatic (1) requires a real owned failoverOutboundNumberId in BOTH directions — "
                         "the save 400s without one and nothing self-heals it. Set a real owned number id "
                         "here (cloudtalk_list_numbers or the dashboard), or set defaultOutboundNumberId to a "
                         "real owned number id instead of 1 (referenced-resources.md#environment).")
            rep.environment("defaultOutboundNumberId", "phoneNumber",
                            "Automatic (1) — must be paired with a real owned failoverOutboundNumberId in "
                            "both directions. Reuse the agent's current failover; the config save does not "
                            "auto-pick a number (referenced-resources.md#environment).")
        else:
            if don == 2:
                rep.warn("outbound-leftover-default", "defaultOutboundNumberId",
                         "defaultOutboundNumberId is 2, which is NOT a backend \"Random\" selector — only 1 is "
                         "magic. 2 is a literal phone-number ID your company rarely owns; when it doesn't, the save is "
                         "refused by name (\"outbound number 2 does not exist or does not belong to the "
                         "company\"). Set a real owned number id (cloudtalk_list_numbers or the dashboard), "
                         "or keep 2 when the agent's read or the number list shows it really is your number "
                         "(referenced-resources.md#environment).")
            rep.environment("defaultOutboundNumberId", "phoneNumber",
                            "Specific outbound number ID — must be a real number your company owns; obtain it "
                            "from cloudtalk_list_numbers or reuse the one already on your agent "
                            "(referenced-resources.md#environment).")

    # -- inbound must speak first (schema §3.3) ------------------------------
    if direction == "inbound" and cfg.get("startSpeakingFirst") is not True:
        rep.err("inbound-speak-first", "startSpeakingFirst",
                "Must be true when direction == \"inbound\" (schema §3.3).")
    elif direction == "outbound" and cfg.get("startSpeakingFirst") is False:
        rep.warn("outbound-speak-first", "startSpeakingFirst",
                 "An outbound agent with startSpeakingFirst: false stays silent until the contact it just "
                 "called speaks — the call opens with dead air. Set true and give it an identifying "
                 "greeting (behavioral §6).")

    # -- provider / language / llm consistency (schema §4-5) -----------------
    provider = resolve_provider(cfg)
    for field in ("provider", "llm"):
        if not effective(cfg, field):
            rep.info("%s-unset" % field, field,
                     "No `%s` — a save keeps the agent's stored one and nothing re-selects it, so whatever "
                     "the agent (often a blank shell) has stays. Emit it (schema §5)." % field)
    def check_served(code, where):
        # The save refuses a code the provider does not serve. As for the llm: an ERROR when the provider
        # is sent (or no provider serves the code at all), a WARN when it is only the create tree's guess,
        # since an edit keeps the stored provider, which this cannot see.
        if provider_serves_language(provider, code):
            return
        if sent_provider in PROVIDER_LANGS or not any(
                provider_serves_language(p, code) for p in PROVIDER_LANGS):
            rep.err("language-not-supported", where,
                    "%r is not served by the provider (%s) — the save is refused with a 422 "
                    "LANGUAGE_NOT_SUPPORTED. Pick a language it serves, or a provider that serves this one "
                    "(schema §4.3/§5)." % (code, provider))
        else:
            rep.warn("language-provider-mismatch", where,
                     "%r is not served by the provider this config would get on create (%s); on an edit the "
                     "stored provider decides, so send provider explicitly (schema §4.3/§5)." % (code, provider))

    lang = cfg.get("language")
    if isinstance(lang, str) and lang:
        check_served(lang, "language")

    sec = cfg.get("secondaryLanguages")
    if sec:
        if provider == "deepgram":
            rep.err("deepgram-multilingual", "secondaryLanguages",
                    "Deepgram has no secondaryLanguages mode — the save keeps a Deepgram provider as sent and "
                    "the agent cannot serve the secondary languages (schema §3.7). Set provider: "
                    "'elevenlabs' or drop secondaryLanguages.")
        elif sent_provider not in ("elevenlabs", OPENAI_PROVIDER):
            rep.err("multilingual-needs-elevenlabs-pin", "provider",
                    "secondaryLanguages is set — set provider: 'elevenlabs'. Multilingual requires ElevenLabs "
                    "(or GPT-Live on a GPT-Live agent), and a save without a provider keeps the agent's stored "
                    "one: a Deepgram agent would stay on Deepgram (schema §5).")
    if cfg.get("knowledgeBaseIds"):
        if sent_provider == "deepgram":
            rep.warn("deepgram-knowledge-base", "provider",
                     "Deepgram cannot serve knowledge bases — the save keeps the provider as sent, but the "
                     "agent will not use them. Set provider: 'elevenlabs' (schema §5).")
        elif sent_provider not in ("elevenlabs", OPENAI_PROVIDER):
            rep.warn("kb-needs-elevenlabs-pin", "provider",
                     "knowledgeBaseIds is set — a KB needs ElevenLabs (or GPT-Live, which reads it only as "
                     "inline text); set provider: 'elevenlabs' explicitly. An omitted provider keeps the "
                     "agent's stored one, which may be Deepgram (schema §5).")
    if isinstance(sec, list):
        for i, code in enumerate(sec):
            if not isinstance(code, str):
                rep.err("bad-type", "secondaryLanguages[%d]" % i,
                        "Expected a language-code string, not %s (schema §4.3)." % type(code).__name__)
            else:
                check_served(code, "secondaryLanguages[%d]" % i)
        # A multilingual set takes only codes ElevenLabs lists exactly, the primary included, whatever the
        # provider (GPT-Live's own list on a GPT-Live agent): en-US or pt-BR cannot join it on ElevenLabs,
        # and `multi` is an agent's only language everywhere.
        via = OPENAI_PROVIDER if sent_provider == OPENAI_PROVIDER else "elevenlabs"
        via_name = "GPT-Live" if via == OPENAI_PROVIDER else "ElevenLabs"
        seen = set()
        entries = [("language", lang)] + [("secondaryLanguages[%d]" % i, c) for i, c in enumerate(sec)]
        for where, code in entries if sec else []:
            if not isinstance(code, str) or not code or code.lower() in seen:
                continue
            seen.add(code.lower())
            served_anywhere = any(provider_serves_language(p, code) for p in PROVIDER_LANGS)
            if served_anywhere and (code.lower() == "multi" or not provider_lists_language(via, code)):
                gpt_live_way_out = ""
                if provider_omitted and code.lower() != "multi" and provider_lists_language(OPENAI_PROVIDER, code):
                    gpt_live_way_out = "; an agent already on GPT-Live sends provider: %s" % OPENAI_PROVIDER
                rep.err("multilingual-combination", where,
                        "%r cannot join a multilingual set — every code in it, the primary included, must be "
                        "one %s lists exactly, and `multi` stands only alone, or the save is refused with a "
                        "422. Use the plain code (en-US → en, pt-BR → pt)%s (schema §4.3)."
                        % (code, via_name, gpt_live_way_out))
    elif sec is not None:
        rep.err("bad-type", "secondaryLanguages", "Expected a list of language codes (schema §3.7).")

    for key in ("llm", "llmOverride"):
        value = cfg.get(key)
        if value is not None and not isinstance(value, str):
            rep.err("bad-type", key,
                    "Expected a canonical model-ID string such as 'anthropic - claude-haiku-4-5', not %s — "
                    "the API refuses any other type (schema §4.2)." % type(value).__name__)
    llm = effective(cfg, "llm")
    if isinstance(llm, str) and llm:
        canonical = LEGACY_LLM_ALIASES.get(llm) or NATIVE_LLM_MASKS.get(llm) or llm
        if llm in LEGACY_LLM_ALIASES:
            rep.info("llm-legacy-alias", "llm",
                     "%r is a legacy alias — accepted but normalized to %r on save; prefer the canonical ID (schema §4.2)." % (llm, canonical))
        elif llm in NATIVE_LLM_MASKS:
            rep.info("llm-native-mask", "llm",
                     "%r is Deepgram's native mask — accepted and normalized to %r on save; prefer the canonical ID (schema §4.2)." % (llm, canonical))
        offered = PROVIDER_MODELS[provider]
        if canonical not in set().union(*PROVIDER_MODELS.values()):
            rep.err("llm-invalid", "llm",
                    "%r is not a model the API knows — the save is refused with a 422 LLM_OVERRIDE_INVALID. "
                    "Use a canonical ID from schema §4.2." % llm)
        elif canonical not in offered and sent_provider in PROVIDER_MODELS:
            rep.err("llm-provider-mismatch", "llm",
                    "%r is not offered by the provider (%s) — the save is refused with a 422 "
                    "LLM_OVERRIDE_NOT_AVAILABLE_FOR_PROVIDER (schema §4.2)." % (canonical, provider))
        elif canonical not in offered:
            # No provider sent: `provider` is the create decision tree's guess; an edit keeps the stored one.
            rep.warn("llm-provider-mismatch-inferred", "llm",
                     "%r is not offered by the provider this config would get on create (%s); on an edit the "
                     "stored provider decides, so send provider explicitly (schema §4.2/§5)." % (canonical, provider))

    # -- dialTime (schema §3.8) ----------------------------------------------
    dt = cfg.get("dialTime")
    if dt is not None and is_num(dt) and dt != 0:
        if not (5 <= dt <= 120):
            rep.err("dial-time", "dialTime", "If non-zero, must be 5-120 s (schema §3.8).")
        elif dt > 90:
            # The save accepts the whole 5-120 range; the dispatcher that actually places the call does
            # not, so a stored 120 means every outbound attempt is refused at dial time.
            rep.warn("dialtime-dispatch-limit", "dialTime",
                     "%s s saves fine but call dispatch rejects anything above 90 s — the call is never "
                     "placed. Keep dialTime at 90 or below (schema §3.8)." % dt)

    # -- elevenLabsSettings (schema §10) -------------------------------------
    els = cfg.get("elevenLabsSettings")
    if els is not None and not isinstance(els, dict):
        rep.err("bad-type", "elevenLabsSettings", "Expected an object (schema §10).")
    if isinstance(els, dict):
        for key, val in els.items():
            shape = ELEVENLABS_SETTING_SHAPES.get(key)
            where = "elevenLabsSettings.%s" % key
            if val is None and key in ELEVENLABS_SETTINGS_READ_AS_NULL:
                continue
            if shape is None:
                # The /validate endpoint (and this validator) reject unknown keys recursively; the save
                # silently drops them. Flagging here catches what the save would swallow unremarked.
                rep.err("unknown-field", where,
                        "Not a documented elevenLabsSettings field — the /validate endpoint (and this "
                        "validator) reject unknown keys, including nested ones; the save silently drops them. "
                        "Allowed: %s (schema §10)." % ", ".join(sorted(ELEVENLABS_SETTING_SHAPES)))
            elif shape == "bool" and not isinstance(val, bool):
                rep.err("bad-type", where, "Expected true or false, not %s (schema §10)."
                        % type(val).__name__)
            elif isinstance(shape, (set, frozenset)):
                # Type before membership — an unhashable value must report, not crash the checker.
                if not isinstance(val, str):
                    rep.err("bad-type", where, "Expected a string (schema §10).")
                elif val not in shape:
                    rep.err("bad-enum", where, "Must be one of %s (schema §10)." % sorted(shape))
            elif shape == "str[]" and (not isinstance(val, list)
                                       or not all(isinstance(k, str) and k.strip() for k in val)):
                rep.err("bad-type", where, "Expected a list of non-empty strings (schema §10).")
            elif shape == "object":
                check_background_sound(val, where, rep)
        terms = els.get("interruptionIgnoreTerms")
        if isinstance(terms, list) and terms and not els.get("interruptionIgnoreTermLanguages"):
            rep.warn("interruption-terms-no-languages", "elevenLabsSettings.interruptionIgnoreTermLanguages",
                     "interruptionIgnoreTerms is set but interruptionIgnoreTermLanguages is empty — set the "
                     "two together (especially on a multilingual agent); a half-configured ignore-terms set "
                     "silently does nothing at runtime (schema §10).")
        if provider != "elevenlabs":
            rep.warn("elevenlabs-settings-ignored", "elevenLabsSettings",
                     "The provider is %s — elevenLabsSettings is ignored (schema §10)." % provider)

    validate_openai_settings(cfg, rep, sent_provider)

    # -- voice ---------------------------------------------------------------
    if voice is not None and not isinstance(voice, str):
        rep.err("bad-type", "voice", "Expected a voice ID string (schema §2).")
    elif voice in OPENAI_VOICES:
        rep.err("voice-not-in-library", "voice",
                "%r is a GPT-Live voice, not a voice-library ID — the save refuses it (VOICE_NOT_FOUND). A "
                "GPT-Live agent sets it as openaiSettings.voice; `voice` takes a library ID "
                "(schema §4.4/§12)." % voice)
    elif isinstance(voice, str) and voice and voice not in KNOWN_VOICE_IDS:
        rep.warn("voice-unknown", "voice",
                 "Voice ID is not in the documented default set (schema §4.4). Valid if it exists in the "
                 "voice library — pick from the dashboard voice picker for the full catalog — otherwise "
                 "import fails (schema §3.5).")

    # -- country tabs and language instructions (schema §13) -----------------
    validate_country_overrides(cfg, rep, direction, provider, sent_provider)

    # -- tone / verbosity (identity presets, schema §11) ---------------------
    tone = cfg.get("tone")
    if isinstance(tone, list):
        for i, t in enumerate(tone):
            if not isinstance(t, str) or t not in TONE_PRESETS:
                rep.err("bad-enum", "tone[%d]" % i,
                        "%r is not a tone preset — tone is a fixed 6-label allowlist %s, no free text (schema §11)."
                        % (t, sorted(TONE_PRESETS)))
        # Advisory only: the save accepts any number of allowlisted labels, and duplicates are deduped
        # server-side, so the count that matters is the distinct one.
        distinct_labels = {t for t in tone if isinstance(t, str)}
        if len(distinct_labels) > 2:
            rep.warn("tone-many-labels", "tone",
                     "%d distinct tone labels — prefer one or two: only one- and two-label combinations "
                     "have been validated, and a wider blend expresses each preset more weakly "
                     "(schema §11)." % len(distinct_labels))
    elif tone is not None:
        rep.err("bad-type", "tone", "Expected a list of tone presets (schema §11).")

    # verbosity accepts "" (unset), mirroring the empty-triggerType parity.
    verbosity = cfg.get("verbosity")
    if verbosity not in ("", None):
        if not isinstance(verbosity, str):
            rep.err("bad-type", "verbosity", "Expected a verbosity string (schema §11).")
        elif verbosity not in VERBOSITIES:
            rep.err("bad-enum", "verbosity",
                    "Value %r not in %s (schema §11)." % (verbosity, sorted(VERBOSITIES)))

    # -- skills / scenarios / behavioral -------------------------------------
    validate_skills(cfg, rep, direction, fields)
    validate_scenarios(cfg, rep)
    validate_guardrails(cfg, rep)
    behavioral_lints(cfg, rep, direction, provider)
    flag_sentinels(cfg, rep)

    # -- knowledge base reference --------------------------------------------
    kbs = cfg.get("knowledgeBaseIds")
    if isinstance(kbs, list):
        for i, k in enumerate(kbs):
            if not isinstance(k, str) or not k.strip():
                rep.err("bad-type", "knowledgeBaseIds[%d]" % i,
                        "Expected a non-empty knowledge-base ID string (schema §2).")
        if kbs:
            rep.reference("knowledgeBaseIds", "knowledgeBase",
                          "Each ID must be an ACTIVE knowledge base in the target company; create it first "
                          "(referenced-resources.md#knowledge-bases).")
    elif kbs is not None:
        rep.err("bad-type", "knowledgeBaseIds",
                "Expected a list of knowledge-base ID strings (schema §2).")


# ---------------------------------------------------------------------------
def provider_lists_language(provider, code):
    """The provider's set holds `code` exactly (case-insensitive) — the bar a multilingual set must clear."""
    langs = PROVIDER_LANGS.get(provider, DEEPGRAM_LANGS)
    return isinstance(code, str) and code.lower() in {c.lower() for c in langs}


def provider_serves_language(provider, code):
    """schema.md §4.3 — the save's rule (voice-agent-api `isLanguageSupportedByProvider`): the exact code,
    else its base code before the `-` (`en-US` on ElevenLabs is served as `en`), except the regional codes
    that are distinct languages (`zh-TW`, `zh-Hant`, `zh-HK`)."""
    if not isinstance(code, str):
        return False
    if provider_lists_language(provider, code):
        return True
    lower = code.lower()
    return lower not in UNMAPPABLE_LANG_VARIANTS and "-" in lower and \
        provider_lists_language(provider, lower.split("-", 1)[0])


def base_language(code):
    return code.lower().split("-", 1)[0].split("_", 1)[0]


def tab_opens_in(provider, code):
    """A country tab's calls can open in `code` on `provider`: a language the provider serves, and on
    Deepgram one the turbo voices that speak its calls cover as well."""
    if not provider_serves_language(provider, code):
        return False
    return provider != "deepgram" or base_language(code) in TURBO_VOICE_LANGS


def check_language_text(text, where, rep):
    if text is None:
        return
    if not isinstance(text, str):
        rep.err("bad-type", where, "Expected a string (schema §13).")
    elif len(text) > MAX_LANGUAGE_TEXT:
        rep.err("override-limit-exceeded", where,
                "%d characters — at most %d are allowed, or the save is refused with a 422 "
                "OVERRIDE_LIMIT_EXCEEDED (schema §13)." % (len(text), MAX_LANGUAGE_TEXT))


def _check_tab_countries(countries, where, claimed, rep):
    if countries is not None and not isinstance(countries, list):
        rep.err("bad-type", where, "Expected a list of country codes such as [\"DE\", \"AT\"] (schema §13).")
        return
    if not countries:
        rep.err("override-countries-required", where,
                "A country tab needs at least one country, or the save is refused with a 422 "
                "OVERRIDE_COUNTRIES_REQUIRED (schema §13).")
        return
    if len(countries) > MAX_OVERRIDE_COUNTRIES:
        rep.err("override-limit-exceeded", where,
                "%d countries — at most %d per tab, or the save is refused with a 422 OVERRIDE_LIMIT_EXCEEDED "
                "(schema §13)." % (len(countries), MAX_OVERRIDE_COUNTRIES))
        return
    for j, country in enumerate(countries):
        at = "%s[%d]" % (where, j)
        if not isinstance(country, str):
            rep.err("bad-type", at, "Expected a country code string such as \"DE\" (schema §13).")
        elif country not in OVERRIDE_COUNTRIES:
            if country.upper() in OVERRIDE_COUNTRIES:
                hint = "write it in uppercase, %r" % country.upper()
            elif country.upper() == "UK":
                hint = "the United Kingdom is \"GB\""
            else:
                hint = "use an uppercase country code from the list in schema §13"
            rep.err("override-country-invalid", at,
                    "%r is not a country a caller's number can belong to: %s. The save refuses it with a 422 "
                    "OVERRIDE_COUNTRY_INVALID (schema §13)." % (country, hint))
        elif country in claimed:
            rep.err("override-country-duplicate", at,
                    "%r is already listed — each country belongs to one tab only, or the save is refused with a "
                    "422 OVERRIDE_COUNTRY_DUPLICATE (schema §13)." % country)
        else:
            claimed.add(country)
            if country in COUNTRIES_NO_CALL_MATCHES:
                rep.warn("override-country-no-call", at,
                         "%r is accepted, but no call matches it: its numbers count as %r. List %r instead "
                         "(schema §13)." % (country, COUNTRIES_NO_CALL_MATCHES[country],
                                            COUNTRIES_NO_CALL_MATCHES[country]))
    _check_shared_number_countries(countries, where, rep)
    _check_mobiles_elsewhere(countries, where, rep)


def _check_shared_number_countries(countries, where, rep):
    listed = [c for c in countries if isinstance(c, str)]
    missing = sorted(SHARED_NUMBER_COUNTRIES - set(listed))
    partial = [j for j, c in enumerate(countries) if c in ("BL", "MF")]
    if partial and missing:
        rep.warn("override-country-shared-numbers", "%s[%d]" % (where, partial[0]),
                 "Saint-Martin (MF), Saint-Barthélemy (BL) and Guadeloupe (GP) share their numbers: every mobile "
                 "counts as GP, and a landline as one of the three by its range. List GP, BL and MF together "
                 "in this tab (add %s), or many of its callers get another tab or the Default (schema §13)."
                 % ", ".join(missing))


def _check_mobiles_elsewhere(countries, where, rep):
    for j, country in enumerate(countries):
        neighbour = MOBILES_COUNT_AS.get(country) if isinstance(country, str) else None
        if neighbour and neighbour not in countries:
            which = "mobiles starting 07924" if country == "IM" else "mobiles"
            rep.warn("override-country-mobiles-elsewhere", "%s[%d]" % (where, j),
                     "%r matches landlines, but its %s count as %r: those callers get another tab or the "
                     "Default. Listing %r in this tab covers them, but takes all of its callers too, so ask "
                     "the user (schema §13)." % (country, which, neighbour, neighbour))


def _check_tab_language(cfg, language, where, rep, provider, sent_provider):
    if language in (None, ""):
        rep.err("missing-required", where, "A country tab needs its opening language (schema §13).")
        return
    if not isinstance(language, str):
        rep.err("bad-type", where, "Expected a language-code string (schema §13).")
        return
    if language == "multi":
        rep.err("language-not-supported", where,
                "`multi` is no opening language, so no tab uses it, on any provider: give the tab the language "
                "its callers speak. The save refuses it with a 422 LANGUAGE_NOT_SUPPORTED (schema §13).")
        return
    if not tab_opens_in(provider, language):
        if sent_provider in PROVIDER_LANGS or not any(tab_opens_in(p, language) for p in PROVIDER_LANGS):
            rep.err("language-not-supported", where,
                    "A %s tab cannot open in %r — the save is refused with a 422 LANGUAGE_NOT_SUPPORTED. On "
                    "ElevenLabs and GPT-Live a tab takes a language the provider serves; on Deepgram one "
                    "Deepgram serves except ca, et, lt, lv and th (schema §4.3/§13)." % (provider, language))
        else:
            rep.warn("language-provider-mismatch", where,
                     "A tab in %r cannot open on the provider this config would get on create (%s); on an edit "
                     "the stored provider decides, so send provider explicitly (schema §13)." % (language, provider))
        return
    # Only a sent Deepgram provider settles that the tab needs no repertoire language: with none sent, an
    # agent this config would create on Deepgram may be stored on ElevenLabs or GPT-Live.
    if sent_provider == "deepgram":
        return
    secondary = cfg.get("secondaryLanguages")
    agent_languages = [cfg.get("language")] + (secondary if isinstance(secondary, list) else [])
    if any(isinstance(code, str) and code.lower() == language.lower() for code in agent_languages):
        return
    message = ("%r is not one of the agent's languages — on ElevenLabs and GPT-Live a tab opens in `language` "
               "or one of `secondaryLanguages`, so add it there; nothing adds it for you (schema §13)." % language)
    if sent_provider == provider:
        rep.err("override-language-not-in-repertoire", where,
                message + " The save refuses it with a 422 OVERRIDE_LANGUAGE_NOT_IN_REPERTOIRE.")
    else:
        rep.warn("override-language-not-in-repertoire", where,
                 message + " No provider is sent, so on an edit the stored one decides (a Deepgram agent needs "
                 "no such language); send provider to settle it.")


def _check_tab_gpt_live_voice(voice, where, rep, sent_provider):
    """A GPT-Live voice name is a tab voice only on GPT-Live; elsewhere the save looks it up in the voice
    library and refuses it as not found."""
    if sent_provider == OPENAI_PROVIDER:
        return
    message = ("%r is a GPT-Live voice, not a voice-library ID: only a GPT-Live agent's tab speaks one, and on "
               "ElevenLabs or Deepgram the save refuses it (VOICE_NOT_FOUND). Give the tab a library voice "
               "(schema §4.4/§13)." % voice)
    if sent_provider in PROVIDER_LANGS:
        rep.err("voice-not-in-library", where, message)
    else:
        rep.warn("voice-not-in-library", where, message + " No provider is sent, so on an edit the stored one decides.")


def validate_country_overrides(cfg, rep, direction, provider, sent_provider):
    """schema.md §13 — the save's rules for `countryOverrides` and `languageInstructions`, at the save's paths.
    Past MAX_COUNTRY_OVERRIDES the save reports only the limit and checks no tab, and so does this."""
    check_language_text(cfg.get("languageInstructions"), "languageInstructions", rep)
    tabs = cfg.get("countryOverrides")
    if tabs is None:
        return
    if not isinstance(tabs, list):
        rep.err("bad-type", "countryOverrides", "Expected a list of country tabs (schema §13).")
        return
    if len(tabs) > MAX_COUNTRY_OVERRIDES:
        rep.err("override-limit-exceeded", "countryOverrides",
                "%d country tabs — at most %d are allowed, or the save is refused with a 422 "
                "OVERRIDE_LIMIT_EXCEEDED (schema §13)." % (len(tabs), MAX_COUNTRY_OVERRIDES))
        return
    claimed = set()
    for i, tab in enumerate(tabs):
        where = "countryOverrides[%d]" % i
        if not isinstance(tab, dict):
            rep.err("bad-type", where, "Expected a country tab object {%s} (schema §13)."
                    % ", ".join(COUNTRY_OVERRIDE_FIELDS))
            continue
        for key in tab:
            if key not in COUNTRY_OVERRIDE_FIELDS:
                rep.err("unknown-field", "%s.%s" % (where, key),
                        "Not a country tab field — the /validate endpoint (and this validator) reject unknown "
                        "keys; the save silently drops them. Allowed: %s (schema §13)."
                        % ", ".join(COUNTRY_OVERRIDE_FIELDS))
        _check_tab_countries(tab.get("countries"), where + ".countries", claimed, rep)
        _check_tab_language(cfg, tab.get("language"), where + ".language", rep, provider, sent_provider)
        voice = tab.get("voice")
        if voice in (None, ""):
            rep.err("missing-required", where + ".voice", "A country tab needs its voice (schema §13).")
        elif not isinstance(voice, str):
            rep.err("bad-type", where + ".voice", "Expected a voice ID string (schema §13).")
        elif voice in OPENAI_VOICES:
            _check_tab_gpt_live_voice(voice, where + ".voice", rep, sent_provider)
        elif voice not in KNOWN_VOICE_IDS:
            rep.warn("voice-unknown", where + ".voice",
                     "Voice ID is not in the documented default set (schema §4.4). Valid if it exists in the "
                     "voice library — pick one that speaks the tab's language in the dashboard voice picker — "
                     "otherwise the save is refused (schema §13).")
        greeting = tab.get("greeting")
        check_language_text(greeting, where + ".greeting", rep)
        check_language_text(tab.get("languageInstructions"), where + ".languageInstructions", rep)
        if greeting in (None, ""):
            if direction == "inbound":
                rep.warn("inbound-greeting", where + ".greeting",
                         "A tab without a greeting opens its inbound calls with a generic phrase in the tab's "
                         "language, never the Default's greeting: write the Default's greeting in the tab's "
                         "language (behavioral §5).")
            elif direction == "outbound":
                rep.warn("outbound-greeting", where + ".greeting",
                         "A tab without a greeting opens its outbound calls with dead air, never the Default's "
                         "greeting: write the Default's greeting in the tab's language (behavioral §5).")


def effective(cfg, field):
    """The value the API uses for `provider` / `llm`: a retired alias wins when both are sent, and a retired
    provider id reads as its current one."""
    value = cfg.get(field)
    for key, alias_of in RETIRED_TOPLEVEL_KEYS.items():
        if alias_of == field and cfg.get(key):
            value = cfg[key]
            break
    if field == "provider":
        return RETIRED_PROVIDER_IDS.get(value, value) if isinstance(value, str) else None
    return value


def is_retired_provider(value):
    return isinstance(value, str) and value in RETIRED_PROVIDER_IDS


def validate_openai_settings(cfg, rep, sent_provider):
    """schema.md §12 — the shape is checked on every provider, the values only on a GPT-Live agent, the
    only one that reads the block. An absent block keeps the stored one, so nothing is assumed."""
    if "openaiSettings" not in cfg:
        return
    settings = cfg["openaiSettings"]
    if not isinstance(settings, dict):
        rep.err("bad-type", "openaiSettings", "Expected an object {voice, reasoningEffort} (schema §12).")
        return
    for key, val in settings.items():
        where = "openaiSettings.%s" % key
        allowed = OPENAI_SETTING_ENUMS.get(key)
        if allowed is None:
            rep.err("unknown-field", where,
                    "Not a documented openaiSettings field — the /validate endpoint (and this validator) reject "
                    "unknown keys, including nested ones. Allowed: %s (schema §12)."
                    % ", ".join(sorted(OPENAI_SETTING_ENUMS)))
        elif not isinstance(val, str):
            rep.err("bad-type", where, "Expected a string (schema §12).")
        elif sent_provider == OPENAI_PROVIDER and val and val not in allowed:
            rep.err("bad-enum", where, "%r is not one of %s — the save refuses it (schema §12)."
                    % (val, sorted(allowed)))
    if sent_provider in ("elevenlabs", "deepgram"):
        rep.warn("openai-settings-ignored", "openaiSettings",
                 "The provider is %s — openaiSettings is kept as sent but not read (schema §12)." % sent_provider)
    elif not sent_provider:
        rep.warn("openai-settings-needs-provider-pin", "provider",
                 "openaiSettings is read only on an %s agent, and a save without a provider keeps the agent's "
                 "stored one. Send provider (schema §5/§12)." % OPENAI_PROVIDER)


def resolve_provider(cfg):
    """The config's `provider` (or its retired alias), else the decision tree a create fills it from
    (schema.md §5). On an update an omitted provider keeps the stored one, which this cannot see."""
    chosen = effective(cfg, "provider")
    if chosen in PROVIDER_LANGS:
        return chosen
    if cfg.get("secondaryLanguages"):
        return "elevenlabs"
    lang = cfg.get("language")
    if isinstance(lang, str) and lang.strip():
        # voice-agent-api `selectProviderV3`: a code only Deepgram lists exactly (`multi`, en-US, pt-BR…)
        # goes to Deepgram (rule 2), anything ElevenLabs serves to ElevenLabs (rule 3) — a plain code
        # Deepgram also lists (ca/et/lv/lt/th) included — and the rest to Deepgram (rule 4).
        if provider_lists_language("deepgram", lang) and not provider_lists_language("elevenlabs", lang):
            return "deepgram"
        if provider_serves_language("elevenlabs", lang):
            return "elevenlabs"
        return "deepgram"
    return "elevenlabs"


def _check_properties(props, where, rep, level="ERROR", allow_values=False):
    """`allow_values` is true only for extractData: a transfer's customProperties have no allowedValues.
    The save drops the key there without a word; the validate endpoint refuses it as an unknown field."""
    if not isinstance(props, list):
        rep.at(level, "bad-type", where, "Expected a list of {name, type, description}.")
        return
    total = 0
    for idx, p in enumerate(props):
        loc = "%s[%d]" % (where, idx)
        if not isinstance(p, dict):
            rep.at(level, "bad-type", loc, "Each property must be an object {name, type, description}.")
            continue
        for k in ("name", "type", "description"):
            if not p.get(k):
                rep.at(level, "missing-required", "%s.%s" % (loc, k), "Required (schema §6.3).")
        t = p.get("type")
        if t is not None and (not isinstance(t, str) or t not in PROPERTY_TYPES):
            rep.at(level, "bad-enum", "%s.type" % loc,
                   "Must be UPPERCASE one of %s (schema §6.3); got %r." % (sorted(PROPERTY_TYPES), t))
        if "allowedValues" not in p:
            continue
        if not allow_values:
            rep.err("unknown-field", "%s.allowedValues" % loc,
                    "allowedValues belongs on extractData properties only; the save drops it here without "
                    "a word, so the list would be lost, and the validate endpoint refuses it as an unknown "
                    "field (schema §6.1, §6.3).")
            continue
        total += _check_allowed_values(p, "%s.allowedValues" % loc, rep, level)
    if allow_values and total > MAX_ALLOWED_VALUES_PER_SKILL:
        rep.at(_semantic_level(level), "allowed-values-total", where,
               "%d allowed values across the properties: the save accepts at most %d per skill. Keep the "
               "closed lists to the fields that need them (schema §6.3)." % (total, MAX_ALLOWED_VALUES_PER_SKILL))


def _semantic_level(level):
    """A switched-off skill's value problems don't block its save (the API reports them as warnings), but
    they are refused the moment the skill is switched on, so they stay louder than a note."""
    return "ERROR" if level == "ERROR" else "WARN"


def _simple_fold(text):
    """Go's strings.EqualFold, which the save compares allowed values with, uses simple case folding: Σ, σ
    and ς are one letter, and so are the micro sign and Greek mu, while ß and "ss" are not, and dotless ı
    is no I. Python's casefold() is the full folding: it agrees wherever it gives one character, and where
    it gives several (ß to "ss") the simple folding is the one-character lowercase, or the character itself."""
    def fold(ch):
        full = ch.casefold()
        if len(full) == 1:
            return full
        lower = ch.lower()
        return lower if len(lower) == 1 else ch
    return "".join(fold(ch) for ch in text)


def _check_allowed_values(prop, where, rep, level):
    """schema §6.3 — an extractData property's closed set, judged as voice-agent-api judges it: on the
    trimmed values, and only as many one by one as a property may hold. Returns how many values the list
    adds to the skill's total."""
    values = prop.get("allowedValues")
    if values is None:
        return 0                                    # the save reads null as no list: free text
    if not isinstance(values, list):
        rep.err("bad-type", where, "Expected a list of strings, or the key left out for free text (schema §6.3).")
        return 0
    if not values:
        return 0
    sem = _semantic_level(level)
    prop_type = prop.get("type")
    if isinstance(prop_type, str) and prop_type in PROPERTY_TYPES - ALLOWED_VALUE_TYPES:
        rep.at(sem, "allowed-values-type", where,
               "allowedValues is accepted on STRING and ARRAY properties only; a %s property takes no list. "
               "Make it a STRING with the outcomes as values, or drop the list (schema §6.3)." % prop_type)
    if len(values) > MAX_ALLOWED_VALUES_PER_PROPERTY:
        rep.at(sem, "allowed-values-too-many", where,
               "%d values: the save accepts at most %d per property (schema §6.3)."
               % (len(values), MAX_ALLOWED_VALUES_PER_PROPERTY))
    first_at = {}                                   # folded value -> index of its first occurrence
    for i, raw in enumerate(values[:MAX_ALLOWED_VALUES_PER_PROPERTY]):
        loc = "%s[%d]" % (where, i)
        if not isinstance(raw, str):
            rep.err("bad-type", loc, "Each allowed value must be a string (schema §6.3); got %r." % (raw,))
            continue
        value = raw.strip(GO_WHITESPACE)
        if not value:
            rep.at(sem, "allowed-value-empty", loc, "An allowed value must not be empty (schema §6.3).")
            continue
        if value != raw:
            rep.info("allowed-value-spaces", loc,
                     "%r is stored without its surrounding spaces, and the extraction answers with the trimmed "
                     "value (schema §6.3)." % raw)
        if len(value) > MAX_ALLOWED_VALUE_LENGTH:
            rep.at(sem, "allowed-value-too-long", loc,
                   "%d characters: an allowed value has at most %d (schema §6.3)."
                   % (len(value), MAX_ALLOWED_VALUE_LENGTH))
        if "{{" in value:
            rep.at(sem, "allowed-value-variable", loc,
                   "An allowed value is fixed text and cannot contain a {{variable}} (schema §6.3).")
        folded = _simple_fold(value)
        if folded in first_at:
            rep.at(sem, "allowed-value-duplicate", loc,
                   "Repeats allowedValues[%d]; values differing only in letter case count as the same "
                   "(schema §6.3)." % first_at[folded])
            continue
        first_at[folded] = i
    return len(values)


def _check_transfer_destination(rule, where, rep, enabled=True, direction=None,
                                allowed=TRANSFER_DESTINATIONS):
    """schema §6.1. A direct destination needs BOTH halves of its pair — agentId + agentExtension, or
    groupId + groupExtension — because the extension is part of the dial. Nothing downstream checks the
    values: the frontend forwards them verbatim, the API has no agent/group ownership check, and the
    runtime dials them raw, so a wrong or half-set target fails only mid-call — where advanced transfer is
    enabled the AI announces the failure and resumes, but on a cold fallback the caller is dropped
    silently. Hence: never guess a value, an empty string is worse than an absent key, and an incomplete
    target on a switched-off skill is something to finish in the dashboard rather than an import error.
    `allowed` is TRANSFER_RULE_DESTINATIONS for a transferToHuman rule, which may also dial an external
    number; answerQuestions.transferConfig keeps the default set (schema §6.5)."""
    if "destination" not in rule:
        rep.err("missing-required", "%s.destination" % where,
                "Required on every rule the config carries — a rule without the key is rejected on import "
                "(422). Use \"\" while the target is undecided (schema §6.1).")
        return
    dest = rule.get("destination")
    if not isinstance(dest, str):
        # Type before membership — an unhashable value must report, not crash the checker.
        rep.err("bad-type", "%s.destination" % where,
                "Expected a string — one of %s, or \"\" while undecided (schema §6.1)." % sorted(allowed))
        return
    if not dest.strip():
        # Unset is only legal while the skill is off; an enabled rule with nowhere to go is an error the
        # same way the API treats it (disabled unit → warning, enabled unit → error).
        if enabled:
            rep.err("missing-required", "%s.destination" % where,
                    "An enabled transfer rule needs a real destination — \"\" means \"not decided yet\", which "
                    "is only legal while the skill is switched off. Set agent/group (with the id AND the "
                    "extension), or — if you have authored a real rule you can't fully ground yet — ship the "
                    "skill `enabled: false` and KEEP the rule (its condition, destination, and whatever id you "
                    "have), omitting only the identifier you're still missing; emptying `rules` discards real "
                    "work (schema §6.1).")
        else:
            rep.info("unfinished-transfer", where,
                     "destination is unset: once the user names the team and its extension, switch the skill "
                     "on, fill the target and change the callback lines to a handoff in one save (fallback: "
                     "they pick it on the skill in the dashboard and switch it on, and the instructions still "
                     "need that change) (referenced-resources.md#direct-transfers).")
            rep.reference("%s.destination" % where, "agent_or_group", pending=True,
                          what="Undecided target: the user names the real agent or ring group and its "
                          "extension; then switch the skill on and change the callback lines to a handoff in "
                          "one save (fallback: they pick it in the dashboard, and the instructions still need "
                          "that change) (referenced-resources.md#direct-transfers).")
        return
    if dest not in allowed:
        if dest in TRANSFER_RULE_DESTINATIONS:
            rep.err("bad-enum", "%s.destination" % where,
                    "\"%s\" is accepted on transferToHuman rules only, not here: this transfer takes one of "
                    "%s (schema §6.5)." % (dest, sorted(allowed)))
        else:
            rep.err("bad-enum", "%s.destination" % where,
                    "Must be one of %s, or \"\" while undecided (schema §6.1)." % sorted(allowed))
        return
    if dest == "external":
        _check_external_rule(rule, where, rep, enabled)
        return
    if dest == "call_flow":
        if direction == "outbound":
            rep.warn("call-flow-outbound", "%s.destination" % where,
                     "call_flow is inbound-only — an outbound agent has no Call Flow to return to, so this "
                     "\"transfer\" just hangs up on the contact. Use a direct agent/group target instead "
                     "(behavioral §3.4).")
        rep.info("call-flow-handoff", where,
                 "CFD handoff — the agent hangs up and the Call Flow continues, so it only does something "
                 "when this agent runs as a step inside a Call Flow (for a standalone agent it just ends the "
                 "call). A direct agent/group transfer is the default way to reach a human (schema §6.1).")
        return
    id_key, ext_key = ("agentId", "agentExtension") if dest == "agent" else ("groupId", "groupExtension")
    missing = []
    # The id is an INTEGER field (*int, omitempty); the extension is a string. An empty STRING where the
    # integer id belongs is an INVALID_TYPE the save rejects even on a disabled skill — a draft OMITS the
    # id key, it never blanks it to "".
    id_val = rule.get(id_key)
    if isinstance(id_val, str):
        rep.err("empty-transfer-id", "%s.%s" % (where, id_key),
                "%s is an integer id — a string (here %r) is an invalid type the save rejects even on a "
                "disabled skill. OMIT the key on a draft; supply a real integer id when you enable the skill "
                "(schema §6.1)." % (id_key, id_val))
        missing.append(id_key)
    elif not id_val:
        # None (omitted), 0, false — nothing dialable, so the pair is incomplete however the key looks.
        missing.append(id_key)
    ext_val = rule.get(ext_key)
    if isinstance(ext_val, str) and not ext_val.strip():
        if enabled:
            rep.err("empty-transfer-target", "%s.%s" % (where, ext_key),
                    "An empty string is worse than an absent key on a LIVE skill: it passes backend "
                    "validation and the runtime's usability check, gets advertised to the LLM as a working "
                    "transfer, then dials nothing — dead air, and the caller is gone. Omit the key until you "
                    "have the real value (schema §6.1).")
        else:
            # A switched-off draft never reaches a live call, so an omitted or blank extension is the
            # scaffold shape the user completes in the dashboard — treat it like an unfilled half.
            missing.append(ext_key)
    elif not ext_val:
        missing.append(ext_key)
    if missing:
        if enabled:
            rep.err("missing-transfer-id", where,
                    "destination \"%s\" requires BOTH %s and %s (missing or unusable: %s). The API requires "
                    "the pair, and nothing validates the values later — a half-set target fails only during a "
                    "live call. Keep the rule you authored (its condition, destination, and any id you already "
                    "have) and ship the skill `enabled: false` — a disabled draft rule may leave the target "
                    "blank for the user to complete in the dashboard. Only when there is no destination worth "
                    "scaffolding at all should `rules` be empty; don't discard real work (schema §6.1)."
                    % (dest, id_key, ext_key, ", ".join(missing)))
        else:
            rep.info("unfinished-transfer", where,
                     "Switched-off transfer draft: the %s destination is scaffolded but its target isn't "
                     "filled in (%s). Once the user names the team and its extension, switch the skill on, "
                     "fill the target and change the callback lines to a handoff in one save (fallback: they "
                     "finish it in the dashboard, where it shows \"Requires configuration\", and the "
                     "instructions still need that change) (referenced-resources.md#direct-transfers)."
                     % (dest, ", ".join(missing)))
    # A half-set pair is work someone still has to do, wherever the enabled toggle sits; a complete
    # pair is wiring done — listed only so the user double-checks values nothing else will.
    rep.reference("%s.%s" % (where, id_key), dest, pending=bool(missing),
                  what="Needs a real %s id AND extension from your company. Nothing validates them — a wrong "
                  "value fails only during a live call; where advanced transfer is enabled the AI resumes, "
                  "but on a cold fallback the caller is dropped.%s "
                  "(referenced-resources.md#direct-transfers)."
                  % (dest, " Prefer a ring group: more targets can answer before an attended transfer falls back."
                     if dest == "agent" else ""))


def _check_external_rule(rule, where, rep, enabled):
    """schema §6.1. An external rule dials `externalNumber` and nothing else: target ids are ignored and the
    instructions fallback belongs to group rules only."""
    level = "ERROR" if enabled else "WARN"
    _check_external_number(rule, where, rep, enabled)
    stray = [k for k in TRANSFER_TARGET_KEYS if rule.get(k) not in (None, "")]
    if stray:
        rep.warn("external-rule-stray-target", where,
                 "%s ignored on an external rule, which dials externalNumber only: drop %s (schema §6.1)."
                 % (", ".join(stray) + (" is" if len(stray) == 1 else " are"),
                    "it" if len(stray) == 1 else "them"))
    fallback = rule.get("fallback")
    if isinstance(fallback, dict) and fallback.get("type") == "instructions":
        rep.at(level, "fallback-not-group", "%s.fallback" % where,
               "An instructions fallback applies to group rules only, and the save refuses it on an external "
               "rule: drop the fallback.")


def _check_external_number(rule, where, rep, enabled):
    """schema §6.1. The number is a value only the user can supply, so a missing one is asked for, never
    invented. This checks the shape only; the save also requires a number its country's numbering plan
    has. A template variable as the number is refused by the save today and kept in a branch of its own,
    since a variable or tool-result number is the form expected next."""
    key = "%s.externalNumber" % where
    level = "ERROR" if enabled else "WARN"
    number = rule.get("externalNumber")
    if number is None or number == "":
        if enabled:
            rep.err("missing-required", key,
                    "destination \"external\" dials externalNumber, and it is missing. Ask the user for the full "
                    "international number (+, country code, digits only); never invent one, copy one from an "
                    "example or guess a country code. Until they give it, ship the skill `enabled: false` with "
                    "this rule kept and externalNumber omitted (schema §6.1).")
        else:
            rep.info("unfinished-transfer", where,
                     "Switched-off external transfer: the number is not filled in. Once the user gives the full "
                     "international number, set externalNumber, switch the skill on and change the callback "
                     "lines to a handoff in one save (referenced-resources.md#external-numbers).")
        rep.reference(key, "externalNumber", pending=True,
                      what="The outside number this rule dials: ask the user for it in full international form "
                      "(+, country code, digits only). It is theirs to give, never invented "
                      "(referenced-resources.md#external-numbers).")
        return
    if not isinstance(number, str):
        rep.err("bad-type", key,
                "Expected a string: the number in canonical E.164, \"+\" and the country code followed by "
                "digits only (schema §6.1); got %r." % (number,))
        return
    valid = False
    if "{{" in number:
        rep.at(level, "external-number-reference", key,
               "A {{variable}} is not accepted as the number yet, and the save refuses it: ask the user for the "
               "fixed number in full international form (schema §6.1).")
    elif looks_sentinel(number):
        pass                                        # flag_sentinels already reports the placeholder
    elif not E164_RE.fullmatch(number):       # match() would let a trailing newline past the $
        rep.at(level, "bad-external-number", key,
               "%r is not a canonical E.164 number: \"+\", the country code and the digits, with no spaces, "
               "dashes, brackets or leading 00. A national number such as 0905 123 456 is refused: ask the "
               "user for the country code, never add one yourself, since a guessed code dials a stranger "
               "(schema §6.1)." % number)
    else:
        valid = True
    stand_in = valid and number in EXAMPLE_EXTERNAL_NUMBERS
    if stand_in:
        rep.info("external-number-example", key,
                 "%s is the examples' fictional stand-in, not a number the user gave: replace it with theirs, or "
                 "ship the skill `enabled: false` without the number until they give it (schema §6.1)." % number)
    rep.reference(key, "externalNumber", pending=not valid or stand_in,
                  what="An outside number, dialled exactly as written: it must be one the user gave. This check "
                  "covers its shape only; the save also refuses a number its country's numbering plan does not "
                  "allow, but nothing checks that the line exists (referenced-resources.md#external-numbers).")


def _skill_enabled(skill, where, rep):
    """Read a present skill's `enabled` flag — a REQUIRED plain bool on every skill object the config
    carries. Without it the import fails (422 `expected required property enabled to be present`) and
    the API's own /validate endpoint does NOT catch it, so this check is the only gate. Absent is
    treated as disabled here, which is what a stored config missing the key does at runtime."""
    val = skill.get("enabled")
    if not isinstance(val, bool):
        rep.err("missing-enabled", "%s.enabled" % where,
                "Required plain bool on every skill object present in the config — a missing `enabled` is "
                "rejected on import (422) and the API's own /validate endpoint does not flag it. Emit true "
                "to switch the skill on, false to ship it switched-off for the user to finish in the "
                "dashboard (schema §6).")
        return False
    return val


def declared_skill_subkeys(fields):
    """Per-skill set of direct sub-keys fields.json declares (the registry is the single source of
    truth for the field set, so the allowlist is derived rather than duplicated here)."""
    subkeys = {}
    for rows in (fields.get("skills") or {}).values():
        for row in rows:
            match = SKILL_SUBKEY_RE.match(row.get("path", ""))
            if match:
                subkeys.setdefault(match.group("skill"), set()).add(match.group("key"))
    return subkeys


def _check_skill_subkeys(obj, where, allowed, rep):
    """The /validate endpoint rejects unknown keys recursively; the save silently drops them — so a typo'd
    sub-key vanishes on save (losing the field) unless caught here first."""
    if not allowed:
        return
    for key in obj:
        if key not in allowed:
            rep.err("unknown-field", "%s.%s" % (where, key),
                    "Not a documented field on this skill — the /validate endpoint (and this validator) "
                    "reject unknown keys, including nested ones; the save silently drops them. Allowed: %s "
                    "(schema §6)." % ", ".join(sorted(allowed)))


def validate_skills(cfg, rep, direction, fields=None):
    skills = cfg.get("skills")
    if skills is None:
        return
    if not isinstance(skills, dict):
        rep.err("bad-type", "skills", "Expected an object (schema §6).")
        return

    # A misspelled skill name is dangerous: the /validate endpoint rejects it, but the save silently DROPS
    # it, quietly shipping an agent without the capability. The validator flags it so the typo surfaces.
    for key in skills:
        if key not in KNOWN_SKILLS:
            rep.err("unknown-skill", "skills.%s" % key,
                    "Not a v2 skill — the /validate endpoint (and this validator) reject unknown keys, but "
                    "the save silently drops a typo like transferToHumans, shipping an agent without the "
                    "capability. Allowed: %s (schema §6)." % ", ".join(sorted(KNOWN_SKILLS)))

    subkeys = declared_skill_subkeys(fields or {})
    for name, obj in skills.items():
        allowed = subkeys.get(name)
        if isinstance(obj, dict):
            _check_skill_subkeys(obj, "skills.%s" % name, allowed, rep)
        elif isinstance(obj, list):
            for idx, element in enumerate(obj):
                if isinstance(element, dict):
                    _check_skill_subkeys(element, "skills.%s[%d]" % (name, idx), allowed, rep)

    # transferToHuman
    th = skills.get("transferToHuman")
    if th is not None and not isinstance(th, dict):
        rep.err("bad-type", "skills.transferToHuman", "Expected an object (schema §6.1).")
    if isinstance(th, dict):
        th_on = _skill_enabled(th, "skills.transferToHuman", rep)
        rules = th.get("rules")
        if "rules" not in th:
            # Structural: `rules` is required as soon as the skill object exists (an omitted key 422s),
            # and [] is legal only on a switched-off skill shipped for the user to finish.
            rep.err("missing-rules", "skills.transferToHuman.rules",
                    "Required whenever the transferToHuman object is present — an omitted `rules` key is "
                    "rejected on import (422). Send [] only for a skill you are shipping switched-off (schema §6.1).")
        elif not isinstance(rules, list):
            rep.err("bad-type", "skills.transferToHuman.rules", "Expected a list (schema §6.1).")
        elif not rules:
            if th_on:
                rep.warn("transfer-no-rules", "skills.transferToHuman.rules",
                         "transferToHuman is ENABLED but has no rules — an enabled transfer needs at least one "
                         "rule and the save is refused without it. `rules: []` is legal only while the skill is "
                         "switched off (schema §6.1).")
            else:
                rep.reference("skills.transferToHuman", "agent_or_group",
                              pending=True, what="Transfer shipped switched-off: once the user names the real "
                              "agent or ring group and its extension, the next save switches it on with the "
                              "callback lines changed to a handoff (fallback: they pick it on the skill in the "
                              "dashboard, where it shows \"Requires configuration\", switch it on, and the "
                              "instructions still need that change) (referenced-resources.md#direct-transfers).")
        else:
            for idx, rule in enumerate(rules):
                loc = "skills.transferToHuman.rules[%d]" % idx
                if not isinstance(rule, dict):
                    rep.err("bad-type", loc, "Each rule must be an object.")
                    continue
                cond = rule.get("condition")
                if "condition" not in rule:
                    rep.err("missing-required", "%s.condition" % loc,
                            "Required on every rule the config carries — a rule without the key is rejected "
                            "on import (422) (schema §6.1).")
                elif not isinstance(cond, str) or not cond.strip():
                    # Same treatment as a scenario `when`: a blank or non-string condition is no trigger at
                    # all. Blocking on an enabled rule; on a switched-off one it is part of the unfinished
                    # skill the user completes in the dashboard.
                    rep.at("ERROR" if th_on else "INFO", "transfer-no-condition", "%s.condition" % loc,
                           "Must be a non-empty string — a blank condition gives the rule no trigger to watch "
                           "for. Write a specific, enumerable one (<= 120 chars) (behavioral §3.4).")
                elif len(cond) > 120:
                    rep.warn("transfer-vague-condition", loc,
                             "condition is long (%d chars, limit 120) — keep it a specific, enumerable "
                             "trigger (behavioral §3.4)." % len(cond))
                _check_transfer_destination(rule, loc, rep, th_on, direction,
                                            allowed=TRANSFER_RULE_DESTINATIONS)
                if rule.get("destination") != "external" and rule.get("externalNumber") not in (None, ""):
                    rep.warn("external-number-unused", "%s.externalNumber" % loc,
                             "externalNumber is ignored unless destination is \"external\": drop it, or set the "
                             "destination to \"external\" if this rule should dial that number (schema §6.1).")
        inc = th.get("includeProperties")
        if isinstance(inc, list):
            bad = [x for x in inc if x not in ("callerName", "summary")]
            if bad:
                rep.err("bad-enum", "skills.transferToHuman.includeProperties",
                        "Only \"callerName\" and \"summary\" are valid; got extra %s (schema §6.1)." % bad)
        cps = th.get("customProperties")
        if cps is not None:
            _check_properties(cps, "skills.transferToHuman.customProperties", rep,
                              "ERROR" if th_on else "INFO")

    # takeMessage
    tm = skills.get("takeMessage")
    if tm is not None and not isinstance(tm, dict):
        rep.err("bad-type", "skills.takeMessage", "Expected an object (schema §6.2).")
    if isinstance(tm, dict):
        if _skill_enabled(tm, "skills.takeMessage", rep) and direction == "outbound":
            rep.warn("takemessage-outbound", "skills.takeMessage",
                     "Do not enable takeMessage on an outbound agent — the agent initiated the call (behavioral §3.3).")

    # extractData
    ed = skills.get("extractData")
    if ed is not None and not isinstance(ed, dict):
        rep.err("bad-type", "skills.extractData", "Expected an object (schema §6.3).")
    if isinstance(ed, dict):
        ed_on = _skill_enabled(ed, "skills.extractData", rep)
        _check_properties(ed.get("properties"), "skills.extractData.properties", rep,
                          "ERROR" if ed_on else "INFO", allow_values=True)

    # custom
    custom = skills.get("custom")
    if custom is not None and not isinstance(custom, list):
        rep.err("bad-type", "skills.custom",
                "Expected a list of {enabled, name, prompt} objects (schema §6.4).")
    if isinstance(custom, list):
        if len(custom) > 6:
            rep.warn("custom-too-many", "skills.custom",
                     "%d custom skills — more than the 6 that stay manageable; keep to the recommended "
                     "2-4, each a genuinely separate capability (behavioral §2.2)." % len(custom))
        for idx, c in enumerate(custom):
            loc = "skills.custom[%d]" % idx
            if not isinstance(c, dict):
                rep.err("bad-type", loc, "Each custom skill must be an object {enabled, name, prompt}.")
                continue
            _skill_enabled(c, loc, rep)
            for k in ("name", "prompt"):
                if c.get(k) in (None, ""):
                    rep.err("missing-required", "%s.%s" % (loc, k), "Required (schema §6.4).")
            prompt = c.get("prompt")
            if isinstance(prompt, str):
                words = len(prompt.split())
                if words and words < 50:
                    rep.warn("custom-too-small", loc,
                             "Custom skill is short (%d words) — trivial rules belong in goalPrompt (behavioral §2.2)." % words)
                elif words > 2000:
                    rep.warn("custom-too-large", loc,
                             "Custom skill is large (%d words) — split, or move facts to a knowledge base (behavioral §2.2)." % words)

    # answerQuestions
    aq = skills.get("answerQuestions")
    if aq is not None and not isinstance(aq, dict):
        rep.err("bad-type", "skills.answerQuestions", "Expected an object (schema §6.5).")
    if isinstance(aq, dict):
        aq_on = _skill_enabled(aq, "skills.answerQuestions", rep)
        action = aq.get("action")
        if action is not None and (not isinstance(action, str) or action not in ANSWER_ACTIONS):
            rep.err("bad-enum", "skills.answerQuestions.action",
                    "Must be one of %s (schema §6.5)." % sorted(ANSWER_ACTIONS))
        if action == "transferToHuman":
            tc = aq.get("transferConfig")
            if not isinstance(tc, dict):
                rep.at("ERROR" if aq_on else "INFO", "missing-required",
                       "skills.answerQuestions.transferConfig",
                       "Required when action == \"transferToHuman\" (schema §6.5).")
                rep.reference("skills.answerQuestions.transferConfig", "agent_or_group", pending=True,
                              what="Undecided transfer target: pick the agent or ring group in the dashboard "
                              "(referenced-resources.md#direct-transfers).")
            else:
                _check_transfer_destination(tc, "skills.answerQuestions.transferConfig", rep, aq_on, direction)
            if aq_on and not cfg.get("knowledgeBaseIds") and not skills.get("custom"):
                rep.warn("answer-autotransfer", "skills.answerQuestions.action",
                         "action \"transferToHuman\" without a KB or custom skills to answer from first causes "
                         "excessive transfers — prefer admitUncertainty / offerAlternative (behavioral §3.2).")

    # appointmentBooking
    ab = skills.get("appointmentBooking")
    if ab is not None and not isinstance(ab, dict):
        rep.err("bad-type", "skills.appointmentBooking", "Expected an object (schema §6.6).")
    if isinstance(ab, dict):
        ab_on = _skill_enabled(ab, "skills.appointmentBooking", rep)
        level = "ERROR" if ab_on else "INFO"
        # The target rules are hard for an event-type skill whatever `enabled` says: the API refuses a
        # switched-off one that carries eventTypeRef or whose integration is a booking platform. Only a
        # calendar skill's target slips stay notes while it is switched off.
        books_event_type = (isinstance(ab.get("eventTypeRef"), str) and ab["eventTypeRef"] != ""
                            or ab.get("integrationType") in BOOKING_PLATFORM_TYPES)
        hard = ab_on or books_event_type
        level_target = "ERROR" if hard else "INFO"
        sem_level = "ERROR" if hard else "WARN"

        def text(key):
            val = ab.get(key)
            return val.strip() if isinstance(val, str) else ""

        for k in ("integrationId", "calendarId", "eventTypeRef", "eventName", "eventTypeName", "schedulingUrl"):
            if ab.get(k) is not None and not isinstance(ab[k], str):
                rep.err("bad-type", "skills.appointmentBooking.%s" % k, "Expected a string (schema §6.6).")
        calendar, event_type = text("calendarId"), text("eventTypeRef")
        raw_url = ab.get("schedulingUrl") if isinstance(ab.get("schedulingUrl"), str) else ""
        scheduling_url_ok = is_absolute_https_url(raw_url)
        for k, hint in (("integrationId", "connect the integration in the dashboard, then switch it on"),
                        ("eventName", "set the name the agent books under, then switch it on")):
            if not text(k) and not isinstance(ab.get(k), (int, float, bool, list, dict)):
                rep.at(level_target if k == "integrationId" else level, "missing-required",
                       "skills.appointmentBooking.%s" % k,
                       "Required when appointmentBooking is enabled — a switched-off skill missing it is "
                       "unfinished: %s (schema §6.6)." % hint)
        if calendar and event_type:
            rep.at(sem_level, "booking-target-conflict", "skills.appointmentBooking",
                   "calendarId and eventTypeRef are mutually exclusive: a calendar (Google, Outlook) or an "
                   "event type (Cal.com, Calendly), never both (schema §6.6).")
        elif not calendar and not event_type:
            rep.at(level_target, "missing-required", "skills.appointmentBooking.calendarId",
                   "Required when appointmentBooking is enabled, unless an event type is booked instead "
                   "(eventTypeRef, schema §6.6) — a switched-off skill missing both is unfinished: connect "
                   "the calendar or booking platform in the dashboard, then switch it on.")
        if event_type:
            for k in ("eventTypeName", "schedulingUrl"):
                if not text(k) and not isinstance(ab.get(k), (int, float, bool, list, dict)):
                    rep.at(level_target, "missing-required", "skills.appointmentBooking.%s" % k,
                           "Required with eventTypeRef — the dashboard stores it together with the event "
                           "type (schema §6.6).")
            if raw_url and not scheduling_url_ok:
                rep.at(sem_level, "bad-scheduling-url", "skills.appointmentBooking.schedulingUrl",
                       "Must be an absolute https URL (schema §6.6).")
            if "needsEmail" not in ab or ab.get("needsEmail") is None:
                rep.at(level_target, "missing-required", "skills.appointmentBooking.needsEmail",
                       "Required with eventTypeRef: true or false, whether the event type asks for the "
                       "invitee's e-mail — `false` is a value, not an absence (schema §6.6).")
            elif not isinstance(ab["needsEmail"], bool):
                rep.err("bad-type", "skills.appointmentBooking.needsEmail",
                        "Expected true or false (schema §6.6).")
        elif calendar and ab.get("integrationType") in BOOKING_PLATFORM_TYPES:
            rep.at("ERROR", "missing-required", "skills.appointmentBooking.eventTypeRef",
                   "Required for a Cal.com or Calendly integration — they book an event type, not a calendar "
                   "(schema §6.6).")
        for k in ("inviteEmailVariable", "inviteEmailSource"):
            if k in ab and not isinstance(ab[k], str):
                rep.err("bad-type", "skills.appointmentBooking.%s" % k, "Expected a string (schema §6.6).")
        variable = text("inviteEmailVariable")
        if variable:
            bare = variable[2:-2].strip() if variable.startswith("{{") and variable.endswith("}}") else variable
            if not INVITE_VARIABLE_RE.match(bare) or len(bare) > 200:
                rep.at(sem_level, "bad-invite-variable", "skills.appointmentBooking.inviteEmailVariable",
                       "Must be a variable name such as contact.emails (schema §6.6).")
            elif not event_type:
                rep.at(sem_level, "invite-without-event-type", "skills.appointmentBooking.inviteEmailVariable",
                       "Only valid with eventTypeRef (schema §6.6).")
        legacy = text("inviteEmailSource")
        if legacy:
            rep.warn("deprecated-field", "skills.appointmentBooking.inviteEmailSource",
                     "Deprecated, request-only and never returned — author inviteEmailVariable instead "
                     "(\"contact\" is contact.emails; schema §6.6).")
            if legacy != "contact":
                rep.at(sem_level, "bad-enum", "skills.appointmentBooking.inviteEmailSource",
                       "Must be \"contact\" (schema §6.6).")
            elif not event_type:
                rep.at(sem_level, "invite-without-event-type", "skills.appointmentBooking.inviteEmailSource",
                       "Only valid with eventTypeRef (schema §6.6).")
        dm = ab.get("durationMinutes")
        if dm is None or not is_num(dm) or dm <= 0:
            rep.at(level, "bad-duration", "skills.appointmentBooking.durationMinutes",
                   "Must be a number > 0 (schema §6.6).")
        for k in ("integrationType", "availabilityToolId", "bookingToolId", "errorCode"):
            if k in ab:
                rep.warn("server-managed-field", "skills.appointmentBooking.%s" % k,
                         "Server-managed — do not author; strip before import (schema §6.6).")
        target_done = (bool(event_type and not calendar and text("eventTypeName") and scheduling_url_ok
                            and isinstance(ab.get("needsEmail"), bool))
                       or bool(calendar and not event_type))
        rep.reference("skills.appointmentBooking.integrationId", "calendarIntegration",
                      pending=not (text("integrationId") and target_done and text("eventName")),
                      what="Connect a calendar (Google, Outlook) or booking platform (Cal.com, Calendly) "
                      "integration and use its ID, plus a calendarId within it or the chosen event type "
                      "(referenced-resources.md#appointment-booking).")


def validate_scenarios(cfg, rep):
    scenarios = cfg.get("scenarios")
    if scenarios is not None and not isinstance(scenarios, list):
        rep.err("bad-type", "scenarios", "Expected a list (schema §7.1).")
        return
    # An absent `scenarios` key is walked as an empty list rather than skipped: no scenarios at all means
    # no hangup scenario either, and end_call coverage is exactly what the tally below reports.
    n_hangup = 0
    for idx, s in enumerate(scenarios or []):
        loc = "scenarios[%d]" % idx
        if not isinstance(s, dict):
            rep.err("bad-type", loc, "Each scenario must be an object.")
            continue
        # `enabled` is a REQUIRED plain bool on every scenario. The API's /validate endpoint green-lights
        # a missing one (the absent key decodes to disabled, so it only demotes the finding to a warning)
        # and the save then 422s — this check is the only place that catches it.
        if not isinstance(s.get("enabled"), bool):
            rep.err("missing-enabled", "%s.enabled" % loc,
                    "Required plain bool on every scenario — a missing `enabled` is rejected on import "
                    "(422), the API's own /validate endpoint does not flag it, and a stored scenario "
                    "without it never fires (schema §7.1).")
        # triggerType (schema §7.1). EffectiveTriggerType parity: missing/empty/"custom" all mean "custom"
        # (requires `when`); "booking_confirmed" may omit `when` (the API auto-fills "the booking is
        # confirmed"). Any other value is rejected (422) — report bad-enum only, and skip the missing-`when`
        # check for it (no double report).
        trigger = s.get("triggerType")
        if trigger in (None, "", "custom"):
            effective = "custom"
        elif trigger == "booking_confirmed":
            effective = "booking_confirmed"
        else:
            effective = None
            rep.err("bad-enum", "%s.triggerType" % loc,
                    "Must be one of %s (schema §7.1)." % sorted(SCENARIO_TRIGGER_TYPES))
        when = s.get("when")
        if effective == "custom" and (not isinstance(when, str) or not when.strip()):
            rep.err("missing-required", "%s.when" % loc,
                    "Required unless triggerType == \"booking_confirmed\" (schema §7.1).")
        reply = s.get("reply")
        action = s.get("action")
        if reply in (None, "") and action not in ("hangup", "sendSms"):
            rep.warn("scenario-no-reply", "%s.reply" % loc,
                     "No reply text — the agent has nothing to say for this scenario (schema §7.1).")
        if action is not None:
            if not isinstance(action, str) or action not in SCENARIO_ACTIONS:
                rep.err("bad-enum", "%s.action" % loc,
                        "Must be one of %s (schema §7.1)." % sorted(SCENARIO_ACTIONS))
            elif action == "hangup":
                # Only an explicitly enabled scenario grants end_call: a missing `enabled` decodes to
                # disabled, exactly like `false`.
                if s.get("enabled") is True:
                    n_hangup += 1
            elif action == "toolCall":
                if not s.get("toolReferenceId"):
                    rep.err("missing-tool-ref", "%s.toolReferenceId" % loc,
                            "Required when action == \"toolCall\" (schema §7.1).")
                rep.reference("%s.toolReferenceId" % loc, "customTool",
                              "Create the custom tool, copy its ID, and RE-ADD the toolCall action in the UI "
                              "after a cross-company paste (referenced-resources.md#custom-tools).")
            elif action == "sendSms":
                params = s.get("params")
                if not isinstance(params, dict) or not params.get("senderNumber") or not params.get("message"):
                    rep.err("missing-sms-params", "%s.params" % loc,
                            "action \"sendSms\" requires params.senderNumber and params.message (schema §7.1).")
                rep.reference("%s.params.senderNumber" % loc, "smsSenderNumber",
                              "Use a real company-owned E.164 sender and RE-ADD the sendSms action in the UI "
                              "after a cross-company paste (referenced-resources.md#send-sms).")
    if n_hangup == 0:
        rep.warn("no-hangup", "scenarios",
                 "No hangup scenario — the runtime then tells the agent it cannot end the call. Add at least one "
                 "scenario with action \"hangup\" for normal completion (+ silence, + voicemail if outbound) (behavioral §4.1).")


def validate_guardrails(cfg, rep):
    guardrails = cfg.get("guardrails")
    if guardrails is None:
        return
    if not isinstance(guardrails, list):
        rep.err("bad-type", "guardrails", "Expected a list (schema §7.2).")
        return
    if guardrails:
        # Accepted and stored by the config API, but INERT at runtime: the runtime model carries no
        # `enabled` field, so every stored guardrail decodes to disabled and is silently skipped — the
        # feature is not yet honored end-to-end. Steer authors toward an empty array; the shape checks
        # below still run so a populated one that slips through is at least structurally sound.
        rep.warn("guardrails-inert", "guardrails",
                 "guardrails are accepted and stored but do NOT take effect yet — the runtime has no "
                 "`enabled` field for them, so each one decodes to disabled and is silently skipped. Do not "
                 "emit guardrails; keep the array empty and put always-on safety rules in the goalPrompt "
                 "`## Guardrails` prose section instead (behavioral §2.1).")
    for idx, g in enumerate(guardrails):
        loc = "guardrails[%d]" % idx
        if not isinstance(g, dict):
            rep.err("bad-type", loc, "Each guardrail must be an object {enabled, when, reply}.")
            continue
        if not isinstance(g.get("enabled"), bool):
            rep.err("missing-enabled", "%s.enabled" % loc,
                    "Required plain bool on every guardrail — a missing `enabled` is rejected on import "
                    "(422) and a stored guardrail without it never fires (schema §7.2).")
        for k in ("when", "reply"):
            v = g.get(k)
            if not isinstance(v, str) or not v.strip():
                rep.err("missing-required", "%s.%s" % (loc, k), "Required (schema §7.2).")


def behavioral_lints(cfg, rep, direction, provider):
    # maxCallDuration — a hard ceiling (call cut off when reached), not a conversation timer (§4.4)
    mcd = cfg.get("maxCallDuration")
    if is_num(mcd):
        if mcd > 120:
            rep.warn("maxcall-over-limit", "maxCallDuration",
                     "%s min is very high — there is no hard API cap, but keep maxCallDuration to 120 or "
                     "below (~20-30 min is typical); a call ceiling that high is a safety net nobody needs "
                     "(behavioral §4.4)." % mcd)
        if mcd <= 2:
            rep.warn("maxcall-tight", "maxCallDuration",
                     "%s min is a very tight hard cap — it will truncate legitimate calls. maxCallDuration is a "
                     "safety ceiling, not a length control; use generous headroom (behavioral §4.4)." % mcd)
        elif direction == "outbound" and mcd > 30:
            rep.warn("maxcall-outbound", "maxCallDuration",
                     "%s min is high for outbound — ~10-15 min headroom recommended (behavioral §4.4)." % mcd)
        elif direction == "inbound" and mcd > 60:
            rep.warn("maxcall-inbound", "maxCallDuration",
                     "%s min is high for inbound — ~20-30 min recommended (behavioral §4.4)." % mcd)

    # optimizeStreamingLatency == 4
    if cfg.get("optimizeStreamingLatency") == 4:
        rep.warn("latency-4", "optimizeStreamingLatency",
                 "Level 4 disables the TTS text normalizer (numbers/dates mispronounced). Use the baseline 2 (behavioral §7a-bis).")

    # temperature — 0.4-0.7 is the legitimate band for a deliberately conversational agent, so the warn
    # only fires above it (behavioral §7a-bis).
    temp = cfg.get("temperature")
    if is_num(temp) and temp > 0.7:
        rep.warn("temperature-high", "temperature",
                 "temperature %s is above the 0.4-0.7 conversational band; use 0.1-0.3 for structured/"
                 "professional agents (behavioral §7a-bis)." % temp)

    # greeting expectations
    greeting = cfg.get("greeting")
    if not greeting:
        if direction == "inbound":
            rep.warn("inbound-greeting", "greeting",
                     "Inbound agents should have a concrete greeting (else a generic server default is used) (behavioral §6).")
        elif direction == "outbound":
            rep.warn("outbound-greeting", "greeting",
                     "Outbound with an empty greeting opens with dead air — add an identifying greeting (behavioral §6).")

    # goalPrompt presence/size sanity (the 5-component coverage is for the LLM self-check, not lintable).
    # A soft target is up to ~250 words; length itself is not flagged. Only a genuinely empty or one-line
    # prompt is too thin to carry the five components at all.
    gp = cfg.get("goalPrompt")
    if isinstance(gp, str) and gp.strip() and len(gp.split()) < 10:
        rep.warn("goalprompt-thin", "goalPrompt",
                 "goalPrompt is a one-liner — too thin to cover identity, style, response guidelines, task "
                 "flow, and ending. Aim for a structured prompt (a soft target of up to ~250 words) "
                 "(behavioral §2.1).")


# ---------------------------------------------------------------------------
def report_glyphs(stream=None):
    """Glyphs for the human report, downgraded to ASCII when the console cannot carry them.

    Windows consoles default to cp1252/cp437, where an unencodable glyph makes print() raise
    UnicodeEncodeError and the whole report is lost. `errors="replace"` keeps the remaining non-ASCII in
    the messages (§, em dashes) printable; the ASCII set keeps the severity column readable rather than
    a row of "?". Streams with no encoding at all (StringIO under a redirect) need neither.
    """
    stream = sys.stdout if stream is None else stream
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(errors="replace")
        except (ValueError, OSError):
            pass
    encoding = getattr(stream, "encoding", None)
    if not encoding:
        return GLYPHS
    try:
        "".join(GLYPHS.values()).encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return GLYPHS_ASCII
    return GLYPHS


def print_human(rep, src_label):
    order = {"ERROR": 0, "WARN": 1, "INFO": 2}
    glyph = report_glyphs()
    bullet = glyph["bullet"]
    issues = sorted(rep.issues, key=lambda i: (order[i.level], i.where))
    print("AI Voice Agent v2 config validation — %s" % src_label)
    print("=" * 64)
    if not issues:
        print("No structural or behavioral issues found.")
    for i in issues:
        print("%s %-5s %-26s %s" % (glyph[i.level], i.level, i.where, i.msg))

    print("-" * 64)
    if rep.env_refs:
        print("Outbound number — reuse your agent's real value when you have one (never invent one):")
        for field_path, kind, what in rep.env_refs:
            print("  %s [%s] %s" % (bullet, kind, field_path))
            print("      %s" % what)
    save_refused = any(i.code in SAVE_REFUSED_CODES for i in rep.issues)
    save_blocked = any(i.code in SAVE_BLOCKING_CODES for i in rep.issues)
    needs_confirm = any(i.code in CONFIRM_FIRST_CODES for i in rep.issues)
    pending = [r for r in rep.references if r[3]]
    supplied = [r for r in rep.references if not r[3]]
    if supplied:
        print("Already wired — confirm each one is real, active, and owned by the target company:")
        for field_path, kind, what, _ in supplied:
            print("  %s [%s] %s" % (bullet, kind, field_path))
            print("      %s" % what)
    if pending:
        print("Needs %d resource(s) you must create/select in your company:" % len(pending))
        for field_path, kind, what, _ in pending:
            print("  %s [%s] %s" % (bullet, kind, field_path))
            print("      %s" % what)
    elif not save_blocked and not needs_confirm:
        print("Nothing else to wire %s — reuses your existing setup; no new resources to create."
              % glyph["ok"])
    if needs_confirm and not save_blocked:
        print("%s Confirm the outbound number above is your company's before saving (the warning says how)."
              % glyph["WARN"])
    # Independent of any resource list: a blocking warning must always be said out loud.
    if save_refused:
        print("%s The warning above blocks the save — fix it before pasting (the message names the way out)."
              % glyph["WARN"])
    elif any(i.code == "no-hangup" for i in rep.issues):
        print("%s The warning above must be fixed before pasting — the config saves, but ships an agent "
              "that cannot end a call (the message names the way out)." % glyph["WARN"])
    elif save_blocked:
        print("%s The warning above must be fixed before pasting — send provider explicitly (the message "
              "names the way out)." % glyph["WARN"])

    print("-" * 64)
    print("Summary: %d error(s), %d warning(s)." % (rep.n_errors, rep.n_warnings))
    print("Reminder: save once to confirm it sticks. A 'Failed to update VoiceAgent' error means a referenced resource isn't provisioned in your company (deprecated voice, unowned sendSms number, custom tool missing its ElevenLabs ID, or a provider/language mismatch) — fix the reference; re-saving won't clear it.")
    if rep.n_errors:
        print("Result: ERRORS present — fix before importing (likely 400/422).")
    elif save_refused:
        print("Result: NOT save-ready — a warning above blocks the save; fix it first.")
    elif save_blocked:
        print("Result: NOT paste-ready — a blocking warning above; fix it first.")
    elif rep.n_warnings:
        print("Result: structurally OK — review warnings for behavioral quality.")
    else:
        print("Result: clean.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate an AI Voice Agent v2 (Expert Mode) config.")
    parser.add_argument("config", help="Path to the config JSON/JSONC, or - for stdin.")
    parser.add_argument("--json", action="store_true", help="Emit a machine-readable JSON report.")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if there are warnings too.")
    parser.add_argument("--fields", help="Path to fields.json (default: sibling of this script's parent).")
    args = parser.parse_args(argv)

    here = os.path.dirname(os.path.abspath(__file__))
    fields_path = args.fields or os.path.join(here, "..", "fields.json")

    try:
        raw = sys.stdin.read() if args.config == "-" else open(args.config, "r", encoding="utf-8").read()
    except OSError as e:
        print("Could not read config: %s" % e, file=sys.stderr)
        return 2

    try:
        cfg = parse_config(raw)
    except (json.JSONDecodeError, ValueError) as e:
        print("Could not parse config as JSON/JSONC: %s" % e, file=sys.stderr)
        return 2

    try:
        fields = load_fields(fields_path)
    except OSError as e:
        print("Could not read fields.json (%s): %s" % (fields_path, e), file=sys.stderr)
        return 2

    rep = Report()
    validate(cfg, fields, rep)

    if args.json:
        save_blocking = any(i.code in SAVE_BLOCKING_CODES for i in rep.issues)
        confirm_first = any(i.code in CONFIRM_FIRST_CODES for i in rep.issues)
        out = {
            "errors": rep.n_errors,
            "warnings": rep.n_warnings,
            "saveBlocking": save_blocking,
            "confirmFirst": confirm_first,
            "nothingElseToWire": not any(r[3] for r in rep.references) and not save_blocking
                                 and not confirm_first,
            "issues": [i.as_dict() for i in rep.issues],
            "references": [{"field": f, "resourceKind": k, "howToWire": w, "pending": p}
                           for f, k, w, p in rep.references],
            "environment": [{"field": f, "resourceKind": k, "reuse": w} for f, k, w in rep.env_refs],
        }
        print(json.dumps(out, indent=2))
    else:
        label = "stdin" if args.config == "-" else os.path.basename(args.config)
        print_human(rep, label)

    if rep.n_errors:
        return 1
    # A save-blocking warning means the paste will be refused — automation reading only the exit code
    # must not treat that as a pass. Ordinary behavioral warnings stay non-blocking without --strict.
    if any(i.code in SAVE_BLOCKING_CODES for i in rep.issues):
        return 1
    if args.strict and rep.n_warnings:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
