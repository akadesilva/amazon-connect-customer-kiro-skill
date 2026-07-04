# Sub-skill: troubleshoot

Diagnose failures across the stack: **CFN/validation**, **flow authoring**, **foundation**, the
**Lex conduit**, **Q in Connect AI agents**, **AgentCore Gateway tools**, and **custom-resource /
one-go** deploys. Most entries below are **deploy-verified** (seen and fixed against a live
sandbox). Load `shared-foundation-dependency-and-associations.md` alongside this.

## Triage — where to look first

1. **CFN stack events** (the failing resource + reason):
   `aws cloudformation describe-stack-events --stack-name <s> --query "StackEvents[?contains(ResourceStatus,'FAILED')].[LogicalResourceId,ResourceStatusReason]" --output text`
2. **Template lint:** `uvx cfn-lint <template>` (use `uvx`; `pip install` is blocked by PEP 668 on
   many machines). cfn-lint knows the newer `AWS::BedrockAgentCore::*` / `AWS::Wisdom::*` schemas
   and catches bad `GetAtt` attributes and enum values.
3. **Flow JSON:** `python3 scripts/flow_validator.py <file> --channel voice --flow-type inbound`.
4. **Runtime (contact) errors:** the Connect **flow CloudWatch logs** — add a *Set logging
   behavior* block; log group `/aws/connect/<instance-alias>`. Each block logs its
   `ContactFlowModuleType` + `Identifier`; errors include an `ErrorDetails` object.
5. **Lex errors:** enable Lex V2 conversation logs.
6. **Gateway errors:** enable the gateway **APPLICATION_LOGS**
   (`/aws/vendedlogs/bedrock-agentcore/gateway/APPLICATION_LOGS/<gateway-id>`); and
   `curl <gateway-url>/.well-known/oauth-protected-resource` to see `authorization_servers` +
   `scopes_supported`.

## CFN / validation

- **`E1010 '<Attr>' is not one of [...]`** — wrong `Fn::GetAtt`. Notably
  `AWS::BedrockAgentCore::Gateway` exposes **`GatewayIdentifier`, `GatewayArn`, `GatewayUrl`** — there
  is **no `GatewayId`** attribute.
- **Stack stuck ~1 hour then rolls back** — almost always a **custom resource that never sent a
  response**. See the custom-resource section.

## Flow authoring

- **`Invalid Contact Flow ... Version`** — the flow `Content` `Version` must be **`2019-10-30`**
  (`2019-10-01` is rejected). `flow_validator.py` errors on the bad value.
- **Flow can't reference a queue/Lambda/Lex/bot** — the target must **exist and be associated** to
  the instance (`IntegrationAssociation`) *before* the flow, and ARNs must be injected into the
  stringified `Content` via `Fn::Sub` (never hard-coded).
- **"The Lambda Function Returned An Error" on a Lambda that succeeded** — Contact-flow
  `InvokeLambdaFunction` with `ResponseValidation: ResponseType=STRING_MAP` requires the Lambda to
  return a **flat map of string→string**. A list or nested object value in the response causes
  Connect to report "The Lambda Function Returned An Error" and take the error branch — even though
  the Lambda ran to 200 with no exception (including completing side-effects like
  `UpdateSessionData`). Fix: ensure every value in the return dict is a plain string (e.g.
  `",".join(items)` for lists).

## Foundation

- **`Queue` create fails** — needs a valid `HoursOfOperationArn`; create hours first, reference via
  `GetAtt`.
- **`RoutingProfile` create fails** — requires **both** `MediaConcurrencies` and a
  `DefaultOutboundQueueArn`.
- **"instance not found"** — `InstanceArn` everywhere is the **ARN**, not the instance id.

## Lex conduit (Q in Connect voice front-end)

- **Runtime: "does not have Language `<locale>` enabled"** — the CFN-created `BotAlias` is missing
  **`BotAliasLocaleSettings`** enabling that locale. (The auto-created `TestBotAlias` enables locales
  for you; a custom alias serves none until listed.) Surfaces only on a call.
- **Alias create fails / DRAFT rejected** — a CFN/API alias needs a **numbered `BotVersion`**; create
  `AWS::Lex::BotVersion` and point the alias at `!GetAtt BotVersion.BotVersion`. Also don't name the
  alias `TestBotAlias` (auto-created).
- **Bot not usable/visible to Connect** — the bot needs the **`AmazonConnectEnabled = True`** tag
  (`BotTags`).
- **Runtime: "Amazon Lex could not access your Q In Connect Assistant"** — the bot's service role
  either (a) isn't **scoped to that assistant**, or (b) doesn't **trust the Lex runtime principal**.
  The role must trust **both** `lexv2.amazonaws.com` (build) **and** `lexv2.aws.internal` (runtime,
  with `aws:SourceAccount` + `aws:SourceArn bot-alias/*`), and allow `wisdom:CreateSession`/
  `GetAssistant` on `assistant/<id>`(+`/*`) and `wisdom:SendMessage`/`GetNextMessage` on
  `session/<id>/*`.
- **Fixed the role but runtime still fails** — a **published bot version snapshots the role binding
  at build time**. Cut a **new version** and repoint the alias; fixing the role alone doesn't repair
  an already-published version.

## Q in Connect / AI agents

- **"Reached Integration association limit for the Amazon Connect instance"** — `WISDOM_ASSISTANT`
  is a **singleton per instance**. Only one assistant may be associated; own that association in one
  stack.
- **`ORCHESTRATION` agent create fails: assistant not associated** — create the `WISDOM_ASSISTANT`
  association **before** the agent (`DependsOn`), and pass **`ConnectInstanceArn`** (service-required
  even though CFN marks it optional).
- **"Prompt is not in expected YAML format"** — the orchestration `AIPrompt` YAML needs **both**
  `system:` and `messages:` top-level keys.
- **"Prompt must not contain illegally formatted variable names"** — **any** `{{...}}` in the
  prompt is parsed as a variable reference. Only valid `{{$....}}` forms are allowed. A literal
  example like `{{CUSTOMER_PHONE}}` (e.g. in a guardrail "never use a placeholder like
  {{CUSTOMER_PHONE}}") triggers this error. Rephrase or remove the offending text. Underscores in
  Custom keys are fine — `{{$.Custom.phone_number}}` saves and resolves correctly.
- **`{{$.Custom.*}}` renders empty / agent doesn't see custom data** — Custom prompt variables are
  populated **only** via `qconnect UpdateSessionData`. Lex session attributes and contact
  attributes do NOT populate them. If the variable isn't set via the API, it silently interpolates
  to an empty string. Fix: add an `InvokeLambdaFunction` block (between `CreateWisdomSession` and
  `ConnectParticipantWithLexBot`) that calls `UpdateSessionData` with the data. See the "Passing
  custom data" section in `ai-agents-instructions.md`.
- **Agent version ARN wrong in the flow** — `AIAgent.AIAgentArn` **already ends in `:$LATEST`**; use
  it as-is, don't append.
- **Model id rejected** — use the **regional cross-region inference profile** (e.g. `au.anthropic...`
  in ap-southeast-2); the CFN docs' model list is not exhaustive.

### How to trace an AI agent turn (`qconnect list-spans`)

- **`aws qconnect list-spans --assistant-id <id> --session-id <id>`** returns per-turn spans:
  `invoke_agent` / `inference` / `execute_tool`, each with `inputMessages`, `outputMessages`
  (`text` / `toolUse{name,arguments}` / `toolResult` / `reasoning`), and the **resolved
  `systemInstructions`** — great for confirming whether a `{{$.Custom.*}}` variable actually
  resolved or rendered empty.
- **Resolve contactId → sessionId:**
  `aws qconnect search-sessions --assistant-id <id> --search-expression '{"filters":[{"field":"NAME","operator":"EQUALS","value":"<contactId>"}]}'`
  (session `NAME` == contactId; only `EQUALS` is supported — you can't list "latest"). Or:
  `aws connect describe-contact --instance-id <id> --contact-id <id>` → `.Contact.WisdomInfo.SessionArn`.
- This is how hypotheses are verified: check the resolved system prompt in the span to see if
  the Custom variable populated or stayed empty.

## AgentCore Gateway tools

- **`403 insufficient_scope` on gateway calls** — misleading. If
  `/.well-known/oauth-protected-resource` shows **`scopes_supported: []`**, it's really an
  **audience mismatch**: set `AllowedAudience = <gateway id>` and **remove any `allowedClients`**
  (a stale/placeholder `allowedClients` rejects Connect's token). The `aud` claim Connect mints =
  the gateway id (documented only in the AWS workshop).
- **`401 invalid_token` / "Missing Bearer token"** — no/invalid token reaching the gateway.
- **Tools don't appear at the agent even with the Administrator security profile** — the `tools/list`
  discovery call is being rejected at the **gateway** (audience), not a Connect-permission problem.
  Fix the gateway audience first.
- **Diagnostics that do / don't help:** the gateway **APPLICATION_LOGS** show the error;
  `oauth-protected-resource` shows the trust anchors. **`ExceptionLevel: DEBUG` does NOT** reveal
  token claims, and **CloudTrail** shows only management events (not the data-plane JWT).
- **`CreateIntegrationAssociation` (APPLICATION) errors:**
  - *"SourceApplicationUrl, SourceApplicationName and SourceType should be empty ..."* — for
    `APPLICATION`, pass **only** `InstanceId` + `IntegrationType` + `IntegrationArn`.
  - *"Access denied updating the Amazon Connect service-linked role"* — the caller needs
    **`iam:PutRolePolicy`/`DeleteRolePolicy` on `role/aws-service-role/connect.amazonaws.com/*`**.
  - *"not authorized ... app-integrations:CreateApplicationAssociation"* — add that action (+
    `Delete*`/`List*ApplicationAssociation`).
  - *"An Application with ApplicationAssociations cannot be deleted"* — on teardown, delete the
    **integration association first, then the application**.

## Custom resource / one-go deploys

- **Stack hangs ~1 hour on a `Custom::` resource** — the Lambda didn't send a response to the
  pre-signed `ResponseURL`. Mitigations baked into the pattern: **fail-fast `FAILED` on any
  exception**, a **timeout on the callback** PUT, and a **never-throw** wrapper around it.
- **Unblock a stuck stack manually** — the handler logs its **input event** first; grab it from
  CloudWatch, hand-invoke the function (or re-create the response) to complete the resource.
- **Develop custom resources out-of-band** — deploy a skeleton that only returns SUCCESS, then
  iterate with `aws lambda update-function-code` + `aws lambda invoke` on synthetic
  `Create`/`Update`/`Delete` events. Never debug logic *through* CFN deploys.
- **`allowedAudience` self-reference** — it must equal the gateway's own id (unknown pre-create).
  Use a small setup custom resource (reads `!GetAtt Gateway.GatewayIdentifier`, calls
  `update-gateway`) or a two-phase parameter deploy.

## Latency (Lex / Q in Connect)

- **MCP tool calls have a ~30s timeout** — a slow tool backend terminates the turn; keep tool
  Lambdas/APIs fast.
- **Slow agent responses** — simplify the prompt (remove heavy multi-step reasoning), prefer a
  faster model where acceptable, and keep tool schemas tight.
- For deeper latency analysis, capture Q in Connect + Lex + Connect logs together and align on the
  `contactId` / `traceId`.

## WhatsApp / End User Messaging Social (channel-specific)

- **JPEG/PNG must be ≤ 5 MB** — `PostWhatsAppMessageMedia` returns
  `InvalidParametersException: Provided parameters are not valid` on oversize (misleading error).
  Video/audio limit is 16 MB; documents 100 MB.
- **`originationPhoneNumberId`** for `SendWhatsAppMessage`/`PostWhatsAppMessageMedia` is the AWS
  End User Messaging Social **"Phone number ID"** (format `phone-number-id-...` or the ARN) —
  **not** Meta's phone-number id.
- **Sending media = 2 steps:** `post_whatsapp_message_media` (uploads from S3 → mediaId) then
  `send_whatsapp_message` (`type:"image"`, `image:{id}`). Message body is the WhatsApp Cloud API
  JSON; interactive buttons/lists use `type:"interactive"`.

## Definition of done

The failure is traced to a specific resource/claim/permission with a cited log or command output;
the fix is applied and re-verified (re-deploy, re-invoke, or a fresh contact); and if it's a new
pattern, it's added to this catalog.
