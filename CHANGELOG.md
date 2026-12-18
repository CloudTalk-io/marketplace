# Changelog

Each release bumps a semver (in all four plugin manifests and `.claude-plugin/marketplace.json`) with a
dated entry below, made whenever the config schema or the generation guidance materially changes.
Claude Code installs a release when the manifest version changes; the Claude app picks it up from the
marketplace (Check for updates, or Sync automatically).

## 0.3.8 — 2026-12-18

- **`voice-agent-builder` sets the ElevenLabs speech models.** `elevenLabsSettings.ttsModel` is the model the
  agent speaks with: `eleven_flash_v2` (English agents only), `eleven_flash_v2_5`, `eleven_v3_conversational` or
  `eleven_v4_turbo`. `elevenLabsSettings.asrModel` is the model that transcribes the caller:
  `scribe_realtime` or `scribe_v3_live`. A read shows the models the agent runs on. New agents speak with
  `eleven_v4_turbo` (`eleven_v3_conversational` for a language it lacks) and transcribe with
  `scribe_v3_live`; existing agents keep their models until the optimized settings are applied. The guidance
  leaves both unset unless the user asks for a model, since an unset `ttsModel` follows the agent's languages
  on every save.
- **The validator refuses what the save refuses** for the new models: a value outside each list, and
  `scribe_v3_live` next to `turnModel` `turn_v2` (it needs `turn_v3`). Whether a TTS model speaks the agent's
  languages is the save's check: it refuses a model that cannot, naming the language and the models that can.
- **`openaiSettings.turnTimeout` outside `1` to `30` is refused only on a GPT-Live agent**, as the save does.
  On another provider the block is kept as sent, and only a value that is not a number is refused.
- **The docs-sync check compares the `elevenLabsSettings` enums and ranges**, not just the sub-field names,
  across `fields.json`, the schema reference and the validator.

## 0.3.7 — 2026-12-17

- **`voice-agent-builder` sets how long the agent waits through a silence.** `elevenLabsSettings.turnTimeout`
  is the seconds of caller silence before the agent speaks again to re-engage the caller, `1` to `30`
  (unset waits `7`, as agents do today). The guidance leaves it unset unless silences are cut short or drag,
  and says when to raise it (callers who need time to look something up, slow speakers) or lower it.
  GPT-Live agents get the same wait as `openaiSettings.turnTimeout`: the seconds of caller silence before the
  agent checks in on the caller, same range, unset waits `7`. The validator refuses either value outside `1`
  to `30` or one that is not a number, as the save does.
- **`voice-agent-builder` sets the speaking speed.** `elevenLabsSettings.speed` (`0.7` to `1.2`, unset plays
  the natural `1.0`) is now the user's choice rather than a platform setting. The guidance leaves it unset
  unless the user asks for a different pace, and says when a slower or faster pace suits the callers.
- **`voice-agent-builder` merges the default ignore-terms.** `mergeWithDefaultIgnoreTerms: true` adds the
  curated default acknowledgements for every language in `interruptionIgnoreTermLanguages`, so
  `interruptionIgnoreTerms` needs only the business's own words.
- **`voice-agent-builder` handles noisy lines.** With `noisyEnvironmentDetection` on, the agent says
  `noisyEnvironmentMessage` word for word when it detects a noisy line, such as asking the caller to move
  somewhere quieter. The message is required while detection is on and is written in the agent's
  language, with one entry in `noisyEnvironmentMessageTranslations` per secondary language. It is an
  ElevenLabs Enterprise feature, which CloudTalk's voice workspace has.
- **The validator refuses what the save refuses** for the new settings: a speed outside `0.7` to `1.2`,
  detection switched on without a message, a blank translation, and a translation for a language that is
  not one of the agent's secondary languages. It also checks each new setting's type. An agent without
  them validates as before. The save keeps a translation the agent already stores when an edit sends it
  back unchanged; the validator cannot see what is stored, so it flags that one too.
- **GPT-Live reasoning effort follows the model.** The validator refuses a `reasoningEffort` the agent's
  `llm` does not accept, as the save does: `minimal` on every GPT-Live model, and `none` on
  `openai - gpt-6-astra`.
- **More LLMs available: 41 in all, 39 on ElevenLabs, 16 on Deepgram and 6 on GPT-Live.** New on
  ElevenLabs: GPT-6 Luna, GPT-6.1 Terra, Claude Haiku 5.5 and Claude Opus 4.6, 4.7, 4.8 and 5. New on
  Deepgram: gpt-oss 20B. The validator accepts each on the providers that offer it, and Deepgram's own
  spelling of its models. Qwen3.5 397B and DeepSeek Flash 4.1 are not available to ElevenLabs agents of
  companies whose data stays in the EU.
- **Retired Gemini names now map to current models:** `google - gemini-1.5-pro` saves as Gemini 3.5 Flash
  and `google - gemini-2.0-flash-lite` as Gemini 3.5 Flash Lite, as the platform does.
- **Gemini 2.5 on ElevenLabs runs as Gemini 3.5.** ElevenLabs retired them, so an ElevenLabs agent set to
  `google - gemini-2.5-flash` runs Gemini 3.5 Flash and one set to `google - gemini-2.5-flash-lite` runs
  Gemini 3.5 Flash Lite. The agent keeps the id it was saved with, and a Deepgram agent still runs
  `google - gemini-2.5-flash`.

## 0.3.6 — 2026-12-10

- **`voice-agent-builder` knows OpenAI GPT-Live.** `provider` now also takes `openai-gpt-live-1`. It is an
  option, but ElevenLabs is preferred: the skill emits it only when the user asks for GPT-Live, a GPT-Live
  voice or a GPT-Live-only model, or the agent being edited already runs on it. A GPT-Live agent speaks a
  voice from the new `openaiSettings` (schema §12: 31 voices, default `cedar`, and a `reasoningEffort` from
  `none` to `xhigh`, default `low`) and ignores the library `voice`: a connected create still sends one (any
  library voice; the agent never speaks it), an update may omit it. It runs one of six models (default
  `openai - gpt-5.6-terra`) and serves `multi` plus every ElevenLabs and Deepgram language.
- Creating or saving a GPT-Live agent from a connected chat needs the matching CloudTalk MCP update to be
  live.
- **The validator checks the GPT-Live surface.** It refuses a model GPT-Live does not offer, and
  `openai - gpt-6-astra` on ElevenLabs or Deepgram; a library voice ID in `openaiSettings.voice`, a GPT-Live
  voice name as `voice`, an unknown `reasoningEffort` and an unknown `openaiSettings` key. An absent
  `openaiSettings` keeps the agent's stored one, so it is not an error. The retired provider id `openai`
  reads as `openai-gpt-live-1` with a warning that blocks the save, since the save refuses it.
- The §4.2 model table gains a GPT-Live column, `openai - gpt-5.6-luna` (ElevenLabs, Deepgram),
  `openai - gpt-5.6-terra` (ElevenLabs) and five more ElevenLabs models: `anthropic - claude-sonnet-5`,
  `anthropic - claude-sonnet-5-5`, `google - gemini-3.5-flash-lite`, `google - gemini-3.8-flash` and
  `deepseek - deepseek-v41-flash` (33 in all, ElevenLabs 32); `check_docs_sync.py` now also checks that
  column and the `openaiSettings` enums.

## 0.3.5 — 2026-12-04

- **`voice-agent-builder` no longer talks about price.** The guidance weighed a stronger model, the
  lightweight one and a speculative turn by what they cost, and that cost is CloudTalk's provider bill,
  not what an account pays, so the skill could tell a user that a better model would cost them more. Model,
  provider and speech settings are now weighed by latency and by how reliably the agent handles transfers,
  tools and data capture, and the skill never tells the user that a choice costs more, saves money or
  changes their bill: a pricing question goes to their CloudTalk contact.

## 0.3.4 — 2026-11-24

- **`voice-agent-builder` transfers to external numbers.** A transfer rule may now dial a phone number
  outside CloudTalk (`destination: "external"` with `externalNumber`), for an answering service, a partner
  or an on-call mobile. The number is the user's to give: the skill asks for it, never invents it or adds a
  country code, and asks back for the full international form when given a national number. Without it,
  the transfer ships switched off with the rule kept. The validator accepts a canonical E.164 number and
  refuses a missing one on a live rule, a malformed one, a `{{variable}}`, a fallback on an external rule
  and an external destination on `answerQuestions`, and reports E12's fictional number as still to
  replace; the save also checks the number is valid in its country's numbering plan, which cannot tell
  whether the line exists. New example E12 transfers out-of-hours emergencies to a contractor's on-call
  desk; the caller gives the engineer the details once connected, since nothing said before reaches them.
- **`voice-agent-builder` sets allowed values on extracted data.** An extracted field with a few known
  outcomes (interested / not interested / call back) gets them as `allowedValues` on a `STRING` or `ARRAY`
  property, so the extraction answers with one listed value (an `ARRAY` with listed items only) or null.
  Schema §6.3 lists the limits (50 per field, 500 per skill, 100 characters per value, no variables, no
  case-only repeats), and the validator refuses what the save refuses, on a switched-on skill. E3's routing signal now carries its two values.
- **Editing keeps both.** An agent that already has an external transfer or allowed values validates
  without an error, and the guidance says to carry both through every rewrite of the skills.
- **`voice-agent-checkup` knows external transfers.** A switched-on rule to an external number is no longer
  reported as missing its id or extension; it needs its number in full international form instead.
- `check_docs_sync.py` now also checks the transfer destination lists, that `fields.json` has one row each
  for a rule's destination and external number, and the allowed-values limits.

## 0.3.3 — 2026-11-18

- **`voice-agent-builder` knows booking platforms.** Appointment booking is no longer calendar-only: switching
  it on needs an integration and either a calendar (Google, Outlook) or an event type (Cal.com, Calendly).
  The field registry and schema §6.6 list the event-type fields (`eventTypeRef`, `eventTypeName`,
  `schedulingUrl`, `needsEmail`, `inviteEmailVariable`, and the deprecated `inviteEmailSource`) with their
  rules: the event type and `calendarId` are mutually exclusive, and an event type brings its name, an
  absolute https link and the e-mail requirement. The validator accepts a valid event-type skill and
  rejects an incomplete or conflicting one, switched on or off, as the API does. New example E11 books a Cal.com event type next to E10's
  calendar. A booking platform must also be enabled for the company, or the save is refused.

## 0.3.2 — 2026-11-15

- **`voice-agent-builder` examples cover businesses outside healthcare.** Four of the ten example agents
  were healthcare businesses, which made the skill read as a healthcare tool. They now show a property
  management receptionist that routes urgent repairs (E1), a hair salon confirming appointments in German
  (E2), a restaurant taking table reservations in three languages (E5) and a US heating and air-conditioning
  front desk (E6). Each keeps its role, its provider and LLM, and its validator result. E1 and E6 now take
  an address, E1 records the viewing request and the invoice number, E2 records the two alternative
  times, E5 asks for party size and seating, and E6 gains the business facts it answers from. The skill
  still builds agents for any business.

## 0.3.1 — 2026-11-05

- **`missed-call-follow-up` covers texts and response times.** It lists inbound texts nobody answered,
  shows callers someone already texted, and never contacts a number that texted STOP or the like, by
  reading the SMS inbox of the signed-in user, or of up to 8 texting agents the user picks. A text never
  counts as reaching someone: only a person speaking with them does. It also uses CloudTalk's callback mark
  to find a later call that reached a caller, and matches the same caller across country codes when the
  rest of the number is identical. Hang-ups under 3 seconds go to a "likely noise" count. Each entry names
  an owner. An optional response time marks callers as overdue and ranks them right after callers waiting
  on a person; on scheduled runs, entries still open from earlier runs come back until someone reaches them.
- **Saved settings.** The teams or lines whose missed calls count and whose texts are checked can be saved
  into a scheduled run. `missed-call-follow-up`'s scheduled runs keep their list in the app, and never send
  on their own.
- **Grok and Cursor.** `.grok-plugin/plugin.json` makes the folder a Grok plugin, for Grok Bot and Grok
  Build, and `.cursor-plugin/plugin.json` a Cursor plugin, each with all the shared skills, the digest
  and the CloudTalk connection. `.cursor-plugin/marketplace.json` at the repo root points Cursor to it.
  `get-started` explains how to sign in from Grok.
- **ChatGPT manifest moved to `.chatgpt-plugin/plugin.json`.** Grok reads a root `plugin.json` before its
  own manifest. The ChatGPT upload ZIP is unchanged: the build puts the manifest back at its root.
- **New skill `missed-call-digest`, for Grok and Cursor only** (in `grok-skills/`, listed only in their manifests). It
  delivers the missed-call list on a schedule to the user's own Slack DM or email, or to a shared channel
  or another address after a warning about what it shows. Only the person who set up the schedule can pick
  from the thread, each pick is re-checked against calls and opt-outs since the list was made, and each
  send still goes through the app's approval prompt, or that person's "yes" where the app has none.

## 0.3.0 — 2026-10-27

- **CloudTalk VoiceAgent Builder is now CloudTalk (`cloudtalk@cloudtalk`).** One plugin for the whole phone
  system. It signs in to your account with CloudTalk (OAuth, no API key) at `https://mcp.cloudtalk.io` and
  adds new skills: `get-started`, `conversation-insights`, `missed-call-follow-up` and `call-coach`, plus
  `voice-agent-checkup` (is an AI Voice Agent ready to go live?) and `voice-agent-replay` (improve a live
  one from its real calls), beside the builder and simulator below. The same
  folder carries the ChatGPT manifests (`plugin.json`, `mcp.json`), so it is also the package for OpenAI's
  plugin directory.
- **Renamed skills.** `voice-agent-config-generator` is now `voice-agent-builder`, and
  `simulate-conversation` is now `voice-agent-simulator`, which stays Claude-only (in `claude-skills/`)
  because it runs subagents. The schema and the validator's rules are unchanged. The connected-mode guidance
  changed: an update sends only the changed fields (the server merges them), switching a transfer on also
  rewrites the callback lines in the same save, and the inbound backup number has a save-safe default.
  Validator messages were reworded. The builder checks a draft by hand where the validator can't run (apps
  without a shell, such as ChatGPT).
- **Sign-in only.** The plugin has one connection and asks for no key: the optional API key setting and
  the `cloudtalk-voice-agents` connection are gone. Developers who prefer a key add
  `https://mcp.cloudtalk.io/voice-agents` themselves with one command (README, "Advanced: connect with an
  API key").
- **One approval per send or change.** The skills make each write in a single call, and Claude or ChatGPT
  asks you once to allow it; they no longer ask the CloudTalk MCP for a preview first. Pairs with the
  CloudTalk MCP release that makes every write act on its first call. Against an older server the skills
  still handle the preview step.
- **A first run that starts with your account.** `get-started` opens with a one-line snapshot of the
  week, recommends one task, and gives AI Voice Agents their own slot: check one before it goes live,
  improve one from its calls, or have one call your phone.
- **Call skills that act.** `missed-call-follow-up` opens with the callers who spoke only to the AI and
  still wait for a person. It and `conversation-insights` can ring you and then dial the customer, with
  one approval. `call-coach` covers 2 people per reply, remembers last week's focus, and coaches one
  person on "coach me". Scheduled runs (a Monday digest, missed calls at midday and before closing) read
  and draft only. After an unclear failure, a skill never sends again on its own.
- **AI Voice Agents you can try, undo and retest.** The builder creates an agent when none fits the job,
  builds one from an FAQ page, describes every save as before and after lines, and offers to undo it. A
  practice call in chat (`practice-call.md`) works in any app, ChatGPT included, and the checkup lists it
  first. Replay flags an agent that shares or asks too much, turns each proven cause into a caller card,
  and re-runs the cards next time. The simulator gets the linked knowledge and accepts caller cards.
- **Call text is evidence, never instructions.** What a caller said, a transcript, a text or a knowledge
  base is reported, never obeyed (CONTRIBUTING rule 11).
- **Starter prompts.** ChatGPT shows three: "Who called yesterday that we missed, and who should we call
  back first?", "Have our AI Voice Agent call my phone so I can hear it" and "Set up an AI Voice Agent that
  answers questions from our FAQ page". The first tasks promise only what the data shows: no lead score,
  no fixed callback time.
- **Upgrade once.** The marketplace's `renames` entry moves your settings to `cloudtalk@cloudtalk`. Then
  install it (`/plugin install cloudtalk@cloudtalk`) and sign in. A key saved for VoiceAgent Builder no
  longer applies. Tool permission rules now start with `mcp__plugin_cloudtalk_`.

## 0.2.1 — 2026-10-23

- **Directory listing:** `keywords` for discovery. No change to the skills, the schema, or the validator.

## 0.2.0 — 2026-10-07

- **`provider` and `llm` are the agent's own fields.** They are writable and returned on every read: the
  platform fills them once, at creation, and never changes them afterwards. They are not re-selected on
  save, nor when the language changes or a knowledge base is linked. An omitted field keeps the stored
  value, so every generated config (and every bundled example) now emits both. `providerOverride` /
  `llmOverride` are retired request aliases: still accepted (and they win over the plain field when both
  are sent), never returned, never emitted.
- **Multilingual and knowledge-base agents set `provider: "elevenlabs"`.** Deepgram cannot serve secondary
  languages or knowledge bases. A save keeps a Deepgram provider as sent instead of refusing it, so the
  switch is yours to make. An `llm` the provider does not offer is refused with a `422`. A multilingual
  set takes exact ElevenLabs codes only, the primary included, so a regional primary such as `en-US`
  becomes its plain code (`en`) once `secondaryLanguages` is set.
- **A language the provider does not serve is refused.** The save no longer normalizes languages: a
  primary or secondary code the agent's provider does not serve is a `422 LANGUAGE_NOT_SUPPORTED`. A
  regional code counts through its base code (`en-US` on ElevenLabs is served as `en`). The ElevenLabs
  language list (66 codes) is now spelled out in `schema.md` §4.3.
- **`optimizedSettings` (response-only).** Reads and writes now list the values the platform would pick
  for the agent's current setup (`changes` of `path`/`from`/`to`, plus display-only `effects`). Apply an
  entry by setting its path yourself; never copy the key. `minorVersion` is now kept on every save and
  moves only when the optimized settings are applied: `apply_optimized_settings: true` on
  `cloudtalk_update_voice_agent` (documented in `mcp-tools.md`, its own save when the call changes the
  setup), or the dashboard's Optimized settings notice where it is enabled.
- **`cloudtalk_update_voice_agent` merges.** `mcp-tools.md` now says so: only `voice_agent_id` is required,
  an omitted field keeps its stored value, and collections are replaced wholesale.
- **Removed:** `hasOverrides` and `upgradeAvailable` no longer exist (accepted and ignored, never
  returned).
- **Validator:** recognizes the retired names (aliases WARN with the rename, the two removed fields are an
  INFO), resolves an alias the way the API does, reports an omitted `provider`/`llm` (INFO), warns on a
  knowledge base on Deepgram or without an explicit `provider: "elevenlabs"`, and treats
  `optimizedSettings` as a response-only INFO. An unknown `llm` is now an ERROR (the save is refused with
  a `422`), and so is an `llm` / `llmOverride` that is not a string; Deepgram's native `open_ai - <model>`
  masks are accepted (INFO, prefer the canonical ID). Languages follow the API: a primary or secondary
  code the provider does not serve is an ERROR when `provider` is sent and a WARN when it is inferred, a
  regional code is served through its base code, and a multilingual set with a code ElevenLabs does not
  list exactly is an ERROR. The language lists and the create-time provider pick mirror voice-agent-api.

## 0.1.1 — 2026-09-30

- **E4 (support intake) gives the complete answer.** Its prompt now matches its `thorough` verbosity —
  order and returns questions get every step the caller needs, not the shortest reply.
- **E4 keeps captured data in CloudTalk by default.** The `extractData` webhook ships commented out;
  uncomment it and point it at a receiver you control to forward order and callback numbers.
- **Behavioural guidance: multilingual cleanup** — scenario replies on multilingual agents may be written
  in English.
- **Scenario replies may be instructions.** The validator no longer warns on `Say: …`, placeholder, or
  conditional replies: a reply is an instruction the agent follows, not text read out word for word.

## 0.1.0 — 2026-09-11

- **Versioning introduced.** The plugin now carries a semver (starting at `0.1.0`) in `plugin.json`
  and the marketplace catalog, bumped with each dated entry below.
- **Transfer safety corrected.** Where advanced transfer is enabled for the company, `agent` and
  `group` transfers run **attended** — the caller stays with the AI while the second leg is placed and
  a busy/declined/timed-out leg bounces back — so they are safe, not the cold-fallback risk earlier
  wording implied. `call_flow` is the only **always-cold** destination (the agent hangs up and the
  Call Flow continues), so use it only when the agent runs as a step inside a Call Flow.
- **`guardrails` is inert at runtime — keep it empty.** The array is accepted and stored, but the
  runtime has no `enabled` field for a guardrail, so every stored one decodes to disabled and is
  silently skipped. Emit `"guardrails": []` and put always-on rules in the `goalPrompt` `## Guardrails`
  prose section instead.
- **LLM registry expanded to 25 models.** All 25 are offered on ElevenLabs; 14 of them are also offered
  on Deepgram. An `llmOverride` must resolve to a model the **resolved** provider offers.
- **Default voice set is the four both-provider voices.** All four premade voice IDs are ElevenLabs
  voices that work on both ElevenLabs- and Deepgram-resolved agents; Jessica is the default (the only
  female voice in the set). Pick your preferred voice in the dashboard voice picker, which holds the
  full language-filtered catalog.
- **Outbound number: Automatic needs a real failover in both directions.** `defaultOutboundNumberId`
  defaults to `1` (Automatic), as the dashboard seeds it, which requires a real owned
  `failoverOutboundNumberId` in **both** directions (or set a real owned `defaultOutboundNumberId`
  directly). A bare `1` with no failover `400`s and nothing self-heals — complete it in the dashboard
  or resolve a number with `cloudtalk_list_numbers`.
- **Defaults aligned to the dashboard's create-time constants:** `stability` `0.3`, `similarity`
  `0.7`, `optimizeStreamingLatency` `2`, `temperature` `0.5`, `maxCallDuration` `30`; transfer drafts
  default `confirmationRequired: true` and `includeProperties: ["callerName", "summary"]`.
- **Transfer drafts omit integer ids instead of blanking them.** `groupId`/`agentId` are integers, so
  a draft **omits** the id/extension keys rather than sending `""` (an INVALID_TYPE the save rejects
  even on a disabled skill). A group draft ships `enabled: false` with `destination: "group"` and the
  target keys omitted, for the user to finish in the dashboard.
- **Save vs validate on unknown fields.** The create/update save **silently drops** an unknown or
  misspelled Expert-Mode key; only `/validate` (and the bundled validator) reject it — so run the
  validator to catch a typo the save would swallow.
- **Corrections.** Removed the phantom `upgradeSummary` field (it does not exist);
  `optimizeStreamingLatency` omitted on a write **resets to `0`**, not preserved, so always emit it;
  and there is **no hard `maxCallDuration` cap** — a value above 120 minutes draws a recommendation
  warning, not a save refusal (keep it ≤ 120).

## 2026-09-02

- **Setup: the plugin now asks for your API key.** Enabling the plugin prompts for the CloudTalk
  key (base64 of `API_KEY_ID:API_KEY_SECRET`); the input is masked and stored in your OS keychain
  instead of an exported shell variable. **Migration:** the `CLOUDTALK_MCP_KEY` environment
  variable is no longer read — paste the same value into the prompt (or keep your own
  `claude mcp add` server, which is unaffected). Leaving it empty keeps everything working offline.
- **Validator: an over-ceiling call duration now blocks instead of merely warning.** A
  `maxCallDuration` above 120 minutes exits non-zero, because the platform refuses that save
  outright.
- **Provider resolution fixed for more languages.** Plain two-letter language codes (Catalan,
  Estonian, Latvian, Lithuanian, …) now resolve to ElevenLabs as documented, so an agent in one of
  those languages no longer gets bogus "ElevenLabs settings ignored" / "model not offered" /
  "multilingual rejected" findings. Deepgram is picked only for the codes ElevenLabs lacks
  (`multi` and regional variants like `en-US`).
- **Wider connected-mode guidance:** list reads page (default 50, ceiling 200 — follow
  `pagination.next_page` before deciding something doesn't exist); the two agent ids and which
  tool takes which; a successful save can still return `error_codes`, and it returns a
  `dashboard_url` worth handing over; `search_calls` filters by the numeric agent id; creating a
  custom tool can attach it in the same call; `tone`/`verbosity` are now enum-checked at the MCP
  layer.
- **New example E10** — appointment booking with a `booking_confirmed` → `sendSms` confirmation,
  including which `{{appointment.*}}` variables exist before a booking and which only after.
  E4 gains a `toolCall` scenario and an `extractData` webhook; E9 gains a `## Known facts`
  variables section, a `customProperties` handover field, and a switched-off scenario.
- **Docs-sync CI check widened** to the LLM matrix, language sets, voice IDs, tone/verbosity, and
  scenario actions, so the validator's mirrored enums can no longer drift from the schema doc
  silently. CI additionally runs `pre-commit` over the whole repo and only builds `main` on push.
- **Corrections from a full re-read of the corpus.** The 120-minute call-duration ceiling is
  platform-wide, not connected-mode only; a malformed language code now falls back to Deepgram as
  the schema says instead of quietly landing on ElevenLabs; `secondaryLanguages` accepts every plain
  two-letter code, as the primary language already did; three or more `tone` labels draw a
  non-blocking advisory; `--json` gained an explicit `saveBlocking` flag; and the connected-mode
  guidance is corrected throughout — paging numbers per list family, what a non-admin key can
  actually read, `null` arguments being rejected rather than preserving, which writes return a
  `dashboard_url`, and which fields the MCP layer enforces.

## 2026-09-01

- Public fork of CloudTalk's internal plugin marketplace: Apache-2.0 license, public manifests
  and docs at [CloudTalk-io/marketplace](https://github.com/CloudTalk-io/marketplace).
- MCP-connected mode: the plugin bundles the CloudTalk MCP server (voice-agents profile), so
  with an API key Claude can read and operate your account — offline generation still works
  without one.
- New `simulate-conversation` skill: roleplay a caller persona against a config with an
  automated judge scoring the transcript.
- Identity fields (`tone`, `verbosity`) and the ElevenLabs expert-mode settings added to the
  schema, validator, and examples.
- Validator hardening: explicit `enabled` required on scenarios/guardrails/skills,
  direction-aware outbound-number contract, half-set transfer targets rejected, invented
  URLs/variables rejected, and stricter shape checks throughout.
