# Shared foundation: dependency graph & associations

The cross-cutting reference every sub-skill leans on. It defines **what depends on what**,
the **association ordering** that trips agents up, and the **stack topology**. Load this
alongside any sub-skill.

## Resource dependency graph

```
Instance (AWS::Connect::Instance)
  ├─ HoursOfOperation ── used by ── Queue
  ├─ Queue (AWS::Connect::Queue)               ── referenced by flows (TransferContactToQueue, UpdateContactTargetQueue)
  ├─ RoutingProfile ── references ── Queue(s)
  ├─ SecurityProfile
  ├─ QuickConnect ── references ── Queue / flow
  ├─ IntegrationAssociation ── associates ── Lex bot alias / Lambda fn / Wisdom
  └─ ContactFlow / ContactFlowModule ── reference ── Queue, Lambda, Lex (by ARN, via Fn::Sub)
```

Rules of thumb:
- A flow can only reference a queue/Lambda/Lex that **exists and is associated** to the instance.
- A routing profile must reference queues that exist; a queue must reference hours that exist.
- Build order follows the arrows: **instance → hours → queues → routing/security profiles →
  integration associations → flows**.
- The **AI layer** has its own strict order: **assistant → `WISDOM_ASSISTANT` association →
  AI agent**, and **assistant → Lex bot → flow** — see "Q in Connect / AI agents" below.

## The association step (the #1 trap)

To invoke a Lambda or use a Lex bot **from a flow**, the resource must be **associated with
the instance** via `AWS::Connect::IntegrationAssociation` — creating the Lambda/bot is not
enough. (Verified: `aws-resource-connect-integrationassociation.html`.)

**Resource:** `AWS::Connect::IntegrationAssociation`
- `InstanceId` — the instance **ARN** (despite the name; pattern is an ARN).
- `IntegrationArn` — the ARN being associated.
- `IntegrationType` — allowed values:
  `LEX_BOT | LAMBDA_FUNCTION | APPLICATION | CASES_DOMAIN | WISDOM_ASSISTANT |
   WISDOM_KNOWLEDGE_BASE | WISDOM_QUICK_RESPONSES | FILE_SCANNER | MESSAGE_PROCESSOR |
   Q_MESSAGE_TEMPLATES | SES_IDENTITY`
- Returns `IntegrationAssociationId` via `Fn::GetAtt`. **All props update-Replacement.**

> **Verified limit:** `WISDOM_ASSISTANT` is **one per instance** — a second association fails
> with *"Reached Integration association limit for the Amazon Connect instance."* Pick a single
> stack to own it. (`LEX_BOT`, `LAMBDA_FUNCTION` etc. allow multiple.)

**Lex V2 bot** (`IntegrationType: LEX_BOT`): `IntegrationArn` = the **bot alias** ARN
(`arn:aws:lex:<region>:<acct>:bot-alias/<bot-id>/<alias-id>`).

```yaml
BotAssociation:
  Type: AWS::Connect::IntegrationAssociation
  Properties:
    InstanceId: !GetAtt ConnectInstance.Arn
    IntegrationType: LEX_BOT
    IntegrationArn: !GetAtt BillingBotAlias.Arn   # bot alias ARN (Ref returns the ID, not the ARN)
```

**Lambda function** (`IntegrationType: LAMBDA_FUNCTION`): `IntegrationArn` = the function ARN.

```yaml
LambdaAssociation:
  Type: AWS::Connect::IntegrationAssociation
  Properties:
    InstanceId: !GetAtt ConnectInstance.Arn
    IntegrationType: LAMBDA_FUNCTION
    IntegrationArn: !GetAtt BrainFunction.Arn
```

> Checkpoint to verify per project: whether a separate `AWS::Lambda::Permission`
> (principal `connect.amazonaws.com`) is also required alongside the association for invoke.
> Confirm against current docs before relying on association alone.

**Ordering in CFN:** the flow that references these depends on the associations. Make the
dependency explicit with `DependsOn` (or via the ARN references), so associations are created
before the flow is published.

## Q in Connect / AI agents (first-class CloudFormation)

Q in Connect AI agents **are** first-class CloudFormation under the `AWS::Wisdom::*` namespace:
`Assistant`, `AIAgent` (+`AIAgentVersion`), `AIPrompt`/`AIGuardrail` (+Versions), `KnowledgeBase`,
`AssistantAssociation`, `MessageTemplate`, `QuickResponse`. Associate the assistant to the
instance with `IntegrationAssociation` `IntegrationType: WISDOM_ASSISTANT` (KBs use
`WISDOM_KNOWLEDGE_BASE`). The customer-facing agentic pattern (CreateWisdomSession + Lex +
the `x-amz-lex:q-in-connect:ai-agent-arn` session attribute) is fully IaC. See
`ai-agents-instructions.md` for the full recipe. (AgentCore Gateway tool registration to
Connect may be a console/API step — verify that specific surface.)

### Verified deploy gotchas — the agentic chain (all confirmed against a live deploy)

These cost real discovery time; treat them as hard requirements, not suggestions:

1. **`WISDOM_ASSISTANT` is a singleton per instance.** An instance accepts **one** Q in Connect
   assistant association (a second fails with *"Reached Integration association limit"*). Exactly
   one stack must own that association; don't declare it in two stacks.
2. **Order: Assistant → `WISDOM_ASSISTANT` association → AIAgent.** An `ORCHESTRATION` agent's
   create-call validates that its assistant is **already associated** to the instance — make the
   agent `DependsOn` the association, and pass `ConnectInstanceArn` (service-required even though
   CFN marks it optional).
3. **`AIAgent.AIAgentArn` already ends in `:$LATEST`** — use it as-is for the flow session
   attribute; do not append a version qualifier.
4. **Orchestration `AIPrompt` YAML needs `system:` *and* `messages:`** keys (`MESSAGES` ApiFormat);
   `system:` alone is rejected. Model id is a regional cross-region inference profile (the CFN
   docs' model list is not exhaustive).
5. **The Lex conduit bot has its own chain of requirements** (all verified) — see
   `ai-agents-instructions.md` for the worked template:
   - QInConnect intent references the **assistant ARN** → assistant must exist first.
   - Alias needs a **numbered `BotVersion`** (DRAFT rejected) and **`BotAliasLocaleSettings`**
     enabling each locale (else runtime *"language not enabled"*).
   - Bot needs the **`AmazonConnectEnabled = True`** tag (`BotTags`) or Connect can't use it.
   - Bot needs a **service role scoped to its assistant** that **trusts both
     `lexv2.amazonaws.com` and `lexv2.aws.internal`** (the runtime principal) — else
     *"could not access your Q In Connect Assistant"*.
   - A **published bot version snapshots the role binding at build time** — publish the version
     only after the scoped role exists; changing the role/assistant later needs a **new version**.

6. **External tools via AgentCore Gateway** — the orchestration agent reaches outside tools
   through an **AgentCore Gateway (MCP)** registered as an instance MCP-server integration. The
   gateway's inbound `CUSTOM_JWT` authorizer uses `discoveryUrl` (the Connect instance OIDC) +
   **`allowedAudience` = the gateway id** (NOT `allowedClients`; no scopes). A wrong audience
   surfaces as a misleading `insufficient_scope`. Gateway/targets are deploy-tested CFN; the Connect
   MCP-server integration (`AppIntegrations` `MCP_SERVER` app + `Connect::IntegrationAssociation`
   `APPLICATION`) is deploy-tested via a **boto3 setup custom resource** that also sets
   `allowedAudience` (one `create-stack`); the pure-CFN resource path is schema-supported but not
   separately tested; the security-profile grant + tool selection stay console/API. Full recipe in
   `ai-agents-instructions.md`.

## Flow `Content` templating

Flows reference queue/Lambda/Lex by ARN inside the **stringified** `Content`. Inject ARNs with
`Fn::Sub` (list form) — never hard-code. Full pattern + worked example: see
`author-flow-instructions.md`.

## Resource ARN attributes (use `Fn::GetAtt` / `Ref`)

Reference resources rather than hard-coding ARNs. Common attributes (confirm per resource in
the CFN template reference, as attribute names vary):
- `AWS::Connect::Instance` → `Arn` (note: `Ref` returns the **ID**, not the ARN)
- `AWS::Connect::Queue` → `QueueArn`
- `AWS::Connect::ContactFlow` → `ContactFlowArn`
- `AWS::Connect::IntegrationAssociation` → `IntegrationAssociationId`
- `AWS::Lex::BotAlias` → `Arn` (note: `Ref` returns the alias **ID**; use `GetAtt Arn` for the ARN)
- `AWS::Wisdom::AIAgent` → `AIAgentArn` (**already includes `:$LATEST`** — don't append a
  version), `AIAgentId`, `AssistantArn`; `AWS::Wisdom::Assistant` → `AssistantArn` (`Ref` =
  assistant ID; use `GetAtt AssistantArn` as the `WISDOM_ASSISTANT` `IntegrationArn`)
- `AWS::Wisdom::AIPrompt` → `AIPromptId` (the value `OrchestrationAIPromptId` expects);
  `AWS::Wisdom::AIAgentVersion` → `AIAgentArn`, `VersionNumber`

## Stack topology (one evolving Connect stack; separate domain stacks)

**Default:** a **single Connect stack** that grows over time under version control. It holds all
`AWS::Connect::*` + `AWS::Wisdom::*` (assistant + AI agent) + `AWS::Lex::*` +
`IntegrationAssociation`s + contact flows. Each feature is a reviewed commit + an
`update-stack` (in-place flow `Content` updates are no-interruption). This matches how teams
actually version and grow a contact center.

**Separate stacks per non-Connect domain.** Bedrock agents and AgentCore Gateway live in their
own stack(s), owned by the `amazon-bedrock` skill. Cross-stack references (Export/ImportValue
or SSM parameters) carry the seam (e.g. a gateway/agent ARN the Connect side consumes).

**Verified: if you split the AI layer across stacks, the chain must be LINEAR.** The agentic
dependencies form a line — *flow* needs the *bot alias*; the *bot* needs the *assistant*; the
*assistant/agent* are independent. Split it as **Wisdom (assistant + `WISDOM_ASSISTANT`
association + AI agent) → Lex (imports assistant, builds bot/alias) → Connect (imports bot alias
+ agent ARN, holds `LEX_BOT` association + flow)**. Do **not** try to put the assistant in the
Connect stack while a separate Lex stack imports it *and* the Connect flow imports the bot —
that is a **cross-stack reference cycle** CFN cannot express. A **single stack** sidesteps the
cycle entirely (intra-stack `DependsOn`/`GetAtt` resolve fine), so the choice is: one stack, or
a strictly linear Wisdom→Lex→Connect split. Either way the `WISDOM_ASSISTANT` association
(singleton) lives in exactly one stack.

**Optional (scale only):** very large estates can split the Connect stack into layers
(foundation / flows / ai) to stay under the ~500-resource per-stack limit and speed updates —
but don't do this by default; it adds cross-stack-ref complexity for little benefit on a
typical build.

## Tagging convention

Apply standard tags on every resource (from steering): e.g. `created_by`, `customer`,
`environment`. Partners reuse a base template parameterized per customer/environment rather
than forking.
