# Amazon Connect skill

Build **Amazon Connect** contact centers and **agentic customer-experience (CX)** solutions as
**infrastructure-as-code (CloudFormation)** through an AI coding agent, using a spec-driven
workflow. The skill is a **router** (`SKILL.md`) over focused sub-skills, plus a deterministic
contact-flow validator.

> **Generate-only.** The skill emits reviewable IaC and stops at a PR. It **never deploys** to live
> AWS — a pipeline (automated tests → human approval → prod) owns deployment. The deterministic
> gates (flow validator + `cfn-lint`) are the safety mechanism.

## Who it's for

AWS partners and builders working on Connect, in either lens:
- **Coming from AI / agents** (fluent in Bedrock/AgentCore, new to Connect) — it orients you to
  Connect primitives (flows, queues, routing, channels, the contact lifecycle).
- **Coming from contact center** (fluent in Connect, new to agents) — it orients you to the
  AI-agent wiring and the AgentCore handoff.

## What it builds

An end-to-end agentic contact center, incrementally:

```
Foundation (instance ref, hours, queues, routing, security)
   → Contact flows (voice/chat/task, escalation/handoff)
      → Lex V2 bot (voice conduit)
         → Q in Connect AI agent (the "brain": AWS::Wisdom::*)
            → AgentCore Gateway tools (order lookup, payments, KB retrieve, …)
```

The Q in Connect AI agent is the brain; Lex is the voice conduit; external tools attach via an
**AgentCore Gateway** (MCP). AgentCore internals are owned by the **`amazon-bedrock`** skill — this
skill owns the Connect-side wiring.

## Prerequisites

- An agent host that loads skills (e.g. Kiro CLI) with this skill available.
- `python3` (for `scripts/flow_validator.py`) and `cfn-lint` — run it via **`uvx cfn-lint`**
  (`pip install` is often blocked by PEP 668).
- AWS access **only for the deploy gate** (a sandbox/throwaway account is ideal). The skill itself
  generates files; you or your pipeline deploy.

## How to use it

Development is **incremental — one feature per spec** (Kiro-native requirements → design → tasks).
Each feature lands either as an **`update-stack`** on the evolving Connect stack (default) or as a
**new stack** (a new domain, e.g. a gateway). Just describe the feature; the router picks the
sub-skill(s) and drives the phase.

A typical feature loop:

1. **Requirements** — the skill elicits scope, channels, teams/queues, the AI-agent brain, tools,
   escalation, and success criteria, and writes **user stories + EARS acceptance criteria**.
   *e.g. "Add an inbound voice line that answers order-status questions with an AI agent and
   escalates to the billing queue after two failed turns."*
2. **Generate** — it produces CloudFormation for the feature (foundation / flow / AI), following the
   dependency + association order.
3. **Validate** — it runs the flow validator and `cfn-lint`, fixing findings.
4. **Assemble + PR** — it composes the resources into the right stack(s), emits a **deploy runbook**
   (and flags manual console steps), and hands back a PR-ready change.
5. **Deploy** — you/your pipeline run the runbook in a sandbox, then promote.

Example requests that route to sub-skills:
- "Create the foundation: an inbound queue for billing with 9–5 Sydney hours and a routing profile."
- "Author an inbound contact flow that greets, checks hours, and transfers to the billing queue."
- "Wire a Q in Connect AI agent as the brain with a Lex voice bot."
- "Expose my order-lookup Lambda as a tool for the AI agent via an AgentCore Gateway."
- "This deploy failed with `insufficient_scope` on the gateway — what's wrong?"

## Sub-skills

| Sub-skill | Use it to… | Reference |
|-----------|------------|-----------|
| `requirements-intake` | Elicit what to build; produce user stories + EARS acceptance criteria + a build map | `references/requirements-intake-instructions.md` |
| `foundation` | Generate instance/hours/queues/routing/security-profile CFN (correct ordering) | `references/foundation-instructions.md` |
| `author-flow` | Author/validate contact flows (`AWS::Connect::ContactFlow.Content`); escalation/handoff | `references/author-flow-instructions.md` (+ `flow-language-notes.md`) |
| `ai-agents` | Q in Connect AI agent + Lex conduit + AgentCore Gateway tools (all CFN) | `references/ai-agents-instructions.md` |
| `assemble-validate` | Compose into stacks, run the gates, emit the deploy runbook + PR | `references/assemble-validate-instructions.md` |
| `troubleshoot` | Diagnose deploy/validation/runtime failures (symptom → cause → fix) | `references/troubleshoot-instructions.md` |

`references/shared-foundation-dependency-and-associations.md` is the cross-cutting reference (the
dependency graph, the association traps, stack topology) loaded alongside every sub-skill.

## Scripts

**Flow validator** — deterministic, stdlib-only check of contact-flow JSON before it ever reaches AWS:

```bash
python3 scripts/flow_validator.py <flow.json> --channel voice --flow-type inbound
```

It enforces the flow `Version` (`2019-10-30`), known block `Type`s + parameter shapes, and graph
wiring. A worked example flow (Q in Connect AI-agent pattern) is in
`references/examples/ai-agent-flow-example.json`.

**Flow layout** — AI-authored flows omit `Metadata` positions, so the designer renders every block
stacked at (0,0). This writes a tidy left-to-right layered layout (run on the flow JSON before
embedding into CFN):

```bash
python3 scripts/flow_layout.py <flow.json> --in-place
```

## Topology & incremental model

- **Single evolving Connect stack (default):** grows via `update-stack` under version control; each
  feature is a reviewed commit.
- **Linear multi-stack (when domains are owned separately):** **Wisdom → Lex → Connect** plus a
  separate AgentCore gateway stack — must be linear (no cross-stack cycles).
- Invariants: **`WISDOM_ASSISTANT` is a singleton per instance**; **one gateway per MCP server /
  one instance per gateway**.

## Guardrails & scope

- **Generate-only** — no live deploys; no number porting / telephony / identity-management setup
  (call those out as pipeline/manual prerequisites).
- **Manual handoffs** (console/API today, not CFN): the security-profile *AgentCore gateway tools*
  grant and selecting tools on the AI agent.
- **AgentCore internals** (runtime, gateway, memory) → use the **`amazon-bedrock`** skill.

## Layout

```
amazon-connect/
├─ SKILL.md                         # router: lenses, operating procedure, sub-skill registry
├─ README.md                        # this file
├─ scripts/
│  ├─ flow_validator.py             # deterministic contact-flow JSON validator
│  └─ flow_layout.py                # deterministic designer layout (sets Metadata x/y)
└─ references/
   ├─ shared-foundation-dependency-and-associations.md
   ├─ requirements-intake-instructions.md
   ├─ foundation-instructions.md
   ├─ author-flow-instructions.md
   ├─ flow-language-notes.md
   ├─ ai-agents-instructions.md
   ├─ assemble-validate-instructions.md
   ├─ troubleshoot-instructions.md
   └─ examples/ai-agent-flow-example.json
```

## Status

v1 ships all six router sub-skills, the shared reference, and the flow validator. The Lex conduit,
Q in Connect orchestration agent, and AgentCore Gateway tool integration were **hardened against
real sandbox deploys**, and those findings are baked into the references and `troubleshoot`.
