# Amazon Connect Flow Language — Block/Action Reference

> Verified from the AWS Connect **Developer Guide → Flow language** (2026 docs pass).
> Source of truth for `flow_validator.py` and the `author-flow` sub-skill.
> Sources:
> - flow-language.html, flow-language-concepts.html, flow-language-actions.html
> - contact-actions.html, flow-control-actions.html, interactions.html, participant-actions.html
> - flow-language-example.html

## Action object structure (every block)

Each flow is `{ "Version", "StartAction", "Actions": [ ... ], "Metadata"? }`.

> **`Version` must be `"2019-10-30"`.** The older `"2019-10-01"` is **rejected by the live
> Connect service** with a generic 400 (verified against a real deploy; cfn-lint and the flow
> validator can't detect this on their own).

Each Action object has:

- **`Identifier`** — unique within the flow, ≤ 50 chars. **Disallowed chars:** `% : ( \ / ) = $ , ; [ ] { }`.
  Disallowed exact strings: `__proto__`, `constructor`, `__defineGetter__`, `__defineSetter__`,
  `toString`, `hasOwnProperty`, `isPrototypeOf`, `propertyIsEnumerable`, `toLocaleString`, `valueOf`.
- **`Type`** — must be one of the allowable types (the 56 enumerated below).
- **`Parameters`** — per-Type object (shape differs by Type; confirm per-block before authoring).
- **`Transitions`** — `{ NextAction, Errors[], Conditions[] }`.
  - `NextAction` — Identifier of the next action.
  - `Errors` — list of `{ ErrorType, NextAction }`; supported ErrorTypes are per-Type.
  - `Conditions` — ordered list of `{ NextAction, Condition: { Operator, Operands[] } }`;
    first true wins.
  - **Terminating actions** (e.g. `DisconnectParticipant`, `EndFlowExecution`) MUST have
    `Transitions` as an empty object `{}`.

**Operators** (Condition.Operator): `Equals`, `TextStartsWith`, `TextEndsWith`, `TextContains`,
`NumberGreaterThan`, `NumberGreaterOrEqualTo`, `NumberLessThan`, `NumberLessOrEqualTo`.
Conditions nest ≤ 5 deep; ≤ 50 sub-conditions per Condition.

Other constraints: flows have a **200-block limit**; `StartAction` must reference a real `Identifier`.

## Complete list of action `Type`s (56)

### Contact actions (27) — require contact context
`CompleteOutboundCall`, `CreateCase`, `CreateTask`, `CreateWisdomSession`,
`DequeueContactAndTransferToQueue`, `EndFlowModuleExecution`, `GetCase`, `InvokeFlowModule`,
`StartOutboundChatContact`, `TagContact`, `TransferContactToAgent`, `TransferContactToQueue`,
`UnTagContact`, `UpdateCase`, `UpdateContactAttributes`, `UpdateContactCallbackNumber`,
`UpdateContactData`, `UpdateContactEventHooks`, `UpdateContactMediaProcessing`,
`UpdateContactMediaStreamingBehavior`, `UpdateContactRecordingAndAnalyticsBehavior`,
`UpdateContactRecordingBehavior`, `ResumeContact`, `UpdateContactRoutingBehavior`,
`UpdateContactTargetQueue`, `UpdateContactTextToSpeechVoice`, `UpdatePreviousContactParticipantState`

### Flow control actions (15) — no side effects; branching/control
`CheckHoursOfOperation`, `CheckMetricData`, `CheckOutboundCallStatus`, `CheckVoiceId`,
`Compare`, `DistributeByPercentage`, `EndFlowExecution`, `GetMetricData`, `Loop`,
`StartVoiceIdStream`, `TransferToFlow`, `UpdateFlowAttributes`, `UpdateFlowLoggingBehavior`,
`UpdateRoutingCriteria`, `Wait`

### Interactions (8) — side effects, no contact/participant required
`AssociateContactToCustomerProfile`, `CreateCallbackContact`, `CreateCustomerProfile`,
`InvokeLambdaFunction`, `GetCustomerProfile`, `GetCustomerProfileObject`,
`GetCalculatedAttributesForCustomerProfile`, `UpdateCustomerProfile`

### Participant actions (6) — require participant context
`ConnectParticipantWithLexBot`, `DisconnectParticipant`, `GetParticipantInput`,
`MessageParticipant`, `MessageParticipantIteratively`, `ShowView`

## Designer label → JSON `Type` (common blocks)

> The designer shows friendly labels; the JSON uses the `Type`. This mapping is the
> usual confusion point. Confirm per-block Parameters before authoring.

| Designer block | JSON `Type` |
|----------------|-------------|
| Play prompt | `MessageParticipant` |
| Get customer input | `GetParticipantInput` (DTMF) / `ConnectParticipantWithLexBot` (Lex) |
| Set contact attributes | `UpdateContactAttributes` |
| Invoke AWS Lambda function | `InvokeLambdaFunction` |
| Check contact attributes (branch) | `Compare` |
| Check hours of operation | `CheckHoursOfOperation` |
| Set working queue | `UpdateContactTargetQueue` |
| Transfer to queue | `TransferContactToQueue` |
| Transfer to agent | `TransferContactToAgent` |
| Transfer to flow | `TransferToFlow` |
| Invoke module / modules | `InvokeFlowModule` / `EndFlowModuleExecution` |
| Disconnect / hang up | `DisconnectParticipant` |
| End flow / Resume | `EndFlowExecution` / `ResumeContact` |
| Wait | `Wait` |
| Loop | `Loop` |
| Distribute by percentage | `DistributeByPercentage` |
| Set logging behavior | `UpdateFlowLoggingBehavior` |
| Set recording & analytics behavior | `UpdateContactRecordingAndAnalyticsBehavior` |
| Set voice | `UpdateContactTextToSpeechVoice` |
| Change/Update routing criteria | `UpdateRoutingCriteria` |
| Show view | `ShowView` |
| Create task | `CreateTask` |
| Cases | `CreateCase` / `GetCase` / `UpdateCase` |
| Customer profiles | `GetCustomerProfile` / `GetCustomerProfileObject` / `CreateCustomerProfile` / `UpdateCustomerProfile` / `AssociateContactToCustomerProfile` |
| Voice ID | `CheckVoiceId` / `StartVoiceIdStream` |
| Amazon Q in Connect session | `CreateWisdomSession` |
| Set callback number | `UpdateContactCallbackNumber` |
| Tag contact | `TagContact` / `UnTagContact` |

## v1 subset (what foundation + author-flow + ai-agents actually emit)

`MessageParticipant`, `GetParticipantInput`, `ConnectParticipantWithLexBot`,
`UpdateContactAttributes`, `Compare`, `CheckHoursOfOperation`, `UpdateContactTargetQueue`,
`TransferContactToQueue`, `TransferContactToAgent`, `InvokeLambdaFunction`,
`DisconnectParticipant`, `EndFlowExecution`, `CreateWisdomSession`, `UpdateContactData`,
`UpdateContactTextToSpeechVoice` (+ `Wait`, `UpdateFlowLoggingBehavior` as common).

Escalation/handoff (folded into `author-flow`) = `UpdateContactTargetQueue` →
`TransferContactToQueue` / `TransferContactToAgent`.

## Validator implications (`flow_validator.py`)

1. **Type allow-list** — reject any `Type` not in the 56 above (catches hallucinated blocks).
2. **Identifier rules** — uniqueness, ≤ 50 chars, disallowed chars/strings.
3. **Graph integrity** — every `NextAction` (in `NextAction`, `Errors[]`, `Conditions[]`)
   must reference an existing `Identifier`; `StartAction` must exist; no orphans/dangling.
4. **Terminating actions** must have empty `Transitions`.
5. **Conditions** — valid `Operator`; nesting ≤ 5; ≤ 50 sub-conditions.
6. **Block count** ≤ 200.
7. **Resolve-then-validate** — resolve CloudFormation intrinsics (`Fn::Sub`, etc.) in the
   `Content` string before parsing the flow graph.

## Still to confirm per-block (before deep author-flow authoring)

- Exact `Parameters` shape per `Type` (each has its own page, e.g.
  `participant-actions-getparticipantinput.html`, `interactions-invokelambdafunction.html`).
- Supported `ErrorType` values per `Type`.
- Per-`Type` channel support (voice/chat/task/email) — varies by block.
- Exact Lex wiring: `GetParticipantInput` vs `ConnectParticipantWithLexBot` usage.

---

## Per-block `Parameters` (v1 subset) — verified

> Each block's own dev-guide page. Channel + flow-type restrictions are first-class
> "agents-get-this-wrong" facts; the validator and author-flow must respect them.

### `MessageParticipant` (UI: Play)
- **Params:** one of `PromptId` | `Text` | `SSML` (mutually exclusive); optional `Media`
  (`Uri`, `SourceType`=S3, `MediaType`=Audio).
- **Channels:** `PromptId`/`SSML` = **voice only**; **all other channels use `Text`**.
- **Conditions:** none. **Errors:** `NoMatchingError`. Flows: contact/transfer/whisper/queue (not hold).

### `GetParticipantInput` (UI: Get customer input — DTMF)
- **Params:** prompt (`PromptId`|`Text`|`SSML`|`Media`); `InputTimeLimitSeconds`;
  `StoreInput` ("True"/"False"); `InputValidation` (`PhoneNumberValidation`{`NumberFormat` Local|E164, `CountryCode`} | `CustomValidation`{`MaximumLength`}); `InputEncryption` (`EncryptionKeyId`, `Key` PEM; only with CustomValidation); `DTMFConfiguration` (`InputTerminationSequence`, `DisableCancelKey`, `InterdigitTimeLimitSeconds` 1–20).
- **Channel:** **VOICE ONLY.**
- **Conditions:** only if `StoreInput`=False; **Equals only**, single char (0-9, `*`, `#`).
- **Errors:** `NoMatchingCondition` (if StoreInput False), `NoMatchingError` (always), `InvalidPhoneNumber` (if phone validation), `InputTimeLimitExceeded`.

### `ConnectParticipantWithLexBot` (UI: Get customer input — Lex)
- **Params:** prompt (`PromptId`|`Text`|`SSML`|`Media`); **`LexV2Bot`{`AliasArn`}** (V2) or
  `LexBot`{`Name`,`Region`,`Alias`} (classic); `LexSessionAttributes` (map);
  `LexInitializationData`{`InitialMessage`} (**chat only**); `LexTimeoutSeconds`{`Text`} (chat).
- **Channels:** **all channels.** (This is the all-channel Lex path; `GetParticipantInput` is voice-only.)
- **Result:** the bot **Intent**; conditions **Equals only**.
- **Errors:** `NoMatchingCondition`, `NoMatchingError`, `InputTimeLimitExceeded`.
- Note: chat needs the initial message attribute present, else the block takes the error branch.
- **Q in Connect AI agent wiring:** to front a Q in Connect self-service AI agent, set
  `LexSessionAttributes["x-amz-lex:q-in-connect:ai-agent-arn"]` to the AI agent **version** ARN
  (`...:ai-agent/<assistant-id>/<ai-agent-id>:$LATEST`). The Lex bot is the conduit; the AI
  agent is the brain. Precede with `CreateWisdomSession` (assistant ARN) + `UpdateContactData`
  (store `$.Wisdom.SessionArn`). See `ai-agents-instructions.md`.

### `CreateWisdomSession` (UI: Amazon Q in Connect session)
- **Params:** `WisdomAssistantArn` = the Q in Connect **Assistant** ARN.
- **Result:** session ARN at `$.Wisdom.SessionArn` (store it via `UpdateContactData`
  `WisdomSessionArn`). **Errors:** `NoMatchingError`. Contact action (needs contact context).

### `UpdateContactData` (UI: various; e.g. set language, store Wisdom session)
- **Params:** depends on use — e.g. `LanguageCode`, or `WisdomSessionArn`. **Errors:** `NoMatchingError`.

### `UpdateContactAttributes` (UI: Set contact attributes)
- **Params:** `Attributes` (key/value map, static or dynamic); `TargetContact` "Current"|"Related" (static).
- **Conditions:** none. **Errors:** `NoMatchingError`. **All channels, all flow types.**

### `Compare` (UI: Check contact attributes)
- **Params:** `ComparisonValue` — a single JSONPath identifier.
- **Result** feeds **Conditions** (full operator set from §Operators). **Errors:** `NoMatchingCondition`.
- **All flow types.**

### `CheckHoursOfOperation` (UI: Check hours of operation)
- **Params:** optional `HoursOfOperationId` (ID or ARN; fully static or fully dynamic). If omitted, uses TargetQueue's hours.
- **Result:** True/False — **must provide exactly one Equals-True and one Equals-False condition, no others.**
- **Errors:** `NoMatchingError`. Flows: inbound/transfer/customer-queue (not hold/whisper).

### `InvokeLambdaFunction` (UI: AWS Lambda function)
- **Params:** `LambdaFunctionARN`; `InvocationTimeLimitSeconds` (1–**8**, static int);
  `InvocationType` "SYNCHRONOUS"|"ASYNCHRONOUS"; `LambdaInvocationAttributes` (map);
  `ResponseValidation`{`ResponseType` "STRING_MAP"|"JSON"}.
- **Result:** response available under **`$.External`**. **Conditions:** none. **Errors:** `NoMatchingError`.
- **All channels, all flow types.** (This is the v1 AgentCore/Bedrock seam.)
- **STRING_MAP constraint:** when `ResponseType=STRING_MAP`, the Lambda **must** return a flat
  `dict[str, str]`. Any value that is a list, nested object, int, or bool causes Connect to
  report "The Lambda Function Returned An Error" and take the error branch — even if the Lambda
  executed successfully (HTTP 200, no exception). Always stringify non-string values.

### `UpdateContactTargetQueue` (UI: Set working queue)
- **Params:** exactly one of `QueueId` (ID/ARN) **or** `AgentId` (agent queue); static or single JSONPath.
- **Conditions:** none. **Errors:** `NoMatchingError`. Flows: inbound/transfer only.

### `TransferContactToQueue` (UI: Transfer to queue)
- **Params:** **none.** Places contact into its TargetQueue; **fails if already queued/connected**.
- **Errors:** `QueueAtCapacity`, `NoMatchingError`. Flows: inbound/transfer only (not whisper/queue/hold).

### `TransferContactToAgent` (UI: Transfer to agent)
- **Params:** **none.** Ends flow, transfers to agent; if agent busy, contact disconnects.
- **Channel:** **VOICE ONLY.** Flows: transfer-to-agent / transfer-to-queue flows only. **Terminal.**

### `DisconnectParticipant` (UI: Disconnect / hang up)
- **Params:** none. **Terminal** — `Transitions` must be `{}`. No conditions/errors.
- **All channels;** contact/transfer/customer-queue flows. (Typical terminal for inbound flows.)

### `EndFlowExecution` (UI: End flow / Resume)
- **Params:** `{}`. **Terminal.** No conditions/errors.
- **Restriction:** **only whisper flows and customer-queue flows** — NOT inbound/transfer/hold.
  (For inbound flows, terminate with `DisconnectParticipant`.)

### `Wait` (UI: Wait)
- **Params:** `TimeoutSeconds` (≤ 604800; static or JSONPath); `Events` (static list:
  "CustomerReturned", "BotParticipantDisconnected").
- **Result:** WaitCompleted or the interrupting event; conditions **Equals only** (WaitCompleted required operand).
- **Channel:** **CHAT ONLY.** **Errors:** `NoMatchingError`, `ParticipantNotFound`.

### `UpdateFlowLoggingBehavior` (UI: Set logging behavior)
- **Params:** `FlowLoggingBehavior` "Enabled"|"Disabled" (**static only**).
- **Conditions:** none. **Errors:** none. **All flow types.**

## Validator additions from per-block facts

- **Channel guards:** `GetParticipantInput` & `TransferContactToAgent` = voice-only;
  `Wait` = chat-only; `MessageParticipant` PromptId/SSML = voice-only. Flag channel mismatches.
- **Flow-type guards:** `EndFlowExecution` only in whisper/customer-queue; `TransferContactToQueue`
  & `UpdateContactTargetQueue` only inbound/transfer; etc. Validate `Type` against flow type.
- **CheckHoursOfOperation** must have exactly Equals-True + Equals-False conditions.
- **InvokeLambdaFunction** `InvocationTimeLimitSeconds` ∈ [1,8]; `InvocationType` enum.
- **Mutually-exclusive params:** Message/GetInput prompt = exactly one of PromptId/Text/SSML;
  UpdateContactTargetQueue = exactly one of QueueId/AgentId; Lex = LexV2Bot xor LexBot.
- **Terminal actions** (`DisconnectParticipant`, `EndFlowExecution`, `TransferContactToAgent`)
  → `Transitions` empty / no NextAction.
