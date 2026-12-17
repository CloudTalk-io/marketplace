# AI Voice Agent v2 — Expert Mode schema (structural reference)

> **What this is:** the structural reference for the **v2 request body**
> (`VoiceAgentV2ConfigurationRequest`) — the canonical importable/exportable JSON. Human view of
> [`fields.json`](./fields.json); if a field's `authoring` tag and its row here ever disagree,
> `fields.json` wins. The `authoring` **column in §2 is the only per-field tier copy** in this doc
> (a convenience overview); the rest of this doc describes structure, not tiers.
>
> **What this is NOT:** quality guidance (see [`behavioral-guidance.md`](./behavioral-guidance.md)) or
> how to create the referenced resources in the UI (see [`referenced-resources.md`](./referenced-resources.md)).
> A good config must satisfy this doc **and** the behavioral one.

Each field carries an **`authoring`** tag — `generate` · `reference` · `environment` ·
`forbidden` (defined in the [README](./README.md#the-authoring-tiers-full-field-partition)).

---

## 1. What this document covers

The dashboard's Expert mode exposes an Advanced/code tab on an agent
you **already created in the UI** — pasting JSON there **edits that agent**, and the editor pre-loads the
agent's current config. There is also an export and a create path. All use the **v2** config document:

- **Export** copies the agent's current JSON to the clipboard (the JSON you paste into an LLM — and the
  source to **reuse** real values from).
- **Edit — the normal path:** saving the pasted body **replaces** the loaded agent's config wholesale
  (a full-document update). Reuse the real values it already has (outbound number, any wired IDs) rather
  than inventing them.
- **Create** makes a new agent from a body. In the dashboard the code tab is reachable only after a UI
  create, so the paste path is **effectively always an edit**; creating a brand-new agent from pasted
  JSON is not available there yet (connected mode can create directly — see [mcp-tools](./mcp-tools.md)).

The legacy v1 wizard fields (`voiceAgentPrompt`, `extractionPrompt`, `transferEnabled/transferTo`,
`hangupEnabled/hangupPrompt`, `resultsEndpoint`) are **not** part of v2 and must not appear.

> **Server-stamped / response-only (do not author):** `version` is always `2`. `minorVersion` is the
> agent's **behaviour version**: a new agent gets the latest (currently `3` → **v2.3**), and every save
> keeps it — an update accepts only the stored value or the latest, so a GET response round-trips safely
> into an update. It moves when the optimized settings are applied (§5): `apply_optimized_settings: true` on
> `cloudtalk_update_voice_agent`, or the dashboard's **Optimized settings** notice where it is enabled. The
> API would also take the latest on a replace; never writing it yourself is this plugin's rule.
> `id` / `voiceAgentId` / `createdAt` / `updatedAt` / `dataResidency` (the region where the agent's AI data
> is processed, `default` or `eu`) are response-only. They appear on GET/export but are ignored on import —
> do not author them. So is `hashes`: fingerprints the server computes over the config
> and returns on a read. `deepgramSettings` comes back on a read too: a stored Deepgram-only settings
> object, empty today and kept when omitted (like `elevenLabsSettings`). The generator omits both.
>
> The platform's **diagnostics are response-only too**: `warnings`, `errorCodes` and `optimizedSettings`
> (§5) ride along on a read or a write result — and a **successful** save can still carry `errorCodes`
> (a stored-but-degraded reference). Read them and report them; never author them. (There is **no**
> `upgradeSummary` field — it does not exist.)

---

## 2. Top-level fields

| Field | `authoring` | Type | Required | Constraints / valid values | Notes |
|---|---|---|---|---|---|
| `agentName` | generate | string | ✅ | non-empty | Display name. |
| `direction` | generate | string | ✅ | `"inbound"` \| `"outbound"` | See dependency rules (§3). |
| `defaultOutboundNumberId` | **environment** | int | ✅ | ≠ `0`. **`1` = Automatic**; **every other value, incl. `2`, is a literal company-owned number ID** (no "Random") | Required even for inbound. **Defaults to `1` (Automatic), exactly as the dashboard seeds it** — the save never auto-picks a number, so `1` needs a real owned `failoverOutboundNumberId` in both directions to complete it (§3, §8). Setting a real owned number id directly is the alternative — reuse the agent's value, fetch it (`cloudtalk_list_numbers`), or ask; never guess `2`. |
| `failoverOutboundNumberId` | **environment** | int | ❌ | a real owned number ID — **omit the key only when `defaultOutboundNumberId` is a real non-`1` id; never `null`** | The number Automatic falls back to. **Required in BOTH directions whenever `defaultOutboundNumberId` is `1`** — the save `400`s without it and nothing self-heals (§3.2). |
| `language` | generate | string | ✅ | a value from the **agent's provider's** set (§4.3) | Changing it never changes `provider` — set that with it (§5). |
| `secondaryLanguages` | generate | string[] | ❌ | each provider-supported | Needs ElevenLabs + marks "complex"; **set `provider: "elevenlabs"`** when set (§5). An agent on GPT-Live, or asked to be, keeps `openai-gpt-live-1` and is checked against its own list (§4.3). |
| `maxCallDuration` | generate | int | ✅ | minutes; **hard cap** — call is cut off when reached; no hard API cap, but keep it **≤ 120** (a value above that draws a recommendation warning, not a save refusal) | Required; the dashboard fills **30** if omitted (no 240 default). Set generous headroom, not a tight fit; ~20–30 min inbound, ~10–15 min outbound (behavioral §4.4). |
| `temperature` | generate | float | ✅ | `0.0`–`1.0` | LLM sampling temperature. Baseline `0.5`; highly structured/deterministic flows may go lower (~`0.1`–`0.3`) (§7a-bis). |
| `voice` | generate | string | ✅ (an update on `openai-gpt-live-1` may omit it) | a voice ID in the library (§4.4) | Built-in premade set is global (self-contained). A GPT-Live agent ignores it and speaks `openaiSettings.voice` (§12), but a connected create still requires one: send any library voice. |
| `optimizeStreamingLatency` | generate | int | ✅ | `0`–`4` | ElevenLabs latency tuning. **The CloudTalk connection refuses a create without it**; the API itself doesn't demand the key and applies no default. Omitted from a full document (Expert-Mode paste, create) = **reset to `0`**, not preserved, so always emit it; the connected update keeps the stored value when it's omitted. Baseline `2`, never `4` (§7a-bis). Unlike `elevenLabsSettings` (omit-to-let-provider-default), this is not backfilled. |
| `stability` | generate | float | ✅ | `0.0`–`1.0` | Voice stability. **Required and passed straight through to ElevenLabs — the API applies no default and does NOT backfill it**; omitting it fails the save. Baseline `0.3` (§7a-bis). |
| `similarity` | generate | float | ✅ | `0.0`–`1.0` | Voice similarity boost. **Required and passed straight through to ElevenLabs — the API applies no default and does NOT backfill it**; omitting it fails the save. Baseline `0.7` (§7a-bis). |
| `provider` | generate | string | ❌ (emit it) | `"elevenlabs"` \| `"deepgram"` \| `"openai-gpt-live-1"` | The agent's speech provider. Filled at creation, kept on every save; omitted = keep the stored one (§5). |
| `llm` | generate | string | ❌ (emit it) | a canonical model ID (§4.2) offered by `provider` | The agent's LLM. Filled at creation, kept on every save; omitted = keep the stored one (§5). |
| `dialTime` | generate | int | ❌ | `0` or `5`–`120` s; `0` = provider default; preserve-on-omit on PUT | Ring/no-answer timeout. Values above `90` fail when the call is dispatched — keep it ≤ `90` (§3.8). |
| `elevenLabsSettings` | generate | object | ❌ | see §10 | ElevenLabs-only tuning; ignored on Deepgram. |
| `openaiSettings` | generate | object | ❌ | see §12 | GPT-Live voice and reasoning effort; read on `openai-gpt-live-1` only. |
| `verbosity` | generate | string | ❌ | `"concise"` \| `"standard"` \| `"thorough"`; `""`/omitted = unset | Response-length preset; platform default `standard` (§11). |
| `tone` | generate | string[] | ❌ | each ∈ the 6-label allowlist (§11); `[]`/omitted = unset | Identity tone presets; platform default `["friendly","direct"]`; no free text (§11). |
| `startSpeakingFirst` | generate | bool | ✅ | **must be `true` when inbound** (platform-enforced) | Gates `greeting`. Author-supplied in Expert Mode and respected; the wizard derives it as `!!greeting`, but that's the wizard path, not Expert Mode (§ greeting note). |
| `goalPrompt` | generate | string | ✅ | non-empty | The agent's core behavioral instructions. Can be substantial — a soft target of up to ~250 words (behavioral §2.1); only a genuinely empty or one-line prompt is flagged as thin. |
| `greeting` | generate | string | ❌ (recommended) | — | Spoken **verbatim** as the first line (§ greeting note). |
| `languageInstructions` | generate | string | ❌ | plain text, ≤ 2000 characters; `""` clears; omitted/`null` keeps the stored text | How the agent sounds in its own language on calls no country tab claims: formality, forms of address, tone. Never the task (§13). |
| `countryOverrides` | generate | object[] | ❌ | ≤ 25 country tabs (§13); `[]` clears; omitted/`null` keeps the stored tabs | Country tabs: callers from a listed country get the tab's language, voice and greeting (§13). |
| `skills` | (per-skill) | object | ❌ | see §6 | Structured capabilities; tags vary by skill. |
| `scenarios` | generate¹ | array | ❌ | see §7 | ¹`action` sub-value changes the tag (§7). |
| `guardrails` | generate | array | ❌ | see §7 | Condition → safe reply. |
| `knowledgeBaseIds` | **reference** | string[] | ❌ | KB IDs owned by the company | Needs ElevenLabs (§5); a GPT-Live agent keeps them but reads a KB only as inline text. **No preserve-on-omit in a full document:** omitting it from an Expert-Mode paste or a create unlinks every KB, so carry the current value forward there; the connected update keeps the stored list when it's omitted. See [referenced-resources](./referenced-resources.md). |

> **System-managed fields — do NOT author (`forbidden`): `presetType`, `status`, `lastConfigurationStep`.**
> These are real stored fields, but on the Expert-Mode editor save path the dashboard sources them from the
> **loaded agent** (not your pasted JSON); on create the platform defaults `status` to enabled and the others
> to empty/0. Net: the generator omits all three — the editor and the platform own them.

> **Retired names — never emit:** `providerOverride` / `llmOverride` are deprecated request **aliases** of
> `provider` / `llm` — still accepted, and an alias **wins** over the plain field when both are sent. A read
> of an agent that still carries a pinned override returns them until its next save folds the value into
> `provider` / `llm`, so a config copied from a read can carry them: set `provider` / `llm` to the alias's value, then drop
> the alias (with `apply_optimized_settings` the connected update refuses an alias outright). `hasOverrides` and `upgradeAvailable` no longer exist: accepted and ignored, never returned.
> Fixing a pasted config that carries them: move each alias's value to `provider` / `llm` and drop the
> alias; drop the other two. The provider id `openai` is the retired name of `openai-gpt-live-1`: a read
> returns the new id, so only an old export or a pasted config carries `openai`; a save that sends it is
> refused, so always emit `openai-gpt-live-1`.

> **Do NOT include (response-only):** `minorVersion`, the response-only fields and the platform's
> diagnostics — `warnings`, `errorCodes`, `optimizedSettings` (§1, §5) — and the export tags `companyId` /
> `environmentName` (§8). Legacy v1 fields are not part of v2 at all — the `/validate` endpoint refuses
> them as unknown keys, and the save silently drops them (§9).

### `greeting` — what actually happens

`greeting` is the **exact line the agent speaks first** — used as written; nothing rewrites or
auto-generates it. It is the only field for the opening line (**there is no `firstMessage` field**).

- The agent speaks the greeting only when `startSpeakingFirst` is `true` (which is required for
  inbound, §3).
- If `greeting` is **empty**: an **inbound** agent falls back to a generic default
  (`"Hello, how can I help you today?"`); an **outbound** agent stays silent until the caller speaks
  — so an outbound agent that should open the call needs a greeting, or it begins with dead air.
- On import, `greeting` is optional: a missing, null, or empty value is accepted — the fallbacks above
  then apply.

**Implication:** always give inbound agents a concrete `greeting` with `startSpeakingFirst: true`;
never rely on the runtime fallback.

---

## 3. Field dependency rules (enforced — cause `400`/`422` on import)

1. `defaultOutboundNumberId` must not be `0`. It **defaults to `1` (Automatic)**, exactly as the dashboard
   seeds it; any other value is a **real owned number ID** (never invented or copied from an example).
2. `defaultOutboundNumberId == 1` (Automatic) picks a number per call and falls back to
   `failoverOutboundNumberId`, so **Automatic REQUIRES a real owned `failoverOutboundNumberId` in BOTH
   directions** — there is no inbound carve-out, the save `400`s without it, and nothing self-heals (the
   config save does not auto-pick a number). **Never send `null`.** Omit the failover key only when
   `defaultOutboundNumberId` is a real non-`1` id. **There is no "Random": every value other than `1` —
   including `2` — is a literal phone-number ID the company must own.**
3. `direction == "inbound"` ⇒ `startSpeakingFirst` **must be `true`**.
4. `temperature`, `stability`, `similarity` ∈ `[0, 1]`; `optimizeStreamingLatency` ∈ `[0, 4]`.
5. `voice` must exist in the voice library — a GPT-Live voice name is not a library ID. An edit needs it unless the provider is `openai-gpt-live-1`; with `provider` omitted the validator cannot tell, so a missing `voice` is a save-blocking warning to send `provider`. A connected create (`cloudtalk_create_voice_agent`) requires it on every provider, `openai-gpt-live-1` included (§4.4).
6. `llm` must be a model offered by the agent's `provider` (§4.2) — else `422` (`LLM_OVERRIDE_NOT_AVAILABLE_FOR_PROVIDER`; an unknown model is `LLM_OVERRIDE_INVALID`).
7. **Deepgram + `secondaryLanguages`** (or a knowledge base) is saved as sent only when Deepgram serves every language — a code it does not serve (e.g. `hr`) is refused with `422 LANGUAGE_NOT_SUPPORTED` — and even then Deepgram cannot serve it (it has no `secondaryLanguages` mode) — so set `provider: "elevenlabs"` for any multilingual or KB config (§5).
8. `dialTime`, if non-zero, must be `5`–`120` s. Values above `90` pass validation but fail when the
   call is dispatched — recommend ≤ `90`. Omitted preserves the stored value.
9. `elevenLabsSettings.turnEagerness` ∈ {`patient`,`normal`,`eager`}, `.turnModel` ∈ {`turn_v2`,`turn_v3`}, `.backgroundSound.preset` ∈ {`office`,`office2`,`restaurant`,`city`,`typing`,`elevator`,`elevator2`,`elevator3`,`elevator4`} (required when `backgroundSound` is present), `.backgroundSound.volume` ∈ `[0,1]`; `.interruptionIgnoreTerms` / `.interruptionIgnoreTermLanguages` are lists of non-empty strings.
10. On `openai-gpt-live-1`: `openaiSettings.voice` ∈ the 31 GPT-Live voices and `.reasoningEffort` ∈ {`none`,`minimal`,`low`,`medium`,`high`,`xhigh`} (§12).
11. Skill / scenario rules — §6 / §7.
12. Country tabs (`countryOverrides`, §13): at most 25 tabs; each lists 1–250 countries from the §13 list,
    uppercase, and each country in one tab only; `language` and `voice` are required and `multi` is never a
    tab language. **ElevenLabs and GPT-Live:** a tab's `language` is one the provider serves and the agent's
    `language` or in `secondaryLanguages` (case-insensitive), so removing a secondary language a tab uses fails
    the save. **Deepgram:** a tab's `language` is one Deepgram serves except `ca`, `et`, `lt`, `lv` and `th`,
    and it never goes into `secondaryLanguages` (rule 7). On GPT-Live a tab's `voice` may also be a GPT-Live
    voice (§12). A tab's `greeting` and `languageInstructions`, and the top-level `languageInstructions`, are
    at most 2000 characters.

> The only *structural* validation on the outbound number is rules 1–2 — nothing here checks that the
> number ID is one your company owns. An unowned ID is a hard `400` at save with a clear error naming the
> number: `outbound number <id> does not exist or does not belong to the company`, with no self-heal. So a
> guessed `2` passes this check but breaks the save; reuse the agent's real value or fetch a real one
> (`cloudtalk_list_numbers` / the dashboard). Bare `1` with no failover breaks the save the same way.

---

## 4. Enumerated valid values

### 4.1 Providers
`elevenlabs`, `deepgram`, `openai-gpt-live-1` (OpenAI GPT-Live). The agent's `provider` field (§5). GPT-Live
is an option, but ElevenLabs is preferred. `openai` is the retired id of `openai-gpt-live-1` (§2): read it as
that, never emit it.

### 4.2 LLM models — canonical IDs (for `llm`)

The API keeps a fixed **registry of 33 canonical models**. The wire format is a canonical id
`"<vendor> - <model>"`, vendor ∈ `openai` | `anthropic` | `google` | `qwen` | `deepseek`.
**ElevenLabs offers 32, Deepgram 15 and GPT-Live 6: the ones marked ✅ in their column below.** The model must be one the agent's `provider`
offers or the save is refused with a `422`. Use the **canonical ID**; native/legacy masks are also accepted and
normalized server-side (responses return the canonical ID).

> **`llm` is the agent's own stored model** (§5): the platform fills it once, at creation, and never
> re-selects it — so emit the one the agent should run.

| Canonical ID (`llm`) | ElevenLabs | Deepgram | GPT-Live |
|---|:---:|:---:|:---:|
| `openai - gpt-4o-mini` | ✅ | ✅ | — |
| `openai - gpt-4o` | ✅ | ✅ | — |
| `openai - gpt-4.1` | ✅ | ✅ | — |
| `openai - gpt-4.1-mini` | ✅ | ✅ | — |
| `openai - gpt-4.1-nano` | ✅ | ✅ | — |
| `openai - gpt-5` | ✅ | — | — |
| `openai - gpt-5-mini` | ✅ | ✅ | — |
| `openai - gpt-5-nano` | ✅ | ✅ | — |
| `openai - gpt-5.1` | ✅ | — | — |
| `openai - gpt-5.2` | ✅ | — | — |
| `openai - gpt-5.4` | ✅ | — | ✅ |
| `openai - gpt-5.4-mini` | ✅ | ✅ | ✅ |
| `openai - gpt-5.4-nano` | ✅ | ✅ | — |
| `openai - gpt-5.5` | ✅ | — | ✅ |
| `openai - gpt-5.6-luna` | ✅ | ✅ | ✅ |
| `openai - gpt-5.6-terra` | ✅ | — | ✅ |
| `openai - gpt-6-astra` | — | — | ✅ |
| `anthropic - claude-haiku-4-5` | ✅ | ✅ | — |
| `anthropic - claude-sonnet-4-5` | ✅ | — | — |
| `anthropic - claude-sonnet-4-6` | ✅ | — | — |
| `anthropic - claude-sonnet-5` | ✅ | — | — |
| `anthropic - claude-sonnet-5-5` | ✅ | — | — |
| `google - gemini-2.5-flash` | ✅ | ✅ | — |
| `google - gemini-2.5-flash-lite` | ✅ | — | — |
| `google - gemini-3-flash-preview` | ✅ | ✅ | — |
| `google - gemini-3.1-flash-lite` | ✅ | ✅ | — |
| `google - gemini-3.5-flash` | ✅ | ✅ | — |
| `google - gemini-3.5-flash-lite` | ✅ | — | — |
| `google - gemini-3.6-flash` | ✅ | — | — |
| `google - gemini-3.8-flash` | ✅ | — | — |
| `qwen - qwen36-35b-a3b` | ✅ | — | — |
| `qwen - qwen35-397b-a17b` | ✅ | — | — |
| `deepseek - deepseek-v41-flash` | ✅ | — | — |

> **Default pick:** `anthropic - claude-haiku-4-5` (offered by ElevenLabs and Deepgram) is the safe default
> for an agent doing real work; a GPT-Live agent takes only its own column, default `openai - gpt-5.6-terra`.
> The two `qwen` models are valid **ElevenLabs-only** choices — and
> `qwen - qwen36-35b-a3b` is also the platform's own pick for a *trivial* ElevenLabs agent (§5).
>
> An `llm` is valid only if the agent's `provider` offers it (e.g. `openai - gpt-5` on a Deepgram agent →
> `422`). When you change `provider`, check the `llm` against the new column.
>
> **Legacy aliases** are accepted on input but **silently normalized to a current canonical ID** on
> save (the export then shows the canonical one). Always author the canonical ID — the bundled validator
> (§9) flags legacy aliases. Examples: `anthropic - claude-3-7-sonnet` → `anthropic - claude-sonnet-4-5`;
> `anthropic - claude-3-haiku` → `anthropic - claude-haiku-4-5`; `google - gemini-1.5-pro` →
> `google - gemini-2.5-flash`; `google - gemini-2.0-flash-lite` → `google - gemini-2.5-flash-lite`.
>
> **Native masks:** Deepgram's own spelling of an OpenAI model is `open_ai - <model>` (e.g.
> `open_ai - gpt-4o-mini`). It is accepted and normalized to the canonical `openai - <model>`, but only
> for models Deepgram offers — there is no `open_ai - gpt-5`. Prefer the canonical ID. Any other string
> is an unknown model: the save is refused with `422` `LLM_OVERRIDE_INVALID`.

### 4.3 Languages (per provider)

- **ElevenLabs** (plain codes only): `af, ar, as, az, be, bg, bn, bs, ca, cs, cy, da, de, el, en, es, et,
  fa, fi, fil, fr, gl, gu, ha, he, hi, hr, hu, hy, id, is, it, ja, jv, ka, kk, kn, ko, ky, lb, lt, lv, mk,
  ml, mr, ms, ne, nl, no, pa, pl, pt, ro, ru, sk, sl, sr, sv, sw, ta, te, th, tr, uk, vi, zh`.
- **Deepgram** (`multi` + regional variants): `multi, en, en-US, en-AU, en-GB, en-NZ, en-IN, bg, ca,
  zh, zh-CN, zh-Hans, zh-TW, zh-Hant, zh-HK, cs, da, da-DK, nl, et, fi, nl-BE, fr, fr-CA, de, de-CH,
  el, hi, hu, id, it, ja, ko, lv, lt, ms, no, pl, pt, pt-BR, pt-PT, ro, ru, sk, es, es-419, sv, th,
  tr, uk, vi`.
- GPT-Live (`openai-gpt-live-1`): `multi` plus every ElevenLabs and Deepgram code above, de-duplicated
  case-insensitively (it speaks the language the prompt asks for).

> **The save refuses a language the agent's provider does not serve**, primary or secondary, with
> `422 LANGUAGE_NOT_SUPPORTED`; nothing is normalized or dropped. A provider serves a code its list holds,
> or a regional code through its base code (`en-US` and `de-AT` on ElevenLabs are served as `en` / `de`) —
> except `zh-TW`, `zh-Hant` and `zh-HK`, distinct languages that never fall back to `zh`. Pick a language
> the provider serves (§5 shows which provider fits which language).
>
> **Multilingual combinations are validated server-side** — not every code can join a multilingual set:
> an incompatible `language` + `secondaryLanguages` combination is rejected on save with per-code errors.
> Every code in the set, **the primary `language` included**, must be one ElevenLabs lists exactly, so a
> regional variant (`en-US`, `en-GB`, `pt-BR`, `es-419`, …) cannot join it: use its plain code (`en`,
> `pt`, `es`). A single-language agent is not held to this — ElevenLabs serves `en-US` through `en`.
> A GPT-Live agent checks the set against its own list instead, so `en-US` can join it there; with no
> `provider` sent the validator checks ElevenLabs' list, so an agent already on GPT-Live sends
> `provider: "openai-gpt-live-1"`. On every provider `multi` is an agent's only language.
>
> **Two distinct multilingual mechanisms — do not conflate them:**
> - **ElevenLabs multilingual** is driven by **`secondaryLanguages`**, which needs `provider: "elevenlabs"`
>   (§5). This is the default for any multilingual agent.
> - **Deepgram multilingual** is the single language code **`multi`** — not on ElevenLabs (GPT-Live takes it
>   too), and it switches Deepgram's listen model to `nova-3`. It is **never the answer to a multilingual
>   request by default**:
>   reach it only by explicitly setting `language: "multi"` **together with** `provider: "deepgram"`.
> - **Deepgram + `secondaryLanguages` is saved as sent only when Deepgram serves every code**, and even
>   then it **cannot be served** (Deepgram has no `secondaryLanguages` mode) — `optimizedSettings` then
>   lists the switch to ElevenLabs (§5).
>
> So: **default to ElevenLabs for multilingual; use Deepgram `multi` only on explicit request.**

### 4.4 Voices (shared IDs)

The platform serves a fixed set of built-in **premade voice IDs** (global, not company-scoped —
`GET /api/v1/voice-agent/voices`). **Every one is an ElevenLabs voice ID, and CloudTalk uses ElevenLabs
voices for every provider**, so all four below are usable on **both** ElevenLabs and Deepgram
agents. There is **no MCP/plugin tool that lists voices**, so this is the confirmed default set to pick
from (or reuse a `voice` from an existing agent's config):

```
cgSgspJ2msm6clMCkdW9  (Jessica — Female, American English; also ar, cs, de, fr, hi, ja, zh)
IKne3meq5aSn9XLyUdCD  (Charlie — Male, Australian English; also es, fil, pt, zh)
cjVigY5qzO86Huf0OWal  (Eric — Male, American English; also de, es, fr, pt, sk)
iP95p4xoKVk53GoZ742B  (Chris — Male, American English; also ar, fr, hi, pt, sv)
```

- **Default when unsure: `cgSgspJ2msm6clMCkdW9` (Jessica)** — the only **female** voice in this default
  set. The model picks by gender/language; for another voice or gender, the **dashboard voice picker** is
  the path.
- **Always advise the user to pick their preferred voice in the dashboard voice picker** — it holds the
  full, language-filtered catalog (synced from ElevenLabs); this short set is only the default.
- The language captions are **free-text labels, not a guarantee of per-language coverage** — a voice speaks
  whatever the agent's `language` is (E2 runs a German agent on an American-English-labelled voice).
- Whatever you pick, `voice` must exist in the **agent's provider's** library or import fails (§3.5).
- A GPT-Live agent ignores `voice` and speaks `openaiSettings.voice` (§12). A connected create
  (`cloudtalk_create_voice_agent`) still requires a library `voice`: send any one (the agent never speaks it),
  and put the spoken voice in `openaiSettings.voice`; an update may omit `voice`. A GPT-Live voice name
  (`cedar`, `marin`, …) is never a library ID.

---

## 5. Provider & LLM — the agent's own values

`provider` and `llm` are ordinary writable fields, and every read returns them. The platform fills them
**once, at creation**, from the decision tree below, and **never changes them on its own** afterwards: no
re-selection on save, none when the language changes or a knowledge base is linked, and no version move on
save. **A field you omit keeps the stored value** — and since a pasted config usually lands on a UI-created
shell whose provider and LLM were picked for an empty agent, **always emit both**, chosen with the tree
below (and §4.2). When editing a real agent, carry its values unless the change needs a switch (secondary
languages or a KB → ElevenLabs). (`providerOverride` / `llmOverride` are retired aliases — §2.)

#### Provider — what to set
1. `secondaryLanguages` or `knowledgeBaseIds` **non-empty** → **ElevenLabs** (an agent on GPT-Live, or asked to
   be, keeps `openai-gpt-live-1` when GPT-Live serves every code). Deepgram can serve neither, and
   a save keeps a Deepgram provider as sent, so set `provider: "elevenlabs"` yourself. An empty list (`[]`)
   does not count — it changes nothing about the provider. With `secondaryLanguages`, a regional primary
   (`en-US`, `pt-BR`, …) must also become its plain code (`en`, `pt`), or ask the user whether the variant
   matters: a multilingual set takes exact ElevenLabs codes only and the save refuses it otherwise (§4.3).
   A knowledge base alone does not need this. A GPT-Live agent keeps its knowledge bases but reads one only
   as inline text.
2. Language listed **exactly** by Deepgram but **not** ElevenLabs — the **non-plain** codes: `multi`
   and the regional variants (`en-US`, `en-GB`, `pt-BR`, `es-419`, `zh-Hans`, …) → **Deepgram**.
3. Else ElevenLabs serves the language (a code in its §4.3 list, or a regional code through its base code,
   `de-AT` → `de`) → **ElevenLabs**.
4. Else → **Deepgram** (and a code neither provider serves is refused on save).

The tree never picks GPT-Live (`openai-gpt-live-1`): emit it only when the user asks for GPT-Live, a GPT-Live
voice or a GPT-Live-only model (§4.2), or the agent being edited already runs on it; otherwise the list above. Its
LLM, languages and voice come from its own lists (§4.2, §4.3, §12).

> Languages ElevenLabs serves go to **ElevenLabs**; Deepgram fits a Deepgram-exclusive code (rule 2) or the rule-4
> fallback. A plain two-letter code that the §4.3 Deepgram list *also* carries (`ca`, `et`, `lv`, `lt`,
> `th`, …) is **not** exclusive — it still goes to ElevenLabs, so ElevenLabs-only settings and models stay
> valid on it. Choosing Deepgram on a plain language (E4) is legitimate — lower latency for a
> single-language agent with no KB — as long as `language` and `llm` are in Deepgram's sets.
>
> **Deepgram `multi` is explicit-only (§4.3).** A multilingual *request* defaults to ElevenLabs via
> `secondaryLanguages`; never route it to Deepgram on your own. Emit `language: "multi"` **only when the
> user explicitly asks for Deepgram multilingual**, and then with `provider: "deepgram"`.

#### LLM — what to set
The platform's tree classifies an agent **complex** if any of: has KB, has secondary languages,
**≥1 custom tool**, **≥3 transfer rules**, **≥3 scenarios**, or **goalPrompt ≥ 1500 chars**; else
**trivial**.

> **"≥1 custom tool" counts enabled `skills.custom` entries PLUS scenarios with `action == "toolCall"`** —
> both feed the same tool tally, so either one on its own tips the agent to complex.

- Deepgram (any tier) → `anthropic - claude-haiku-4-5`
- ElevenLabs + complex → `anthropic - claude-haiku-4-5`
- ElevenLabs + **trivial** → `qwen - qwen36-35b-a3b` (lightweight)
- GPT-Live (any tier) → `openai - gpt-5.6-terra`

> Emit `llm: "anthropic - claude-haiku-4-5"` on ElevenLabs and Deepgram (`"openai - gpt-5.6-terra"`, the
> GPT-Live default, on GPT-Live) for any agent doing real work (transfers, careful data
> capture), trivial-tier or not — see behavioral §7b. The tree's Qwen pick is the lightweight option, not a
> correction.

#### `optimizedSettings` — the platform's suggestion (response-only)
Every single-agent read and write result carries `optimizedSettings`:
`{ "available": bool, "changes": [ { "path": "llm", "from": "…", "to": "…" } ], "effects": [ "…" ] }`.
It lists what the decision tree, at the newest `minorVersion`, would pick for the agent's **current**
setup. `path` is a request field (`provider`, `llm`, `elevenLabsSettings.vad`,
`elevenLabsSettings.turnModel`, `elevenLabsSettings.speculativeTurn`, `elevenLabsSettings.turnEagerness`,
`minorVersion`); `effects` are display-only consequences of the version move (e.g. backup models added).
Applying it = setting each `path` to its `to` and saving. Connected, `cloudtalk_update_voice_agent` with
`apply_optimized_settings: true` applies the whole list in one save, `minorVersion` included — its own save
when the call also changes `language`, `secondaryLanguages`, `knowledgeBaseIds`, `skills.custom`,
`skills.transferToHuman`, `scenarios` or `goalPrompt` ([`mcp-tools.md`](./mcp-tools.md)). The dashboard's
**Optimized settings** notice does the same where it is enabled. When a pasted or fetched config carries
it: never copy it into the output; mention a listed change worth taking (e.g. a Deepgram agent that now has
secondary languages) and, if the user wants it, set those paths yourself — `minorVersion` excepted, which
moves only through one of the apply paths above (the user opts into a behaviour change). A config
that deliberately differs (Haiku on a trivial ElevenLabs agent) will list the tree's pick there; that is
expected.

---

## 6. `skills` sub-schema

All skills optional — but **every skill object you *do* send must carry an explicit `enabled` bool**
(plain `true`/`false`, never omitted): the API rejects a skill without it (`422 expected required
property enabled to be present`), and nothing defaults it on import. `enabled: false` is a legal,
useful shape — it ships a skill switched-off for the user to finish in the dashboard (§6.1).

```jsonc
"skills": {
  "transferToHuman":    { ... },
  "takeMessage":        { ... },
  "extractData":        { ... },
  "custom":             [ ... ],
  "answerQuestions":    { ... },
  "appointmentBooking": { ... }
}
```

> **Some of these need an already-created company object** (a custom tool, agent/group, or calendar
> integration or booking platform) — those are **not** self-contained: a human must create/select the resource and wire its
> ID in the UI. A direct `transferToHuman`/`answerQuestions` transfer needs a real agent/group **id +
> extension** (a transfer to an external number needs the number from the user), and
> `appointmentBooking` needs a connected calendar or booking platform. When the real values aren't available,
> the shape that still saves is the skill **switched off** — `enabled: false` with `rules: []` — which the
> dashboard surfaces as *"Requires configuration"* for the user to finish (§6.1). The `authoring` tier per
> field is in the §2 column and [`fields.json`](./fields.json); **what each referenced object is and how to
> create + wire it is in [`referenced-resources.md`](./referenced-resources.md).**

**What each skill does:**

| Skill | Dashboard name | What it does |
|---|---|---|
| `transferToHuman` | Transfer to Human | Transfer callers based on what they say or need |
| `takeMessage` | Take a message | Takes a message and collects caller details |
| `extractData` | Extract information | Capture specific data points during the call |
| `answerQuestions` | Answer Questions | Answer FAQs from your knowledge base |
| `appointmentBooking` | Appointment Booking | Connect your calendar or booking platform so the agent can book meetings |
| `custom` | Custom | Configure your own skill |

### 6.1 `transferToHuman`
```jsonc
{
  "enabled": false,                         // required bool — the generator ships this draft switched OFF
  "confirmationRequired": true,             // optional; the scaffold default (matches the dashboard create-time default)
  "rules": [                                // required key whenever this object is present ([] legal only while OFF)
    {
      "condition": "when the customer explicitly asks for a human agent",
      "destination": "group"                 // "agent" | "group" | "call_flow" | "external" — the intended human target
      // groupId / groupExtension OMITTED on a switched-off draft: the user completes the target in the
      // dashboard, then switches the skill on. Never blank an integer id to "" — that is an INVALID_TYPE.
      // When you DO have a complete real pair: enabled: true with groupId + groupExtension both set (or
      // agentId + agentExtension for an "agent" target) — both halves are part of the dial
    }
  ],
  "includeProperties": ["callerName", "summary"],   // optional; scaffold default — ONLY these two valid — context for the human who picks up
  "customProperties": [ { "name": "accountTier", "type": "STRING", "description": "Plan tier" } ]
}
```
- **`rules` is a required key** as soon as the object exists — omitting it is a `422`. **`[]` is legal only
  while the skill is switched off**; an **enabled** `transferToHuman` needs **≥ 1 rule** (an enabled skill
  with `rules: []` is save-refused). Every rule you do send needs both a `condition` and a non-blank
  `destination` — `""` (target not decided) is legal only while the skill is switched off.
- `destination` ∈ `agent | group | call_flow | external`. **A direct destination needs BOTH halves of its pair** —
  `agent` ⇒ `agentId` **and** `agentExtension`; `group` ⇒ `groupId` **and** `groupExtension`. **`agentId`
  and `groupId` are INTEGERS** (the extension is a string, and is part of the dial; see
  [referenced-resources](./referenced-resources.md)). `external` ⇒ `externalNumber` (below).
- **The default way to ship a transfer the generator can't fully ground is a *disabled draft*.** Two shapes:
  - **Scaffold the group** — `enabled: false` with a rule carrying `destination: "group"` and the id/extension
    keys **omitted** (`groupId`/`groupExtension` absent). The group intent is visible; the target is the
    user's to finish. This is the default, because a group's extension **can't be read programmatically**, so
    the generator scaffolds and the user completes it.
  - **Or `enabled: false` with `rules: []`** when there is no specific group in mind at all.
  Both save cleanly and the dashboard shows the skill as *"Requires configuration"* (locked toggle) for the
  user to finish with the real pickers. Say it to the user in plain terms — *"finish setting up the transfer
  to your team in the dashboard and turn it on"* — never in DB terms like "add a group extension."
- **On a draft, OMIT the id/extension keys — never blank them to `""`.** `agentId`/`groupId` are integers,
  so `"groupId": ""` is an **INVALID_TYPE** the save rejects even on a disabled skill; and on an *enabled*
  rule an empty extension passes validation *and* the runtime's usability check, gets advertised to the LLM
  as a working transfer, then dials nothing — dead air on a cold fallback. So a draft omits the keys, and an
  enabled rule always carries a complete real pair.
- **Transfer ids/extensions are not verified at save.** A wrong or foreign id/extension pair fails only
  mid-call — where advanced transfer is enabled the AI announces the failure and resumes, but on a cold
  fallback the caller is dropped silently — double-check both halves. Wire a complete pair (`enabled: true`)
  only from IDs the user gave you or that came out of their current config — in connected mode
  `cloudtalk_list_agents` returns an agent's id **and** extension, while `cloudtalk_list_groups` gives the id
  and name but **not** the group extension; **never guess one.**
- Where advanced transfer is enabled for the company, `agent` / `group` run **attended** (the caller stays
  with the AI while the second leg is placed, and a leg that goes busy, declined, timed-out, or dropped
  bounces back to the AI); where it is not enabled they fall back to **cold**.
- `call_flow` needs no ID: the agent hangs up and the Call Flow continues — **always a cold hand-off with
  no resume**. That only means something when the agent **runs as a step inside a Call Flow** — for a
  standalone agent it is just a hangup — so use it when the user says that's their setup, not as the
  default handoff.
- `external` dials **a phone number outside CloudTalk** — an answering service, a partner, an on-call
  mobile — written in `externalNumber`:
  ```jsonc
  { "condition": "the caller reports a burst pipe or flooding outside office hours",
    "destination": "external", "externalNumber": "+442079460123" }   // the number the user gave you
  ```
  - `externalNumber` is **required** for `external` and is today **a fixed number in canonical E.164**:
    `+`, the country code and the digits, with no spaces, dashes, brackets or leading `00`. The save also
    checks that the number is valid in its country's numbering plan, so a well-formed number the plan
    does not allow is refused there (`SKILL_INVALID`), not by the bundled validator. It cannot tell whether
    the line exists or whose it is: a mistyped number that fits the plan saves. A missing number is
    `REQUIRED_FIELD_MISSING`.
  - It is **the user's number to give**: never invent one, copy one from an example, or complete a
    national number with a guessed country code — a guessed code dials a stranger. A national number
    (`0905 123 456`) is refused: ask for the full international one.
  - No ids and no fallback: an external rule carries no `agentId`/`groupId`/extensions, and the
    `instructions` fallback is accepted on group rules only. `externalNumber` on any other destination is
    ignored, so drop it when a rule leaves `external`.
  - It runs **attended** where advanced transfer is enabled, like `agent`/`group`, and **cold** where it is
    not. The person answering has no CloudTalk app, so the `includeProperties`/`customProperties` handover
    never reaches them.
  - **Draft shape:** no number yet ⇒ `enabled: false` with the rule kept (`destination: "external"`) and
    `externalNumber` **omitted**, never blanked to `""`; it saves with a warning and the dashboard shows the
    transfer as needing configuration.
  - Prefer a group or agent rule for colleagues who use CloudTalk; `external` is for people who don't.
- `includeProperties` (`callerName` | `summary`) plus any `customProperties` you define are the **data
  extracted and handed to the human who picks up the transferred call**, so the receiver has context on the
  transfer (not a caller-facing feature). `customProperties[].type` ∈ `STRING|NUMBER|BOOLEAN|ARRAY`; a
  custom property takes no `allowedValues` (the save drops the key here).

### 6.2 `takeMessage`
```jsonc
{ "enabled": true, "prompt": "Ask the caller for their name, number, and reason for calling." }
```
`prompt` optional. Self-contained.

### 6.3 `extractData`

`properties` is a **list** of `{ name, type, description }` items; `type` ∈ `STRING|NUMBER|BOOLEAN|ARRAY`
(**uppercase**), all three fields required. An optional `allowedValues` closes a property to a fixed list.

```jsonc
{
  "enabled": true,
  "properties": [
    { "name": "customerName", "type": "STRING", "description": "Caller's full name" },
    { "name": "orderNumber",  "type": "NUMBER", "description": "Order reference number" },
    { "name": "callOutcome",  "type": "STRING", "description": "How the call ended for the lead",
      "allowedValues": ["Interested", "Not interested", "Call back"] }   // optional closed set
  ],
  "endpoint": "https://example.com/webhook"   // optional, user-supplied (not a company-resource ID)
}
```

**`allowedValues` — fixed outcomes (structured outcomes).** On a `STRING` property the extraction answers
with exactly one listed value, on an `ARRAY` property with only listed items, and with `null` when none
fits; it never makes up a value outside the list. Leave the key out (or send `[]`) for free text.

- Only `STRING` and `ARRAY` take a list; on `NUMBER` or `BOOLEAN` the save refuses it (`SKILL_INVALID`).
- Limits: at most **50** values per property, **500** across the skill, and **100** characters per value
  (`OUT_OF_RANGE`). Each value must be non-empty once trimmed, contain no `{{variable}}`, and not repeat
  another value that differs only in letter case (`SKILL_INVALID`). Values are stored trimmed.
- Use it when the user wants fixed outcomes ("interested / not interested / call back") or the value feeds
  routing, reporting, a filter or a Call Flow splitter. Use the user's own words; add a catch-all such as
  `Other` only when they ask for one, and spell out in `description` what each value means when it isn't
  obvious.
- When editing, keep a stored list unless the user asks to change it, and drop it when the property's
  type becomes `NUMBER` or `BOOLEAN`. A switched-off skill saves with list problems as warnings, but they
  are refused once it is switched on.

A **lead-qualification** set, for example, might capture: **full name** (`STRING`), **company size**
(`STRING` band or `NUMBER`), **budget range** (`STRING`), and **callback requested** (`BOOLEAN`) — write
each `description` as an extraction instruction ("the budget the caller states, as a range"), never as a
quoted question.

> **`extractData` is a PASSIVE, post-call step — it does NOT steer the live conversation.** The agent does
> not ask for these values just because they are declared here; extraction runs **after the call, against
> the transcript** (a runtime code comment confirms extract-data is handled post-call, not in the prompt —
> behavioral §1/§3.1). To have the agent **actively collect** a value during the call, put the ask in
> `goalPrompt` (or a custom skill) **and** declare the matching `extractData` property — the two together.
> A property on its own captures only what the caller happened to say.

### 6.4 `custom`
```jsonc
[ { "enabled": true, "name": "verifyIdentity", "prompt": "Verify the caller via their account number + the last 4 digits of their phone number." } ]
```
All three fields required per entry. Self-contained.

### 6.5 `answerQuestions`
```jsonc
{
  "enabled": true,
  "action": "admitUncertainty"   // "admitUncertainty" | "offerAlternative" | "transferToHuman" (the last requires transferConfig)
}
```
**What it does:** lets the agent answer caller questions from the attached knowledge base / custom
skills. **`action` tells the agent how to behave when it *can't* answer a question** from what it knows:

| `action` | What the agent does when it can't answer | Example response |
|---|---|---|
| `admitUncertainty` | Says it doesn't have the answer, and leaves it there | *"I'm sorry, I don't have that information right now."* |
| `offerAlternative` | Admits it can't answer, then steers the caller to what it *can* help with | *"I can't answer that, but I can help you with [other topics]."* |
| `transferToHuman` | Hands the caller to a person (requires `transferConfig` — a real agent/group **id + extension**, or `call_flow` inside a Call Flow) | *"Let me transfer you to someone who can help."* |

- **`action` is a 3-value enum** — `admitUncertainty` | `offerAlternative` | `transferToHuman`. The first
  two are **self-contained** (no target). `transferToHuman` ⇒ `transferConfig` required.
- **`transferConfig.destination` is the fixed enum** `agent` | `group` | `call_flow` — never `external`,
  which only a `transferToHuman` rule takes (§6.1) — but the concrete
  **target IDs are free-form** (an agent id + extension from `cloudtalk_list_agents`, a group id +
  extension) — **not an API-provided option list**; nothing hands you the valid targets. Same rules as §6.1:
  a direct target needs the id **and** the extension.
- **Don't emit a wired group target here either** (per §6.1) — a group's extension can't be read
  programmatically. Either scaffold `transferToHuman` as a **disabled draft** (`enabled: false`, a rule
  with `destination: "group"` and the id/extension omitted) for the user to *finish setting up the
  transfer to their team in the dashboard*, or — the
  simpler default — pick `admitUncertainty`/`offerAlternative`, which need no target at all. Picking the
  action: behavioral §3.2.

### 6.6 `appointmentBooking`  — needs a connected integration and a calendar or an event type
Booking runs against a connected integration and books **either** a calendar (Google, Outlook) **or** an
event type (Cal.com, Calendly) — never both.

A calendar:
```jsonc
{
  "enabled": true,
  "integrationId": "65f...",            // required — a Google/Outlook integration owned by the company
  "calendarId": "primary",              // required for a calendar; absent with an event type
  "eventName": "Discovery call",        // required
  "durationMinutes": 30,                // required — > 0
  "serviceDescription": "30-min intro call.",         // optional
  "calendarEventDescription": "Booked by Acme agent"  // optional
}
```
An event type:
```jsonc
{
  "enabled": true,
  "integrationId": "65f...",            // required — a Cal.com/Calendly integration owned by the company
  "eventTypeRef": "123456",             // the event type the agent books; instead of calendarId
  "eventTypeName": "Discovery call",    // required with eventTypeRef
  "schedulingUrl": "https://cal.com/acme/discovery",  // required with eventTypeRef — absolute https
  "needsEmail": true,                   // required with eventTypeRef — `false` is a value
  "inviteEmailVariable": "contact.emails",            // optional, only with eventTypeRef
  "eventName": "Discovery call",        // required
  "durationMinutes": 30                 // required — > 0
}
```
- `enabled: true` ⇒ `integrationId`, `eventName` and a booking target required; `durationMinutes > 0`.
- **Booking target** — `calendarId` (Google, Outlook) and `eventTypeRef` (Cal.com, Calendly) are always
  mutually exclusive: both set is refused, switched on or off. Switched on, exactly one is required; a
  switched-off calendar draft may carry neither. The event-type rules are hard even while switched off: a
  skill that carries `eventTypeRef`, or whose integration is Cal.com or Calendly, is refused unless it books
  one complete event type. With `eventTypeRef`, `eventTypeName`, an absolute https `schedulingUrl` and
  `needsEmail` are required; the dashboard's event-type picker stores the four together, so they are
  `reference` fields (see [`fields.json`](./fields.json)), copied from a saved agent, never invented.
- **`inviteEmailVariable`** — a variable name such as `contact.emails` that the platform's invite takes the
  caller's e-mail from; only with `eventTypeRef`. Absent, an event type that needs an e-mail books no one.
  The deprecated `inviteEmailSource` (only `"contact"`, the same as `contact.emails`) is accepted on a
  request but never returned; author `inviteEmailVariable`.
- **`durationMinutes`** — any positive duration (e.g. `15` or `30` minutes); set whatever the booked
  service needs.
- **`serviceDescription`** — a description of the service, made available to the AI Voice Agent's LLM so it knows
  what it is booking and can communicate it to the contact.
- **`calendarEventDescription`** — the description written onto the scheduled calendar event itself (may be
  customer-facing).
- **Server-managed — do not author:** `integrationType` (`google_calendar`, `outlook`, `cal_com` or
  `calendly`, resolved from the integration), `availabilityToolId`, `bookingToolId`,
  `errorCode`. Strip `errorCode` if present in an export.
- `integrationId`, `calendarId` and `eventTypeRef` are company-scoped — see [referenced-resources](./referenced-resources.md).
  A Cal.com or Calendly integration also needs that booking platform enabled for the company, or the save is
  refused.
- Booking data is exposed as `{{appointment.*}}` template variables (behavioral §6); to text a confirmation
  after an in-call booking, use a `triggerType: "booking_confirmed"` scenario (§7.1) — there is no
  customer-facing booking/calendar link.

---

## 7. `scenarios` and `guardrails`

### 7.1 `scenarios`
```jsonc
[
  {
    "enabled": true,                               // REQUIRED plain bool on every scenario
    "when": "the customer asks about their order status",
    "reply": "Let me check that for you.",
    "triggerType": "custom",                       // optional: "custom" (default) | "booking_confirmed"
    "action": "toolCall",                          // "toolCall" | "sendSms" | "hangup"; omittable, but a hangup must say so explicitly
    "toolReferenceId": "aabbccddeeff001122334455"  // REQUIRED when action == "toolCall"
  },
  {
    "enabled": true,
    "triggerType": "booking_confirmed",            // fires automatically after a successful in-call booking; omit `when` — the platform overwrites it
    "action": "sendSms",                           // REQUIRED params shape below
    "params": {
      "senderNumber": "+15555550100",              //   valid E.164, owned by the company
      "message": "You're booked for {{appointment.event_name}} on {{appointment.start_pretty}}. See you then!"
    }
  }
]
```
- **`enabled` is required** on every scenario — omit it and the save fails with `422 expected required
  property enabled to be present`. Two traps: a pre-save check **green-lights a missing `enabled`** (the
  absent key decodes to *disabled*, so it only demotes the finding to a warning) while the save then 422s
  — the bundled validator (§9) closes that gap; and a stored scenario without it is **silently inactive**
  at runtime. Always emit it.
- `triggerType` (optional) ∈ `"custom"` (default when omitted) | `"booking_confirmed"`. **`custom` requires
  a non-empty `when`** — author `when` only for custom triggers. **`booking_confirmed`** fires
  automatically after a successful in-call booking and the platform **overwrites `when`** with its own
  text (*"the booking is confirmed"*), so anything you put there is discarded — omit the key. Any other
  `triggerType` value → `422`.
- `action == "hangup"` → self-contained, and the **only** way to give the agent `end_call`. **Write it
  explicitly:** an omitted `action` leaves the scenario a plain reply, so a config whose closing scenario
  has no `action` ships an agent that cannot end a call (the validator's save-blocking `no-hangup`).
  `enabled: true` is part of the same rule — a switched-off hangup scenario grants nothing.
- `action == "toolCall"` → needs `toolReferenceId` (a company custom tool).
- `action == "sendSms"` → needs `params.senderNumber` (a company-owned number). **`params.message` is fixed
  config text** — the LLM only decides *whether* to send (it passes a logging `reason`), never writes or
  edits the body. Before sending, the body runs through a **template engine**: `{{…}}` variables resolve
  (call-placement dynamic vars, `{{caller_number}}`, `{{contact.*}}`, and — post-booking — `{{appointment.*}}`;
  full set in behavioral §6). An **unknown/unset variable resolves to an empty string** (silently deleted,
  no braces shown). **URLs must be user-supplied verbatim** — never invent one, and there is **no per-call/
  booking-link variable**. A `triggerType: "booking_confirmed"` + `sendSms` scenario is the correct way to
  send a booking-confirmation SMS.

> On a **cross-account** paste (a config from a *different* company — `companyId`/`environmentName` ≠
> target; **not** the normal case of editing your own agent, where the company matches) the dashboard **silently
> strips** `toolCall`/`sendSms` actions down to plain replies; the backend also rejects an unowned
> `senderNumber`. The generator does not emit these unless explicitly asked — see
> [generator-contract](./generator-contract.md) and [referenced-resources](./referenced-resources.md).

### 7.2 `guardrails`

**Do not emit guardrails — keep the array empty (`[]`).** They are **accepted and stored** by the config
API, but the runtime model carries **no `enabled` field**, so at runtime every stored guardrail
deserializes to `enabled=false` and is **silently skipped** — the feature is not yet honored end-to-end.
Put always-on safety rules in the `goalPrompt` `## Guardrails` prose section instead (behavioral §2.1). The
bundled validator warns (`guardrails-inert`) on any non-empty array.

Shape, for reference only — if one is ever populated, `enabled`, `when`, and `reply` are all required and
each carries the same `enabled` contract as scenarios (missing → `422` on save):
```jsonc
[ { "enabled": true, "when": "the customer uses abusive language", "reply": "I'm here to help respectfully; let's keep it civil." } ]
```

---

## 8. Export wrapper metadata (`VoiceAgentV2ExportPayload`)

A clipboard export = the v2 body **plus** two frontend-only provenance tags (do not author):
```jsonc
{ /* ...all v2 fields... */ "companyId": 12345, "environmentName": "production" }
```
- **Export-only tags — omit both keys from a generated write payload.** They are provenance for the
  clipboard, not config fields: the API ignores them (used only for cross-account-import detection, next
  bullet) and the validator tolerates them as INFO `export-tag`, never an `unknown-field` error — but a
  clean, schema-only body still carries neither (§9).
- On import, if `companyId`/`environmentName` differ from the target, the dashboard treats it as a
  **cross-account** import and strips/replaces company-scoped references (chiefly the outbound number
  IDs, and the `toolCall`/`sendSms` actions). Editing your own agent is same-company — nothing is stripped.
- **Connected mode rarely needs the clipboard flow at all:** `cloudtalk_get_voice_agent` returns the full
  config document — no export tags to strip. Always **get → modify → update**
  ([mcp-tools](./mcp-tools.md)).

**Why the outbound number IDs are `environment` (never invented):** they are environment-specific and not
portable, and **there is no "Random"** — only `1` (Automatic) is magic; every other value, including `2`, is
a literal ID the company must own. **The config save stores exactly what you send and does not auto-pick a
number**, so `1` on its own is not save-ready — it needs a real owned failover to complete it, and any
specific number id must be **real ground truth**:

- `defaultOutboundNumberId` **defaults to `1` (Automatic), exactly as the dashboard seeds it.** Setting a
  specific number instead means a real owned id — reuse the agent's current value when editing, fetch one
  (`cloudtalk_list_numbers`), or ask the user. A guessed `2` overwrites a working number and the save is
  refused **by name** (a `400`), with no self-heal.
- With Automatic (`1`), pair it with a real owned `failoverOutboundNumberId` **in both directions** —
  the save `400`s without it (there is no inbound carve-out, and nothing fills it in for you). Completing
  that failover is the FE-faithful path (connected: `cloudtalk_list_numbers`; offline: the dashboard).

The same "owned by this company" caveat applies to every
company-scoped reference (`toolReferenceId`, `agentId`, `groupId`, `knowledgeBaseIds`, `senderNumber`,
`integrationId`/`calendarId`/`eventTypeRef`) — [referenced-resources](./referenced-resources.md) covers each.

---

## 9. Validating a draft

- **Run the bundled validator before every save:**
  [`scripts/validate_config.py`](./scripts/validate_config.py) (structural + dependency rules + the
  behavioral §8 lints). It also enforces **paste-ready**: any non-schema key (including a
  `_requiredResources` block) or any placeholder/sentinel ID is an **error to fix** — the body must be
  schema-only and run as-is. Or check by hand against this doc + `fields.json` + the dependency rules
  (§3, §6, §7).
- **The platform check is the save itself.** In connected mode there is no separate validate tool: the
  write (`cloudtalk_update_voice_agent` / `cloudtalk_create_voice_agent`) validates the
  document and returns the platform's verdict — so the local validator runs first, and the write is the
  authority ([mcp-tools](./mcp-tools.md)). Offline, the dashboard's Expert-Mode save plays the same role:
  a violation comes back as a `400`/`422` with a descriptive message.
- **Omit the export tags.** When the draft came from a clipboard export, drop `companyId` and
  `environmentName` (§8) from the write payload. They are tolerated, not rejected — the validator reports
  them as INFO `export-tag` (never an `unknown-field` error) and the API ignores them (using them only for
  cross-account-import detection) — but a clean paste-ready body carries neither.
- **Unknown keys are NOT caught by the save — they are silently dropped.** The create/update save relaxes
  `additionalProperties` and drops an unknown or misspelled key (nested ones too): the field just vanishes,
  unremarked, so a typo is *lost*, not flagged. Only the `/validate` endpoint and this local validator
  reject them (`UNKNOWN_FIELD`) — which is exactly why running the validator matters, since it is the only
  thing that surfaces a typo before it is silently dropped.

---

## 10. `elevenLabsSettings` — ElevenLabs advanced tuning  (ElevenLabs-only)

Optional object exposing ElevenLabs `conversation_config` knobs. Meaningful only when the agent's
`provider` is `elevenlabs` (ignored on Deepgram). Every knob is **omit-to-let-provider-default**: leave a
field unset to accept ElevenLabs' own default, and set one **only to solve a specific problem** —
turn-taking that cuts callers off or lags, background noise/voices, mis-heard brand names, backchannel
that interrupts, or ambience. **When to reach for each, and what values to pick:** behavioral §7a-bis
(values) and §9 (when).

```jsonc
"elevenLabsSettings": {
  "speculativeTurn": true,            // start composing the reply before the caller finishes — cuts perceived latency
  "turnEagerness": "normal",          // how readily the agent takes its turn: "patient" | "normal" | "eager"
  "turnModel": "turn_v2",             // turn-detection model version: "turn_v2" | "turn_v3"
  "vad": true,                        // ignore background voices (TV, bystanders) so they don't trigger a turn
  "asrKeywords": ["CloudTalk", "VoIP"], // boost speech recognition of these niche words/phrases
  "interruptionIgnoreTerms": ["...", "..."],      // caller acknowledgements that must NOT count as an interruption (in the caller's language)
  "interruptionIgnoreTermLanguages": ["en"],      // languages the ignore-terms are matched in
  "backgroundSound": {                            // ambient bed played under the agent's speech
    "preset": "office",                           // REQUIRED when backgroundSound is present (one of 9 presets)
    "volume": 0.3,                                // optional, 0–1
    "crossfadeLoop": true                         // optional, seamlessly loop the bed
  }
}
```

- The API enforces the `turnEagerness` / `turnModel` enums **and** `backgroundSound.preset`
  (required-when-present, the 9-value enum) and `backgroundSound.volume` (range `[0,1]`); the remaining
  sub-fields' types are unchecked server-side, so `validate_config.py` holds the line — each field above
  must have exactly the shape shown. `vad` is a flag, not an object: the nested `background_voice_detection`
  form is built server-side and is never accepted as input, and a wrong type is refused with a `422`. An
  undocumented sub-field — **including a nested one** under `backgroundSound` — is rejected by the
  `/validate` endpoint and this validator (`UNKNOWN_FIELD`, recursively), while the **save silently drops
  it** (§9).
- **`interruptionIgnoreTerms`** — short caller acknowledgements/backchannel that should not be treated
  as a turn-taking interruption (in the caller's language); **`interruptionIgnoreTermLanguages`** lists
  the languages those terms are matched in. Both are lists of non-empty strings.
- **`backgroundSound`** — an ambient bed played under the agent: `preset` (**required when the object is
  present**; one of `office`, `office2`, `restaurant`, `city`, `typing`, `elevator`, `elevator2`,
  `elevator3`, `elevator4`), `volume` (optional, `0`–`1`), `crossfadeLoop` (optional bool). Omit the
  whole object, or send `null` as a read returns it for an agent without one, to play no bed.
- **`turn_v3` is safe** through this API: the ASR provider is pinned server-side to the one `turn_v3`
  needs (`scribe_realtime`) on every ElevenLabs payload — it is never yours to set.
- **Preserve-on-omit on PUT at the object level:** omit the whole object → stored settings kept; send
  it → it **replaces** the stored one (clear a sub-field by omitting it from the sent object).

---

## 11. `tone` and `verbosity` — identity presets

Two optional top-level fields that shape the agent's identity independently of `goalPrompt`. Both are
provider-agnostic (they apply whatever the agent's provider is). What to pick: behavioral §2.1.

### `tone` — how the agent should sound

A **flat `string[]`** drawn from a **fixed allowlist of exactly six labels** — **no free text**, no
nesting, no objects:

`professional`, `friendly`, `casual`, `calm`, `empathetic`, `direct`

Every element must be one of the six; anything else is rejected (error `bad-enum` at `tone[i]`).
**Duplicates are de-duplicated** on save — repeating a label does not strengthen it. Prefer one or two:
a blend expresses each preset more weakly than a single label, and only one- and two-label combinations
have been validated. `[]` or an omitted key means **unset**, which **self-heals to
`["friendly","direct"]`** server-side. Nuance beyond the six labels belongs in `goalPrompt` style
guardrails (behavioral §2.1), described as intent in the caller's language — not as quoted example lines.

### `verbosity` — how much the agent says

A single enum controlling response length — `concise` | `standard` | `thorough`:

- `concise` — the shortest useful answer.
- `standard` — balanced (the default).
- `thorough` — fuller, more detailed replies.

`""` or an omitted key means **unset**, which **self-heals to `standard`** server-side. Any other value
is rejected (`bad-enum` at `verbosity`). This is a length dial, not a substitute for the
response-guideline prose in `goalPrompt`.

---

## 12. `openaiSettings` — GPT-Live voice and reasoning  (`openai-gpt-live-1` only)

Read only when the provider the save keeps is `openai-gpt-live-1` (the one sent, else the stored one). On
another provider it is kept as sent and not read. The validator checks the `voice` / `reasoningEffort` enums
only when `provider: "openai-gpt-live-1"` is sent (with `provider` omitted it warns to pin it); shape and
unknown-key checks run on every provider.

```jsonc
"openaiSettings": {
  "voice": "cedar",          // the voice the agent speaks; default "cedar"
  "reasoningEffort": "low"   // how hard the model reasons before it replies; default "low"
}
```

- **`voice`** — one of 31: `alloy`, `ash`, `ballad`, `beacon`, `bossa`, `brise`, `cedar`, `cinder`,
  `coral`, `delta`, `echo`, `flitz`, `gleam`, `harema`, `juni`, `marin`, `meridian`, `nira`, `noeul`,
  `nuri`, `quartz`, `ripple`, `sage`, `shida`, `shimmer`, `sillage`, `stone`, `tempo`, `verse`,
  `vesper`, `willow`. A voice-library ID here is refused (`bad-enum` at `openaiSettings.voice`). Each voice
  comes with the languages its dashboard voice picker plays it in. On an agent with country tabs, a call, on
  a tab or the Default, switches only among its opening language and its voice's; an agent without tabs
  keeps the languages its `language` and `secondaryLanguages` give it, so an agent on `multi`, which cannot
  have tabs, still follows the caller (§13). English, Spanish and German:
  `alloy`, `ash`, `ballad`, `beacon`, `cedar`, `cinder`, `coral`, `delta`, `echo`, `gleam`, `marin`,
  `meridian`, `quartz`, `ripple`, `sage`, `shimmer`, `stone`, `verse`, `vesper`, `willow`. English, Spanish,
  German and Portuguese: `bossa`, `tempo`. French only: `brise`, `sillage`. German only: `flitz`, `juni`,
  `nuri`. Japanese only: `harema`, `shida`. Hindi only: `nira`. Korean only: `noeul`.
- **`reasoningEffort`** — `none` | `minimal` | `low` | `medium` | `high` | `xhigh`; anything else is
  refused (`bad-enum` at `openaiSettings.reasoningEffort`).
- No other keys: an unknown one is rejected, as in `elevenLabsSettings`.
- The top-level `voice` is ignored on GPT-Live, but a connected create still requires a library voice: send
  any one, and the spoken voice here (§4.4).
- **Preserve-on-omit at the object level:** omit the object → the stored block is kept (a create fills
  `cedar` / `low`), so an absent block says nothing about the agent's voice; send it → it replaces the
  stored one, a key left out running with its default.

---

## 13. `countryOverrides` and `languageInstructions` — country tabs

The top-level `language`, `voice`, `greeting` and `languageInstructions` are the **Default**: every call no
tab claims. A **country tab** (one entry of `countryOverrides`) gives the calls of the countries it lists
their own opening language, voice and greeting, plus language instructions. On ElevenLabs the agent stays
multilingual: a tab's call still answers in any of the agent's languages when the caller switches. On a
GPT-Live agent with tabs, a call, on a tab or the Default, switches only among its opening language and its
voice's languages (§12); `secondaryLanguages` does not widen it. On Deepgram a tab's call stays in the tab's
language; calls on the Default work as before, so on `multi` they still follow the caller. An agent without
tabs, including one whose last tab a save removed, speaks the languages its `language` and
`secondaryLanguages` give it, so a GPT-Live agent on `multi`, which cannot have tabs, still follows the
caller.

```json
"countryOverrides": [
  {
    "countries": ["DE", "AT"],
    "language": "de",
    "voice": "<voice ID that speaks German>",
    "greeting": "<the Default's greeting, written in German>",
    "languageInstructions": "<how to sound in German: formality, forms of address>"
  }
],
"languageInstructions": "<how to sound in the Default's language>"
```

**Which calls a tab gets.** The other party's phone number decides: the caller's on an inbound call, the
number called on an outbound one. The tab that lists the number's country applies; a withheld or
unrecognised number, or a country no tab lists, gets the Default. A territory with its own code is that
code, not its country's: Puerto Rico is `PR`, not `US`; Réunion and Guadeloupe are `RE` and `GP`, not `FR`;
Jersey, Guernsey and the Isle of Man are `JE`, `GG` and `IM`, not `GB`. List them in the tab when their
callers should get it. A few codes work differently. `EH` is accepted but matches no call, since Western
Sahara numbers count as Morocco, so list `MA`. Saint-Martin (`MF`), Saint-Barthélemy (`BL`) and Guadeloupe
(`GP`) share their numbers, every mobile counting as `GP` and a landline as one of the three by its range, so
list `GP`, `BL` and `MF` together for callers from any of them. `AX`, `SJ`, `CC`, `CX` and `VA` match
landlines only: their mobiles count as `FI`, `NO`, `AU`, `AU` and `IT`; on the Isle of Man (`IM`), mobiles
starting 07924 count as `GB`. Listing that neighbour covers them, but takes all of its callers too, so ask the
user. The validator warns about all of these.

| Field | Type | Required | Rule |
|---|---|---|---|
| `countries` | string[] | ✅ | 1–250 codes from the list below, uppercase (`GB`, never `gb` or `UK`). Each country in **one** tab only, across all tabs. |
| `language` | string | ✅ | The tab's opening language, never `multi`. **ElevenLabs and GPT-Live:** a language the provider serves (§4.3) that is the agent's `language` or one of its `secondaryLanguages`: add it there first. **Deepgram:** a Deepgram language (§4.3) other than `ca`, `et`, `lt`, `lv` and `th`, which the voices that speak Deepgram calls do not cover; Deepgram takes no `secondaryLanguages` (§3.7). |
| `voice` | string | ✅ | A voice ID from the library (§4.4), like the top-level `voice`. Pick one that speaks the tab's language. **GPT-Live:** a GPT-Live voice (§12), which no other provider accepts; the tab's calls switch only among the tab's language and the voice's, so pick one that speaks the tab's language and the others its callers may use. A library voice saves too, but the call then falls back to a GPT-Live voice and stays in the tab's language. |
| `greeting` | string | ❌ (always author it) | Spoken verbatim, so write it in the tab's language; `{{variables}}` allowed. Empty: an inbound call hears a generic opening in the tab's language and an outbound call starts silent. It never falls back to the Default's `greeting`. |
| `languageInstructions` | string | ❌ | Plain text, `{{variables}}` allowed. Omit it when empty. |

**Limits:** at most **25** tabs per agent, at most **250** countries per tab, and at most **2000**
characters for a tab's `greeting`, a tab's `languageInstructions` and the top-level `languageInstructions`.

**`languageInstructions` is never the goal.** `goalPrompt` says what the agent does; language instructions
say how it sounds in one language: formality, forms of address, tone, grammar. The platform scopes them to
their language: write the instructions themselves, never a lead-in naming the language. The top-level one applies to the
Default's calls and is accepted with or without tabs.

**Saving.** Both fields keep their stored value when omitted or `null`. `[]` clears every tab and `""`
clears the Default's language instructions; a sent `countryOverrides` **replaces** the stored tabs
wholesale: send every tab you keep, and a tab left out is deleted. A broken tab refuses the whole save with a `422`, at the
tab's path (`countryOverrides[1].countries[0]`):

| Code | When |
|---|---|
| `OVERRIDE_LIMIT_EXCEEDED` | more than 25 tabs (then no tab is checked), more than 250 countries in one, or a text over 2000 characters |
| `OVERRIDE_COUNTRIES_REQUIRED` | a tab with no country |
| `OVERRIDE_COUNTRY_INVALID` | a code outside the list below |
| `OVERRIDE_COUNTRY_DUPLICATE` | a country listed a second time, in the same tab or another |
| `REQUIRED_FIELD_MISSING` | an empty `language` or `voice` |
| `LANGUAGE_NOT_SUPPORTED` | `multi`, or a language the provider cannot open a tab in |
| `OVERRIDE_LANGUAGE_NOT_IN_REPERTOIRE` | ElevenLabs and GPT-Live: a tab language that is neither `language` nor in `secondaryLanguages` |
| `VOICE_NOT_FOUND` | a voice outside the library; on GPT-Live a GPT-Live voice passes too |

On ElevenLabs and Deepgram the save also **warns**, without refusing, when a tab's voice is not verified for
the tab's language (`OVERRIDE_VOICE_LANGUAGE_MISMATCH`): it may speak it with an accent or lower quality.
Pick another voice in the dashboard voice picker, or try the agent first.

**Countries** (245 codes: the ISO 3166-1 alpha-2 codes that have phone numbering, plus `AC` Ascension,
`TA` Tristan da Cunha and `XK` Kosovo):
`AC, AD, AE, AF, AG, AI, AL, AM, AO, AR, AS, AT, AU, AW, AX, AZ, BA, BB, BD, BE, BF, BG, BH, BI, BJ, BL,
  BM, BN, BO, BQ, BR, BS, BT, BW, BY, BZ, CA, CC, CD, CF, CG, CH, CI, CK, CL, CM, CN, CO, CR, CU, CV, CW,
  CX, CY, CZ, DE, DJ, DK, DM, DO, DZ, EC, EE, EG, EH, ER, ES, ET, FI, FJ, FK, FM, FO, FR, GA, GB, GD, GE,
  GF, GG, GH, GI, GL, GM, GN, GP, GQ, GR, GT, GU, GW, GY, HK, HN, HR, HT, HU, ID, IE, IL, IM, IN, IO, IQ,
  IR, IS, IT, JE, JM, JO, JP, KE, KG, KH, KI, KM, KN, KP, KR, KW, KY, KZ, LA, LB, LC, LI, LK, LR, LS, LT,
  LU, LV, LY, MA, MC, MD, ME, MF, MG, MH, MK, ML, MM, MN, MO, MP, MQ, MR, MS, MT, MU, MV, MW, MX, MY, MZ,
  NA, NC, NE, NF, NG, NI, NL, NO, NP, NR, NU, NZ, OM, PA, PE, PF, PG, PH, PK, PL, PM, PR, PS, PT, PW, PY,
  QA, RE, RO, RS, RU, RW, SA, SB, SC, SD, SE, SG, SH, SI, SJ, SK, SL, SM, SN, SO, SR, SS, ST, SV, SX, SY,
  SZ, TA, TC, TD, TG, TH, TJ, TK, TL, TM, TN, TO, TR, TT, TV, TW, TZ, UA, UG, US, UY, UZ, VA, VC, VE, VG,
  VI, VN, VU, WF, WS, XK, YE, YT, ZA, ZM, ZW`
