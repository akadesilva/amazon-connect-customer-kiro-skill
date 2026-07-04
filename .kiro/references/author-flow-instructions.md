# Sub-skill: author-flow

Generate and validate Amazon Connect **contact flows** as
`AWS::Connect::ContactFlow.Content`, and wire agent-to-human **escalation/handoff**.

> Block `Type` names and parameter shapes: **always** consult
> `references/flow-language-notes.md`. Never invent block types or parameters.

## When this runs

The user wants a new or edited contact flow — an IVR, a routing flow, a chat flow, the
flow that fronts an AI agent, etc. Produces a CloudFormation `ContactFlow` resource whose
`Content` passes `scripts/flow_validator.py`.

## Inputs to confirm first

1. **Channel** — voice, chat, or task (drives which blocks are valid).
2. **Flow type** — inbound (contact flow), transfer, customer-queue, whisper, hold.
   Block legality depends on it (e.g. `EndFlowExecution` is only valid in whisper/customer-queue;
   inbound flows terminate with `DisconnectParticipant`).
3. **What the flow should do** — the intent, as an ordered journey.
4. **Referenced resources** — queue(s), Lex bot alias, fulfillment Lambda, other flows.
   These come from the committed IaC / `foundation` / `ai-agents`; reference them, don't redeclare.

## Authoring procedure

1. **Sketch the graph** from intent: entry block → … → terminal block. Every branch ends
   in a terminal (`DisconnectParticipant` for inbound) or a transfer.
2. **Map each step to a verified block `Type`** using `flow-language-notes.md` (e.g. "play a
   message" → `MessageParticipant`; "ask via Lex" → `ConnectParticipantWithLexBot`; "call the
   agent brain" → `InvokeLambdaFunction`).
3. **Write each Action**: `Identifier` (unique, ≤50 chars, no disallowed chars), `Type`,
   `Parameters` (per the reference), `Transitions`.
4. **Wire every transition**: `NextAction` for the happy path, an `Errors` entry for each
   error the block can raise (at minimum `NoMatchingError`), and `Conditions` where you branch.
   No dangling targets; terminal blocks get `Transitions: {}`.
5. **Template ARNs** with intrinsics (see pattern below) — never hard-code ARNs in `Content`.
6. **Validate**: `python3 scripts/flow_validator.py <file> --channel <ch> --flow-type <ft>`.
   Fix all errors before presenting.
7. **Lay out** (designer positions): `python3 scripts/flow_layout.py <file> --in-place`. AI-authored
   flows omit `Metadata.ActionMetadata` positions, so the designer renders every block stacked at
   (0,0); this writes a tidy left-to-right layered layout. Run it on the flow JSON before embedding.
8. **Embed** the validated, laid-out JSON as the `Content` of an `AWS::Connect::ContactFlow`.

## The CFN `Content` templating pattern

`Content` is a **stringified JSON** flow. ARNs of resources created in the same template
must be injected with `Fn::Sub` (list form) so they resolve at deploy time:

```yaml
MainIvrFlow:
  Type: AWS::Connect::ContactFlow
  Properties:
    InstanceArn: !GetAtt ConnectInstance.Arn   # or a parameter
    Name: main-ivr
    Type: CONTACT_FLOW
    Content:
      Fn::Sub:
        - |-
          { ... flow JSON, referencing ${BotAliasArn}, ${BrainLambdaArn}, ${BillingQueueArn} ... }
        - BotAliasArn:     !Ref BillingBotAlias
          BrainLambdaArn:  !GetAtt BrainFunction.Arn
          BillingQueueArn: !GetAtt BillingQueue.QueueArn
```

The validator resolves `${...}` tokens before checking the graph, so validate the templated
form directly.

## Escalation / handoff (folded in here)

Agent-to-human handoff is expressed as flow blocks:

- **Set the destination**: `UpdateContactTargetQueue` (`QueueId` for a queue, or `AgentId`
  for a specific agent's queue).
- **Hand off**: `TransferContactToQueue` (places the contact in its target queue; handles
  `QueueAtCapacity`), or `TransferContactToAgent` (voice-only, direct to agent).
- **Carry context**: set `UpdateContactAttributes` before the transfer so the human agent
  receives the conversation context (e.g. the AI summary the Lambda returned under `$.External`).
- **Agent-initiated trigger**: the `ai-agents` Lambda decides *when* to escalate (low
  confidence, customer request) and returns a signal; the flow branches on it via `Compare`.

## Channel notes

- **Voice**: `MessageParticipant` may use `PromptId`/`SSML`/`Text`; `GetParticipantInput`
  (DTMF) is voice-only; `TransferContactToAgent` is voice-only.
- **Chat/task**: use `Text` only for messages; `ConnectParticipantWithLexBot` works on all
  channels and is the all-channel input path; `Wait` is chat-only.

## Worked example — voice inbound IVR fronting an AI agent

Greet → collect intent via Lex → invoke the agent brain (Lambda) → route to the billing
queue, with error handling and an at-capacity path. This `Content` passes the validator
with `--channel voice --flow-type inbound`.

```json
{
  "Version": "2019-10-30",
  "StartAction": "set-logging",
  "Actions": [
    { "Identifier": "set-logging", "Type": "UpdateFlowLoggingBehavior",
      "Parameters": { "FlowLoggingBehavior": "Enabled" },
      "Transitions": { "NextAction": "greet" } },

    { "Identifier": "greet", "Type": "MessageParticipant",
      "Parameters": { "Text": "Welcome to Acme billing support." },
      "Transitions": { "NextAction": "collect-intent",
        "Errors": [ { "ErrorType": "NoMatchingError", "NextAction": "error-msg" } ] } },

    { "Identifier": "collect-intent", "Type": "ConnectParticipantWithLexBot",
      "Parameters": { "Text": "How can I help you today?",
        "LexV2Bot": { "AliasArn": "${BotAliasArn}" } },
      "Transitions": { "NextAction": "invoke-brain",
        "Errors": [
          { "ErrorType": "NoMatchingError", "NextAction": "error-msg" },
          { "ErrorType": "NoMatchingCondition", "NextAction": "invoke-brain" },
          { "ErrorType": "InputTimeLimitExceeded", "NextAction": "error-msg" } ] } },

    { "Identifier": "invoke-brain", "Type": "InvokeLambdaFunction",
      "Parameters": { "LambdaFunctionARN": "${BrainLambdaArn}",
        "InvocationTimeLimitSeconds": 8, "InvocationType": "SYNCHRONOUS",
        "ResponseValidation": { "ResponseType": "JSON" } },
      "Transitions": { "NextAction": "set-queue",
        "Errors": [ { "ErrorType": "NoMatchingError", "NextAction": "error-msg" } ] } },

    { "Identifier": "set-queue", "Type": "UpdateContactTargetQueue",
      "Parameters": { "QueueId": "${BillingQueueArn}" },
      "Transitions": { "NextAction": "to-queue",
        "Errors": [ { "ErrorType": "NoMatchingError", "NextAction": "error-msg" } ] } },

    { "Identifier": "to-queue", "Type": "TransferContactToQueue",
      "Parameters": {},
      "Transitions": { "NextAction": "hangup",
        "Errors": [
          { "ErrorType": "QueueAtCapacity", "NextAction": "capacity-msg" },
          { "ErrorType": "NoMatchingError", "NextAction": "error-msg" } ] } },

    { "Identifier": "capacity-msg", "Type": "MessageParticipant",
      "Parameters": { "Text": "All agents are busy. Please try again later." },
      "Transitions": { "NextAction": "hangup",
        "Errors": [ { "ErrorType": "NoMatchingError", "NextAction": "hangup" } ] } },

    { "Identifier": "error-msg", "Type": "MessageParticipant",
      "Parameters": { "Text": "Sorry, something went wrong. Goodbye." },
      "Transitions": { "NextAction": "hangup",
        "Errors": [ { "ErrorType": "NoMatchingError", "NextAction": "hangup" } ] } },

    { "Identifier": "hangup", "Type": "DisconnectParticipant",
      "Parameters": {}, "Transitions": {} }
  ]
}
```

Notes: the brain Lambda's response is available under `$.External` for downstream blocks
(e.g. branch with `Compare` on `$.External.escalate` to decide human handoff). The AI-agent
brain wiring (Lex bot, Lambda, associations) is owned by the `ai-agents` sub-skill.

## Common pitfalls (verified)

- Using a designer label as the JSON `Type` (e.g. "Play prompt" instead of `MessageParticipant`).
- Forgetting `NoMatchingError` on blocks that require it — every interaction block needs error wiring.
- Giving a terminal block (`DisconnectParticipant`/`EndFlowExecution`/`TransferContactToAgent`)
  a `NextAction`.
- `EndFlowExecution` in an inbound flow (invalid — use `DisconnectParticipant`).
- `GetParticipantInput` on chat (voice-only) or `Wait` on voice (chat-only).
- Hard-coding ARNs instead of `Fn::Sub` — breaks portability and the deploy.
- `InvocationTimeLimitSeconds` > 8 for `InvokeLambdaFunction`.
- **`InvokeLambdaFunction` with `STRING_MAP` response type:** the Lambda must return a **flat
  dict of string→string**. Any list or nested value causes "The Lambda Function Returned An
  Error" even though the Lambda succeeded (HTTP 200). Stringify all values.
- **"Connect assistant" block vs self-service AI-agent flow config:** the admin guide's
  `connect-assistant-block.html` describes the `CreateWisdomSession` action framed for
  **agent-assist** (real-time recommendations to a human agent). For a **self-service AI agent**,
  the same underlying `CreateWisdomSession` action is already emitted by the AI-agent flow
  config — don't add an extra "Connect assistant" block; the session is already being created.

## Definition of done

Flow `Content` passes `flow_validator.py` (with the correct `--channel`/`--flow-type`),
designer positions are set via `flow_layout.py`, cfn-lint passes on the template, and ARNs are
templated. Hand back the CFN + validator output.
