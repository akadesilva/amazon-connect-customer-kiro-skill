---
name: amazon-connect
description: >-
  Build Amazon Connect contact centers and agentic customer-experience (CX) solutions as
  infrastructure-as-code using a spec-driven workflow (requirements -> design -> tasks).
  Use when creating or editing Connect contact flows, queues, routing profiles, hours of
  operation, security profiles, quick connects, Lex V2 bots, and Q in Connect AI agents, or
  exposing an Amazon Bedrock / AgentCore agent as a tool for a Connect AI agent across channels
  (voice, chat, tasks). Covers contact flow JSON authoring with deterministic validation,
  CloudFormation generation, and agent-to-human escalation/handoff. Generate-only: emits
  reviewable IaC for a deployment pipeline and never deploys to live AWS. For AgentCore
  internals (runtime, gateway, memory) use the amazon-bedrock skill. Triggers: Amazon Connect,
  contact center, call center, CX agent, agentic customer experience, IVR, contact flow,
  Amazon Lex, Q in Connect, customer experience, contact center migration or greenfield build.
version: 1
---

# Amazon Connect

A modular toolkit for building **Amazon Connect** contact centers and **agentic CX**
solutions as **infrastructure-as-code**, organized as a router over sub-skills. It steers
the host's spec-driven workflow (requirements -> design -> tasks) so it produces sound
Connect IaC, and supplies a deterministic flow-JSON validator.

**Generate-only.** This skill emits reviewable IaC (CloudFormation) and stops at a PR. It
does NOT deploy to live AWS — a pipeline (automated tests -> human approval -> prod) owns
deployment. The deterministic gates (flow validator + cfn-lint) are the safety mechanism.

## Audience lenses (orient first)

Pick the lens that matches the user and orient to *their gap*:

- **Coming from AI / agents** (fluent in Bedrock/AgentCore, new to Connect): orient to Connect
  primitives — flows, queues, routing, channels, the contact lifecycle. Treat AgentCore as
  known; it plugs in as tools (via AgentCore Gateway) for the Q in Connect AI agent (see `ai-agents`).
- **Coming from contact center** (fluent in Connect, new to agents): orient to the AI-agent
  wiring and the AgentCore handoff. Treat Connect foundation as known. For agent internals,
  defer to the `amazon-bedrock` skill.

## Operating procedure (follow in order)

1. **Route** — match the request to a sub-skill via the registry (match on meaning).
2. **Load** — read the matched sub-skill's reference file(s) under `references/` and announce
   the path. Do NOT author Connect IaC or flow JSON from general knowledge alone — Connect
   flow block `Type` names and parameter shapes are easy to get wrong; use the reference.
3. **Generate** — produce CloudFormation (primary) for the feature, extending the committed
   IaC. Follow the dependency/association order in `shared-foundation-*`.
4. **Validate** — run `scripts/flow_validator.py` on any flow `Content`, and cfn-lint on
   templates. Fix findings before presenting.
5. **Present for review** — hand back valid IaC + a summary for the pipeline/PR. Never deploy.

If a request spans sub-skills, run them in sequence. If none match, answer from general
Connect knowledge and link to AWS docs.

## Incremental development (spec per feature)

The contact center grows **one feature at a time**. Each feature is a **separate spec**
(requirements → design → tasks) that produces a reviewable change which lands in one of two ways:

- **Append to an existing stack (default).** Add the feature's resources (a queue+routing profile,
  a flow, an AI flow, a gateway target) and ship as an **`update-stack`** on the evolving stack —
  in-place flow `Content` updates are no-interruption. Each feature = a reviewed commit + an update.
- **Add a new stack.** For a new non-Connect domain (a Lex bot, a Bedrock/AgentCore gateway) or to
  keep domains separate — a new stack wired via `Export`/`Fn::ImportValue`.

Guardrails that decide append-vs-new (details in `shared-foundation-*` and `assemble-validate`):
- **`WISDOM_ASSISTANT` is a singleton per instance** — reuse the one association; don't add a second.
- **Split stacks must stay linear** (Wisdom → Lex → Connect), no cross-stack cycles; when a feature
  changes an exported ARN, **redeploy the importing stack**.
- A few changes need care, not a naive append: **repointing a Lex bot ⇒ new version**; **gateway
  `allowedAudience` ⇒ two-phase/custom-resource**; tool features still carry the **manual
  security-profile + tool-selection handoff**.

## Sub-skill registry

| ID | Sub-skill | Route here when... | Reference |
|----|-----------|--------------------|-----------|
| `requirements-intake` | Requirements intake | Eliciting what to build: channels, teams/queues/routing, AI-agent brain, escalation, greenfield vs migration. Drives the requirements phase with Connect-appropriate questions + EARS. | `references/requirements-intake-instructions.md` |
| `foundation` | Foundation IaC | Generate CFN for instance, hours of operation, queues, routing profiles, security profiles, quick connects (+ correct ordering). | `references/foundation-instructions.md` |
| `author-flow` | Flow authoring + validation | Generate/edit contact flows as `AWS::Connect::ContactFlow.Content`; validate the flow graph; template ARNs via intrinsics. **Includes escalation/handoff.** | `references/author-flow-instructions.md` (+ `flow-language-notes.md`) |
| `ai-agents` | AI agent integration | Q in Connect AI agent (`AWS::Wisdom::AIAgent`) as the brain + Lex V2 bot conduit, wired in-flow via `CreateWisdomSession` + the `x-amz-lex:q-in-connect:ai-agent-arn` session attribute. AgentCore Gateway for tools. All CFN. | `references/ai-agents-instructions.md` |
| `assemble-validate` | Assemble + validate | Stitch resources into layered stacks (foundation / flows / AI), run cfn-lint + flow validator, prep the PR. | `references/assemble-validate-instructions.md` |
| `troubleshoot` | Troubleshoot | Deploy/validation failures, Lex/Q in Connect latency. | `references/troubleshoot-instructions.md` |

Shared reference (load alongside any sub-skill): `references/shared-foundation-dependency-and-associations.md`
— resource dependency graph, association ordering, and the flow-content templating pattern.

> **Build status:** v1 ships all router sub-skills — `requirements-intake`, `foundation`,
> `author-flow`, `ai-agents`, `assemble-validate`, `troubleshoot` — plus the shared reference and
> `flow_validator.py`. Backlog (not built): `agent-workspace`, `analytics-dashboarding`,
> `agent-evaluation`.

## Global rules (apply to every sub-skill)

1. **Generate-only; never deploy.** Produce IaC for the pipeline. Do NOT run
   `cloudformation deploy`, `connect create-*`, or other live mutations against prod.
2. **Validation gates are mandatory before "done."** Flow `Content` must pass
   `flow_validator.py`; templates must pass cfn-lint. Fix findings, don't hand back invalid IaC.
3. **CloudFormation-first.** Emit CFN. CDK is L1-only for Connect in `aws-cdk-lib`; only use
   CDK if the user's estate is already CDK (it wraps the same L1 resources).
4. **Source of truth = committed IaC + steering.** What already exists is the committed IaC;
   read existing templates before adding a feature. Conventions (naming/tagging) come from
   steering. Do not redeclare resources another feature already owns.
5. **Never fabricate flow blocks.** Use only the action `Type`s and parameter shapes in
   `references/flow-language-notes.md`. Respect channel and flow-type restrictions (e.g.
   `GetParticipantInput` is voice-only; `Wait` is chat-only; `EndFlowExecution` is not valid
   in inbound flows — use `DisconnectParticipant`).
6. **Contact flow `Content` is a stringified JSON blob.** ARNs inside (queue/Lambda/Lex) must
   be templated with intrinsics (`Fn::Sub`). The validator resolves intrinsics, then validates.
7. **The agent brain = a Q in Connect AI agent (all CFN).** Connect = orchestration (channel,
   routing, human-in-the-loop); the brain is a Q in Connect AI agent (`AWS::Wisdom::AIAgent`,
   `SELF_SERVICE`/`ORCHESTRATION`) under an `AWS::Wisdom::Assistant`. Wire it in-flow with
   `CreateWisdomSession` (assistant ARN) → `UpdateContactData` → `ConnectParticipantWithLexBot`
   (Lex alias ARN + `LexSessionAttributes["x-amz-lex:q-in-connect:ai-agent-arn"]` = the AI agent
   **version** ARN). All first-class CloudFormation. Do NOT use a contact-flow Lambda calling
   Bedrock as the brain (narrow non-agentic exception only).
8. **AgentCore Gateway is the tools layer.** When the AI agent needs tools, expose them
   (a Bedrock agent, Lambda, API) as MCP tools via AgentCore Gateway. Build the gateway/Bedrock
   agent with the `amazon-bedrock` skill; this skill owns the Connect-side wiring. The
   Connect↔gateway registration may be console/API — verify that surface before assuming CFN.
9. **Multi-channel awareness.** Voice, chat, and tasks differ in flow behavior and block
   support. Confirm the channel and use channel-appropriate blocks.
10. **Secret safety.** No long-lived credentials in templates; use Secrets Manager references.
    Never expose resources publicly by default.
11. **Never fabricate** API names, resource types, limits, or block parameters. When unsure,
    verify against AWS documentation before emitting.

## Scripts

| Script | Purpose | Usage |
|--------|---------|-------|
| `scripts/flow_validator.py` | Deterministic contact flow JSON validation (resolve intrinsics, then check the graph: valid `Type`s, identifier rules, no dangling `NextAction`, terminal-action transitions, condition/channel/flow-type rules, 200-block limit). | `python3 scripts/flow_validator.py <flow.json|template.yaml>` |
| `scripts/flow_layout.py` | Deterministic auto-layout — writes `Metadata` `entryPointPosition` + per-action `position` (left-to-right layered) so flows don't render stacked at (0,0) in the designer. Run on the flow JSON before embedding into CFN. | `python3 scripts/flow_layout.py <flow.json> --in-place` |

Run the validator on every flow before presenting. If a shell is unavailable, walk the
checks manually using `references/flow-language-notes.md`.

## Key Connect facts the skill must honor (verified)

- `AWS::Connect::*` has rich CFN coverage (Instance, ContactFlow, ContactFlowModule[+Version],
  Queue, RoutingProfile, HoursOfOperation, SecurityProfile, QuickConnect, User,
  IntegrationAssociation, PhoneNumber, etc.). CDK = L1 `Cfn*` only in `aws-cdk-lib`.
- **Q in Connect AI agents are first-class CFN** under `AWS::Wisdom::*` (`Assistant`, `AIAgent`,
  `AIAgentVersion`, `AIPrompt`, `AIGuardrail`, `KnowledgeBase`, ...). The agentic path is fully IaC.
- **The AI agent is the brain; the Lex bot is the conduit.** Wire in-flow via `CreateWisdomSession`
  → `UpdateContactData` → `ConnectParticipantWithLexBot` with
  `LexSessionAttributes["x-amz-lex:q-in-connect:ai-agent-arn"]` = the AI agent **version** ARN.
- **No native contact-flow block invokes Bedrock directly.** A Bedrock agent is exposed as a
  *tool* via AgentCore Gateway for the AI agent. Direct `InvokeLambdaFunction` → Bedrock
  (timeout 1-8s) is a narrow non-agentic exception only.
- Lex / Lambda / Wisdom wiring goes through `AWS::Connect::IntegrationAssociation`
  (`LEX_BOT` / `LAMBDA_FUNCTION` / `WISDOM_ASSISTANT`; ordering: resource exists -> associate -> reference).
- Instance creation and phone-number claim/port have automation limits — call them out.

## References

- `references/flow-language-notes.md` — complete flow block/action reference + per-block params (v1).
- `references/author-flow-instructions.md` — flow authoring procedure, CFN templating, escalation, worked example.
- `references/shared-foundation-dependency-and-associations.md` — dependency graph, association ordering (IntegrationAssociation), stack topology.
- `references/foundation-instructions.md` — foundation-layer CFN (instance/hours/queues/routing/security) with verified schemas + worked template.
- `references/ai-agents-instructions.md` — Q in Connect AI agent (Wisdom) + Lex conduit wiring, the AI-agent-ARN session attribute, CFN resources, AgentCore Gateway tools.
- `references/troubleshoot-instructions.md` — deploy-verified symptom→cause→fix catalog across
  CFN/flow/foundation/Lex/Q-in-Connect/AgentCore-gateway/custom-resource, plus triage + latency.
- `references/assemble-validate-instructions.md` — compose resources into single/linear-multi
  stacks, wire refs, run cfn-lint + flow validator, emit the deploy runbook + prep the PR.
- `references/requirements-intake-instructions.md` — steers the requirements phase: adaptive
  dual-lens elicitation catalog, EARS acceptance criteria, greenfield/migration, and the build map
  (sub-skill + stack landing + manual handoffs) handed to design.

## Additional resources

- [Amazon Connect Flow language](https://docs.aws.amazon.com/connect/latest/devguide/flow-language.html)
- [Amazon Connect CloudFormation resources](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/AWS_Connect.html)
- [Amazon Connect Administrator Guide](https://docs.aws.amazon.com/connect/latest/adminguide/)
- For AI agent internals: the `amazon-bedrock` skill (AgentCore runtime, gateway, memory).
