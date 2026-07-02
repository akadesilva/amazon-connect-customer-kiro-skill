# Sub-skill: requirements-intake

Drive the **requirements phase** of a feature's Kiro-native spec: turn a fuzzy ask into
**user stories + EARS acceptance criteria** and a **build map** (which sub-skills realize it,
append-vs-new-stack, manual handoffs). This **steers** the host's native requirements → design →
tasks flow; it does not replace or reformat it. Load
`shared-foundation-dependency-and-associations.md` alongside this.

## How to run it (flexible, not a script)

- **Adaptive.** Ask only what's missing for *this* feature; infer sensible defaults and confirm
  them rather than interrogating. Scale intake to the increment — "add a billing queue" is a few
  questions; "add an agentic order line" is broader. This matches the spec-per-feature model.
- **Dual-lens** (reuse the lenses in `SKILL.md`, don't restate them): for the **AI-practice**
  persona, probe Connect primitives (flows, queues, routing, channels, lifecycle); for the
  **contact-center** persona, probe the AI-agent/tool wiring and the AgentCore handoff.
- **Surface guardrails early** so requirements stay realistic (see "Guardrails to raise up front").
- The catalog and templates below are **prompts to adapt**, not a fixed form.

## Elicitation catalog (pick what's relevant)

1. **Scope & mode** — greenfield vs migration; existing instance (reference its ARN) or create;
   which feature/increment this spec covers.
2. **Channels** — voice / chat / task (drives routing `MediaConcurrencies` + flow types).
3. **Teams / queues / routing / hours** — who handles what; hours of operation + time zone;
   priorities/overflow.
4. **AI-agent brain** (if agentic) — the job (self-service tasks, FAQ, triage); orchestration vs
   answer-recommendation; **tools** needed (order lookup, payments, KB retrieve → AgentCore
   Gateway); guardrails; persona; locale(s).
5. **Escalation / handoff** — trigger conditions; target queue; what context/transcript to pass.
6. **Integrations** — CRM, backends, existing Lambdas/APIs the flow or tools call.
7. **NFRs** — latency expectations; volume/scale; compliance (PII, recording); region.
8. **Success criteria / test** — the concrete acceptance (e.g. "a call to the number reaches the
   order agent and can look up an order and escalate on failure").

## Greenfield vs migration (light branch)

- **Greenfield:** create/reference the instance; build foundation → flows → AI incrementally.
- **Migration:** capture the current platform and the queues/flows/prompts to **replicate**, and a
  **phased cutover** (e.g. shadow a single queue first). ⚠️ **Out of generate-only scope:** number
  porting, telephony/DID provisioning, and identity-management setup — call these out as manual /
  pipeline prerequisites, don't try to encode them.

## Writing acceptance criteria in EARS

Narrative stays as plain **user stories** ("As a caller, I want …, so that …"); **acceptance
criteria are EARS** (testable). Patterns + Connect examples:

- **Ubiquitous** — "The inbound flow shall set the language to `en-AU` before prompting."
- **Event-driven (WHEN)** — "WHEN a caller reaches the inbound flow outside business hours, the
  system shall play the closed-hours prompt and offer a callback."
- **State-driven (WHILE)** — "WHILE the Q in Connect session is active, the flow shall pass the
  `x-amz-lex:q-in-connect:ai-agent-arn` session attribute on each Lex turn."
- **Unwanted (IF/THEN)** — "IF the AI agent cannot resolve the intent after 2 turns, THEN the
  system shall escalate to the billing queue with the transcript attached."
- **Optional/feature (WHERE)** — "WHERE order-status tooling is enabled, the AI agent shall call
  `get_order_status` before answering delivery questions."

Good criteria are singular, observable, and map to something the deterministic gates or a sandbox
call can check.

## Output contract → hand to design

The requirements phase should end with:
- **User stories** (narrative) + **EARS acceptance criteria** (testable).
- A **build map**: each requirement → the sub-skill that realizes it (`foundation` / `author-flow`
  / `ai-agents`) → its **stack landing** (append to the evolving stack, or a new stack).
- The **manual handoffs** it will require (security-profile grant + AI-agent tool selection;
  telephony/number porting for migrations).
- **Success criteria** (how it'll be verified).

Design then cites the sub-skills that realize each requirement; `assemble-validate` composes and
gates; `troubleshoot` covers failures.

## Guardrails to raise up front

- **Generate-only** — emits IaC + a runbook; never deploys, no number porting/telephony.
- **`WISDOM_ASSISTANT` is a singleton per instance** — one assistant; a feature reuses it.
- **One gateway per MCP server; one instance per gateway** — plan tool grouping accordingly.
- **Manual handoffs** — the security-profile AgentCore-gateway-tools grant + selecting tools on the
  agent are console/API today; include them in the plan, not the CFN.

## Definition of done

Requirements are **testable EARS**, **scoped to the feature**, mapped to sub-skills + a stack
landing, with the manual handoffs and success criteria named — enough for the design phase to
proceed without re-eliciting.
