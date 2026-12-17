#!/usr/bin/env python3
"""Smoke tests for validate_config.py — the paste-ready gate.

Three halves:
  1. POSITIVE — every bundled examples/E*.jsonc must validate with zero errors, and only E2 (outbound
     behind Automatic with no failover) may carry a warning: its documented save-blocking one.
  2. NEGATIVE — the violations this validator exists to catch must each produce a specific ERROR
     (a `_requiredResources` block, an unambiguous placeholder ID, a legacy v1 field, a missing
     `enabled`, a half-set transfer target), AND a config that bakes in a *real* small-integer ID must
     NOT be flagged (regression guard: real group/agent IDs are small integers, so they are valid —
     not sentinels).
  3. CONTRACTS — the shapes the generator is supposed to emit must stay clean: Automatic with no
     failover inbound, a switched-off transfer skill, a complete direct transfer.

Stdlib only. Run: python3 scripts/test_validate.py   (exit 0 = all pass, 1 = a check failed)
"""
import contextlib
import copy
import io
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import validate_config as V  # noqa: E402

FIELDS = V.load_fields(os.path.join(HERE, "..", "fields.json"))

# A minimal, clean, valid inbound config (zero errors, zero warnings). Its number wiring is the clean shape
# both directions now need: Automatic paired with a real owned failover. Negative tests mutate a copy.
BASE = {
    "agentName": "Test Agent",
    "direction": "inbound",
    "defaultOutboundNumberId": 1,
    "failoverOutboundNumberId": 202,
    "language": "en",
    "maxCallDuration": 20,
    "temperature": 0.2,
    "voice": "cgSgspJ2msm6clMCkdW9",
    "optimizeStreamingLatency": 2,
    "stability": 0.5,
    "similarity": 0.75,
    "provider": "elevenlabs",
    "llm": "anthropic - claude-haiku-4-5",
    "startSpeakingFirst": True,
    "greeting": "Hello, thanks for calling Acme. How can I help you today?",
    "goalPrompt": (
        "## Identity\nYou are a test receptionist for Acme.\n## Tone\nBe brief and warm; ask one "
        "question at a time and wait for the answer.\n## Task flow\nUnderstand why the caller is "
        "calling, answer from this prompt, and route them if needed.\n## Guardrails\nUse only this "
        "prompt; never guess. End the call cleanly once the caller is done."
    ),
    "scenarios": [
        {"enabled": True, "when": "the caller's request is handled and they have nothing else",
         "reply": "Thanks for calling Acme. Have a great day!", "action": "hangup"},
    ],
}

failures = []


def error_codes(cfg):
    rep = V.Report()
    V.validate(cfg, FIELDS, rep)
    return [i.code for i in rep.issues if i.level == "ERROR"]


def warn_codes(cfg):
    rep = V.Report()
    V.validate(cfg, FIELDS, rep)
    return [i.code for i in rep.issues if i.level == "WARN"]



def capture_human(rep):
    """The human report as a string, so a check can assert on what the user actually reads."""
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            V.print_human(rep, "test")
    except Exception as exc:                                # pragma: no cover - defensive
        failures.append("print_human raised %r" % exc)
        return ""
    return buf.getvalue()

# 1) POSITIVE: every bundled example validates clean. The one allowed warning is E2's — an outbound
# agent on Automatic with no failover, which is honest and documented in the example itself.
EXPECTED_EXAMPLE_WARNINGS = {"E2-outbound-confirmation-de.jsonc": ["outbound-automatic-no-failover"]}
for path in sorted(glob.glob(os.path.join(HERE, "..", "examples", "E*.jsonc"))):
    name = os.path.basename(path)
    cfg = V.parse_config(open(path, encoding="utf-8").read())
    codes = error_codes(cfg)
    if codes:
        failures.append("%s: expected 0 errors, got %s" % (name, codes))
    warns = warn_codes(cfg)
    expected = EXPECTED_EXAMPLE_WARNINGS.get(name, [])
    if warns != expected:
        failures.append("%s: expected warnings %s, got %s" % (name, expected, warns))

# 2) BASE itself is clean — no errors, no warnings.
if error_codes(copy.deepcopy(BASE)) or warn_codes(copy.deepcopy(BASE)):
    failures.append("BASE fixture should validate with 0 errors and 0 warnings, got %s / %s"
                    % (error_codes(copy.deepcopy(BASE)), warn_codes(copy.deepcopy(BASE))))


def expect_error(name, mutate, code):
    cfg = copy.deepcopy(BASE)
    mutate(cfg)
    codes = error_codes(cfg)
    if code not in codes:
        failures.append("%s: expected error %r, got %s" % (name, code, codes))


def expect_no_code(name, mutate, code):
    cfg = copy.deepcopy(BASE)
    mutate(cfg)
    codes = error_codes(cfg)
    if code in codes:
        failures.append("%s: should NOT raise %r, got %s" % (name, code, codes))


def expect_warn(name, mutate, code):
    cfg = copy.deepcopy(BASE)
    mutate(cfg)
    codes = warn_codes(cfg)
    if code not in codes:
        failures.append("%s: expected warning %r, got %s" % (name, code, codes))


def expect_no_warn(name, mutate, code):
    cfg = copy.deepcopy(BASE)
    mutate(cfg)
    codes = warn_codes(cfg)
    if code in codes:
        failures.append("%s: should NOT warn %r, got %s" % (name, code, codes))


def expect_clean(name, mutate):
    """No ERRORs and no WARNs — the bar for a shape the generator is expected to emit."""
    cfg = copy.deepcopy(BASE)
    mutate(cfg)
    errs, warns = error_codes(cfg), warn_codes(cfg)
    if errs or warns:
        failures.append("%s: expected clean, got errors %s / warnings %s" % (name, errs, warns))


def set_kbs(val):
    return lambda c: c.__setitem__("knowledgeBaseIds", val)


def transfer_rule(**fields):
    """A transferToHuman skill with one rule, for the destination/target checks."""
    rule = {"condition": "the caller asks for sales"}
    rule.update(fields)
    enabled = rule.pop("_enabled", True)
    return lambda c: c.__setitem__("skills", {"transferToHuman": {"enabled": enabled, "rules": [rule]}})


def set_transfer_group(group_id):
    return transfer_rule(destination="group", groupId=group_id, groupExtension="2001")


# 3) NEGATIVE: violations the gate must catch.
expect_error("_requiredResources block", lambda c: c.__setitem__("_requiredResources", [{"field": "x"}]), "unknown-field")
expect_error("legacy v1 field", lambda c: c.__setitem__("transferEnabled", True), "unknown-field")
expect_error("hex placeholder KB id", set_kbs(["000000000000000000000001"]), "sentinel-placeholder")
expect_error("REPLACE_WITH placeholder KB id", set_kbs(["REPLACE_WITH_KB_ID"]), "sentinel-placeholder")

# 4) REGRESSION GUARD (finding from PR review): a real small-integer ID is NOT a sentinel.
expect_no_code("real groupId 201", set_transfer_group(201), "sentinel-placeholder")
expect_no_code("real specific outbound number 101", lambda c: c.__setitem__("defaultOutboundNumberId", 101), "sentinel-placeholder")

# 5) OUTBOUND DEFAULT: a bare defaultOutboundNumberId: 2 is the old broken default — only 1 is magic,
# so 2 is a literal ID that almost never exists. WARN (not a backend "Random"), but NOT an error.
expect_warn("bare outbound default 2", lambda c: c.__setitem__("defaultOutboundNumberId", 2), "outbound-leftover-default")
_two = copy.deepcopy(BASE)
_two["defaultOutboundNumberId"] = 2
if error_codes(_two):
    failures.append("defaultOutboundNumberId: 2 should produce no ERRORs (only a WARN), got %s" % error_codes(_two))

# Number id 2 must NOT read as "nothing else to wire" (the green ✅ bug): the save fails unless the company
# really owns number 2, so it needs confirming first.
_two_rep = V.Report()
V.validate(_two, FIELDS, _two_rep)
if not _two_rep.references and not any(i.code in (V.SAVE_BLOCKING_CODES | V.CONFIRM_FIRST_CODES)
                                       for i in _two_rep.issues):
    failures.append("defaultOutboundNumberId: 2 must not read 'nothing else to wire' — confirm it first")

# 6) triggerType (schema §7.1): booking_confirmed + sendSms is the booking-confirmation recipe.
def add_booking_confirmed_sms(c):
    c["scenarios"] = c["scenarios"] + [
        {"enabled": True, "triggerType": "booking_confirmed", "action": "sendSms",
         "params": {"senderNumber": "+15555550100",
                    "message": "You're booked for {{appointment.event_name}} on {{appointment.start_pretty}}."}}]

# A booking_confirmed sendSms scenario (no `when`) is valid — produces no ERRORs.
_bc = copy.deepcopy(BASE)
add_booking_confirmed_sms(_bc)
if error_codes(_bc):
    failures.append("booking_confirmed sendSms scenario should validate with 0 errors, got %s" % error_codes(_bc))
# ...and specifically must NOT be flagged for a missing `when` (booking_confirmed may omit it).
expect_no_code("booking_confirmed omits when", add_booking_confirmed_sms, "missing-required")
# ...and must be WARNING-free re scenario-no-reply — a sendSms scenario's output is the SMS, not speech.
if "scenario-no-reply" in warn_codes(_bc):
    failures.append("booking_confirmed sendSms scenario should not raise scenario-no-reply, got %s" % warn_codes(_bc))

# An unknown triggerType value is rejected (422 at the API → bad-enum here).
expect_error("invalid triggerType", lambda c: c["scenarios"][0].__setitem__("triggerType", "on_hangup"), "bad-enum")

# triggerType "" == omitted == custom (EffectiveTriggerType parity): empty string is NOT a bad enum.
expect_no_code("empty triggerType is not bad-enum",
               lambda c: c["scenarios"][0].__setitem__("triggerType", ""), "bad-enum")
# ...but empty triggerType (custom) without `when` is still missing-required.
expect_error("empty triggerType without when",
             lambda c: c.__setitem__("scenarios", [{"enabled": True, "triggerType": "", "reply": "Bye!", "action": "hangup"}]),
             "missing-required")

# A custom scenario (default) without `when` is still an error.
def custom_without_when(c):
    c["scenarios"] = [{"enabled": True, "triggerType": "custom", "reply": "Thanks, goodbye!", "action": "hangup"}]
expect_error("custom triggerType without when", custom_without_when, "missing-required")

# ...and the same when triggerType is OMITTED entirely (default == custom) — the invariant that a bare
# scenario still requires `when`.
expect_error("omitted triggerType without when",
             lambda c: c.__setitem__("scenarios", [{"enabled": True, "reply": "Thanks, goodbye!", "action": "hangup"}]),
             "missing-required")

# An invalid triggerType WITHOUT `when` reports bad-enum ONLY — no double-report of missing-required.
def invalid_trigger_no_when(c):
    c["scenarios"] = [{"enabled": True, "triggerType": "on_hangup", "reply": "Bye!", "action": "hangup"}]
expect_error("invalid triggerType without when → bad-enum", invalid_trigger_no_when, "bad-enum")
expect_no_code("invalid triggerType without when → no missing-required", invalid_trigger_no_when, "missing-required")

# 7) A `when` that is whitespace-only or non-string is treated as missing (the API trims custom triggers;
# non-strings fail JSON decode). Matches the validator's isinstance+strip convention for required fields.
expect_error("custom when whitespace-only",
             lambda c: c.__setitem__("scenarios", [{"enabled": True, "triggerType": "custom", "when": "   ", "reply": "Bye!", "action": "hangup"}]),
             "missing-required")
expect_error("custom when non-string",
             lambda c: c.__setitem__("scenarios", [{"enabled": True, "triggerType": "custom", "when": 123, "reply": "Bye!", "action": "hangup"}]),
             "missing-required")

# Guardrails have the identical gap: whitespace-only / non-string when|reply is missing.
expect_error("guardrail when whitespace-only",
             lambda c: c.__setitem__("guardrails", [{"enabled": True, "when": "   ", "reply": "Let's keep it respectful."}]),
             "missing-required")
expect_error("guardrail reply whitespace-only",
             lambda c: c.__setitem__("guardrails", [{"enabled": True, "when": "the caller is abusive", "reply": "   "}]),
             "missing-required")
# ...but a guardrail with real strings raises no structural error (no false positive).
expect_no_code("well-formed guardrail raises no structural error",
               lambda c: c.__setitem__("guardrails", [{"enabled": True, "when": "the caller is abusive", "reply": "Let's keep it respectful, please."}]),
               "missing-required")

# Guardrails are accepted but INERT at runtime (no runtime `enabled` field), so a POPULATED array is
# steered toward empty with a non-blocking warning; an empty array is the desired shape and is not flagged.
expect_warn("populated guardrails are flagged inert",
            lambda c: c.__setitem__("guardrails", [{"enabled": True, "when": "the caller is abusive", "reply": "Let's keep it respectful."}]),
            "guardrails-inert")
expect_no_warn("an empty guardrails array is not flagged",
               lambda c: c.__setitem__("guardrails", []), "guardrails-inert")
if "guardrails-inert" in V.SAVE_BLOCKING_CODES:
    failures.append("guardrails-inert must stay non-blocking — a populated guardrails array still saves")

# 8) OUTBOUND NUMBER: Automatic (1) requires a real owned failover in BOTH directions (schema §3.2).
# BASE is inbound Automatic WITH a real failover — the clean shape (check 2). Removing the failover from an
# inbound agent now fails the gate too (no inbound carve-out).
expect_warn("inbound Automatic without failover", lambda c: c.pop("failoverOutboundNumberId", None),
            "outbound-automatic-no-failover")


def specific_number_no_failover(c):
    """A real non-1 defaultOutboundNumberId needs no failover key — omitting it is clean."""
    c["defaultOutboundNumberId"] = 101
    c.pop("failoverOutboundNumberId", None)


expect_clean("inbound specific number, no failover needed", specific_number_no_failover)
expect_clean("inbound specific number + failover", lambda c: c.update({"defaultOutboundNumberId": 101,
                                                                       "failoverOutboundNumberId": 202}))
# A quoted id is a string, not a number: it must be a type error, never a clean "real number id".
expect_error("quoted defaultOutboundNumberId", lambda c: c.__setitem__("defaultOutboundNumberId", "101"),
             "bad-type")
expect_error("quoted failoverOutboundNumberId", lambda c: c.__setitem__("failoverOutboundNumberId", "202"),
             "bad-type")


def outbound(c):
    """Turn BASE into a minimal outbound agent on Automatic WITHOUT a failover — the save-blocking shape."""
    c["direction"] = "outbound"
    c["maxCallDuration"] = 10
    c.pop("failoverOutboundNumberId", None)


expect_warn("outbound Automatic without failover", outbound, "outbound-automatic-no-failover")
_ob = copy.deepcopy(BASE)
outbound(_ob)
if error_codes(_ob):
    failures.append("outbound Automatic without failover should produce no ERRORs, got %s" % error_codes(_ob))
_ob_rep = V.Report()
V.validate(_ob, FIELDS, _ob_rep)
if not any(i.code in V.SAVE_BLOCKING_CODES for i in _ob_rep.issues):
    failures.append("outbound Automatic without failover must not read 'nothing else to wire'")


def outbound_with_failover(c):
    outbound(c)
    c["failoverOutboundNumberId"] = 202


expect_clean("outbound Automatic with a real failover", outbound_with_failover)

# An explicit null is never right: it is unsupported and means the same as an absent key on import.
expect_error("null failover", lambda c: c.__setitem__("failoverOutboundNumberId", None), "null-failover")

# 9) `enabled` is required on every scenario, guardrail and present skill object (schema §6/§7).
expect_error("scenario without enabled",
             lambda c: c["scenarios"][0].pop("enabled"), "missing-enabled")
expect_error("guardrail without enabled",
             lambda c: c.__setitem__("guardrails", [{"when": "the caller is abusive", "reply": "Let's keep it civil."}]),
             "missing-enabled")
expect_error("skill without enabled",
             lambda c: c.__setitem__("skills", {"takeMessage": {"prompt": "Take a name and number."}}),
             "missing-enabled")
expect_error("custom skill without enabled",
             lambda c: c.__setitem__("skills", {"custom": [{"name": "verify", "prompt": "Verify the caller."}]}),
             "missing-enabled")
# A non-bool `enabled` is the same failure (the platform wants a plain bool).
expect_error("scenario enabled as string",
             lambda c: c["scenarios"][0].__setitem__("enabled", "true"), "missing-enabled")

# 10) TRANSFERS: a direct destination needs BOTH halves of its pair; an unfinished skill ships off.
expect_clean("direct group transfer with id + extension",
             transfer_rule(destination="group", groupId=456, groupExtension="2001"))
expect_error("agent transfer with the id only",
             transfer_rule(destination="agent", agentId=123), "missing-transfer-id")
expect_error("agent transfer with the extension only",
             transfer_rule(destination="agent", agentExtension="1001"), "missing-transfer-id")
# An empty string on a LIVE (enabled) transfer is worse than an absent key — it is advertised to the LLM,
# then dials nothing — so it stays a hard error there.
expect_error("empty extension on an enabled transfer",
             transfer_rule(destination="agent", agentId=123, agentExtension=""), "empty-transfer-target")
# ...but a switched-off draft never reaches a live call, so a blank target is the scaffold shape the user
# completes in the dashboard: no empty-transfer-target error, just an unfinished-transfer INFO.
expect_no_code("empty extension on a switched-off transfer is a draft, not an error",
               transfer_rule(destination="agent", agentId=123, agentExtension="", _enabled=False),
               "empty-transfer-target")
# The switched-off shape the generator emits when it has no real target.
expect_clean("switched-off transfer with rules: []",
             lambda c: c.__setitem__("skills", {"transferToHuman": {"enabled": False, "rules": []}}))
# ...and it must still read as one thing left to wire, not a green "nothing else to wire".
_off = copy.deepcopy(BASE)
_off["skills"] = {"transferToHuman": {"enabled": False, "rules": []}}
_off_rep = V.Report()
V.validate(_off, FIELDS, _off_rep)
if not _off_rep.references:
    failures.append("a switched-off transfer skill must be reported as something to finish in the dashboard")
# A switched-off rule whose target isn't decided yet is legal (destination "" / absent target fields).
expect_clean("switched-off rule with an undecided destination",
             transfer_rule(destination="", _enabled=False))
expect_clean("switched-off rule missing its target",
             transfer_rule(destination="group", _enabled=False))
# A FILLED-but-partial draft is legal too: a switched-off group rule that HAS its groupId but omits the
# extension is a valid draft, not an error — the shape the generator keeps rather than collapsing to
# `rules: []`, reported as unfinished-transfer INFO.
expect_clean("switched-off group rule with id but no extension",
             transfer_rule(destination="group", groupId=88337, _enabled=False))
_draft = copy.deepcopy(BASE)
transfer_rule(destination="group", groupId=88337, _enabled=False)(_draft)
_draft_rep = V.Report()
V.validate(_draft, FIELDS, _draft_rep)
if not any(i.code == "unfinished-transfer" for i in _draft_rep.issues):
    failures.append("a switched-off group rule with an id but no extension must report unfinished-transfer INFO")
# The default transfer scaffold: a switched-off group rule with the id/extension keys OMITTED for the user
# to complete in the dashboard. It must NOT hard-error — no error at all — and read as unfinished-transfer
# INFO plus pending wiring.
expect_clean("switched-off group rule with the id/extension omitted",
             transfer_rule(destination="group", _enabled=False))
_scaffold = copy.deepcopy(BASE)
transfer_rule(destination="group", _enabled=False)(_scaffold)
_scaffold_rep = V.Report()
V.validate(_scaffold, FIELDS, _scaffold_rep)
if any(i.code == "empty-transfer-target" for i in _scaffold_rep.issues):
    failures.append("a switched-off group draft with omitted target must not raise empty-transfer-target")
if not any(i.code == "unfinished-transfer" for i in _scaffold_rep.issues):
    failures.append("a switched-off group draft with omitted target must report unfinished-transfer INFO")
if not any(r[3] for r in _scaffold_rep.references):
    failures.append("an omitted-target group draft must be reported as pending wiring")
# A switched-off rule whose destination is still "" (the team isn't decided yet) is legal, and must say
# what is left to do: name the team, then switch the skill on and fix the callback lines in one save.
_unset = copy.deepcopy(BASE)
transfer_rule(destination="", _enabled=False)(_unset)
_unset_rep = V.Report()
V.validate(_unset, FIELDS, _unset_rep)
if not any(i.code == "unfinished-transfer" for i in _unset_rep.issues):
    failures.append("a switched-off rule with an unset destination must report unfinished-transfer INFO")
# groupId/agentId are INTEGERS: blanking one to "" is an INVALID_TYPE the save rejects even on a disabled
# skill — a draft OMITS the key, never blanks it. So "" is an error whether the skill is on or off.
expect_error("switched-off group rule with groupId blanked to \"\"",
             transfer_rule(destination="group", groupId="", groupExtension="", _enabled=False),
             "empty-transfer-id")
expect_error("enabled group rule with groupId blanked to \"\"",
             transfer_rule(destination="group", groupId="", groupExtension="2001"), "empty-transfer-id")
# `rules: []` is legal ONLY on a switched-off skill; an ENABLED transferToHuman needs >= 1 rule, and the
# empty-rules warning is save-refusing there.
expect_warn("enabled transfer with empty rules",
            lambda c: c.__setitem__("skills", {"transferToHuman": {"enabled": True, "rules": []}}),
            "transfer-no-rules")
if "transfer-no-rules" not in V.SAVE_REFUSED_CODES:
    failures.append("transfer-no-rules must be save-refusing — an enabled transfer needs >= 1 rule")
_enabled_no_rules = copy.deepcopy(BASE)
_enabled_no_rules["skills"] = {"transferToHuman": {"enabled": True, "rules": []}}
_enr_rep = V.Report()
V.validate(_enabled_no_rules, FIELDS, _enr_rep)
if not any(i.code in V.SAVE_BLOCKING_CODES for i in _enr_rep.issues):
    failures.append("an enabled transfer with empty rules must be save-blocking")

# Structure: `rules` is required as soon as the skill object exists; each rule needs condition + destination.
expect_error("transfer skill without the rules key",
             lambda c: c.__setitem__("skills", {"transferToHuman": {"enabled": False}}), "missing-rules")
expect_error("transfer rule without a destination",
             lambda c: c.__setitem__("skills", {"transferToHuman": {"enabled": True, "rules": [
                 {"condition": "the caller asks for sales"}]}}),
             "missing-required")
expect_error("transfer rule without a condition",
             lambda c: c.__setitem__("skills", {"transferToHuman": {"enabled": True, "rules": [
                 {"destination": "group", "groupId": 456, "groupExtension": "2001"}]}}),
             "missing-required")
# call_flow stays valid — it is the explicit-request path, reported as an environment note only.
expect_clean("call_flow destination", transfer_rule(destination="call_flow"))

# 11) An UNSET destination is only legal while the skill is off (the API's disabled-unit demotion): an
# enabled rule with nowhere to go must not read clean.
expect_error("enabled rule with an unset destination",
             transfer_rule(destination=""), "missing-required")
expect_error("enabled rule with a whitespace destination",
             transfer_rule(destination="  "), "missing-required")
expect_clean("switched-off rule with a whitespace destination",
             transfer_rule(destination="  ", _enabled=False))

# A falsy target value is not a target: 0 / false dial nothing, so the pair is still incomplete.
expect_error("agent transfer with agentId 0",
             transfer_rule(destination="agent", agentId=0, agentExtension="1001"), "missing-transfer-id")
expect_error("group transfer with groupExtension false",
             transfer_rule(destination="group", groupId=456, groupExtension=False), "missing-transfer-id")

# A rule `condition` gets the same isinstance+strip treatment as a scenario `when`.
expect_error("enabled rule with a whitespace condition",
             transfer_rule(condition="   ", destination="group", groupId=456, groupExtension="2001"),
             "transfer-no-condition")
expect_error("enabled rule with a non-string condition",
             transfer_rule(condition=42, destination="group", groupId=456, groupExtension="2001"),
             "transfer-no-condition")
expect_no_code("switched-off rule with a whitespace condition",
               transfer_rule(condition="   ", destination="", _enabled=False), "transfer-no-condition")

# 12) end_call coverage: only an explicitly enabled hangup scenario grants it (absent == disabled).
expect_warn("switched-off hangup scenario leaves no way to end the call",
            lambda c: c["scenarios"][0].__setitem__("enabled", False), "no-hangup")
_no_hangup = copy.deepcopy(BASE)
_no_hangup["scenarios"][0].pop("enabled")
if "no-hangup" not in warn_codes(_no_hangup):
    failures.append("a hangup scenario with no `enabled` must not count as end_call coverage (absent == disabled)")
_nh_rep = V.Report()
V.validate(_no_hangup, FIELDS, _nh_rep)
if "cannot end a call" not in capture_human(_nh_rep):
    failures.append("a no-hangup warning must say the agent cannot end a call")

# 13) A save-blocking warning must be reported even when the config also needs a resource — and must not
# be summarised as a mere behavioural warning.
_blocked_with_ref = copy.deepcopy(BASE)
outbound(_blocked_with_ref)
_blocked_with_ref["knowledgeBaseIds"] = ["66aa11bb22cc33dd44ee55ff"]
_bwr_rep = V.Report()
V.validate(_blocked_with_ref, FIELDS, _bwr_rep)
if not _bwr_rep.references:
    failures.append("outbound-no-failover + a KB should still list the KB as a resource")
if not any(i.code in V.SAVE_BLOCKING_CODES for i in _bwr_rep.issues):
    failures.append("outbound-no-failover + a KB must keep nothingElseToWire false")
_out = capture_human(_bwr_rep)
if "blocks the save" not in _out:
    failures.append("the save-blocking notice must print even when resources are listed")
if "review warnings for behavioral quality" in _out:
    failures.append("a save-blocking warning must not be summarised as a behavioural warning")

# 14) Supplied ids are wiring already done: they are listed for confirmation, but they never leave the
# config "not ready". Only a target nobody has picked yet is outstanding work.
_wired = copy.deepcopy(BASE)
_wired["knowledgeBaseIds"] = ["66aa11bb22cc33dd44ee55ff"]
_wired["skills"] = {"transferToHuman": {"enabled": True, "rules": [{
    "condition": "the caller wants to discuss an urgent issue with a specialist",
    "destination": "group",
    "groupId": 456,
    "groupExtension": "901",
}]}}
_wired_rep = V.Report()
V.validate(_wired, FIELDS, _wired_rep)
if any(r[3] for r in _wired_rep.references):
    failures.append("a supplied group id + KB id must not be reported as pending wiring")
if len(_wired_rep.references) != 2:
    failures.append("a supplied group id and KB id should both still be listed for confirmation")
_wired_out = capture_human(_wired_rep)
if "Already wired" not in _wired_out:
    failures.append("supplied references must print under the confirm-these heading")
if "you must create/select" in _wired_out:
    failures.append("a fully wired config must not claim resources still need creating")
if "Nothing else to wire" not in _wired_out:
    failures.append("a fully wired config must read as ready")

# A switched-off transfer has no target at all — that IS outstanding work.
_pending_rep = V.Report()
V.validate(_off, FIELDS, _pending_rep)
if not any(r[3] for r in _pending_rep.references):
    failures.append("a switched-off transfer with no rules must be reported as pending wiring")
_pending_out = capture_human(_pending_rep)
if "you must create/select" not in _pending_out:
    failures.append("pending wiring must print under the create/select heading")
if "Nothing else to wire" in _pending_out:
    failures.append("a config with pending wiring must not read as ready")

# 15) elevenLabsSettings sub-fields have documented shapes. Nothing downstream type-checks them, so the
# checker is the only thing standing between a plausible wrong shape and the API.
def els(**settings):
    return lambda c: c.__setitem__("elevenLabsSettings", settings)

expect_error("vad as an object instead of a flag", els(vad={"background_voice_detection": True}), "bad-type")
expect_error("speculativeTurn as a string", els(speculativeTurn="yes"), "bad-type")
expect_error("asrKeywords as a bare string", els(asrKeywords="Acme"), "bad-type")
expect_error("asrKeywords holding a blank entry", els(asrKeywords=["Acme", "  "]), "bad-type")
# An undocumented sub-field is flagged unknown-field: the /validate endpoint (and this validator) reject
# unknown keys recursively, while the save silently drops them (UNKNOWN_FIELD). `background_voice_detection`
# is exactly this case: ElevenLabs' nested shape is built server-side from the `vad` flag, never input.
expect_error("an undocumented elevenLabsSettings field", els(backgroundVoiceDetection=True), "unknown-field")
expect_clean("the documented elevenLabsSettings shapes",
             els(speculativeTurn=True, turnEagerness="patient", turnModel="turn_v3", vad=True,
                 asrKeywords=["Acme", "boiler"],
                 interruptionIgnoreTerms=["one moment"], interruptionIgnoreTermLanguages=["en"],
                 backgroundSound={"preset": "office", "volume": 0.3, "crossfadeLoop": True}))

# 16) A wrong-shaped enum value must report, not crash — set membership on an unhashable value throws.
expect_error("turnEagerness as a list", els(turnEagerness=["patient"]), "bad-type")
expect_error("turnModel as an object", els(turnModel={"v": 3}), "bad-type")
expect_error("turnEagerness bad value still caught", els(turnEagerness="impatient"), "bad-enum")

# 16a) The added elevenLabsSettings sub-fields: two ignore-term lists and a nested backgroundSound object.
expect_error("interruptionIgnoreTerms as a bare string", els(interruptionIgnoreTerms="hi"), "bad-type")
expect_error("backgroundSound with an unknown preset", els(backgroundSound={"preset": "disco"}), "bad-enum")
# A backgroundSound with no preset AND an out-of-range volume must report BOTH, not stop at the first.
expect_error("backgroundSound missing its required preset", els(backgroundSound={"volume": 2}), "missing-required")
expect_error("backgroundSound volume out of range", els(backgroundSound={"volume": 2}), "out-of-range")
expect_error("backgroundSound crossfadeLoop as a string",
             els(backgroundSound={"preset": "office", "crossfadeLoop": "yes"}), "bad-type")
expect_error("backgroundSound preset wrong type", els(backgroundSound={"preset": 5}), "bad-type")
expect_error("backgroundSound volume wrong type",
             els(backgroundSound={"preset": "office", "volume": "loud"}), "bad-type")
# Unknown-key handling is recursive: /validate rejects an unknown NESTED key while the save drops it, so the
# validator flags it either way.
expect_error("backgroundSound with an unknown nested key",
             els(backgroundSound={"preset": "office", "fade": True}), "unknown-field")

# 16d) interruptionIgnoreTerms and its languages list are a pair: a terms list without languages warns
# (the half-configured set does nothing at runtime), and setting both is clean.
expect_warn("interruption terms without languages",
            els(interruptionIgnoreTerms=["one moment"]), "interruption-terms-no-languages")
expect_clean("interruption terms with languages",
             els(interruptionIgnoreTerms=["one moment"], interruptionIgnoreTermLanguages=["en"]))

# 16b) Same crash class on the transfer side: an unhashable destination must report, not TypeError.
expect_error("destination as a list", transfer_rule(destination=["agent"]), "bad-type")
expect_error("destination as an object", transfer_rule(destination={"type": "agent"}), "bad-type")
expect_error("destination as a number", transfer_rule(destination=2), "bad-type")

# 16c) ...and on every other enum read straight from config: unhashable values report, never crash.
expect_error("extractData property type as a list",
             lambda c: c.__setitem__("skills", {"extractData": {"enabled": True, "properties": [
                 {"name": "x", "type": ["STRING"], "description": "d"}]}}), "bad-enum")
expect_error("answerQuestions action as an object",
             lambda c: c.__setitem__("skills", {"answerQuestions": {"enabled": True,
                 "action": {"a": 1}}}), "bad-enum")
expect_error("scenario action as a list",
             lambda c: c["scenarios"].append({"enabled": True, "when": "the caller asks for a person",
                 "reply": "One moment.", "action": ["hangup"]}), "bad-enum")

# 17) call_flow is inbound-only: an outbound agent has no flow to return to.
_ob_cf = copy.deepcopy(BASE)
outbound(_ob_cf)
_ob_cf["failoverOutboundNumberId"] = 202
_ob_cf["skills"] = {"transferToHuman": {"enabled": True, "rules": [
    {"condition": "the contact asks for a person", "destination": "call_flow"}]}}
_ob_cf_rep = V.Report()
V.validate(_ob_cf, FIELDS, _ob_cf_rep)
if "call-flow-outbound" not in [i.code for i in _ob_cf_rep.issues if i.level == "WARN"]:
    failures.append("outbound + call_flow must warn (inbound-only destination)")
_in_cf = copy.deepcopy(BASE)
_in_cf["skills"] = {"transferToHuman": {"enabled": True, "rules": [
    {"condition": "the caller asks for a person", "destination": "call_flow"}]}}
_in_cf_rep = V.Report()
V.validate(_in_cf, FIELDS, _in_cf_rep)
if any(i.code == "call-flow-outbound" for i in _in_cf_rep.issues):
    failures.append("inbound + call_flow must not carry the outbound warning")

# 18) An incomplete target is outstanding work whatever the enabled toggle says — only a complete
# pair counts as wiring done.
_half_off = copy.deepcopy(BASE)
_half_off["skills"] = {"transferToHuman": {"enabled": False, "rules": [
    {"condition": "the caller asks for sales", "destination": "group", "groupId": 456}]}}
_half_off_rep = V.Report()
V.validate(_half_off, FIELDS, _half_off_rep)
if not any(r[3] for r in _half_off_rep.references):
    failures.append("a switched-off rule with half a target must be pending wiring")
_unset_off = copy.deepcopy(BASE)
_unset_off["skills"] = {"transferToHuman": {"enabled": False, "rules": [
    {"condition": "the caller asks for sales", "destination": ""}]}}
_unset_off_rep = V.Report()
V.validate(_unset_off, FIELDS, _unset_off_rep)
if not any(r[3] for r in _unset_off_rep.references):
    failures.append("a switched-off rule with an unset destination must be pending wiring")

# 18c) tone / verbosity identity presets (schema §11).
expect_clean("verbosity concise", lambda c: c.__setitem__("verbosity", "concise"))
expect_error("verbosity unknown value", lambda c: c.__setitem__("verbosity", "verbose"), "bad-enum")
expect_clean("verbosity empty string is unset", lambda c: c.__setitem__("verbosity", ""))
expect_error("verbosity wrong type (list)", lambda c: c.__setitem__("verbosity", ["concise"]), "bad-type")
expect_clean("tone allowlist values", lambda c: c.__setitem__("tone", ["friendly", "direct"]))
expect_error("tone free-text value", lambda c: c.__setitem__("tone", ["warm"]), "bad-enum")
expect_error("tone as a scalar string", lambda c: c.__setitem__("tone", "friendly"), "bad-type")

# A mixed tone list flags only the bad element, pinned to its index: bad-enum at tone[1], not tone[0].
_mixed_tone = copy.deepcopy(BASE)
_mixed_tone["tone"] = ["friendly", "warm"]
_mixed_rep = V.Report()
V.validate(_mixed_tone, FIELDS, _mixed_rep)
if not any(i.level == "ERROR" and i.code == "bad-enum" and i.where == "tone[1]" for i in _mixed_rep.issues):
    failures.append("mixed tone list must flag bad-enum at tone[1], got %s"
                    % [(i.code, i.where) for i in _mixed_rep.issues if i.level == "ERROR"])

# 18d) Three or more distinct labels is an advisory, not a blocker: the save takes them, but only one-
# and two-label combinations have been validated (schema §11).
expect_no_warn("two tone labels stay clean",
               lambda c: c.__setitem__("tone", ["professional", "calm"]), "tone-many-labels")
expect_warn("three tone labels draw the advisory",
            lambda c: c.__setitem__("tone", ["professional", "calm", "friendly"]), "tone-many-labels")
expect_no_code("three tone labels are not an error",
               lambda c: c.__setitem__("tone", ["professional", "calm", "friendly"]), "bad-enum")
expect_no_warn("a repeated label is deduped before counting",
               lambda c: c.__setitem__("tone", ["professional", "calm", "calm"]), "tone-many-labels")
if "tone-many-labels" in V.SAVE_BLOCKING_CODES:
    failures.append("tone-many-labels must stay non-blocking — the save accepts a wider blend")

# null / [] / "" all mean unset (the BE self-heals to its defaults), so they validate clean.
expect_clean("tone null is unset", lambda c: c.__setitem__("tone", None))
expect_clean("tone empty list is unset", lambda c: c.__setitem__("tone", []))
expect_clean("verbosity null is unset", lambda c: c.__setitem__("verbosity", None))

# 19) A misspelled skill name is not silently dropped — the platform hard-rejects unknown keys, so a
# typo'd skill ships an agent without the capability AND fails the save.
expect_error("typo'd skill name",
             lambda c: c.__setitem__("skills", {"transferToHumans": {"enabled": False, "rules": []}}),
             "unknown-skill")
expect_error("snake_case skill name",
             lambda c: c.__setitem__("skills", {"take_message": {"enabled": True, "prompt": "Take a name."}}),
             "unknown-skill")
expect_no_code("correctly spelled skill name",
               lambda c: c.__setitem__("skills", {"takeMessage": {"enabled": True, "prompt": "Take a name and number."}}),
               "unknown-skill")

# 19a) Unknown-key rejection is recursive, so a typo'd SUB-key inside a skill fails the save the same
# way a typo'd skill name does. The allowlist is derived from fields.json, not duplicated in the checker.
expect_error("unknown takeMessage sub-key",
             lambda c: c.__setitem__("skills", {"takeMessage": {"enabled": True, "prompt": "Take a name.",
                                                                "bogusSubKey": True}}),
             "unknown-field")
expect_error("unknown custom-skill sub-key",
             lambda c: c.__setitem__("skills", {"custom": [{"enabled": True, "name": "verify",
                                                            "prompt": "verify " * 60, "bogus": 1}]}),
             "unknown-field")
expect_no_code("documented skill sub-keys stay clean",
               lambda c: c.__setitem__("skills", {"takeMessage": {"enabled": True,
                                                                  "prompt": "Take a name and number."}}),
               "unknown-field")
expect_no_code("appointmentBooking's server-managed keys are documented, not unknown",
               lambda c: c.__setitem__("skills", {"appointmentBooking": {
                   "enabled": False, "integrationId": "", "calendarId": "", "eventName": "Fitting",
                   "durationMinutes": 30, "integrationType": "google_calendar"}}),
               "unknown-field")

# 19b) appointmentBooking books a calendar OR an event type (schema §6.6): the event-type skill validates,
# and an incomplete or conflicting one is refused the way the API's targetIssues refuses it.
def booking(**fields):
    base = {"enabled": True, "integrationId": "6a1b2c3d4e5f60718293a4b6", "eventName": "Discovery call",
            "durationMinutes": 30}
    base.update(fields)
    return lambda c: c.__setitem__("skills", {"appointmentBooking": base})


EVENT_TYPE = {"eventTypeRef": "1234567", "eventTypeName": "Discovery call",
              "schedulingUrl": "https://cal.com/acme/discovery", "needsEmail": False}
expect_clean("event-type booking skill, with no calendarId", booking(**EVENT_TYPE))
expect_clean("event-type booking skill with an invite variable",
             booking(**EVENT_TYPE, inviteEmailVariable="contact.emails"))
expect_clean("event-type booking skill with a braced custom invite variable",
             booking(**EVENT_TYPE, inviteEmailVariable="{{ contact.custom.work email }}"))
expect_clean("calendar booking skill is unchanged", booking(calendarId="primary"))
expect_error("enabled booking with neither calendar nor event type", booking(), "missing-required")
expect_error("calendarId and eventTypeRef together", booking(calendarId="primary", **EVENT_TYPE),
             "booking-target-conflict")
expect_error("a switched-off skill's target conflict is still refused",
             booking(enabled=False, calendarId="primary", **EVENT_TYPE), "booking-target-conflict")
for _field in ("eventTypeName", "schedulingUrl", "needsEmail"):
    expect_error("eventTypeRef without %s" % _field,
                 booking(**{k: v for k, v in EVENT_TYPE.items() if k != _field}), "missing-required")
# The API's target rules are hard for an event-type skill even while it is switched off (bookingSaveInScope).
for _name, _fields, _code in (
        ("eventTypeRef with the event-type fields missing", {"eventTypeRef": "1234567"}, "missing-required"),
        ("an http link", {**EVENT_TYPE, "schedulingUrl": "http://cal.com/acme"}, "bad-scheduling-url"),
        ("a bad invite variable", {**EVENT_TYPE, "inviteEmailVariable": "not a variable"}, "bad-invite-variable"),
        ("an invite source other than contact", {**EVENT_TYPE, "inviteEmailSource": "agent"}, "bad-enum"),
        ("an empty integrationId", {**EVENT_TYPE, "integrationId": ""}, "missing-required"),
        ("a calendar and an event type", {**EVENT_TYPE, "calendarId": "primary"}, "booking-target-conflict"),
        ("a Cal.com integration with no eventTypeRef", {"integrationType": "cal_com", "calendarId": "primary"},
         "missing-required"),
        ("a Calendly integration with no target", {"integrationType": "calendly"}, "missing-required")):
    expect_error("switched-off skill with " + _name, booking(enabled=False, **_fields), _code)
# ...while a switched-off calendar skill is still just a draft.
for _name, _fields in (("no target at all", {}),
                       ("a Google calendar and no id", {"integrationType": "google_calendar"}),
                       ("an event-type field next to a calendar", {"calendarId": "primary", "needsEmail": True})):
    _cfg = copy.deepcopy(BASE)
    booking(enabled=False, **_fields)(_cfg)
    if error_codes(_cfg):
        failures.append("switched-off calendar skill with %s must raise no error, got %s"
                        % (_name, error_codes(_cfg)))
expect_error("schedulingUrl over http", booking(**{**EVENT_TYPE, "schedulingUrl": "http://cal.com/acme"}),
             "bad-scheduling-url")
expect_error("schedulingUrl that is relative", booking(**{**EVENT_TYPE, "schedulingUrl": "/acme/discovery"}),
             "bad-scheduling-url")
# The link check is the API's isAbsoluteHTTPSURL (url.Parse, scheme https, Host != ""), in both directions.
for _url, _accepted in (("https://:443/acme", True), ("https://user@:443/acme", True), ("HTTPS://cal.com/x", True),
                        ("https://cal.com/x ", True), ("https://cal.com/a b", True),
                        (" https://cal.com/x", False), ("https://ca l.com/x", False),
                        ("https://cal.com/x\n", False), ("https:///x", False), ("https://", False),
                        ("http://cal.com/x", False),
                        ("https://cal.com:99999/a", True), ("https://cal.com:/a", True),
                        ("https://[::1]:443/a", True), ("https://cal.com:abc/a", False),
                        ("https://cal.com:80:80/a", False)):
    _cfg = copy.deepcopy(BASE)
    booking(**{**EVENT_TYPE, "schedulingUrl": _url})(_cfg)
    _flagged = "bad-scheduling-url" in error_codes(_cfg)
    if _flagged == _accepted:
        failures.append("schedulingUrl %r: the API %s it, the validator %s it"
                        % (_url, "accepts" if _accepted else "rejects", "refuses" if _flagged else "accepts"))
expect_error("integrationId that is not a string", booking(calendarId="primary", integrationId=123), "bad-type")
expect_no_code("a non-string integrationId is present, not missing",
               booking(calendarId="primary", integrationId=123), "missing-required")
expect_error("calendarId that is not a string", booking(calendarId=5), "bad-type")
expect_error("eventTypeRef that is not a string", booking(**{**EVENT_TYPE, "eventTypeRef": 1234567}), "bad-type")
expect_error("whitespace-only eventName", booking(calendarId="primary", eventName="  "), "missing-required")
for _key in ("eventTypeName", "schedulingUrl"):
    expect_error("%s that is not a string" % _key, booking(**{**EVENT_TYPE, _key: 5}), "bad-type")
    expect_no_code("a non-string %s is present, not missing" % _key, booking(**{**EVENT_TYPE, _key: 5}),
                   "missing-required")
_cfg = copy.deepcopy(BASE)
booking(calendarId="primary", eventName="")(_cfg)
_rep = V.Report()
V.validate(_cfg, FIELDS, _rep)
_msgs = [i.msg for i in _rep.issues if i.where == "skills.appointmentBooking.eventName"]
if not _msgs or "integration" in _msgs[0]:
    failures.append("a blank eventName must tell the author to set it, not to connect the integration: %s" % _msgs)
expect_error("needsEmail as a string", booking(**{**EVENT_TYPE, "needsEmail": "no"}), "bad-type")
expect_error("inviteEmailVariable that is not a variable name",
             booking(**EVENT_TYPE, inviteEmailVariable="not a variable"), "bad-invite-variable")
expect_error("inviteEmailVariable without an event type",
             booking(calendarId="primary", inviteEmailVariable="contact.emails"), "invite-without-event-type")
expect_error("legacy inviteEmailSource other than contact",
             booking(**EVENT_TYPE, inviteEmailSource="agent"), "bad-enum")
expect_warn("legacy inviteEmailSource is deprecated",
            booking(**EVENT_TYPE, inviteEmailSource="contact"), "deprecated-field")
expect_clean("event-type fields next to a calendar are accepted, as the API does",
             booking(calendarId="primary", eventTypeName="Discovery call", schedulingUrl="/x", needsEmail=True))
# inviteEmailVariable: the 200-character limit is on the bare name, braces stripped; contact.custom. is
# case-insensitive and takes any title without braces or newlines.
expect_clean("an invite variable of exactly 200 characters", booking(**EVENT_TYPE, inviteEmailVariable="a" * 200))
expect_error("an invite variable of 201 characters", booking(**EVENT_TYPE, inviteEmailVariable="a" * 201),
             "bad-invite-variable")
expect_clean("a braced invite variable of 200 characters",
             booking(**EVENT_TYPE, inviteEmailVariable="{{" + "a" * 200 + "}}"))
expect_error("a braced invite variable of 201 characters",
             booking(**EVENT_TYPE, inviteEmailVariable="{{" + "a" * 201 + "}}"), "bad-invite-variable")
expect_clean("contact.custom. in upper case", booking(**EVENT_TYPE, inviteEmailVariable="CONTACT.CUSTOM.Work email"))
expect_error("contact.custom. title with a brace",
             booking(**EVENT_TYPE, inviteEmailVariable="contact.custom.a{b"), "bad-invite-variable")
expect_error("inviteEmailSource without an event type",
             booking(calendarId="primary", inviteEmailSource="contact"), "invite-without-event-type")
for _key in ("inviteEmailVariable", "inviteEmailSource"):
    expect_error("%s that is not a string" % _key, booking(**EVENT_TYPE, **{_key: 5}), "bad-type")
# The pending-wiring note clears only for a finished target.
for _name, _fields, _pending in (
        ("a complete event type", EVENT_TYPE, False),
        ("a complete calendar", {"calendarId": "primary"}, False),
        ("an event type with an http link", {**EVENT_TYPE, "schedulingUrl": "http://cal.com/x"}, True),
        ("an event type next to a calendar", {**EVENT_TYPE, "calendarId": "primary"}, True)):
    _cfg = copy.deepcopy(BASE)
    booking(**_fields)(_cfg)
    _rep = V.Report()
    V.validate(_cfg, FIELDS, _rep)
    _is_pending = any(r[0] == "skills.appointmentBooking.integrationId" and r[3] for r in _rep.references)
    if _is_pending != _pending:
        failures.append("booking wiring for %s: pending=%s, expected %s" % (_name, _is_pending, _pending))
expect_error("a placeholder event type id", booking(**{**EVENT_TYPE, "eventTypeRef": "REPLACE_WITH_EVENT_TYPE"}),
             "sentinel-placeholder")

# 20) A section sent with the wrong JSON type must report, not be skipped by an isinstance guard.
expect_error("skills as a list", lambda c: c.__setitem__("skills", []), "bad-type")
expect_error("transferToHuman as a list",
             lambda c: c.__setitem__("skills", {"transferToHuman": []}), "bad-type")
expect_error("takeMessage as a string",
             lambda c: c.__setitem__("skills", {"takeMessage": "take a message"}), "bad-type")
expect_error("extractData as a list",
             lambda c: c.__setitem__("skills", {"extractData": []}), "bad-type")
expect_error("answerQuestions as a string",
             lambda c: c.__setitem__("skills", {"answerQuestions": "admitUncertainty"}), "bad-type")
expect_error("appointmentBooking as a list",
             lambda c: c.__setitem__("skills", {"appointmentBooking": []}), "bad-type")
expect_error("custom as an object",
             lambda c: c.__setitem__("skills", {"custom": {"name": "verify"}}), "bad-type")
expect_error("scenarios as an object", lambda c: c.__setitem__("scenarios", {"enabled": True}), "bad-type")
expect_error("guardrails as an object", lambda c: c.__setitem__("guardrails", {"enabled": True}), "bad-type")
expect_error("elevenLabsSettings as a list", lambda c: c.__setitem__("elevenLabsSettings", []), "bad-type")

# 21) Scalar types the enum/range loops cannot reach: a JSON string where a number belongs passes the
# required-field check and skips every range check, which only runs on values that are already numbers.
expect_error("maxCallDuration as a string", lambda c: c.__setitem__("maxCallDuration", "20"), "bad-type")
expect_error("dialTime as a string", lambda c: c.__setitem__("dialTime", "20"), "bad-type")
expect_error("agentName as a number", lambda c: c.__setitem__("agentName", 123), "bad-type")
expect_error("secondaryLanguages holding a number",
             lambda c: c.update({"secondaryLanguages": [123], "provider": "elevenlabs"}), "bad-type")
expect_error("secondaryLanguages as a bare string",
             lambda c: c.update({"secondaryLanguages": "de", "provider": "elevenlabs"}), "bad-type")
expect_error("knowledgeBaseIds holding a number", set_kbs([123]), "bad-type")
expect_error("knowledgeBaseIds as a bare string", set_kbs("66aa11bb22cc33dd44ee55ff"), "bad-type")
expect_clean("real secondaryLanguages with the ElevenLabs pin",
             lambda c: c.update({"secondaryLanguages": ["de", "fr"], "provider": "elevenlabs"}))
expect_no_code("real knowledgeBaseIds", set_kbs(["66aa11bb22cc33dd44ee55ff"]), "bad-type")

# 22) Languages mirror voice-agent-api: the save refuses a primary or secondary code the provider does not
# serve (422 LANGUAGE_NOT_SUPPORTED), exact or through its base code. ERROR when the provider is sent,
# WARN when it is only inferred, like the llm.
expect_clean("an ElevenLabs code outside the old subset", lambda c: c.__setitem__("language", "af"))
expect_clean("a three-letter ElevenLabs code", lambda c: c.__setitem__("language", "fil"))
expect_error("a language the sent provider does not serve",
             lambda c: c.update({"provider": "deepgram", "language": "hr", "llm": "anthropic - claude-haiku-4-5"}),
             "language-not-supported")
expect_error("a secondary language the sent provider does not serve",
             lambda c: c.update({"provider": "deepgram", "language": "en", "secondaryLanguages": ["hr"]}),
             "language-not-supported")
# No provider sent: secondary languages infer ElevenLabs, which lacks zh-TW. The stored provider may serve
# it, so that is a WARN, not an ERROR (the missing pin and the combination are errors of their own).
_cfg = copy.deepcopy(BASE)
_cfg.pop("provider")
_cfg.update({"language": "zh-TW", "secondaryLanguages": ["de"]})
if "language-provider-mismatch" not in warn_codes(_cfg) or "language-not-supported" in error_codes(_cfg):
    failures.append("zh-TW with an inferred ElevenLabs: expected a language WARN, not an ERROR, got %s / %s"
                    % (error_codes(_cfg), warn_codes(_cfg)))
expect_error("a code no provider serves", lambda c: c.__setitem__("language", "xx"), "language-not-supported")
expect_clean("a regional code served through its base code",
             lambda c: c.update({"provider": "elevenlabs", "language": "en-US"}))
expect_error("zh-TW is never served through zh",
             lambda c: c.update({"provider": "elevenlabs", "language": "zh-TW"}), "language-not-supported")
expect_no_code("an ElevenLabs code outside the old subset as a secondary",
               lambda c: c.update({"secondaryLanguages": ["af"], "provider": "elevenlabs"}),
               "language-not-supported")
# A multilingual set takes only codes ElevenLabs lists exactly, the primary included, whatever the provider.
expect_error("a regional secondary language",
             lambda c: c.update({"secondaryLanguages": ["pt-BR"], "provider": "elevenlabs"}),
             "multilingual-combination")
expect_error("a regional primary language with secondary languages",
             lambda c: c.update({"language": "en-US", "secondaryLanguages": ["de"], "provider": "elevenlabs"}),
             "multilingual-combination")
expect_no_code("a regional primary language alone",
               lambda c: c.update({"language": "en-US", "provider": "elevenlabs"}), "multilingual-combination")
# ...but the multilingual provider rules are independent and must keep erroring.
expect_error("multilingual without a provider",
             lambda c: (c.pop("provider"), c.__setitem__("secondaryLanguages", ["de"])),
             "multilingual-needs-elevenlabs-pin")
expect_error("multilingual on Deepgram",
             lambda c: c.update({"secondaryLanguages": ["de"], "provider": "deepgram"}),
             "deepgram-multilingual")

# 22a) PROVIDER RESOLUTION (schema §4.3/§5): a plain two-letter code is ElevenLabs territory, so
# resolution must not key off absence from the validator's documented ElevenLabs subset. ca/et/lv/lt are
# plain codes Deepgram also lists — routing them to Deepgram invented a provider mismatch out of nothing
# (elevenLabsSettings "ignored", an ElevenLabs-only model "not offered", a language "mismatch").
for _plain in ("ca", "et", "lv", "lt", "th"):
    _got = V.resolve_provider({"language": _plain})
    if _got != "elevenlabs":
        failures.append("plain language %r must resolve to elevenlabs, got %r" % (_plain, _got))
for _exclusive in ("en-US", "en-GB", "pt-BR", "es-419", "zh-Hans", "multi"):
    _got = V.resolve_provider({"language": _exclusive})
    if _got != "deepgram":
        failures.append("Deepgram-exclusive language %r must resolve to deepgram, got %r"
                        % (_exclusive, _got))
if V.resolve_provider({"language": "ca", "provider": "deepgram"}) != "deepgram":
    failures.append("provider must win over the language rule")
if V.resolve_provider({"language": "ca", "provider": "elevenlabs", "providerOverride": "deepgram"}) != "deepgram":
    failures.append("the retired providerOverride alias must win over provider, as the API resolves it")

expect_clean("Catalan agent keeps its ElevenLabs settings",
             lambda c: c.update({"language": "ca",
                                 "elevenLabsSettings": {"turnEagerness": "normal", "vad": True}}))
expect_no_warn("Catalan agent does not get the settings-ignored warning",
               lambda c: c.update({"language": "ca",
                                   "elevenLabsSettings": {"vad": True}}), "elevenlabs-settings-ignored")
expect_no_warn("Latvian agent does not get a language mismatch",
               lambda c: c.__setitem__("language", "lv"), "language-provider-mismatch")
expect_no_code("Estonian agent may use an ElevenLabs-only model",
               lambda c: c.update({"language": "et", "llm": "openai - gpt-5"}),
               "llm-provider-mismatch")
expect_clean("Catalan multilingual agent with ElevenLabs settings and the pin",
             lambda c: c.update({"language": "ca", "secondaryLanguages": ["es"],
                                 "provider": "elevenlabs",
                                 "elevenLabsSettings": {"turnModel": "turn_v3"}}))
# A Deepgram-exclusive code still gets the Deepgram consequences when no provider is sent (the tree a
# create fills it from).
expect_warn("en-US agent is Deepgram, so ElevenLabs settings are ignored",
            lambda c: (c.pop("provider"),
                       c.update({"language": "en-US", "elevenLabsSettings": {"vad": True}})),
            "elevenlabs-settings-ignored")
# The llm, though, is checked against that guess only as a WARN: an edit keeps the stored provider,
# which the validator cannot see. A sent provider makes the same mismatch an ERROR.
_cfg = copy.deepcopy(BASE)
_cfg.pop("provider")
_cfg.update({"language": "en-US", "llm": "openai - gpt-5"})
if error_codes(_cfg) or "llm-provider-mismatch-inferred" not in warn_codes(_cfg):
    failures.append("no provider + llm the inferred provider lacks: expected a WARN only, got %s / %s"
                    % (error_codes(_cfg), warn_codes(_cfg)))
expect_error("sent provider + llm it does not offer",
             lambda c: c.update({"provider": "deepgram", "language": "en-US", "llm": "openai - gpt-5"}),
             "llm-provider-mismatch")
expect_clean("no provider + llm the inferred provider offers",
             lambda c: (c.pop("provider"), c.update({"language": "en-US", "llm": "openai - gpt-4o-mini"})))
expect_clean("en-US on an explicit ElevenLabs provider is served as en",
             lambda c: c.__setitem__("language", "en-US"))

# 22b) Schema §5 rule 4 ("else Deepgram") must be reachable: a code that is neither plain nor a listed
# Deepgram variant used to fall through to ElevenLabs, which suppressed every Deepgram consequence.
for _malformed in ("zz-ZZ", "pt-br", "EN_us-Garbage!"):
    _got = V.resolve_provider({"language": _malformed})
    if _got != "deepgram":
        failures.append("non-plain unknown language %r must resolve to deepgram (schema §5 rule 4), "
                        "got %r" % (_malformed, _got))
# ...as does a plain code no provider lists (the API's tree gives ElevenLabs only what it serves), while a
# regional code ElevenLabs serves through its base code goes to ElevenLabs.
if V.resolve_provider({"language": "xx"}) != "deepgram":
    failures.append("unknown plain language 'xx' must resolve to deepgram, as the API's create tree does")
if V.resolve_provider({"language": "de-AT"}) != "elevenlabs":
    failures.append("de-AT is served by ElevenLabs through de, so it must resolve to elevenlabs")
expect_no_warn("unknown plain language keeps its ElevenLabs settings",
               lambda c: c.update({"language": "xx", "elevenLabsSettings": {"vad": True}}),
               "elevenlabs-settings-ignored")
expect_warn("malformed language makes elevenLabsSettings ignored",
            lambda c: (c.pop("provider"),
                       c.update({"language": "zz-ZZ", "elevenLabsSettings": {"vad": True}})),
            "elevenlabs-settings-ignored")

# 23) Numeric thresholds: dialTime saves across 5-120 but dispatch refuses above 90. maxCallDuration has no
# hard API cap; above 120 is a recommendation warning only.
expect_warn("dialTime above the dispatch limit", lambda c: c.__setitem__("dialTime", 100),
            "dialtime-dispatch-limit")
expect_clean("dialTime at the dispatch limit", lambda c: c.__setitem__("dialTime", 90))
expect_clean("dialTime 0 is the provider default", lambda c: c.__setitem__("dialTime", 0))
expect_error("dialTime out of the saved range", lambda c: c.__setitem__("dialTime", 130), "dial-time")
expect_no_warn("dialTime out of range reports the range only, not the dispatch limit",
               lambda c: c.__setitem__("dialTime", 130), "dialtime-dispatch-limit")
expect_warn("maxCallDuration above the recommended 120", lambda c: c.__setitem__("maxCallDuration", 130),
            "maxcall-over-limit")
expect_no_warn("maxCallDuration at 120 is fine", lambda c: c.__setitem__("maxCallDuration", 120),
               "maxcall-over-limit")
# There is NO hard API cap, so maxcall-over-limit is a recommendation warning, NOT save-refusing — a value
# above 120 still exits 0, and a value inside the recommended band stays clean.
if "maxcall-over-limit" in V.SAVE_REFUSED_CODES or "maxcall-over-limit" in V.SAVE_BLOCKING_CODES:
    failures.append("maxcall-over-limit must NOT be save-refusing — there is no hard API cap")
expect_warn("maxCallDuration far above the recommendation", lambda c: c.__setitem__("maxCallDuration", 200),
            "maxcall-over-limit")
if "maxcall-over-limit" in error_codes(dict(BASE, maxCallDuration=200)):
    failures.append("maxcall-over-limit must stay a WARN, not become an ERROR")
expect_clean("maxCallDuration inside the inbound band", lambda c: c.__setitem__("maxCallDuration", 60))

# 23a) An int-typed field that declares no `range` skips the range loop entirely, so its integer-ness
# needs its own check — otherwise 30.5 minutes reaches the API unremarked.
expect_error("fractional maxCallDuration", lambda c: c.__setitem__("maxCallDuration", 30.5), "bad-type")
expect_error("fractional dialTime", lambda c: c.__setitem__("dialTime", 30.5), "bad-type")
_frac_over = copy.deepcopy(BASE)
_frac_over["maxCallDuration"] = 120.5
if "bad-type" not in error_codes(_frac_over) or "maxcall-over-limit" not in warn_codes(_frac_over):
    failures.append("maxCallDuration 120.5 must report both bad-type and maxcall-over-limit, got %s / %s"
                    % (error_codes(_frac_over), warn_codes(_frac_over)))

# 24) temperature warns only above the 0.4-0.7 conversational band.
expect_warn("temperature above the conversational band", lambda c: c.__setitem__("temperature", 0.8),
            "temperature-high")
expect_clean("temperature at the top of the conversational band",
             lambda c: c.__setitem__("temperature", 0.7))

# 25) An outbound agent that does not speak first opens with dead air.
def outbound_silent(c):
    outbound(c)
    c["failoverOutboundNumberId"] = 202
    c["startSpeakingFirst"] = False


expect_warn("outbound not speaking first", outbound_silent, "outbound-speak-first")
expect_clean("outbound speaking first", outbound_with_failover)
# Inbound keeps the hard rule — it is BE-enforced, so it stays an ERROR, not this warning.
expect_error("inbound not speaking first",
             lambda c: c.__setitem__("startSpeakingFirst", False), "inbound-speak-first")
expect_no_warn("inbound not speaking first is not the outbound warning",
               lambda c: c.__setitem__("startSpeakingFirst", False), "outbound-speak-first")

# 26) The transfer-condition length limit is one number in both the code and the message: 120.
expect_warn("over-long transfer condition",
            transfer_rule(condition="x" * 121, destination="group", groupId=456, groupExtension="2001"),
            "transfer-vague-condition")
expect_clean("transfer condition at the limit",
             transfer_rule(condition="x" * 120, destination="group", groupId=456, groupExtension="2001"))
_long_cond = copy.deepcopy(BASE)
transfer_rule(condition="x" * 121, destination="group", groupId=456,
              groupExtension="2001")(_long_cond)
_long_rep = V.Report()
V.validate(_long_cond, FIELDS, _long_rep)
if not any("limit 120" in i.msg for i in _long_rep.issues if i.code == "transfer-vague-condition"):
    failures.append("the transfer-condition warning must name the same 120-char limit the code applies")

# 27) `upgradeAvailable` and `hasOverrides` are retired: accepted and ignored on save, never returned. An
# echoed old export is an INFO note, not a WARN, and never an unknown-field error. (There is no
# `upgradeSummary` field — it does not exist.)
for _retired in ("upgradeAvailable", "hasOverrides"):
    _old = copy.deepcopy(BASE)
    _old[_retired] = True
    _old_rep = V.Report()
    V.validate(_old, FIELDS, _old_rep)
    if not any(i.level == "INFO" and i.code == "retired-field" and i.where == _retired
               for i in _old_rep.issues):
        failures.append("%s must report as a retired-field INFO, got %s"
                        % (_retired, [(i.level, i.code, i.where) for i in _old_rep.issues]))
    if error_codes(_old) or warn_codes(_old):
        failures.append("%s must not error or warn, got %s / %s"
                        % (_retired, error_codes(_old), warn_codes(_old)))
if "upgradeSummary" in V.RESPONSE_ONLY_DIAGNOSTIC_KEYS:
    failures.append("upgradeSummary is a phantom field — it must not be in RESPONSE_ONLY_DIAGNOSTIC_KEYS")

# 27a) The server-emitted diagnostics get the same treatment: an echoed GET response is an INFO note, not
# an unknown-field ERROR (they are documented forbidden rows, not typos).
for _diag in sorted(V.RESPONSE_ONLY_DIAGNOSTIC_KEYS):
    _echo = copy.deepcopy(BASE)
    _echo[_diag] = ["something the server said"]
    _echo_rep = V.Report()
    V.validate(_echo, FIELDS, _echo_rep)
    if not any(i.level == "INFO" and i.code == "response-only" and i.where == _diag
               for i in _echo_rep.issues):
        failures.append("%s must report as a response-only INFO, got %s"
                        % (_diag, [(i.level, i.code, i.where) for i in _echo_rep.issues]))
    if error_codes(_echo) or warn_codes(_echo):
        failures.append("%s must not error or warn, got %s / %s"
                        % (_diag, error_codes(_echo), warn_codes(_echo)))

# 28) The human report survives a console that cannot encode its glyphs: on Windows (cp1252/cp437) an
# unencodable glyph makes print() raise and the whole report is lost.
class _NarrowConsole(io.TextIOBase):
    """A cp1252 console with no reconfigure() escape hatch — write() fails exactly like the real thing."""
    encoding = "cp1252"

    def __init__(self):
        self.chunks = []

    def write(self, s):
        s.encode(self.encoding)
        self.chunks.append(s)
        return len(s)


if V.report_glyphs(_NarrowConsole()) is not V.GLYPHS_ASCII:
    failures.append("a cp1252 console must get the ASCII glyph set")
if V.report_glyphs(io.StringIO()) is not V.GLYPHS:
    failures.append("a stream with no encoding must keep the Unicode glyphs")
_narrow = _NarrowConsole()
try:
    with contextlib.redirect_stdout(_narrow):
        V.print_human(_wired_rep, "test")
except UnicodeEncodeError:
    failures.append("the human report must not crash on a cp1252 console")
_narrow_out = "".join(_narrow.chunks)
if "Nothing else to wire" not in _narrow_out:
    failures.append("the ASCII report must still carry its content, got %r" % _narrow_out[:200])

# 29) The exit code is the automation contract: a blocking warning is a failure, ordinary behavioral
# warnings without --strict are not. Example filenames are resolved by prefix so a rename cannot silently
# turn this check into a "could not read the file" pass.
import subprocess
import tempfile

_here = os.path.dirname(os.path.abspath(__file__))
_examples = os.path.join(_here, "..", "examples")


def run_validator(path):
    return subprocess.run([sys.executable, os.path.join(_here, "validate_config.py"), path],
                          capture_output=True).returncode


def run_validator_on(cfg):
    """Exit code for an in-memory config — the contract automation reads."""
    fh = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    try:
        fh.write(json.dumps(cfg))
        fh.close()
        return run_validator(fh.name)
    finally:
        os.unlink(fh.name)


def example_path(prefix):
    # `prefix + "-"`, not a bare prefix: "E1" must not also match E10.
    matches = sorted(glob.glob(os.path.join(_examples, prefix + "-*.jsonc")))
    if not matches:
        failures.append("no example matching %s* — update the exit-code checks" % prefix)
        return None
    return matches[0]


_e2 = example_path("E2")
if _e2 and run_validator(_e2) == 0:
    failures.append("E2's save-blocking warning must exit non-zero")
_e1 = example_path("E1")
if _e1 and run_validator(_e1) != 0:
    failures.append("E1 must still exit zero (pending wiring is not a failure)")

# no-hangup keeps WARN severity in the report, but its code is a blocking one: an agent that cannot end
# a call is not shippable, so the exit code must say so.
if "no-hangup" not in V.SAVE_BLOCKING_CODES:
    failures.append("no-hangup must be a save-blocking code")
_nh = copy.deepcopy(BASE)
_nh["scenarios"][0]["enabled"] = False
if "no-hangup" in error_codes(_nh):
    failures.append("no-hangup must stay a WARN, not become an ERROR")
if run_validator_on(_nh) != 1:
    failures.append("a config with no enabled hangup scenario must exit 1")

# maxCallDuration above 120 is a recommendation warning, not a save refusal — there is no hard API cap — so
# it exits ZERO (an ordinary behavioral warning), same as a value inside the band.
_over = copy.deepcopy(BASE)
_over["maxCallDuration"] = 200
if run_validator_on(_over) != 0:
    failures.append("maxCallDuration above 120 must exit 0 — it is a recommendation, not a save refusal")
_under = copy.deepcopy(BASE)
_under["maxCallDuration"] = 60
if run_validator_on(_under) != 0:
    failures.append("maxCallDuration 60 must exit 0")
# A genuinely save-blocking config for the --json blocking checks below: outbound on Automatic with no
# failover (both-directions gate).
_blocked = copy.deepcopy(BASE)
outbound(_blocked)
if run_validator_on(_blocked) != 1:
    failures.append("outbound Automatic with no failover must exit 1 — the save is refused")


# 30) `--json` states the blocking verdict outright, so automation reading the report does not have to
# re-derive the blocking code set for itself.
def run_validator_json(cfg):
    fh = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    try:
        fh.write(json.dumps(cfg))
        fh.close()
        proc = subprocess.run(
            [sys.executable, os.path.join(_here, "validate_config.py"), fh.name, "--json"],
            capture_output=True, text=True)
        return json.loads(proc.stdout)
    finally:
        os.unlink(fh.name)


_clean_json = run_validator_json(BASE)
if _clean_json.get("saveBlocking") is not False:
    failures.append("a clean config must report saveBlocking false, got %r"
                    % _clean_json.get("saveBlocking"))
if _clean_json.get("confirmFirst") is not False:
    failures.append("a clean config must report confirmFirst false, got %r" % _clean_json.get("confirmFirst"))
if _clean_json.get("nothingElseToWire") is not True:
    failures.append("the pre-existing --json keys must keep their meaning on a clean config")
_over_json = run_validator_json(_over)
if _over_json.get("saveBlocking") is not False:
    failures.append("a maxCallDuration above 120 must report saveBlocking false, got %r"
                    % _over_json.get("saveBlocking"))
_blocked_json = run_validator_json(_blocked)
if _blocked_json.get("saveBlocking") is not True:
    failures.append("outbound Automatic with no failover must report saveBlocking true, got %r"
                    % _blocked_json.get("saveBlocking"))
if _blocked_json.get("nothingElseToWire") is not False:
    failures.append("a save-blocking config must not read as nothing-else-to-wire")

# 31) The trailing-comma retry must be string-aware: a comma-space-bracket sequence INSIDE a string value
# must survive, while a real trailing comma is still stripped. The real trailing comma below forces the
# retry path; the earlier string values would be corrupted by a document-wide regex strip.
_raw_trailing = (
    '{\n'
    '  "agentName": "Acme, }",\n'
    '  "note": "list was [a, b, ]",\n'
    '  "direction": "inbound",\n'
    '}'
)
_parsed = V.parse_config(_raw_trailing)
if _parsed.get("agentName") != "Acme, }":
    failures.append("trailing-comma retry corrupted a string ending in ', }': got %r"
                    % _parsed.get("agentName"))
if _parsed.get("note") != "list was [a, b, ]":
    failures.append("trailing-comma retry corrupted a string containing ', ]': got %r"
                    % _parsed.get("note"))
if _parsed.get("direction") != "inbound":
    failures.append("trailing-comma retry dropped a value: got %r" % _parsed.get("direction"))
# A genuine trailing comma outside any string is still removed (behavior unchanged).
if V.parse_config('{"a": 1, "b": [2, 3,],}') != {"a": 1, "b": [2, 3]}:
    failures.append("trailing-comma retry no longer strips real trailing commas")

# 32) `provider` and `llm` are the agent's own writable fields: filled at creation, kept on every save,
# never re-selected. `providerOverride` / `llmOverride` are retired request aliases that still win when
# sent; `optimizedSettings` is response-only.
def info_codes(cfg):
    rep = V.Report()
    V.validate(cfg, FIELDS, rep)
    return [i.code for i in rep.issues if i.level == "INFO"]


_registry_top = {f["path"] for f in FIELDS["topLevel"]}
_registry_forbidden = {f["path"] for f in FIELDS["forbidden"]}
for _path in ("provider", "llm"):
    if _path not in _registry_top or _path in _registry_forbidden:
        failures.append("fields.json: `%s` must be a writable topLevel field, not forbidden" % _path)
for _path in ("providerOverride", "llmOverride", "hasOverrides", "upgradeAvailable"):
    if _path in _registry_top or _path in _registry_forbidden:
        failures.append("fields.json: retired `%s` must not be in the registry" % _path)
for _path in ("minorVersion", "optimizedSettings", "hashes", "deepgramSettings"):
    if _path not in _registry_forbidden:
        failures.append("fields.json: `%s` must be forbidden" % _path)

expect_clean("multilingual on ElevenLabs", lambda c: c.__setitem__("secondaryLanguages", ["de"]))
expect_error("bogus provider", lambda c: c.__setitem__("provider", "openai_realtime"), "bad-enum")
expect_error("bogus providerOverride alias", lambda c: c.__setitem__("providerOverride", "openai_realtime"),
             "bad-enum")
expect_error("llm the provider does not offer",
             lambda c: c.update({"provider": "deepgram", "llm": "openai - gpt-5"}), "llm-provider-mismatch")
expect_clean("Deepgram with a model it offers",
             lambda c: c.update({"language": "en-US", "provider": "deepgram"}))
expect_warn("knowledge base on Deepgram",
            lambda c: c.update({"provider": "deepgram", "knowledgeBaseIds": ["66aa11bb22cc33dd44ee55ff"]}),
            "deepgram-knowledge-base")
expect_no_warn("knowledge base on ElevenLabs", set_kbs(["66aa11bb22cc33dd44ee55ff"]), "deepgram-knowledge-base")
expect_warn("retired providerOverride alias", lambda c: c.__setitem__("providerOverride", "elevenlabs"),
            "retired-alias")
expect_warn("retired llmOverride alias", lambda c: c.__setitem__("llmOverride", "openai - gpt-4o"),
            "retired-alias")
# The alias wins over the plain field, exactly as the API resolves it.
expect_error("providerOverride wins over provider",
             lambda c: c.update({"secondaryLanguages": ["de"], "providerOverride": "deepgram"}),
             "deepgram-multilingual")
expect_error("llmOverride wins over llm",
             lambda c: c.update({"provider": "deepgram", "llmOverride": "openai - gpt-5"}),
             "llm-provider-mismatch")
_opt = copy.deepcopy(BASE)
_opt["optimizedSettings"] = {"available": True,
                             "changes": [{"path": "llm", "from": "anthropic - claude-haiku-4-5",
                                          "to": "qwen - qwen36-35b-a3b"}],
                             "effects": []}
if error_codes(_opt) or warn_codes(_opt) or "response-only" not in info_codes(_opt):
    failures.append("optimizedSettings must be a response-only INFO only, got %s / %s / %s"
                    % (error_codes(_opt), warn_codes(_opt), info_codes(_opt)))
# Every bundled example emits both, under their real names: they are the model for generated output.
for _path in sorted(glob.glob(os.path.join(HERE, "..", "examples", "E*.jsonc"))):
    _ex = V.parse_config(open(_path, encoding="utf-8").read())
    _missing = [k for k in ("provider", "llm") if not _ex.get(k)]
    _retired = [k for k in V.RETIRED_TOPLEVEL_KEYS if k in _ex]
    if _missing or _retired:
        failures.append("%s: must emit provider and llm (missing %s) and no retired key (found %s)"
                        % (os.path.basename(_path), _missing, _retired))
for _field in ("provider", "llm"):
    _cfg = copy.deepcopy(BASE)
    _cfg.pop(_field)
    if "%s-unset" % _field not in info_codes(_cfg):
        failures.append("an omitted %s must be reported, got %s" % (_field, info_codes(_cfg)))
    if "%s-unset" % _field in info_codes(copy.deepcopy(BASE)):
        failures.append("BASE emits %s, so it must not be reported unset" % _field)

# 33) A knowledge base needs ElevenLabs, and an omitted provider keeps the stored one (maybe Deepgram):
# a KB without an explicit ElevenLabs provider is a WARN. An empty list changes nothing.
_KB = "66aa11bb22cc33dd44ee55ff"


def kb_without_provider(language):
    return lambda c: (c.pop("provider"), c.update({"language": language, "knowledgeBaseIds": [_KB]}))


expect_warn("knowledge base without a provider", kb_without_provider("en"), "kb-needs-elevenlabs-pin")
expect_warn("knowledge base on the retired alias deepgram",
            lambda c: (c.pop("provider"), c.update({"providerOverride": "deepgram", "knowledgeBaseIds": [_KB]})),
            "deepgram-knowledge-base")
expect_no_warn("knowledge base on ElevenLabs needs no pin", set_kbs([_KB]), "kb-needs-elevenlabs-pin")
for _name, _mutate in (("empty knowledgeBaseIds without a provider",
                        lambda c: (c.pop("provider"), c.__setitem__("knowledgeBaseIds", []))),
                       ("empty secondaryLanguages without a provider",
                        lambda c: (c.pop("provider"), c.__setitem__("secondaryLanguages", [])))):
    _cfg = copy.deepcopy(BASE)
    _mutate(_cfg)
    if error_codes(_cfg) or warn_codes(_cfg):
        failures.append("%s: expected clean, got %s / %s" % (_name, error_codes(_cfg), warn_codes(_cfg)))
# en-US + KB with no provider: only the pin warning — no language check against a guessed provider, and
# no "Deepgram cannot serve" claim about a provider the config never sent.
_cfg = copy.deepcopy(BASE)
kb_without_provider("en-US")(_cfg)
if warn_codes(_cfg) != ["kb-needs-elevenlabs-pin"]:
    failures.append("en-US + KB without a provider: expected only the pin warning, got %s" % warn_codes(_cfg))

# 34) llm: the accepted set mirrors the API's registry — canonical IDs, legacy aliases and Deepgram's
# `open_ai - <model>` masks (only for models Deepgram offers). Anything else is a 422 LLM_OVERRIDE_INVALID.
expect_error("unknown llm", lambda c: c.__setitem__("llm", "not-a-model"), "llm-invalid")
expect_error("llm as a list", lambda c: c.__setitem__("llm", ["openai - gpt-4o"]), "bad-type")
expect_error("llm as a number", lambda c: c.__setitem__("llm", 42), "bad-type")
expect_error("llmOverride as a list", lambda c: c.__setitem__("llmOverride", ["openai - gpt-4o"]), "bad-type")
expect_error("native mask of a model Deepgram does not offer",
             lambda c: c.update({"provider": "deepgram", "language": "en-US", "llm": "open_ai - gpt-5"}),
             "llm-invalid")
for _provider, _language in (("deepgram", "en-US"), ("elevenlabs", "en")):
    _cfg = copy.deepcopy(BASE)
    _cfg.update({"provider": _provider, "language": _language, "llm": "open_ai - gpt-4o-mini"})
    if error_codes(_cfg) or warn_codes(_cfg) or "llm-native-mask" not in info_codes(_cfg):
        failures.append("open_ai - gpt-4o-mini on %s: expected an INFO llm-native-mask only, got %s / %s / %s"
                        % (_provider, error_codes(_cfg), warn_codes(_cfg), info_codes(_cfg)))
expect_clean("gemini-3.6-flash on ElevenLabs", lambda c: c.__setitem__("llm", "google - gemini-3.6-flash"))
for _model in ("anthropic - claude-sonnet-5", "anthropic - claude-sonnet-5-5", "google - gemini-3.5-flash-lite",
               "google - gemini-3.8-flash", "deepseek - deepseek-v41-flash"):
    expect_clean("%s on ElevenLabs" % _model, lambda c, m=_model: c.__setitem__("llm", m))
expect_error("gemini-3.6-flash on Deepgram",
             lambda c: c.update({"provider": "deepgram", "language": "en-US", "llm": "google - gemini-3.6-flash"}),
             "llm-provider-mismatch")
_cfg = copy.deepcopy(BASE)
_cfg["llm"] = "anthropic - claude-3-7-sonnet"
if error_codes(_cfg) or "llm-legacy-alias" not in info_codes(_cfg):
    failures.append("legacy alias: expected an INFO llm-legacy-alias only, got %s / %s"
                    % (error_codes(_cfg), info_codes(_cfg)))
if set(V.NATIVE_LLM_MASKS.values()) - V.DEEPGRAM_MODELS:
    failures.append("every native mask must map to a model Deepgram offers")

# 28) Keys a read returns that the builder never authors. `hashes` is server-computed (response-only), and
# `deepgramSettings` is a stored Deepgram-only field, empty today and kept when omitted. A config copied
# from a read must not turn either into an unknown-field ERROR.
for _key, _value, _code in (("hashes", {"scheme": 1, "full": "f", "behaviour": "b"}, "response-only"),
                            ("deepgramSettings", {}, "not-authored")):
    _read = copy.deepcopy(BASE)
    _read[_key] = _value
    _read_rep = V.Report()
    V.validate(_read, FIELDS, _read_rep)
    if not any(i.level == "INFO" and i.code == _code and i.where == _key for i in _read_rep.issues):
        failures.append("%s from a read must report as a %s INFO, got %s"
                        % (_key, _code, [(i.level, i.code, i.where) for i in _read_rep.issues]))
    if error_codes(_read) or warn_codes(_read):
        failures.append("%s from a read must not error or warn, got %s / %s"
                        % (_key, error_codes(_read), warn_codes(_read)))

# 29) The CloudTalk connection refuses a create without `optimizeStreamingLatency`, and a full document
# without it resets the stored value to 0, so a missing value is an ERROR, never a silent pass.
expect_error("optimizeStreamingLatency missing", lambda c: c.pop("optimizeStreamingLatency"),
             "missing-required")

# 30) A real owned number id 2 is valid, so it must not block the save or fail the exit code; it only
# keeps "nothing else to wire" false until the user confirms the number is theirs.
_two_json = run_validator_json(_two)
if _two_json["saveBlocking"] or _two_json["nothingElseToWire"]:
    failures.append("defaultOutboundNumberId: 2 must be saveBlocking false and nothingElseToWire false, got %s / %s"
                    % (_two_json["saveBlocking"], _two_json["nothingElseToWire"]))
if _two_json.get("confirmFirst") is not True:
    failures.append("defaultOutboundNumberId: 2 must report confirmFirst true, got %r" % _two_json.get("confirmFirst"))
if run_validator_on(_two) != 0:
    failures.append("defaultOutboundNumberId: 2 must exit 0: a number the company owns saves fine")

# 35) EXTERNAL TRANSFERS: a rule may dial an outside number in canonical E.164. The number is the user's to
# give, so a missing one is an error on a live rule and something to finish on a switched-off draft.
# A UK number from Ofcom's drama range, valid in the save's numbering plan check. Not E12's stand-in, which
# the validator reports as a number still to replace.
_EXTERNAL = "+442079460456"
expect_clean("external rule with a canonical E.164 number",
             transfer_rule(destination="external", externalNumber=_EXTERNAL))
expect_error("enabled external rule without a number",
             transfer_rule(destination="external"), "missing-required")
expect_error("enabled external rule with an empty number",
             transfer_rule(destination="external", externalNumber=""), "missing-required")
expect_clean("switched-off external rule without a number",
             transfer_rule(destination="external", _enabled=False))
_ext_draft = copy.deepcopy(BASE)
transfer_rule(destination="external", _enabled=False)(_ext_draft)
_ext_draft_rep = V.Report()
V.validate(_ext_draft, FIELDS, _ext_draft_rep)
if not any(i.code == "unfinished-transfer" for i in _ext_draft_rep.issues):
    failures.append("a switched-off external rule without a number must report unfinished-transfer INFO")
if not any(r[3] and r[0].endswith(".externalNumber") for r in _ext_draft_rep.references):
    failures.append("a missing external number must be pending wiring, got %s" % _ext_draft_rep.references)
_ext_ok = copy.deepcopy(BASE)
transfer_rule(destination="external", externalNumber=_EXTERNAL)(_ext_ok)
_ext_ok_rep = V.Report()
V.validate(_ext_ok, FIELDS, _ext_ok_rep)
if any(r[3] for r in _ext_ok_rep.references):
    failures.append("a supplied external number is wiring done, not pending: %s" % _ext_ok_rep.references)
if not any(r[0].endswith(".externalNumber") and "numbering plan" in r[2] for r in _ext_ok_rep.references):
    failures.append("a supplied external number must say the save also checks the numbering plan")
# E12's stand-in is well formed and saves, but a config that copies it still dials a stranger: it reads as
# a number to replace, never as wiring done.
for _stand_in in sorted(V.EXAMPLE_EXTERNAL_NUMBERS):
    expect_clean("stand-in %s is well formed" % _stand_in,
                 transfer_rule(destination="external", externalNumber=_stand_in))
    _ext_copy = copy.deepcopy(BASE)
    transfer_rule(destination="external", externalNumber=_stand_in)(_ext_copy)
    _ext_copy_rep = V.Report()
    V.validate(_ext_copy, FIELDS, _ext_copy_rep)
    if "external-number-example" not in [i.code for i in _ext_copy_rep.issues if i.level == "INFO"]:
        failures.append("stand-in %s must report external-number-example INFO" % _stand_in)
    if not any(r[3] and r[0].endswith(".externalNumber") for r in _ext_copy_rep.references):
        failures.append("stand-in %s must be pending wiring, got %s" % (_stand_in, _ext_copy_rep.references))
    if "Nothing else to wire" in capture_human(_ext_copy_rep):
        failures.append("a config carrying stand-in %s must not read as ready" % _stand_in)
# Every number an example actually dials is a listed stand-in, read from the rules, not the comments.
_example_numbers = []
for _path in sorted(glob.glob(os.path.join(HERE, "..", "examples", "E*.jsonc"))):
    _ex = V.parse_config(open(_path, encoding="utf-8").read())
    for _rule in ((_ex.get("skills") or {}).get("transferToHuman") or {}).get("rules") or []:
        if _rule.get("destination") == "external":
            _example_numbers.append((os.path.basename(_path), _rule.get("externalNumber")))
if not any(name.startswith("E12-") for name, _ in _example_numbers):
    failures.append("E12 must carry an external rule, got %s" % _example_numbers)
for _name, _number in _example_numbers:
    if _number not in V.EXAMPLE_EXTERNAL_NUMBERS:
        failures.append("%s dials %r, which EXAMPLE_EXTERNAL_NUMBERS must list" % (_name, _number))
expect_error("external number with non-ASCII digits",
             transfer_rule(destination="external", externalNumber="+44\u0662\u0660\u0667\u0669\u0664"
                           "\u0666\u0660\u0661\u0662\u0663"), "bad-external-number")
# National, spaced, 00-prefixed, zero country code and over-long numbers are not canonical E.164.
for _bad in ("0905 123 456", "0905123456", "+44 20 7946 0123", "+44-20-7946-0123", "00442079460123",
             "+0442079460123", "+1234567890123456", "442079460123", "+44 (0)20 7946 0123",
             "+442079460123\n"):
    expect_error("external number %r" % _bad,
                 transfer_rule(destination="external", externalNumber=_bad), "bad-external-number")
# The shape allows up to 15 digits after the "+", and at least two: the country code's first digit and one
# more. A short number such as +12 passes the shape only; the save's numbering plan check refuses it.
expect_clean("15-digit external number", transfer_rule(destination="external", externalNumber="+441234567890123"))
expect_error("external number with one digit", transfer_rule(destination="external", externalNumber="+1"),
             "bad-external-number")
expect_no_code("two digits pass the shape-only check", transfer_rule(destination="external", externalNumber="+12"),
               "bad-external-number")
# ...and a switched-off draft saves with them (the API warns), so they are a warning there, not an error.
expect_no_code("bad external number on a switched-off rule is not an error",
               transfer_rule(destination="external", externalNumber="0905 123 456", _enabled=False),
               "bad-external-number")
expect_warn("bad external number on a switched-off rule warns",
            transfer_rule(destination="external", externalNumber="0905 123 456", _enabled=False),
            "bad-external-number")
expect_error("external number as an integer",
             transfer_rule(destination="external", externalNumber=442079460123), "bad-type")
expect_error("all-zero external number is a placeholder",
             transfer_rule(destination="external", externalNumber="+00000000000"), "sentinel-placeholder")
expect_no_code("a placeholder number is reported once, as a placeholder",
               transfer_rule(destination="external", externalNumber="+00000000000"), "bad-external-number")
# A variable or tool-result number is the form expected next; until the save takes it, it is refused in a
# branch of its own so these cases flip together.
for _ref in ("{{contact.phone}}", "{{caller_number}}"):
    expect_error("external number %r" % _ref,
                 transfer_rule(destination="external", externalNumber=_ref), "external-number-reference")
    expect_no_code("external number %r is not reported as a bad format" % _ref,
                   transfer_rule(destination="external", externalNumber=_ref), "bad-external-number")
# answerQuestions never takes an external destination.
expect_error("answerQuestions transfer to an external number",
             lambda c: c.__setitem__("skills", {"answerQuestions": {
                 "enabled": True, "action": "transferToHuman",
                 "transferConfig": {"destination": "external", "externalNumber": _EXTERNAL}}}),
             "bad-enum")
# An external rule dials the number only: an instructions fallback is refused, stray target ids are noise.
expect_error("external rule with an instructions fallback",
             transfer_rule(destination="external", externalNumber=_EXTERNAL,
                           fallback={"type": "instructions", "text": "Offer a callback."}),
             "fallback-not-group")
expect_warn("an instructions fallback on a switched-off external rule warns",
            transfer_rule(destination="external", externalNumber=_EXTERNAL, _enabled=False,
                          fallback={"type": "instructions", "text": "Offer a callback."}),
            "fallback-not-group")
expect_no_code("an instructions fallback on a switched-off external rule is not an error",
               transfer_rule(destination="external", externalNumber=_EXTERNAL, _enabled=False,
                             fallback={"type": "instructions", "text": "Offer a callback."}),
               "fallback-not-group")
_ext_bad_off = copy.deepcopy(BASE)
transfer_rule(destination="external", externalNumber="0905 123 456", _enabled=False)(_ext_bad_off)
_ext_bad_off_rep = V.Report()
V.validate(_ext_bad_off, FIELDS, _ext_bad_off_rep)
if not any(r[3] and r[0].endswith(".externalNumber") for r in _ext_bad_off_rep.references):
    failures.append("a malformed number on a switched-off rule must still be pending wiring")
expect_clean("external rule with a none fallback",
             transfer_rule(destination="external", externalNumber=_EXTERNAL, fallback={"type": "none"}))
expect_warn("external rule carrying a groupId",
            transfer_rule(destination="external", externalNumber=_EXTERNAL, groupId=456),
            "external-rule-stray-target")
# The dashboard form keeps empty extensions on an external rule; they dial nothing and must stay silent.
expect_clean("external rule with the dashboard's empty extensions",
             transfer_rule(destination="external", externalNumber=_EXTERNAL, agentExtension="",
                           groupExtension=""))
expect_warn("group rule carrying an externalNumber",
            transfer_rule(destination="group", groupId=456, groupExtension="2001", externalNumber=_EXTERNAL),
            "external-number-unused")
if V.TRANSFER_RULE_DESTINATIONS != V.TRANSFER_DESTINATIONS | {"external"}:
    failures.append("a rule takes the answerQuestions destinations plus external, got %s"
                    % sorted(V.TRANSFER_RULE_DESTINATIONS))


# 36) ALLOWED VALUES: a closed set on a STRING or ARRAY extractData property, within the save's limits.
def extract_props(*props, **kw):
    enabled = kw.get("enabled", True)
    return lambda c: c.__setitem__("skills", {"extractData": {"enabled": enabled, "properties": list(props)}})


def prop(name="outcome", type_="STRING", values=None):
    p = {"name": name, "type": type_, "description": "The outcome of the call"}
    if values is not None:
        p["allowedValues"] = values
    return p


expect_clean("STRING property with allowed values",
             extract_props(prop(values=["Interested", "Not interested", "Call back"])))
expect_clean("ARRAY property with allowed values",
             extract_props(prop(type_="ARRAY", values=["Pricing", "Support", "Billing"])))
expect_clean("empty allowedValues list means free text", extract_props(prop(values=[])))
for _type in ("NUMBER", "BOOLEAN"):
    expect_error("%s property with allowed values" % _type,
                 extract_props(prop(type_=_type, values=["1", "2"])), "allowed-values-type")
    expect_no_code("%s property with allowed values on a switched-off skill" % _type,
                   extract_props(prop(type_=_type, values=["1", "2"]), enabled=False), "allowed-values-type")
    expect_warn("%s property with allowed values on a switched-off skill warns" % _type,
                extract_props(prop(type_=_type, values=["1", "2"]), enabled=False), "allowed-values-type")
expect_clean("exactly 50 allowed values", extract_props(prop(values=["v%d" % i for i in range(50)])))
expect_error("51 allowed values", extract_props(prop(values=["v%d" % i for i in range(51)])),
             "allowed-values-too-many")
expect_clean("500 allowed values across the skill",
             extract_props(*[prop(name="p%d" % n, values=["v%d" % i for i in range(50)]) for n in range(10)]))
expect_error("501 allowed values across the skill",
             extract_props(*[prop(name="p%d" % n, values=["v%d" % i for i in range(50)]) for n in range(10)],
                           prop(name="last", values=["only"])),
             "allowed-values-total")
expect_warn("over 500 allowed values on a switched-off skill warns",
            extract_props(*[prop(name="p%d" % n, values=["v%d" % i for i in range(50)]) for n in range(10)],
                          prop(name="last", values=["only"]), enabled=False),
            "allowed-values-total")
expect_no_code("over 500 allowed values on a switched-off skill is not an error",
               extract_props(*[prop(name="p%d" % n, values=["v%d" % i for i in range(50)]) for n in range(10)],
                             prop(name="last", values=["only"]), enabled=False),
               "allowed-values-total")
expect_error("over 500 allowed values across the skill",
             extract_props(*[prop(name="p%d" % n, values=["v%d" % i for i in range(46)]) for n in range(11)]),
             "allowed-values-total")
for _empty in ("", "   "):
    expect_error("allowed value %r" % _empty, extract_props(prop(values=["Yes", _empty])), "allowed-value-empty")
expect_clean("a 100-character allowed value", extract_props(prop(values=["x" * 100])))
expect_error("a 101-character allowed value", extract_props(prop(values=["x" * 101])), "allowed-value-too-long")
# Characters, not bytes, as the save counts them.
expect_clean("100 accented characters", extract_props(prop(values=["é" * 100])))
expect_error("an allowed value with a variable", extract_props(prop(values=["{{contact.name}}"])),
             "allowed-value-variable")
expect_error("allowed values differing only in case", extract_props(prop(values=["Yes", "yes"])),
             "allowed-value-duplicate")
expect_error("allowed values equal once trimmed", extract_props(prop(values=["Yes", " Yes "])),
             "allowed-value-duplicate")
# The save folds case as Go does: Σ, σ and ς are one letter, ß and "ss" are not.
expect_error("final sigma repeats capital sigma", extract_props(prop(values=["Σ", "ς"])),
             "allowed-value-duplicate")
expect_clean("sharp s is not ss", extract_props(prop(values=["Straße", "Strasse"])))
expect_error("the micro sign repeats Greek mu", extract_props(prop(values=["\u00b5", "\u03bc"])),
             "allowed-value-duplicate")
expect_clean("dotless i is not capital I", extract_props(prop(values=["I", "\u0131"])))
expect_error("a non-string allowed value", extract_props(prop(values=["Yes", 1])), "bad-type")
expect_error("allowedValues as a string", extract_props(prop(values="Yes, No")), "bad-type")
_spaced = copy.deepcopy(BASE)
extract_props(prop(values=[" Yes", "No"]))(_spaced)
if error_codes(_spaced) or warn_codes(_spaced) or "allowed-value-spaces" not in info_codes(_spaced):
    failures.append("surrounding spaces are trimmed by the save: an INFO only, got %s / %s / %s"
                    % (error_codes(_spaced), warn_codes(_spaced), info_codes(_spaced)))
# A transfer's customProperties take no allowed values: the save drops the key without a word.
expect_error("allowed values on a transfer custom property",
             lambda c: c.__setitem__("skills", {"transferToHuman": {
                 "enabled": False, "rules": [],
                 "customProperties": [prop(values=["Gold", "Silver"])]}}),
             "unknown-field")

# The save judges only the first 50 values one by one, counts every listed value toward the skill's 500,
# skips an empty or null list on any type, measures a value once trimmed and trims only what Go's
# strings.TrimSpace trims.
_av51 = copy.deepcopy(BASE)
extract_props(prop(values=["v%d" % i for i in range(50)] + ["v0"]))(_av51)
if error_codes(_av51) != ["allowed-values-too-many"]:
    failures.append("only the first 50 values are judged one by one, got %s" % error_codes(_av51))
expect_error("the total counts every listed value, as the save does",
             extract_props(prop(name="a", values=["v%d" % i for i in range(60)]),
                           *[prop(name="p%d" % n, values=["v%d" % i for i in range(50)]) for n in range(9)]),
             "allowed-values-total")
expect_clean("an empty list on a NUMBER property is free text", extract_props(prop(type_="NUMBER", values=[])))
expect_clean("a null list is free text, as the save reads it",
             extract_props({"name": "n", "type": "STRING", "description": "d", "allowedValues": None}))
# The examples that teach allowedValues keep their closed lists.
for _file, _prop_name in (("E3-inbound-qualification-cfd.jsonc", "routingDecision"),
                          ("E12-inbound-afterhours-external.jsonc", "urgency")):
    _ex = V.parse_config(open(os.path.join(HERE, "..", "examples", _file), encoding="utf-8").read())
    _props = {p.get("name"): p for p in _ex["skills"]["extractData"]["properties"]}
    if not (_props.get(_prop_name) or {}).get("allowedValues"):
        failures.append("%s must keep allowedValues on %s" % (_file, _prop_name))
expect_clean("100 characters once trimmed", extract_props(prop(values=[" " + "x" * 100 + " "])))
expect_clean("a U+001F separator is not trimmed by the save", extract_props(prop(values=["\x1f"])))

# 37) An agent that already carries both settings, as a read returns it, validates with no error.
_stored = copy.deepcopy(BASE)
_stored["skills"] = {
    "transferToHuman": {"enabled": True, "confirmationRequired": True, "rules": [
        {"condition": "the caller reports an emergency out of hours", "destination": "external",
         "externalNumber": _EXTERNAL, "agentExtension": "", "groupExtension": ""},
        {"condition": "the caller asks for sales", "destination": "group", "groupId": 456,
         "groupExtension": "2001"}],
        "includeProperties": ["callerName", "summary"]},
    "extractData": {"enabled": True, "properties": [
        prop(values=["Interested", "Not interested", "Call back"]),
        prop(name="topics", type_="ARRAY", values=["Pricing", "Support"]),
        prop(name="callbackTime", values=None)]},
}
if error_codes(_stored) or warn_codes(_stored):
    failures.append("a stored agent with an external rule and allowed values must validate clean, got %s / %s"
                    % (error_codes(_stored), warn_codes(_stored)))


# 38) OpenAI GPT-Live (`openai-gpt-live-1`) has its own LLM, voice and language lists. The agent speaks
# openaiSettings.voice, so a save needs no library voice (a connected create still sends one, which this
# cannot tell from an update); `openai` is the retired id, read as the new one.
OPENAI = "openai-gpt-live-1"
OPENAI_MODELS = ["openai - gpt-5.4", "openai - gpt-5.4-mini", "openai - gpt-5.5", "openai - gpt-5.6-luna",
                 "openai - gpt-5.6-terra", "openai - gpt-6-astra"]
OPENAI_VOICES = ["alloy", "ash", "ballad", "beacon", "bossa", "brise", "cedar", "cinder", "coral", "delta",
                 "echo", "flitz", "gleam", "harema", "juni", "marin", "meridian", "nira", "noeul", "nuri",
                 "quartz", "ripple", "sage", "shida", "shimmer", "sillage", "stone", "tempo", "verse",
                 "vesper", "willow"]
OPENAI_EFFORTS = ["none", "minimal", "low", "medium", "high", "xhigh"]


def on_openai(c):
    c.pop("voice")
    c.update({"provider": OPENAI, "llm": "openai - gpt-5.6-terra",
              "openaiSettings": {"voice": "cedar", "reasoningEffort": "low"}})


def openai_with(**fields):
    return lambda c: (on_openai(c), c.update(fields))


def openai_settings(**settings):
    return lambda c: (on_openai(c), c.__setitem__("openaiSettings", settings))


def issues_at(cfg):
    rep = V.Report()
    V.validate(cfg, FIELDS, rep)
    return [(i.level, i.code, i.where) for i in rep.issues]


def expect_at(name, mutate, level, code, where):
    cfg = copy.deepcopy(BASE)
    mutate(cfg)
    found = issues_at(cfg)
    if (level, code, where) not in found:
        failures.append("%s: expected %s %r at %r, got %s" % (name, level, code, where, found))


expect_clean("a GPT-Live agent without a library voice", on_openai)
expect_clean("an absent openaiSettings is unknown, not wrong", lambda c: (on_openai(c), c.pop("openaiSettings")))
expect_clean("an empty openaiSettings", openai_settings())
for _model in OPENAI_MODELS:
    expect_clean("%s on GPT-Live" % _model, openai_with(llm=_model))
for _voice in OPENAI_VOICES:
    expect_clean("GPT-Live voice %s" % _voice, openai_settings(voice=_voice))
for _effort in OPENAI_EFFORTS:
    expect_clean("reasoning effort %s" % _effort, openai_settings(reasoningEffort=_effort))
# GPT-Live keeps a knowledge base (read as inline text), so a KB there needs no ElevenLabs pin.
expect_no_warn("knowledge base on GPT-Live needs no ElevenLabs pin",
               openai_with(knowledgeBaseIds=["66aa11bb22cc33dd44ee55ff"]), "kb-needs-elevenlabs-pin")

_cfg = copy.deepcopy(BASE)
on_openai(_cfg)
_cfg["provider"] = "openai"
if error_codes(_cfg) or "retired-provider-id" not in warn_codes(_cfg):
    failures.append("provider openai: expected a retired-provider-id WARN only, got %s / %s"
                    % (error_codes(_cfg), warn_codes(_cfg)))
if not any(code in V.SAVE_BLOCKING_CODES for code in warn_codes(_cfg)):
    failures.append("provider openai: the save refuses the retired id, so its warning must block the save")
expect_at("the retired id is read as openai-gpt-live-1",
          openai_with(provider="openai", llm="anthropic - claude-haiku-4-5"), "ERROR", "llm-provider-mismatch", "llm")
expect_at("the retired id on the providerOverride alias",
          lambda c: (on_openai(c), c.pop("provider"), c.__setitem__("providerOverride", "openai")),
          "WARN", "retired-provider-id", "providerOverride")
expect_no_code("the retired id on the providerOverride alias is no bad-enum",
               lambda c: (on_openai(c), c.pop("provider"), c.__setitem__("providerOverride", "openai")), "bad-enum")

expect_at("a model GPT-Live does not offer", openai_with(llm="anthropic - claude-haiku-4-5"),
          "ERROR", "llm-provider-mismatch", "llm")
expect_at("gpt-5 on GPT-Live", openai_with(llm="openai - gpt-5"), "ERROR", "llm-provider-mismatch", "llm")
expect_at("gpt-6-astra on ElevenLabs", lambda c: c.__setitem__("llm", "openai - gpt-6-astra"),
          "ERROR", "llm-provider-mismatch", "llm")
expect_at("gpt-6-astra on Deepgram",
          lambda c: c.update({"provider": "deepgram", "language": "en-US", "llm": "openai - gpt-6-astra"}),
          "ERROR", "llm-provider-mismatch", "llm")
expect_clean("gpt-5.6-terra on ElevenLabs", lambda c: c.__setitem__("llm", "openai - gpt-5.6-terra"))
expect_clean("gpt-5.6-luna on Deepgram",
             lambda c: c.update({"provider": "deepgram", "language": "en-US", "llm": "openai - gpt-5.6-luna"}))
expect_at("gpt-5.6-terra on Deepgram",
          lambda c: c.update({"provider": "deepgram", "language": "en-US", "llm": "openai - gpt-5.6-terra"}),
          "ERROR", "llm-provider-mismatch", "llm")

expect_at("a library voice id as the GPT-Live voice", openai_settings(voice="cgSgspJ2msm6clMCkdW9"),
          "ERROR", "bad-enum", "openaiSettings.voice")
expect_at("a GPT-Live voice as the ElevenLabs voice", lambda c: c.__setitem__("voice", "cedar"),
          "ERROR", "voice-not-in-library", "voice")
expect_at("a GPT-Live voice as the Deepgram voice",
          lambda c: c.update({"provider": "deepgram", "language": "en-US", "voice": "marin"}),
          "ERROR", "voice-not-in-library", "voice")
expect_at("an out-of-range reasoning effort", openai_settings(voice="cedar", reasoningEffort="maximum"),
          "ERROR", "bad-enum", "openaiSettings.reasoningEffort")
expect_at("an undocumented openaiSettings field", openai_settings(voice="cedar", speed=1.2),
          "ERROR", "unknown-field", "openaiSettings.speed")
expect_at("openaiSettings as a string", lambda c: (on_openai(c), c.__setitem__("openaiSettings", "cedar")),
          "ERROR", "bad-type", "openaiSettings")
_cfg = copy.deepcopy(BASE)
_cfg["openaiSettings"] = {"voice": "cgSgspJ2msm6clMCkdW9", "reasoningEffort": "maximum"}
if error_codes(_cfg) or "openai-settings-ignored" not in warn_codes(_cfg):
    failures.append("openaiSettings on ElevenLabs is kept as sent, not checked: expected the ignored WARN only, "
                    "got %s / %s" % (error_codes(_cfg), warn_codes(_cfg)))
expect_at("openaiSettings without a provider",
          lambda c: (c.pop("provider"), c.__setitem__("openaiSettings", {"voice": "cedar"})),
          "WARN", "openai-settings-needs-provider-pin", "provider")

expect_clean("multi on GPT-Live", openai_with(language="multi"))
expect_clean("zh-TW on GPT-Live", openai_with(language="zh-TW"))
expect_clean("hr on GPT-Live", openai_with(language="hr"))
expect_at("a language GPT-Live does not serve", openai_with(language="xx"),
          "ERROR", "language-not-supported", "language")
expect_clean("a multilingual GPT-Live agent, en-US with hr", openai_with(language="en-US", secondaryLanguages=["hr"]))
expect_at("a secondary GPT-Live does not serve", openai_with(secondaryLanguages=["de", "xx"]),
          "ERROR", "language-not-supported", "secondaryLanguages[1]")
expect_at("multi is an agent's only language", openai_with(language="multi", secondaryLanguages=["de"]),
          "ERROR", "multilingual-combination", "language")
_no_provider_en_us = lambda c: (c.pop("provider"), c.update({"language": "en", "secondaryLanguages": ["en-US"]}))
expect_at("a set only GPT-Live takes, no provider sent", _no_provider_en_us,
          "ERROR", "multilingual-combination", "secondaryLanguages[0]")
_ml_cfg = copy.deepcopy(BASE)
_no_provider_en_us(_ml_cfg)
_ml_rep = V.Report()
V.validate(_ml_cfg, FIELDS, _ml_rep)
if not any(i.code == "multilingual-combination" and OPENAI in i.msg for i in _ml_rep.issues):
    failures.append("multilingual-combination with no provider must name %s for an agent already on it" % OPENAI)
expect_clean("a set only GPT-Live takes, on GPT-Live", openai_with(language="en", secondaryLanguages=["en-US"]))
_pin_cfg = copy.deepcopy(BASE)
_pin_cfg.pop("provider")
_pin_cfg.pop("voice")
_pin_rep = V.Report()
V.validate(_pin_cfg, FIELDS, _pin_rep)
_pin_out = capture_human(_pin_rep)
if "cannot end a call" in _pin_out:
    failures.append("a provider-pin warning must not be reported as an agent that cannot end a call")
if "must be fixed before pasting" not in _pin_out:
    failures.append("a provider-pin warning must still say it blocks pasting")
expect_error("a set only GPT-Live takes, on ElevenLabs",
             lambda c: c.update({"language": "en", "secondaryLanguages": ["en-US"]}), "multilingual-combination")
_langs = getattr(V, "OPENAI_LANGS", set())
_union = {"multi"} | {c.lower() for c in V.DEEPGRAM_LANGS | V.ELEVENLABS_LANGS}
if {c.lower() for c in _langs} != _union or len(_langs) != len(_union):
    failures.append("GPT-Live languages must be multi plus the case-insensitive union of Deepgram and ElevenLabs")


def issues_or_crash(name, mutate):
    cfg = copy.deepcopy(BASE)
    mutate(cfg)
    try:
        return issues_at(cfg)
    except Exception as exc:  # noqa: BLE001
        failures.append("%s: the validator raised %s: %s" % (name, type(exc).__name__, exc))
        return []


_found = issues_or_crash("no provider and no voice", lambda c: (c.pop("provider"), c.pop("voice")))
if ("ERROR", "missing-required", "voice") in _found \
        or ("WARN", "voice-needs-provider-pin", "provider") not in _found:
    failures.append("no provider and no voice: expected the provider-pin WARN, not missing-required, got %s"
                    % _found)
if "voice-needs-provider-pin" not in V.SAVE_BLOCKING_CODES:
    failures.append("voice-needs-provider-pin must block the save")
for _provider, _lang in (("elevenlabs", "en"), ("deepgram", "en-US")):
    expect_at("no voice on %s" % _provider, lambda c, p=_provider, l=_lang: (
        c.update({"provider": p, "language": l}), c.pop("voice")), "ERROR", "missing-required", "voice")

for _bad in ([], {}):
    for _key, _expected in (("provider", ("ERROR", "bad-enum", "provider")),
                            ("providerOverride", ("ERROR", "bad-enum", "providerOverride")),
                            ("voice", ("ERROR", "bad-type", "voice"))):
        _name = "%s as %r" % (_key, _bad)
        _found = issues_or_crash(_name, lambda c, k=_key, b=_bad: c.__setitem__(k, b))
        if _found and _expected not in _found:
            failures.append("%s: expected %s, got %s" % (_name, _expected, _found))

_top = {f["path"]: f for f in FIELDS["topLevel"]}
_subs = {s["path"]: s for s in (_top.get("openaiSettings") or {}).get("subFields") or []}
if (_subs.get("voice", {}).get("enum") != OPENAI_VOICES or _subs["voice"].get("default") != "cedar"
        or _subs.get("reasoningEffort", {}).get("enum") != OPENAI_EFFORTS
        or _subs["reasoningEffort"].get("default") != "low"):
    failures.append("fields.json openaiSettings: voice (31, default cedar) and reasoningEffort (6, default low)")
if OPENAI not in _top["provider"]["enum"] or "openai" in _top["provider"]["enum"]:
    failures.append("fields.json provider enum must offer openai-gpt-live-1 and never the retired openai")
if _top["voice"].get("required") is not True:
    failures.append("fields.json voice stays required; only a GPT-Live agent goes without one")

# 39) A document fetched from the platform carries the server-owned keys, the agent's data region among
# them, and the full `elevenLabsSettings` block, `backgroundSound: null` when no ambience is set. It
# validates without an error: each server-owned key is reported like `id`, as a key not to author.
_fetched = copy.deepcopy(BASE)
_fetched.update({"id": "66aa11bb22cc33dd44ee55ff", "voiceAgentId": "66aa11bb22cc33dd44ee55fe",
                 "version": 2, "minorVersion": 3, "createdAt": "2026-12-01T10:00:00Z",
                 "updatedAt": "2026-12-02T10:00:00Z", "dataResidency": "eu",
                 "hashes": {"scheme": 1, "full": "f", "behaviour": "b"}, "warnings": [], "errorCodes": [],
                 "elevenLabsSettings": {"speculativeTurn": False, "turnEagerness": "normal",
                                        "turnModel": "turn_v3", "vad": False, "asrKeywords": [],
                                        "interruptionIgnoreTerms": [], "interruptionIgnoreTermLanguages": [],
                                        "backgroundSound": None}})
if error_codes(_fetched):
    failures.append("a fetched document must validate without an error, got %s" % error_codes(_fetched))
_fetched_rep = V.Report()
V.validate(_fetched, FIELDS, _fetched_rep)
_levels = {i.where: (i.level, i.code) for i in _fetched_rep.issues}
if _levels.get("dataResidency") != _levels.get("id"):
    failures.append("dataResidency must report like id, got %s / %s"
                    % (_levels.get("dataResidency"), _levels.get("id")))
if "dataResidency" not in _registry_forbidden:
    failures.append("fields.json: `dataResidency` must be forbidden")

# 40) Country tabs (`countryOverrides`) and `languageInstructions` (schema §13): every rule the save applies,
# as an ERROR at the save's path; nothing the save accepts is an ERROR, except an unknown key in a tab, which
# the save drops without a word and the /validate endpoint refuses.
def issues_of(cfg):
    rep = V.Report()
    V.validate(cfg, FIELDS, rep)
    return [(i.level, i.code, i.where) for i in rep.issues]


def tab(countries=("DE", "AT"), language="de", voice="cgSgspJ2msm6clMCkdW9",
        greeting="Willkommen bei Acme. Wie kann ich helfen?", **extra):
    out = {"countries": list(countries) if isinstance(countries, (list, tuple)) else countries,
           "language": language, "voice": voice, "greeting": greeting}
    out.update(extra)
    return out


def with_tabs(*tabs, **top):
    def mutate(cfg):
        cfg["secondaryLanguages"] = ["de", "fr"]
        cfg["countryOverrides"] = list(tabs)
        cfg.update(top)
    return mutate


def expect_issue(name, mutate, level, code, where):
    cfg = copy.deepcopy(BASE)
    mutate(cfg)
    got = issues_of(cfg)
    if (level, code, where) not in got:
        failures.append("%s: expected %s %s at %s, got %s" % (name, level, code, where, got))
    return got


_tabs_ok = with_tabs(tab(), tab(["FR"], "fr", greeting="Bienvenue chez Acme. Comment puis-je vous aider ?",
                                languageInstructions="Use the formal form of address."),
                     languageInstructions="Keep a warm, informal tone.")
expect_clean("two valid country tabs with language instructions", _tabs_ok)
expect_clean("an empty tab list clears the tabs", lambda c: c.update({"countryOverrides": [],
                                                                   "languageInstructions": ""}))
expect_clean("a tab in the agent's own language needs no secondary language",
             lambda c: c.__setitem__("countryOverrides", [tab(["US", "GB"], "en")]))
expect_clean("XK, AC and TA are regions a phone number resolves to",
             with_tabs(tab(["XK", "AC", "TA"])))
_eh = expect_issue("EH is accepted but matches no call", with_tabs(tab(["MA", "EH"])),
                   "WARN", "override-country-no-call", "countryOverrides[0].countries[1]")
if [i for i in _eh if i[0] == "ERROR"]:
    failures.append("the save accepts EH, so it is no error, got %s" % _eh)
expect_issue("MF alone misses the mobile callers, which count as GP", with_tabs(tab(["MF"])),
             "WARN", "override-country-shared-numbers", "countryOverrides[0].countries[0]")
expect_issue("BL and MF without GP", with_tabs(tab(["FR", "BL", "MF"])),
             "WARN", "override-country-shared-numbers", "countryOverrides[0].countries[1]")
for _codes in (["GP", "MF"], ["GP", "BL"]):
    expect_issue("%s without the third shared-number code" % "+".join(_codes), with_tabs(tab(_codes)),
                 "WARN", "override-country-shared-numbers", "countryOverrides[0].countries[1]")
expect_clean("GP, BL and MF listed together", with_tabs(tab(["MF", "GP", "BL"])))
for _code, _neighbour in (("AX", "FI"), ("SJ", "NO"), ("CC", "AU"), ("CX", "AU"), ("VA", "IT"), ("IM", "GB")):
    _got = expect_issue("%s without %s, which its mobiles count as" % (_code, _neighbour),
                        with_tabs(tab(["DE", _code])),
                        "WARN", "override-country-mobiles-elsewhere", "countryOverrides[0].countries[1]")
    if [i for i in _got if i[0] == "ERROR"]:
        failures.append("the save accepts %s, so it is no error, got %s" % (_code, _got))
    expect_no_warn("%s with %s in the same tab" % (_code, _neighbour), with_tabs(tab([_code, _neighbour])),
                   "override-country-mobiles-elsewhere")
expect_issue("AX with FI in another tab still misses its mobile callers",
             with_tabs(tab(["AX"]), tab(["FI"], "fr")),
             "WARN", "override-country-mobiles-elsewhere", "countryOverrides[0].countries[0]")
expect_no_warn("a neighbour alone needs nothing more", with_tabs(tab(["FI", "NO", "AU", "IT", "GB"])),
               "override-country-mobiles-elsewhere")
_im_cfg = copy.deepcopy(BASE)
with_tabs(tab(["DE", "IM"]))(_im_cfg)
_im_rep = V.Report()
V.validate(_im_cfg, FIELDS, _im_rep)
if not any("mobiles starting 07924 count as 'GB'" in i.msg
           for i in _im_rep.issues if i.code == "override-country-mobiles-elsewhere"):
    failures.append("the IM warning must say only its mobiles starting 07924 count as GB, got %s"
                    % [i.msg for i in _im_rep.issues])
_listed = issues_or_crash("a country as a list next to AX", with_tabs(tab(["AX", ["FI"]])))
if ("ERROR", "bad-type", "countryOverrides[0].countries[1]") not in _listed:
    failures.append("a country as a list is a bad-type error, got %s" % _listed)
expect_clean("GP alone needs no BL or MF", with_tabs(tab(["GP"])))
for _code in ("de", "UK", "ZZ", "001", "D", "DEU", "AQ"):
    expect_issue("country %r" % _code, with_tabs(tab([_code])),
                 "ERROR", "override-country-invalid", "countryOverrides[0].countries[0]")
expect_issue("a country as a number", with_tabs(tab([49])), "ERROR", "bad-type", "countryOverrides[0].countries[0]")
expect_issue("a country twice in one tab", with_tabs(tab(["DE", "AT", "DE"])),
             "ERROR", "override-country-duplicate", "countryOverrides[0].countries[2]")
expect_issue("a country in two tabs", with_tabs(tab(), tab(["CH", "AT"])),
             "ERROR", "override-country-duplicate", "countryOverrides[1].countries[1]")
expect_issue("a tab with no country", with_tabs(tab([])),
             "ERROR", "override-countries-required", "countryOverrides[0].countries")
expect_issue("a tab without the countries key", with_tabs({"language": "de", "voice": "cgSgspJ2msm6clMCkdW9"}),
             "ERROR", "override-countries-required", "countryOverrides[0].countries")
_many = expect_issue("251 countries in one tab", with_tabs(tab(["DE"] * 251)),
                     "ERROR", "override-limit-exceeded", "countryOverrides[0].countries")
if any(code.startswith("override-country") for _, code, _ in _many):
    failures.append("a list over 250 countries is reported once, without its countries, got %s" % _many)
expect_no_code("250 countries in one tab is the limit, not over it", with_tabs(tab(["DE"] * 250)),
               "override-limit-exceeded")
_26_COUNTRIES = "AD AE AF AG AI AL AM AO AR AS AT AU AW AZ BA BB BD BE BF BG BH BI BJ BM BN BR".split()
_26 = expect_issue("26 tabs", with_tabs(*[tab([c], "xx", voice="") for c in _26_COUNTRIES]),
                   "ERROR", "override-limit-exceeded", "countryOverrides")
if [i for i in _26 if i[2].startswith("countryOverrides[")]:
    failures.append("past 25 tabs no tab is checked, as on the save, got %s" % _26)
expect_clean("25 tabs is the limit, not over it", with_tabs(*[tab([c]) for c in _26_COUNTRIES[:25]]))
expect_issue("a tab without a language", with_tabs(tab(language="")),
             "ERROR", "missing-required", "countryOverrides[0].language")
expect_issue("a tab without a voice", with_tabs(tab(voice="")),
             "ERROR", "missing-required", "countryOverrides[0].voice")
expect_issue("a tab without the language key", with_tabs({"countries": ["DE"], "voice": "cgSgspJ2msm6clMCkdW9"}),
             "ERROR", "missing-required", "countryOverrides[0].language")
expect_issue("a tab without the voice key", with_tabs({"countries": ["DE"], "language": "de"}),
             "ERROR", "missing-required", "countryOverrides[0].voice")
expect_issue("multi in a tab", with_tabs(tab(language="multi")),
             "ERROR", "language-not-supported", "countryOverrides[0].language")
expect_issue("multi in a tab on Deepgram too",
             lambda c: c.update({"language": "multi", "provider": "deepgram", "llm": "openai - gpt-4o-mini",
                                 "countryOverrides": [tab(language="multi")]}),
             "ERROR", "language-not-supported", "countryOverrides[0].language")
expect_issue("a language ElevenLabs does not serve", with_tabs(tab(language="xx")),
             "ERROR", "language-not-supported", "countryOverrides[0].language")
_rep = expect_issue("an ElevenLabs tab language outside the agent's languages", with_tabs(tab(language="it")),
                    "ERROR", "override-language-not-in-repertoire", "countryOverrides[0].language")
expect_clean("the agent's languages match case-insensitively",
             with_tabs(tab(), secondaryLanguages=["DE", "fr"]))
expect_clean("a tab language matches the agent's languages case-insensitively", with_tabs(tab(language="DE")))
expect_issue("without a sent provider the stored one decides, so a warning",
             lambda c: (c.pop("provider"), c.__setitem__("countryOverrides", [tab(language="it")])),
             "WARN", "override-language-not-in-repertoire", "countryOverrides[0].language")
expect_issue("without a sent provider, a language only another provider opens is a warning",
             lambda c: (c.pop("provider"), c.__setitem__("countryOverrides", [tab(["TW"], "zh-TW")])),
             "WARN", "language-provider-mismatch", "countryOverrides[0].language")
expect_issue("without a sent provider, a language no provider opens is still an error",
             lambda c: (c.pop("provider"), c.__setitem__("countryOverrides", [tab(language="xx")])),
             "ERROR", "language-not-supported", "countryOverrides[0].language")
_stored_may_be_elevenlabs = expect_issue(
    "without a sent provider an agent that looks like Deepgram may be stored on ElevenLabs, so a warning",
    lambda c: (c.pop("provider"), c.update({"language": "en-US", "llm": "openai - gpt-4o-mini",
                                             "countryOverrides": [tab()]})),
    "WARN", "override-language-not-in-repertoire", "countryOverrides[0].language")
if [i for i in _stored_may_be_elevenlabs if i[0] == "ERROR"]:
    failures.append("a Deepgram-looking tab config without a sent provider has no error, got %s"
                    % _stored_may_be_elevenlabs)
expect_issue("a tab language that is not a string", with_tabs(tab(language=5)),
             "ERROR", "bad-type", "countryOverrides[0].language")
expect_issue("a tab voice that is not a string", with_tabs(tab(voice=5)),
             "ERROR", "bad-type", "countryOverrides[0].voice")
_deepgram = {"language": "en-US", "provider": "deepgram", "llm": "openai - gpt-4o-mini"}
expect_clean("a Deepgram tab needs no secondary language",
             lambda c: c.update(dict(_deepgram, countryOverrides=[tab(), tab(["NL", "BE"], "nl-BE")])))
for _code in ("ca", "et", "lt", "lv", "th"):
    expect_issue("Deepgram tab in %r, which its voices do not speak" % _code,
                 lambda c, code=_code: c.update(dict(_deepgram, countryOverrides=[tab(["ES"], code)])),
                 "ERROR", "language-not-supported", "countryOverrides[0].language")
expect_issue("a Deepgram tab in a language Deepgram does not serve",
             lambda c: c.update(dict(_deepgram, countryOverrides=[tab(["HR"], "hr")])),
             "ERROR", "language-not-supported", "countryOverrides[0].language")


def gpt_live_tabs(*tabs):
    return lambda c: (on_openai(c), c.update({"secondaryLanguages": ["de", "fr"], "countryOverrides": list(tabs)}))


expect_clean("a GPT-Live tab speaks a GPT-Live voice", gpt_live_tabs(tab(voice="marin")))
expect_clean("a GPT-Live tab may keep a library voice", gpt_live_tabs(tab()))
expect_issue("a GPT-Live tab language outside the agent's languages", gpt_live_tabs(tab(language="it")),
             "ERROR", "override-language-not-in-repertoire", "countryOverrides[0].language")
expect_issue("multi in a GPT-Live tab", gpt_live_tabs(tab(language="multi")),
             "ERROR", "language-not-supported", "countryOverrides[0].language")
expect_issue("a language GPT-Live does not serve", gpt_live_tabs(tab(language="xx")),
             "ERROR", "language-not-supported", "countryOverrides[0].language")
expect_issue("a GPT-Live voice in an ElevenLabs tab", with_tabs(tab(voice="marin")),
             "ERROR", "voice-not-in-library", "countryOverrides[0].voice")
expect_issue("a GPT-Live voice in a Deepgram tab",
             lambda c: c.update(dict(_deepgram, countryOverrides=[tab(voice="marin")])),
             "ERROR", "voice-not-in-library", "countryOverrides[0].voice")
expect_issue("a GPT-Live voice in a tab without a sent provider",
             lambda c: (with_tabs(tab(voice="marin"))(c), c.pop("provider")),
             "WARN", "voice-not-in-library", "countryOverrides[0].voice")
for _where, _mutate in (
        ("countryOverrides[0].greeting", with_tabs(tab(greeting="x" * 2001))),
        ("countryOverrides[0].languageInstructions", with_tabs(tab(languageInstructions="x" * 2001))),
        ("languageInstructions", lambda c: c.__setitem__("languageInstructions", "x" * 2001))):
    expect_issue("%s over 2000 characters" % _where, _mutate, "ERROR", "override-limit-exceeded", _where)
expect_clean("2000 characters, counted as characters, not bytes",
             with_tabs(tab(greeting="ü" * 2000, languageInstructions="ß" * 2000), languageInstructions="é" * 2000))
expect_issue("an inbound tab without a greeting", with_tabs(tab(greeting="")),
             "WARN", "inbound-greeting", "countryOverrides[0].greeting")
expect_no_code("an empty tab greeting is no error", with_tabs(tab(greeting="")), "missing-required")
expect_issue("an outbound tab without a greeting",
             lambda c: (with_tabs({"countries": ["DE"], "language": "de", "voice": "cgSgspJ2msm6clMCkdW9"})(c),
                        c.update({"direction": "outbound"})),
             "WARN", "outbound-greeting", "countryOverrides[0].greeting")
expect_issue("a tab voice outside the documented set", with_tabs(tab(voice="AbCdEfGhIjKlMnOpQrSt")),
             "WARN", "voice-unknown", "countryOverrides[0].voice")
expect_issue("an unknown key in a tab", with_tabs(tab(instructions="formal")),
             "ERROR", "unknown-field", "countryOverrides[0].instructions")
expect_issue("countryOverrides as an object", lambda c: c.__setitem__("countryOverrides", tab()),
             "ERROR", "bad-type", "countryOverrides")
expect_issue("a tab that is not an object", with_tabs("DE"), "ERROR", "bad-type", "countryOverrides[0]")
expect_issue("the tab after one that is not an object is still checked", with_tabs("DE", tab(language="")),
             "ERROR", "missing-required", "countryOverrides[1].language")
expect_issue("countries as a string", with_tabs(tab("DE")), "ERROR", "bad-type", "countryOverrides[0].countries")
expect_issue("countries as an empty string", with_tabs(tab("")), "ERROR", "bad-type", "countryOverrides[0].countries")
expect_issue("a greeting as a list", with_tabs(tab(greeting=["Hallo"])),
             "ERROR", "bad-type", "countryOverrides[0].greeting")
expect_issue("languageInstructions as a list", lambda c: c.__setitem__("languageInstructions", ["formal"]),
             "ERROR", "bad-type", "languageInstructions")
_country_rows = {f["path"]: f for f in FIELDS["topLevel"]}
for _path in ("countryOverrides", "languageInstructions"):
    if (_country_rows.get(_path) or {}).get("authoring") != "generate":
        failures.append("fields.json: `%s` must be a generate topLevel field" % _path)
_tab_fields = ["countries", "language", "voice", "greeting", "languageInstructions"]
if [s["path"] for s in (_country_rows.get("countryOverrides") or {}).get("subFields", [])] != _tab_fields:
    failures.append("fields.json: countryOverrides subFields must be %s" % _tab_fields)
_e5 = V.parse_config(open(os.path.join(HERE, "..", "examples", "E5-inbound-multilingual.jsonc"),
                          encoding="utf-8").read())
if not _e5.get("countryOverrides") or not _e5.get("languageInstructions"):
    failures.append("E5 must teach country tabs and the Default's languageInstructions")

if failures:
    print("FAIL — %d check(s):" % len(failures))
    for f in failures:
        print("  ✗ %s" % f)
    sys.exit(1)
print("OK — all positive, negative, and regression checks passed.")
sys.exit(0)
