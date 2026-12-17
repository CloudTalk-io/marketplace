# AI Voice Agent v2 — behavioral guidance (what performs well)

> Companion to [`schema.md`](./schema.md). The schema tells you what is **valid**; this doc tells
> you what **performs well**. A config can pass every validation rule and still talk over callers,
> never hang up, transfer everything, or switch language mid-call. These rules prevent that.
>
> **Scope & emit mechanics** (edit-an-existing-agent default, the reference decision tree — reuse /
> fetch / substitute / ask / omit — and the connected-mode write contract) live in
> [`generator-contract.md`](./generator-contract.md); the rules below are provider-agnostic *quality*.

**The platform mediates everything.** The config is consumed by **the platform**, which builds the
speech-provider payloads for you. ElevenLabs/Deepgram guidance here applies **only through the fields
the v2 schema exposes**; the knobs the platform pins or manages on your behalf (ElevenLabs `style`,
`speed`, TTS model, RAG `usage_mode`/chunk counts, turn timeouts, ASR provider) are **not**
user-actionable — they are not settings you own, and changing anything in the speech provider's own
console has no effect on your agent, so never point anyone there. Where the schema leaves an
`elevenLabsSettings` field unset the provider's own default applies, **and those defaults drift** — so
set a field explicitly when its value matters.

---

## 1. Mental model — how the config becomes a prompt

Everything you write is **assembled into one system prompt** at call time. There is no separate
"scenario engine" — scenarios, guardrails, skills, and language all become prompt text a single LLM
interprets. Consequences:

- **Each scenario becomes one prompt line**, `- **<when>** — <reply> → then CALL <tool>`, under a header
  telling the model to follow these instructions and rephrase naturally in its own words; guardrails
  become `**When** <when>, **then** <reply>`. Nothing sends a `reply` to text-to-speech directly: the LLM
  follows it as an instruction. So `reply` can be the line to say or an instruction for what to say or
  do, and `when` is the condition to watch for (§4.2).
- **The runtime injects a language directive** (`Communicate in <language>`; on a multilingual agent,
  respond in the caller's language). It governs what the agent says whatever language the config text is
  written in, so English config text on a non-English agent is spoken in the agent's language (§5).
- **Built-in tools become callable functions** with protocol sections (TRANSFER/HANGUP/SMS/BOOKING)
  appended.
- **`greeting` is injected** as a greet-the-caller instruction — so if `goalPrompt` *also* contains
  the greeting, the agent may say it twice.
- **`extractData` is NOT in the prompt** — it runs post-call on the transcript.

---

## 2. Prompt architecture — `goalPrompt` and `skills.custom`

### 2.1 The five prompt components

Every well-performing agent's prompt material (across `goalPrompt` + custom skills) covers all five.
Missing two or more reliably produces inconsistent behavior:

1. **Identity** — clear role and context, so tone/intent/priorities stay consistent.
2. **Style guardrails** — how it should sound: brevity, clarity, conversational behavior.
3. **Response guidelines** — handling mishearing/repetition, staying in character (no
   hallucinations), and off-topic questions without losing the task.
4. **Task flow with branching logic** — what to ask, in what order, what to do per answer.
   **One question per turn**; make decision criteria explicit so the agent never concludes (e.g.
   "qualified") without the minimum required answers.
5. **Hang-up instructions** — how/when to end cleanly, including negative paths (unqualified,
   uninterested, needs human) — paired with hangup scenarios (§4).

**Generation rule:** draft `goalPrompt` as a structured document covering 1–5 (short markdown headers
inside the prompt help the LLM). It can be substantial — a **soft target of up to ~250 words**; length
itself is not a problem. The bundled validator flags only a genuinely empty or one-line prompt as thin.

**ElevenLabs' six-block guide** (Personality, Environment, Tone, Goal, Guardrails, Tools) maps onto
the same five. Worth adopting:
- Write the task flow as a **numbered step-by-step workflow**.
- Put non-negotiable rules under one **`# Guardrails`** heading (models pay extra attention); don't
  scatter them. This is prose inside `goalPrompt` — *always-on* behavioral constraints — and it is where
  safety rules belong, because the v2 **`guardrails` array is currently inert**: the runtime has no
  `enabled` field for it, so stored guardrails deserialize to disabled and are silently skipped (they do
  not take effect end-to-end — schema §7.2). **Do not populate the `guardrails` array; keep it empty**
  and express every constant rule in this prose section instead.
- Keep instructions **short, clear, action-based**; verbose wording is an anti-pattern.
- **Repeat the 1–2 most critical rules twice** (recency-bias counter) — only those.
- Target **2–3 sentence responses** unless detail is requested.

#### `tone` and `verbosity` — the identity presets (schema §11)

Two structured knobs back the Identity/Style components; they steer the agent without prose. **Emit
either one only when the use case wants a non-default** — an unset key takes the platform default, which
is the right answer for most agents.
- **`tone`** — **one or two** labels drawn from the closed set (`professional`, `friendly`, `casual`,
  `calm`, `empathetic`, `direct`): a blend expresses each preset more weakly than a single label, and
  only one- and two-label combinations have been validated (schema §11). It is an allowlist, **not free
  text** — nuance beyond the six labels goes
  in `goalPrompt` style guardrails, described as intent in the caller's language. Unset (omitted or `[]`)
  means the platform applies `["friendly", "direct"]`.
- **`verbosity`** — `concise` for quick transactional agents (booking, confirmations), `standard` for
  the common case, `thorough` only when callers genuinely need detail. Unset (omitted or `""`) means the
  platform applies `standard`. It is a length dial, not a replacement for the Response-guidelines prose.
- These presets **complement** `goalPrompt`; keep them consistent with it rather than contradicting the
  style you already wrote there. Neither one replaces the platform's own safety and style baseline (§9).

### 2.2 Custom skills: few, substantial, behavioral

- **DO** keep custom skills to a recommended **2–4**; up to **6** is tolerated, and the validator warns
  only **above 6**. Each one a genuinely separate *capability*.
- **DON'T** create trivial skills (< 50 words) — short rules go in `goalPrompt`.
- **DON'T** exceed ~2000 words in any skill; factual content > ~500 words → a knowledge base.
- **DON'T** put URLs as knowledge sources in skill prompts (the agent can't browse) — use a URL-type
  KB. A URL is fine only as **literal text to read out or send, and only when the user supplied the exact
  URL** — copy it verbatim; never invent, guess, or shorten one. There is **no per-call/dynamic link** (no
  booking/calendar-link variable — §6).
- **DON'T** mention any business/product/URL other than the one this agent serves (copy-paste defect).
- **DO** include a grounding instruction: *"use only information from this prompt and the knowledge
  base; do not infer or add anything else."* Add channel guardrails when needed ("Only offer SMS;
  never mention WhatsApp/email").
- **DO** declare injected facts in a dedicated section ("## Contact: You are calling {{name}}…"). Each
  `{{variable}}` is substituted inline before the agent reads the prompt — an unset one collapses to an
  empty string (never visible braces, and no cue for the agent to ask). So one dropped only inside an
  example line resolves to a bare, unframed value (or nothing); the facts section is what gives the
  resolved value a role the agent can act on.

### 2.3 Prompting for custom tools (`toolCall` scenarios)

Follow the per-tool template: **when to use** (explicit triggers), **parameters** (format spec *with a
concrete example*), **usage sequence**, **error handling**. Key rules:
- Speech is spoken-style ("john at gmail dot com") but **tool parameters must stay machine-formatted**
  — without a format example the LLM passes spoken-style values.
- Before **irreversible actions** (booking, refund, sending data): state the details, get explicit
  confirmation, then call the tool.
- Define failure behavior: acknowledge, **never invent a result**, offer an alternative, escalate
  after 2 failed attempts.

---

## 3. Skills — behavioral rules per skill

**An enabled unit that isn't fully wired is dropped at call time — silently.** A `transferToHuman` rule
missing a complete target, a `sendSms` action missing its sender number or its message: the save
succeeds, nothing warns, and the capability simply isn't there while the rest of the config still behaves
as though it is. So every enabled unit gets **explicit, complete wiring**, or it ships `enabled: false`
(§9) — never enabled-and-half-filled.

### 3.1 `extractData` — post-call, passive, atomic

- **It does not steer the live conversation.** It runs **after the call, against the transcript** (a
  runtime code comment confirms extract-data is handled post-call, not injected into the prompt), so
  declaring a property does **not** make the agent ask for it. To actively *collect* a value, write the
  ask into `goalPrompt`/a custom skill **and** define the matching `extractData` property — the two
  together.
- **DO** make each property **atomic** — one fact per property; split "name and phone number".
- **DO** write `description`s as extraction instructions ("order number, digits only"), not questions.
- **DON'T** put conditional logic or `{{contact.x}}` masks in descriptions — both degrade extraction.
- **DO** have the agent **restate key facts aloud** — extraction works on the transcript.
- **DO present your proposed properties to the user** — list each with a one-line *why it's useful* and
  invite them to add or drop fields. Don't embed a data-collection schema silently; the user owns what
  gets captured.
- **DO close a property with `allowedValues` when the answer is one of a few known outcomes** — "interested
  / not interested / call back", a routing decision, a reason category — and whenever the value feeds
  routing, a report, a filter or a CFD splitter: a `STRING` then answers with exactly one listed value, an
  `ARRAY` with listed items only, and either with `null` when none fits, so a splitter or a report never
  meets a near-synonym. `STRING` or `ARRAY` only, in the user's words, a catch-all only on request
  (`schema.md` §6.3). Keep free text for names, numbers and anything open-ended.
- If extracted values drive **CFD routing**, tell the user to test extraction before going live —
  splitter mismatches silently drop calls. Listing the splitter's values in `allowedValues` removes the
  near-synonyms, not the need to test.

### 3.2 `answerQuestions` — don't default to transfer

- **DON'T** set `action: "transferToHuman"` unless the agent has a KB or substantial skills to answer
  from first — auto-transfer on every unanswered question produces excessive transfers. Prefer
  `admitUncertainty` or `offerAlternative` (the two self-contained actions, `schema.md` §6.5); reserve
  `transferToHuman` for explicit transfer intents — with a real id + extension for a direct agent/group
  target; `call_flow` (CFD-embedded only) needs neither (§3.4).
- **`action` sets a global conversation style, not this skill's local behavior.** It shapes how the agent
  carries itself whenever it is short of an answer *anywhere* in the call — not only inside the
  answer-questions block. Pick it for the whole conversation: `admitUncertainty` reads as careful,
  `offerAlternative` as helpful-and-redirecting, `transferToHuman` as escalation-first.

### 3.3 `takeMessage` — inbound only

- **DON'T** enable on an outbound agent — the agent initiated the call.
- **Present-but-disabled renders differently from absent.** `takeMessage` with `enabled: false` puts an
  explicit *cannot take messages* instruction in the prompt, so the agent will state that limitation when
  a caller asks; leaving the skill out entirely says nothing, and the agent handles the request from its
  general instructions. Emit the disabled skill **only when you want that refusal spoken** — otherwise
  omit the key.

### 3.4 `transferToHuman` — specific conditions, right destination

- **DO** write each `condition` as a **specific, enumerable trigger** under **120 characters** ("caller
  asks about billing or invoices") — past 120 the validator warns. Vague conditions ("anything the agent
  can't handle") fire constantly.
- **The destinations, in order of use:**
  - `group` / `agent` — the **default**: a live in-call transfer to a real target (`reference` —
    [referenced-resources](./referenced-resources.md)). Needs **both** the id and the extension.
    Where advanced transfer is enabled for the company these run **attended**: the second leg is placed
    while the caller stays with the AI, and on busy, decline, timeout, or a dropped leg the AI announces
    the failure and **resumes the conversation** — the caller is not stranded. Where it is not enabled
    they fall back to a **cold** transfer with no resume. **Prefer `group`**: more targets can answer
    before an attended transfer has to fall back, and a lone unavailable agent is a cold drop for any
    company not on advanced transfer.
  - `call_flow` — **only when the agent runs as a step inside a Call Flow** (the user says so or asks for
    it). The agent hangs up and the flow routes next; for a standalone agent it is just a hangup. In a
    CFD-embedded agent, expressing transfer intent this way — or as plain `action: "hangup"` scenarios —
    is **correct and intended**; give the CFD a routing signal via an `extractData` property. **Inbound**
    only (no flow to return to on outbound).
  - `external` — **only when the user asks to transfer to a phone number outside CloudTalk** (an
    answering service, a partner, an on-call engineer's mobile) and gives the number. It dials
    `externalNumber`, attended where advanced transfer is enabled like `agent`/`group`. The number is the
    user's: never invent it or complete it with a guessed country code; a national number gets one
    question back for the full international form (`schema.md` §6.1). Colleagues who use CloudTalk stay a
    `group`/`agent` rule — they get the caller's details on screen, an outside number does not. When the
    user wants the transfer but can't give the number yet, ship the skill off with the rule kept and the
    number omitted, exactly like a group draft.
- **No real target? Ship the skill off as a draft.** The default is to **scaffold the group**:
  `enabled: false` with a rule carrying `destination: "group"` and the id/extension keys **omitted**
  (`groupId`/`groupExtension` absent — never blanked to `""`, an INVALID_TYPE on the integer id) — the group
  intent stays visible and the user completes the destination in the dashboard (a group's extension can't be
  read programmatically, so the target is theirs to finish).
  When there is no group in mind at all, `enabled: false` + `rules: []` is the other draft shape. Both save
  cleanly, the dashboard shows the skill as *"Requires configuration,"* and you tell the user in plain,
  user-facing terms: *"the transfer is in place but switched off; tell me which team should take the calls
  and its extension, and I'll switch it on and change the callback lines to a handoff in one save"* (or
  they switch it on in the dashboard, then have you change the instructions), never in DB terms like "add
  a group extension." Keep the prompt honest while it's off: the agent offers a **callback**, not
  a handoff it can't perform — a promise it can't keep is the defect the config would otherwise ship. The
  save that switches it on rewrites those callback lines to offer the handoff: instructions that still
  refuse handoffs under a live transfer are the same defect, reversed. Never
  guess an id/extension for a live rule: nothing validates them, so a wrong one fails only mid-call — where
  advanced transfer is enabled the AI announces the failure and resumes, but on a cold fallback the caller
  is dropped.
- ElevenLabs agents add an ask-before-transfer step when `confirmationRequired: true` — the scaffold
  defaults it to `true` (the dashboard's create-time default), so the agent announces the handoff before
  moving the caller; leave it off only where speed matters more than the announcement, such as a pure
  routing or triage line.

---

## 4. Scenarios, hangup, and call duration

### 4.1 The agent MUST be given a way to end calls

The v2 API has **no `hangup` field** — ending calls is expressed only through a scenario carrying an
**explicit `action: "hangup"` *and* `enabled: true`**. Both halves count: an omitted `action` is a plain
reply, not a hangup, and a hangup scenario shipped switched off — or missing its `enabled` key, which
decodes to disabled — grants nothing. The runtime exposes `end_call` only when at least one such
scenario exists; otherwise it injects *"You are unable to end the call yourself."* An agent with no
enabled hangup scenario cannot end a call.

**Generation rule:** always include hangup scenarios for at least:
- (a) **normal completion**; (b) **prolonged silence / unresponsive caller**; (c) **voicemail
  detection** for outbound — written as **positive instructions** ("leave this message, then end the
  call"), not negatives ("DO NOT say you'll leave a voicemail").

Platform facts: the agent **cannot navigate IVR menus** (detection only, no DTMF) and **cannot
measure silence duration** ("hang up after 30s of silence" is not implementable). A 30-second *audio*
inactivity disconnect exists but is a transport safety net, not graceful ending.

### 4.2 Scenario `reply` and `when` = instructions, not quoted text

- **`reply`** is what the agent should say or do when the scenario fires: the line itself, or an
  instruction for what to say or do. It is not spoken word for word; the LLM follows it and phrases it
  naturally. **`when`** is the condition the model watches for.
- **Language.** `reply` and `when` are not quoted word for word: the agent speaks its configured
  `language` (or the caller's, on a multilingual agent) whatever language they are written in, so English
  is fine for any agent — no need to translate them or to leave `reply` empty. Phrasing them in the
  agent's language is an optional preference for a single-language agent.

### 4.3 One owner per behavior

- **DON'T** handle the same trigger in both `goalPrompt` and a scenario with different outcomes.
- **DON'T** create a call-start scenario (`when: "the call is picked up"`) alongside a non-empty
  `greeting` — it can override the greeting and stop the goal flow.
- **DON'T** repeat the `greeting` text in `goalPrompt` — the runtime already injects it (double-say).
- **DON'T** give contradictory capability statements across skills.

### 4.4 `maxCallDuration` — a generous safety cap, not a conversation timer

A **hard ceiling in minutes**: when reached the call is **cut off mid-conversation** (on ElevenLabs it
is passed as the conversation's max duration; `value × 60` seconds). It is the **last line of defense**
when hangup/silence handling fails — **not** the graceful length control (that's your hangup scenarios
and prompt). So set it with **generous headroom above the expected call length** — too tight and it
truncates a legitimate call.
- The platform **requires** the field and applies **no default of its own** (there is no "240"); if you
  omit it the dashboard fills **30**. Always emit it deliberately.
- **Inbound** (receptionist, intake): **~20–30 min**. **Outbound** (cold call, confirmation, survey):
  **~10–15 min** (headroom over the ~2–3 min a short call actually takes).
- **The documented edges the validator warns at:** **≤ 2 min** is too tight (it truncates legitimate
  calls), **> 30 min on an outbound** agent and **> 60 min on an inbound** one are more headroom than any
  real call needs. The recommendations above sit comfortably inside all three. **There is no hard API cap**,
  but keep it **≤ 120**: a value above that is a recommendation warning, not a save refusal — a ceiling that
  high is a safety net nobody needs.
- Only set a **tight** cap (e.g. 3–5 min) when the user explicitly wants calls hard-stopped at that
  length and accepts that a longer legitimate call will be cut off.

---

## 5. Language consistency

- **Defaulting the `language` field.** When the user does not specify the agent's language and states no
  caller-language requirement, default `language` to the language the user is writing in during setup,
  resolved to a supported code (`schema.md` §4.3); the `provider` you set then follows `schema.md` §5.
  Name it as an overridable default the user can change in one word. If the setup conversation's language
  is not a supported agent language, fall back to a supported one and say so. It sets the language the
  agent speaks and the `greeting` is written in; it is a default, not a new field.
- **Config text may be written in English.** The runtime instructs the agent to speak its configured
  `language` (`Communicate in <language>`), so `goalPrompt`, custom skills, and scenario/guardrail
  `reply` and `when` written in English are honored in the agent's language: a Spanish agent instructed in
  English speaks Spanish. Writing them in the agent's language is a fine preference, not a requirement
  (`examples/E2` keeps its German agent's `when` in German). Write the `greeting` in the agent's
  language: it is the opening line callers hear.
- For **multilingual** (ElevenLabs + `secondaryLanguages`), the runtime tells the agent to detect and
  answer in the caller's language, so the config text needs no per-language copies.
- When callers' language follows their **country** (one number serves several markets), use **country
  tabs** on one agent (below). When the languages need different jobs, not just different words, prefer
  **one agent per language**.

### Country tabs — `countryOverrides` (schema §13)

A tab gives the calls from the countries it lists their own **opening language, voice and greeting**, plus
**language instructions**; every other call gets the Default (the top-level `language`, `voice`, `greeting`
and `languageInstructions`). The agent stays the same agent: one `goalPrompt`, the same skills and
scenarios. On ElevenLabs it still switches to any of its languages mid-call; on a GPT-Live agent with tabs a
call, on a tab or the Default, switches only among its opening language and the languages of its voice
(schema §12), whatever `secondaryLanguages` holds. An agent without tabs keeps the languages its `language`
and `secondaryLanguages` give it, so a GPT-Live agent on `multi`, which cannot have tabs, still follows the
caller.

- **Suggest tabs** when the business serves callers from several countries on one number and their first words
  should be in their own language: a cross-border shop, a hotel with guests from neighbouring countries, a
  support line for several markets. Don't suggest them for a single-country agent, or when the caller's
  language does not follow their country (then plain `secondaryLanguages` on ElevenLabs does the job).
- **The countries are the user's to give** — the markets they serve. Ask which countries, and which
  language each should get, in the intake batch; never assume a language from a country that has several.
  Callers from a territory with its own code (schema §13) need it listed too; list `MA` for Western Sahara,
  whose own `EH` matches no call, and `GP`, `BL` and `MF` together for Guadeloupe, Saint-Barthélemy or
  Saint-Martin. For Åland, Svalbard, the Cocos or Christmas Islands and Vatican City the code matches
  landlines only, their mobiles counting as `FI`, `NO`, `AU` or `IT`, and some Isle of Man mobiles count as
  `GB`: ask the user whether that neighbour's callers may join the tab.
- **Language.** On ElevenLabs and GPT-Live every tab language must already be the agent's `language` or in
  its `secondaryLanguages`: add it there in the same config. On Deepgram the tab opens in its own language
  without `secondaryLanguages` (the tab's call stays in that language), and a few languages are out
  (schema §13). A GPT-Live agent whose `language` is `multi` cannot have tabs until it gets a concrete
  language: `multi` stands alone, so the tab's language cannot join `secondaryLanguages`.
- **Greeting.** Write each tab's `greeting` yourself: the Default's greeting, said in the tab's language,
  with the same business name and the same offer — never new content, and never left empty (an empty one
  does not fall back to the Default's). The greeting is spoken verbatim, so it is the one text that must be
  in the tab's language.
- **Voice.** A voice that speaks the tab's language natively sounds best; on ElevenLabs and Deepgram the save
  only warns when the voice is not verified for it. On GPT-Live give the tab a GPT-Live voice (schema §12), as
  the agent has, one that speaks the tab's language and the others its callers may switch to: the call
  switches only among those. A library voice saves too, but the call then falls back to a GPT-Live voice and
  stays in the tab's language. Keep the persona the prompt names: if `goalPrompt` gives the agent a name, pick
  a voice that fits it in every tab. Advise the user to choose each tab's voice in the dashboard voice picker,
  as for the Default.
- **Language instructions** (`languageInstructions`, per tab and top-level) say **how to sound in that
  language**: formality, how to address people, tone, grammar points. Never the task, the facts or the
  flow: those stay in `goalPrompt`, written once. Write them as instructions, not as sample lines, and
  never scope them to the language yourself: the platform does. Author them only when the language needs
  something the prompt does not already say; omit the key otherwise.
- **Editing an agent with tabs:** when the save changes the tabs, or in a full document (offline or a create),
  send every stored tab back unless the user asked to remove it (a sent list replaces the stored one, so a tab
  left out is deleted). When a save changes `provider`, `language`, `secondaryLanguages` or the Default
  `greeting`, re-check every stored tab and send the updated list in the same save (`generator-contract.md`
  *Connected mode*). A connected update that leaves all of these alone omits `countryOverrides`, which keeps
  the stored tabs.

---

## 6. Direction-specific rules

### Inbound
- `startSpeakingFirst: true` (enforced) **paired with a concrete non-empty `greeting`** — the two always
  travel together. `true` with an empty greeting doesn't open on silence, but it does fall back to a
  generic default line that names no business; never ship that as the opener.
- Cover business-hours/identity questions via KB or skills before enabling
  `answerQuestions → transferToHuman` (§3.2).
- **After-hours:** use **two agents** routed by the CFD time condition, not time-based scenario logic.

### Outbound
- **DO** set `startSpeakingFirst: true` + non-empty identifying `greeting` — the agent is the caller;
  waiting for the callee opens with dead air. **The two go together:** `startSpeakingFirst: true` **and**
  a concrete greeting. `false` with an empty greeting is the trap — the call connects to silence and the
  person on the other end hangs up before the agent has said anything.
- Greeting should identify the business **by its real name** and the reason for calling immediately
  (compliance + answer-machine). If you don't know the name, **ask the user** — it's ground truth
  (`SKILL.md` step 1), never coined from the use case — or, only if they want a template, use a clearly-marked placeholder (`[Company Name]`)
  and say so. **Never** ship a nameless opener ("…calling from a company that sells air conditioning"):
  it is unrealistic, non-compliant, and the most visible tell of an auto-generated config. A good greeting
  names a real business and reads like a person would actually say it aloud.
- Include a **voicemail-detection hangup scenario** (§4.1) and a short `maxCallDuration` (§4.4).
- `takeMessage` off (§3.3).

### Outbound dynamic variables (`{{…}}`)

> The full variable reference — every family the platform resolves, when, and with what — is
> [`variables.md`](./variables.md). This section covers the outbound authoring rules only.

Outbound personalization values — the callee's name, appointment date/time, order number, etc. — are
**not auto-injected**. They arrive as **`call_properties`** set by whatever triggers the call (a campaign,
the public API, or a Call Flow), and the runtime substitutes them into the prompt at call time. So when an
outbound agent personalizes:

- **Declare every `{{variable}}` in a dedicated facts section** of `goalPrompt` (§2.2) — e.g.
  `## Contact\nYou are calling {{customer_name}} about the appointment on {{appointment_date}}.` A variable
  is substituted inline before the agent reads the prompt, so one dropped only inside an example line has no
  framing — and if it's unset it collapses to an empty string (see next point), never surfacing as braces or
  a cue to ask. (See `examples/E2`.)
- **The user must wire matching `call_properties` keys at the trigger** — the names must match exactly. Say
  this plainly in your output: the config alone cannot supply the values. An **unset/unknown variable
  resolves to an empty string** — silently deleted, no error, no visible braces (this holds **everywhere**
  the engine runs: `goalPrompt`, `greeting`, `sendSms` message). So **declare only variables the trigger
  will actually supply**, and **never rely on an undeclared variable being visible as a cue** — it vanishes,
  leaving a broken line (e.g. `calling about ` with nothing after).
- The platform **does** auto-inject the current date/time in UTC (§7c) — but **not** contact/campaign data.

(Inbound agents rarely need this — they have no pre-call context beyond the caller's number.)

### Template variables — the same substitution runs on `goalPrompt`, `greeting`, and `sendSms` messages

One `{{…}}` template engine resolves variables in **all three** places. The resolvable sets:

- **Call-placement dynamic variables** — any key the caller passes when placing an outbound call (above).
- **`{{caller_number}}`** — the caller's number.
- **`{{contact.*}}`** — CRM contact fields (`{{contact.name}}`, `{{contact.company}}`, emails, …) plus
  `{{contact.custom.<title>}}` for a custom field.
- **`{{appointment.*}}`** — from the `appointmentBooking` skill. Known from config even before booking:
  `{{appointment.event_name}}`, `{{appointment.service_description}}`, `{{appointment.duration_minutes}}`.
  Filled once a booking succeeds in-call: `{{appointment.start}}`, `{{appointment.start_pretty}}`,
  `{{appointment.end}}`, `{{appointment.event_id}}`, `{{appointment.caller_name}}`, `{{appointment.reason}}`.

An **unknown/unset variable resolves to an empty string** (no error, no braces) — so never invent a
`{{placeholder}}` hoping the platform fills it, and **never inject a URL as a variable**: URLs must be
**user-supplied literal text, copied verbatim** (no per-call/booking-link variable exists).

### Booking confirmation by SMS — the one supported recipe

To text a customer after they book **during the call**: a scenario with `triggerType: "booking_confirmed"`
+ `action: "sendSms"`, whose `params.message` uses real `{{appointment.*}}` variables (e.g. *"You're booked
for {{appointment.event_name}} on {{appointment.start_pretty}}."*). It fires automatically once the booking
succeeds; `when` may be omitted (the API auto-fills it). Needs a company-owned `senderNumber` (reference
tier — `referenced-resources.md`). What this **cannot** do:

- **No booking/calendar link** — there is no such variable; the calendar event link is discarded by the
  runtime. Offer a **static user-provided URL** (the company's public booking page, verbatim) if they want a
  link at all.
- **No email invite**, and the event is **not added to the customer's calendar** — the booked event lands
  only in the company's connected calendar (Google Calendar or Outlook), with no attendees. This describes a
  calendar booking; for a Cal.com or Calendly event type the platform's invite takes the caller's e-mail from
  `inviteEmailVariable`, and still no `{{appointment.*}}` variable carries a link.

---

## 7. Knowledge bases vs. prompts

- **DO** move factual/reference content (FAQ answers, product details, changing policies/hours) into a
  **knowledge base**; keep skills/goal focused on *behavior*. Threshold: > ~500 words → KB.
- KBs are **referenced company resources** — a config only references existing `ACTIVE` KBs; the user
  creates them first ([referenced-resources](./referenced-resources.md)).
- A KB needs **ElevenLabs** (Deepgram cannot serve it) and marks the agent "complex", so the platform's
  own LLM pick is Haiku 4.5. Linking one never changes the stored `provider`/`llm` — set
  `provider: "elevenlabs"` in the same config (`schema.md` §5). The exception is GPT-Live: an agent on
  `openai-gpt-live-1` keeps its KBs and stays there, but reads a KB only as inline text.
- **ElevenLabs serves KBs through RAG** (long docs; retrieved chunks appended each turn). Text-only,
  simple layout.
- **Tiny KBs (~a screenful) are better as a custom skill** (lower latency).
- ElevenLabs RAG: ~250 ms/turn added latency; ~20 chunks/turn; **URL KBs scrape one page only**.

### 7a-bis. ElevenLabs numeric settings — what values to pick

Voice fields (`stability`/`similarity`/`optimizeStreamingLatency`) and `elevenLabsSettings` take
effect **only when `provider` is ElevenLabs**. *When* to reach for each `elevenLabsSettings`
knob at all — and its preserve/replace mechanics on an update — is §9.

**The three voice numbers are authoring-set and pass straight through to ElevenLabs — the API applies no
default and does NOT backfill them.** `stability` and `similarity` are **required** (omitting either fails
the save); omitting `optimizeStreamingLatency` on a write **resets it to 0** rather than preserving it. So
always emit all three deliberately, at the baselines below. This is the **opposite** of `elevenLabsSettings`,
where an omitted knob simply lets the provider's own default apply.

| Field | Recommendation |
|---|---|
| `stability` | **0.3 baseline** (a single hardcoded constant, not derived from the voice). 0.30–0.50 = dynamic but may sound unstable; 0.60–0.85 = consistent but can go monotone. Raise to 0.7–0.8 for non-English agents or pitch drift. Too low → mispronunciations. |
| `similarity` | **0.7 baseline.** Raise to ~0.8 to fix mumbling; very high distorts + adds latency. |
| `temperature` | **0.5 baseline.** Highly structured/deterministic flows may go lower (~0.1–0.3); up to **0.7** for a deliberately conversational agent. **Above 0.7 the validator warns:** phrasing drifts and instruction-following degrades, which shows up first on the steps that matter (transfers, data capture). |
| `optimizeStreamingLatency` | **2 baseline** for realtime. **Never 4** — level 4 disables the TTS text normalizer (numbers/dates mispronounced; defeats §7c). |
| `elevenLabsSettings.turnEagerness` | `normal` default. `patient` for **data-collection/forms** (numbers/emails/spelling) so the agent doesn't cut callers off; `eager` for **snappy Q&A** / short-turn support. |
| `elevenLabsSettings.speculativeTurn` | Cuts perceived latency by drafting the reply before the caller has finished (the draft is dropped when they keep talking); carries a **small risk on interruption-heavy calls**. Leave unset to accept the provider default. |
| `elevenLabsSettings.asrKeywords` | Niche brand/product/person names the STT mishears. Short terms (~50 keyterms ≤20 chars). Pair with the canonical-name list in the prompt (§7c). |
| `elevenLabsSettings.turnModel` | `turn_v3` is safe through the platform (the ASR model is pinned for you); it is also the provider's own default. |
| `elevenLabsSettings.vad` | `vad.background_voice_detection` — filters background **voices** (TV, bystanders). Enable for consumer/home calls; leave unset for quiet office. |
| `elevenLabsSettings.interruptionIgnoreTerms` | Short caller acknowledgements/backchannel (in the caller's language) that shouldn't cut the agent off mid-sentence. Use when the agent gives longer explanations and callers tend to interject brief affirmations. |
| `elevenLabsSettings.interruptionIgnoreTermLanguages` | The languages the ignore-terms are matched in — set alongside `interruptionIgnoreTerms`, especially on multilingual agents. |
| `elevenLabsSettings.backgroundSound` | Ambient bed under the agent (`preset` required when present; `volume` 0–1; `crossfadeLoop`). Use only when a subtle environment adds realism; keep `volume` low (~0.1–0.3) so it never masks speech. Omit for a clean line. |

### 7b. Model, provider & latency

How the platform would pick provider and model, and what a "trivial" agent gives up. **When** to depart
from those picks — and what each departure trades — is §9.

- **Model floor** (`schema.md` §5): `llm` is the agent's stored model — filled at creation, never
  re-selected — so an omitted `llm` keeps whatever the agent (often a blank shell) got, and for a
  **trivial** ElevenLabs agent the platform's pick is lightweight `qwen - qwen36-35b-a3b` ("trivial" = no
  KB, no secondary langs, <1 tool, <3 transfer rules, <3 scenarios, goalPrompt < 1500 chars). The **tool
  count sums enabled `skills.custom` entries and scenarios with `action == "toolCall"`** — either kind on
  its own counts toward "≥1 custom tool". Always emit `llm`; on any agent doing real work (transfers, data
  capture) set `"anthropic - claude-haiku-4-5"` on ElevenLabs and Deepgram (`"openai - gpt-5.6-terra"`, the
  GPT-Live default, on GPT-Live). Small/nano-class models fail at
  transfers/tools/name-capture. Don't move such an agent down to the lightweight model — `optimizedSettings`
  may list Qwen afterwards; that is the platform's lighter default, not a fix.
- **No price talk.** Model, provider and speech settings are weighed by latency and by how reliably the
  agent handles transfers, tools and data capture, never by price. Never tell the user that a choice costs
  more, saves money, uses more tokens or changes their bill, and never claim the opposite either: what an
  account pays is not documented here. A pricing question goes to their CloudTalk contact.
- **Provider fit:** language-based — plain langs → `elevenlabs`; Deepgram-exclusive codes → `deepgram`;
  a non-empty `secondaryLanguages` or a KB → `elevenlabs`. Always emit `provider`; choose `deepgram` on a plain
  language only for a single-language, no-KB agent where latency matters (E4). **Multilingual:** whenever
  `secondaryLanguages` is non-empty, `provider` **must** be `"elevenlabs"` (unless the agent is on GPT-Live, or
  asked to be, and GPT-Live serves every code: it keeps `"openai-gpt-live-1"`) — a save keeps the stored provider
  when none is sent, and Deepgram cannot serve secondary languages (it saves, then fails the caller).
  There are **two distinct multilingual mechanisms**: ElevenLabs via `secondaryLanguages` (the default for
  any multilingual agent), and Deepgram via the single language code `multi` (not on ElevenLabs; on
  Deepgram it switches the listen model to `nova-3`, and GPT-Live takes it too). **Never route a
  multilingual request to Deepgram on your own** —
  emit `multi` only when the user explicitly asks for Deepgram multilingual, and then with
  `provider: "deepgram"` (schema §4.3/§5). GPT-Live (`openai-gpt-live-1`) only when the user asks for
  GPT-Live, a GPT-Live voice or a GPT-Live-only model, or the agent being edited already runs on it; otherwise
  the provider fit above (schema §5).
- **Latency levers** (by impact): shorten `goalPrompt`; instruct **short sentences, especially the
  first of each turn**; convert small KBs to skills; only then a smaller LLM. 1–2 s/turn normal,
  < 3 s acceptable — don't promise less.

### 7c. Speech & TTS formatting (put in `goalPrompt` style guardrails)

- Numbers as **words**; phone/order/reference numbers in **3–4 digit blocks**.
- Dates/times in **word form in the agent's language**; spell abbreviations as letters.
- The platform **auto-injects current date/time (UTC)** — don't add timezone arithmetic; state the
  business's timezone as a plain fact if local time matters.
- For niche names the STT mishears: include a **canonical-name list** in the prompt and, on
  ElevenLabs, mirror in `asrKeywords`. On **Deepgram** the prompt list is the *only* lever.
- Barge-in is **not prompt-controllable** (platform turn-taking); the prompt can only tell the agent
  to yield gracefully when interrupted.

---

## 8. Generation self-check (condensed)

Run a generated config against this before presenting it:

| # | Check |
|---|---|
| 1 | `goalPrompt` covers all 5 components (identity, style, response guidelines, task flow, ending) |
| 1b | Task flow asks **one question per turn** with explicit decision criteria |
| 2 | Custom skills in the recommended **2–4** band (6 tolerated, validator warns above 6); none < 50 or > 2000 words; no knowledge-source URLs in skills |
| 3 | Factual content > ~500 words moved to KB (referenced; user told to create) |
| 4 | Every `extractData` property atomic; active collection instructed, not assumed; a property with a few known outcomes carries them as `allowedValues` (`STRING`/`ARRAY`, within the §6.3 limits), and a stored list is kept |
| 5 | `answerQuestions` doesn't auto-transfer without KB/skills to try first |
| 6 | `takeMessage` not enabled on outbound |
| 7 | Transfer conditions specific, **< 120 chars**, no "anything/everything"; each **enabled** direct target carries **both** its id and extension, or the skill ships `enabled: false` as a draft — a scaffolded group rule with the id/extension **omitted** (never blanked to `""`), or `rules: []` — with the prompt offering a **callback** instead of a handoff (§3.4); a **switched-on** transfer's prompt offers the handoff and never says it can't connect callers; every **enabled** `external` rule carries a number the user gave, in canonical E.164; a switched-off draft may omit the number (never blank it to `""`), and a stored one is kept verbatim |
| 8 | Hangup scenarios present with an **explicit `action: "hangup"` and `enabled: true`** (an omitted action is a plain reply, and a switched-off scenario grants nothing): normal end + silence (+ voicemail if outbound) |
| 9 | Every scenario without a `hangup`/`sendSms` action has a `reply`: the line to say or an instruction, not spoken word for word, in any language (§4.2) |
| 10 | No behavior owned twice (greeting duplication, silence handling, conflicting rules) |
| 11 | No call-start scenario competing with `greeting` |
| 12 | `maxCallDuration` set with generous headroom (hard cap that truncates the call): ~10–15 min outbound / ~20–30 min inbound; never omit (the dashboard fills 30) (§4.4) |
| 13 | Outbound: `startSpeakingFirst: true` + non-empty identifying `greeting` |
| 14 | Single consistent business identity throughout |
| 15 | `greeting` written in the configured `language` (it is spoken as written); other config text may be in English (§5) |
| 16 | No nano/lite-class LLM on agents with transfers/tools/booking/data capture (§7b) |
| 17 | Speech formatting rules present (numbers as words, digit blocks, dates in words — §7c) |
| 18 | Grounding instruction present; injected `{{variables}}` declared as facts |
| 19 | No IVR-navigation or silence-timer instructions (not supported) |
| 20 | Numeric settings per §7a-bis (esp. `optimizeStreamingLatency` ≠ 4; `temperature` 0.5 baseline — ~0.1–0.3 for highly structured flows, never above 0.7; `turnEagerness: patient` for data collection) |
| 21 | Custom-tool prompts follow when/params(+format example)/usage/error-handling; confirmation before irreversible actions |
| 22 | **Self-contained unless a `reference` was explicitly requested**; outbound number completed — `defaultOutboundNumberId` defaults to `1` (Automatic, as the dashboard seeds it) with a real owned `failoverOutboundNumberId` in both directions, or a real owned `defaultOutboundNumberId` set directly (reused, fetched, or asked). Never guessed (a guessed `2` included), never `null`; a bare `1` with no failover `400`s (`generator-contract.md`) |
| 23 | `greeting` names the **real business** — **ask** for the name (it is ground truth, never coined from the use case); a clearly-marked `[placeholder]` is allowed **only** when the user explicitly wants a template. Reads like a person would say it — never a nameless/awkward opener (§6) |
| 24 | **Prose coherence:** every prose field (`greeting`, `goalPrompt`, skills, replies) re-read: grammatical, complete, no garbled or truncated text |
| 25 | `extractData` properties **presented to the user with a one-line rationale** and open to edit — not silently embedded (§3.1) |
| 26 | **Save-ready:** schema-only JSON — no `_requiredResources`, no placeholder/sentinel IDs, no forbidden fields — saves cleanly **and** runs as-is, reusing the agent's existing setup (`generator-contract.md`) |
| 27 | **Outbound `startSpeakingFirst` is a deliberate choice**, not a leftover default: `true` with a concrete identifying `greeting`, unless the user asked for an agent that waits (§6) |
| 28 | `tone`/`verbosity` emitted **only when the use case wants a non-default**, every label from the closed set — otherwise the keys are absent and the platform default applies (§2.1) |
| 29 | `dialTime` (outbound only) is `0` or **≤ 90 s** — 91–120 passes validation but the call is refused when it's dispatched (§9) |
| 30 | **Connected:** the update was built on a **fresh `cloudtalk_get_voice_agent` read in this turn**, not assembled from the conversation, and sends only the changed fields, each changed collection or `elevenLabsSettings` in full (`generator-contract.md` *Connected mode*) |
| 31 | **Country tabs** (when present, §5): countries the user gave, uppercase and each in one tab; each tab's `language` is in the agent's languages (ElevenLabs and GPT-Live); each `greeting` is the Default's greeting in the tab's language with the same business name; each voice speaks the tab's language and fits the persona (a GPT-Live voice on GPT-Live); `languageInstructions` cover only how to sound, never the task; on an edit that changes the tabs, or in a full document (offline or a create), every stored tab sent back except one the user asked to remove, and a connected update that leaves the tabs alone omits `countryOverrides` |

---

## 9. Overriding the platform's choices

The platform has its own picks for provider, model, and most speech-side tuning, derived from `language`
and the shape of the agent (§7b). `provider` and `llm` are the agent's **own stored values** — always emit
them, chosen with `schema.md` §5 — and every value you emit **stays as written**: nothing re-evaluates it
on a later save, and a later edit keeps it unless that edit sends a new one. So depart from the platform's
pick, or set an optional knob below, **only when you can name the reason**. When the setup moves away from
what the platform would pick, its pick is listed in `optimizedSettings` (on the agent's MCP read, and in the dashboard's Optimized settings notice where it is enabled); that is a
suggestion for the user, not an error. For the optional knobs, silence (an omitted key) is a real answer,
and usually the right one.

### `llm` — a stronger model than the platform's pick

- **When:** the agent looks small to the platform's decision tree but does **real work** — live
  transfers, careful data capture (names, phone numbers, spellings), custom tool calls, booking. Those are
  exactly the steps the lightweight pick fumbles (§7b), and nothing warns you at save time.
- **Safe values:** canonical model IDs only (`schema.md` §4.2), and the model **must be offered by the
  agent's `provider`** — a mismatch is refused at save (`422`), so decide the provider first (§7b).
  `anthropic - claude-haiku-4-5` is the general-purpose choice for a small-but-important agent on ElevenLabs
  and Deepgram; on GPT-Live, `openai - gpt-5.6-terra` (its default).
- **Consequences:** more latency per turn than the lightweight pick, bought in exchange for
  instruction-following that holds under pressure. The trade only runs one way — **don't choose downward**
  on an agent that transfers calls or captures data. Price is not part of this trade (§7b).

### `provider` — dictated by language, not preference

- **What to set:** language decides it (`schema.md` §5).
  - **A non-empty `secondaryLanguages` or a KB ⇒ always `elevenlabs`** (an empty list changes nothing; an
    agent on GPT-Live, or asked to be, keeps `openai-gpt-live-1` when GPT-Live serves every code).
    Deepgram serves neither, and a re-saved agent whose stored provider is Deepgram stays on Deepgram
    until you send the switch. A GPT-Live agent reads a KB only as inline text.
  - **A Deepgram-exclusive locale code ⇒ `deepgram`** (the platform's own pick too).
  - **A plain code ⇒ `elevenlabs`**, unless a single-language, no-KB agent wants Deepgram's latency (E4).
  - **GPT-Live (`openai-gpt-live-1`)** only when the user asks for GPT-Live, a GPT-Live voice or a
    GPT-Live-only model, or the agent being edited already runs on it; otherwise the rules above (schema §5, §12).
- **Never set `deepgram` on an agent with `secondaryLanguages`** — it saves only when Deepgram serves
  every code (any other is a `422 LANGUAGE_NOT_SUPPORTED`), and even then the agent cannot serve the extra
  languages.
- **Validate locally before saving:** the bundled validator checks the enum and the provider's language
  and model sets, so a mismatch is caught before the save.
- **Consequences:** the provider decides **which voices exist**, **which languages are available**, and
  **which models are offered**. A provider that contradicts the `voice`, the `language` or the `llm` you
  also emitted fails at save; one that quietly disagrees with the use case (Deepgram on an agent that
  later needs a second language) needs switching at the next edit — nothing switches it for you.

### The outbound number pair — connected mode only

- `defaultOutboundNumberId` / `failoverOutboundNumberId` stay environment-tier: carry the agent's real
  values. When connected, changing them is legitimate **only** to an id read from
  `cloudtalk_list_numbers` — pick by label/E.164 with the user, never by guessing. `1` stays the only
  magic value (Automatic).
- **Consequences:** the default outbound number is the caller ID real callees see, and the failover is
  what Automatic falls back to — a wrong edit here breaks live dialing, which is why these two were the
  most dangerous fields to touch before account reads existed.

### `dialTime` — the outbound ring timeout

- **Outbound only** — how long the callee's phone rings before the attempt is given up. It has no
  meaning on an inbound agent.
- **Safe values:** `0` = the provider's own default; otherwise `5`–`120` seconds. Values **above 90 pass
  validation but are rejected when the call is dispatched**, so treat **≤ 90** as the real ceiling.
  20–40 s suits most campaigns; long rings mostly buy voicemail.
- **Omitted preserves the stored value** on an update — so leaving the key out is the correct way to keep
  an agent's current ring timeout, not an oversight.

### `elevenLabsSettings` — speech-side tuning

Meaningful **only when `provider` is ElevenLabs**. On Deepgram the object is stored and
**silently inert** — it is never a substitute for fixing the prompt. Two mechanics to keep straight on an
update: an **omitted** `elevenLabsSettings` **preserves** the stored object, while a **present** one
**replaces it wholesale**. So to change one knob, send back the whole object with that one knob changed —
a one-key object silently drops every other setting the agent had. Values: §7a-bis. Shapes: `schema.md`
§10.

| Reach for it when | Knob |
|---|---|
| Turn-taking is wrong — the agent cuts callers off, or waits too long before replying | `turnEagerness`, `turnModel`, `speculativeTurn` |
| The line is noisy — TV, bystanders, a household in the background | `vad` |
| The transcription mangles brand, product, or person names | `asrKeywords` (mirror the canonical-name list in the prompt, §7c) |
| Callers interject short acknowledgements that cut the agent off mid-sentence | `interruptionIgnoreTerms` **with** `interruptionIgnoreTermLanguages` |
| A subtle ambience adds realism | `backgroundSound`: `preset` (required whenever the object is present) + `volume` `0`–`1` kept low + `crossfadeLoop` |

**Off-limits:** streaming-latency level **4**. It disables the TTS text normalizer, so numbers, dates,
and abbreviations get mispronounced and the §7c speech-formatting rules stop working. Stay at the baseline 2.

### Disabled drafts — a deliberate shape, not an unfinished one

A skill may ship `enabled: false` as a **staged draft**: the behavior is authored, the wiring isn't
available yet, and the dashboard shows the user the one field it still needs. Two canonical drafts:

- **`transferToHuman`** — ship it `enabled: false`. The default draft **scaffolds the group**: a rule with
  `destination: "group"` and the id/extension keys **omitted** (`groupId`/`groupExtension` absent), so the
  group intent is visible and the user completes it in the dashboard (a group's extension can't be read
  programmatically); `rules: []` is the alternative when no group is in mind (§3.4). `agentId`/`groupId` are
  integers, so **omit them on a draft — never blank one to `""`**, which is an INVALID_TYPE the save rejects
  even while the skill is off. Keep the prompt honest while it is off: the agent offers a **callback**, never
  a handoff it can't perform; and when it is switched on, the same save rewrites those lines to offer the
  handoff (`SKILL.md` step 6). (Note that `appointmentBooking` below is the opposite case — its `integrationId`
  and `calendarId` are string fields, so an empty string is the right *not-chosen-yet* draft value there.)
- **`appointmentBooking`** — switching it on needs an integration and either a calendar (Google, Outlook)
  or an event type (Cal.com, Calendly). Disabled, with the non-ID fields authored (`eventName`,
  `durationMinutes`, the descriptions) while `integrationId` and `calendarId` stay **empty strings** until
  a calendar is connected; for a booking platform leave `integrationId` empty and omit `calendarId` and
  the event-type fields until the user has connected it and picked the event type in the dashboard (a
  Cal.com or Calendly `integrationId` without a complete event type is refused even switched off, so never
  author one half-way). Keep required keys **present with an empty value rather than absent**: an empty string reads
  as *not chosen yet* and saves cleanly, while dropping a required key is what breaks an import (the same
  rule as `enabled` — `generator-contract.md`). On a **switched-off calendar** skill those empty IDs are a
  noted gap, not an error; the moment it is enabled they become required. An event-type skill has no such
  slack: its target rules are errors whatever `enabled` says.

Draft minimums the platform requires even when disabled: every skill object carries `enabled`;
`transferToHuman` also needs its `rules` key (`[]`, or a scaffolded rule with the id/extension omitted, is
the draft shape); `answerQuestions` also needs `action` — pick `admitUncertainty`/`offerAlternative` for a
draft, or scaffold `transferToHuman` with the id/extension omitted, since a live `transferConfig` demands a
real target;
the remaining per-skill required keys are marked in `fields.json`.

The principle: **grounding is an enable-time obligation, not a write-time one.** A behavior you can't
ground yet is worth shipping switched off, because the user can finish it in one click. A *live* skill
pointing at an ID you invented is the opposite — it looks finished and fails on a real call.

### The safety floor

Underneath every agent the platform maintains its own **safety and style baseline** — the constraints
that hold whatever a config says. `tone`, `verbosity`, and your `goalPrompt` style guardrails shape
**delivery on top of** that floor; they do not replace it, relax it, or switch it off. Don't write prompt
text that tries to, and don't promise a user behavior that would require it.
