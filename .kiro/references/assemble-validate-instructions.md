# Sub-skill: assemble + validate

Stitch the resources produced by `foundation`, `author-flow`, and `ai-agents` into deployable
CloudFormation, run the validation gates, and prep a reviewable PR. **Generate-only:** this
sub-skill emits IaC + a deploy runbook; it never deploys. Load
`shared-foundation-dependency-and-associations.md` alongside this.

## When this runs

After the layer sub-skills have generated resources — to compose them into stacks, wire the
cross-references, validate, and package for review.

## Step 1 — choose the stack layout

Two supported shapes (see the stack-topology section of `shared-foundation`):

- **Single evolving Connect stack (default).** All `AWS::Connect::*` + `AWS::Wisdom::*` +
  `AWS::Lex::*` + `IntegrationAssociation`s + flows in one stack that grows via `update-stack`.
  Simplest; no cross-stack refs; intra-stack `DependsOn`/`GetAtt` resolve cleanly.
- **Linear multi-stack (when domains are owned separately).** **Wisdom → Lex → Connect**, plus a
  separate **AgentCore gateway** stack (owned by the `amazon-bedrock` skill). Must be **linear** —
  the flow needs the bot alias, the bot needs the assistant; a non-linear split is a **cross-stack
  reference cycle CFN can't express**.

Invariants either way:
- **`WISDOM_ASSISTANT` is a singleton per instance** — exactly one stack owns that association.
- Build order: **instance → hours → queues → routing/security → integration associations → flows**;
  AI layer: **assistant → `WISDOM_ASSISTANT` association → AI agent**, and **assistant → Lex bot →
  flow**.

## Step 2 — wire the references

- Within a stack: `!GetAtt`/`!Ref` (never hard-code ARNs). Make the flow (and the associations it
  needs) explicit with `DependsOn`.
- Across stacks: `Export`/`Fn::ImportValue` (or SSM parameters) — e.g. Wisdom exports the assistant
  ARN + AI-agent version ARN; Lex imports the assistant, exports the bot alias ARN; Connect imports
  both. When an imported value changes (e.g. a rebuilt Lex alias ARN), **redeploy the importing
  stack** so the flow `Content` re-resolves.
- Flow `Content` is stringified — inject ARNs with `Fn::Sub` (list form). See `author-flow`.

## Step 3 — validation gates (in order)

1. **cfn-lint every template:** `uvx cfn-lint <template>` (use `uvx`; `pip install` is often blocked
   by PEP 668). Fix all errors — it catches bad `GetAtt` attributes, enum values, and missing
   required properties for `AWS::Connect::*`, `AWS::Wisdom::*`, `AWS::Lex::*`,
   `AWS::BedrockAgentCore::*`.
2. **Validate every flow:** `python3 scripts/flow_validator.py <flow.json> --channel <voice|chat>
   --flow-type <inbound|...>`. Confirms `Version: 2019-10-30`, block params, and wiring.
3. **Cross-stack sanity:** every `Fn::ImportValue` has a matching `Export`; the dependency graph is
   linear (no cycles); the `WISDOM_ASSISTANT` association appears in exactly one stack.
4. **Sandbox deploy is the real gate (operator step).** Emit the ordered deploy runbook (below); the
   reviewer/operator runs it in a throwaway/sandbox account. Watch stack events; a stack that hangs
   ~1 hour is a non-responding custom resource (see `troubleshoot`).

## Step 4 — the deploy runbook (emit alongside the PR)

Ordered, copy-pasteable, parameterized. Typical multi-stack order:

1. **Foundation** (if not already present) — exports the instance/queue ARNs.
2. **Wisdom** — assistant + `WISDOM_ASSISTANT` association + AIPrompt + AIAgent (+ version).
3. **Lex** — imports the assistant ARN; builds bot + numbered version + alias (locale settings +
   `AmazonConnectEnabled` tag + scoped role w/ dual trust). Exports the bot alias ARN.
4. **Connect** — imports the bot alias + agent ARNs; adds the `LEX_BOT` association + the flow.
5. **AgentCore gateway** (optional tools) — one-go via the setup custom resource (audience +
   MCP-server registration). See `ai-agents-instructions.md`.

**Flag the manual handoff explicitly** (not yet IaC): the **security-profile AgentCore-gateway-tools
grant** + **selecting tools on the AI agent** are console/API steps.

## Step 5 — prep the PR

Include in the description:
- **Summary** of what changed (feature / new team / AI capability).
- **Resources** added/modified per stack.
- **Validation evidence** — cfn-lint clean, `flow_validator` pass; sandbox deploy result if run.
- **Deploy order** (the runbook) + any **manual/console steps** (security profile, tool selection).
- **Rollback** notes (delete-stack ordering is the reverse; note the gateway custom resource cleans
  up its app + association on delete, association-before-app).

Keep the PR title < 70 chars; details in the body. Do not push to protected branches without
permission; do not deploy from the PR.

## Definition of done

Every template passes `cfn-lint`; every flow passes `flow_validator.py`; imports/exports resolve
and the graph is acyclic with a single `WISDOM_ASSISTANT` owner; a deploy runbook + manual-steps
list are included; ARNs are referenced not hard-coded; resources are parameterized for reuse.
