#!/usr/bin/env python3
"""Amazon Connect contact flow validator.

Deterministic, stdlib-only validation of contact flow JSON (the
`AWS::Connect::ContactFlow.Content` blob). Catches the failure modes AI agents
produce: hallucinated block types, dangling NextAction targets, malformed
identifiers, missing terminal transitions, and per-block parameter mistakes.

Facts encoded here come from the Amazon Connect Flow language reference and are
documented in references/flow-language-notes.md (verified 2026).

Usage:
    python3 flow_validator.py <flow.json | template.json | template.yaml>
    python3 flow_validator.py flow.json --channel voice --flow-type inbound

Input detection:
    * A flow JSON document (has "Actions"/"StartAction") is validated directly.
    * A CloudFormation template (has "Resources") has every
      AWS::Connect::ContactFlow / ContactFlowModule Content extracted and validated.
      JSON templates are supported natively; YAML requires PyYAML (optional).

Exit status: 0 if no errors, 1 if any errors. Warnings do not fail.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# --- Verified constants (see references/flow-language-notes.md) ---------------

CONTACT_ACTIONS = {
    "CompleteOutboundCall", "CreateCase", "CreateTask", "CreateWisdomSession",
    "DequeueContactAndTransferToQueue", "EndFlowModuleExecution", "GetCase",
    "InvokeFlowModule", "StartOutboundChatContact", "TagContact",
    "TransferContactToAgent", "TransferContactToQueue", "UnTagContact",
    "UpdateCase", "UpdateContactAttributes", "UpdateContactCallbackNumber",
    "UpdateContactData", "UpdateContactEventHooks", "UpdateContactMediaProcessing",
    "UpdateContactMediaStreamingBehavior", "UpdateContactRecordingAndAnalyticsBehavior",
    "UpdateContactRecordingBehavior", "ResumeContact", "UpdateContactRoutingBehavior",
    "UpdateContactTargetQueue", "UpdateContactTextToSpeechVoice",
    "UpdatePreviousContactParticipantState",
}
FLOW_CONTROL_ACTIONS = {
    "CheckHoursOfOperation", "CheckMetricData", "CheckOutboundCallStatus",
    "CheckVoiceId", "Compare", "DistributeByPercentage", "EndFlowExecution",
    "GetMetricData", "Loop", "StartVoiceIdStream", "TransferToFlow",
    "UpdateFlowAttributes", "UpdateFlowLoggingBehavior", "UpdateRoutingCriteria", "Wait",
}
INTERACTION_ACTIONS = {
    "AssociateContactToCustomerProfile", "CreateCallbackContact",
    "CreateCustomerProfile", "InvokeLambdaFunction", "GetCustomerProfile",
    "GetCustomerProfileObject", "GetCalculatedAttributesForCustomerProfile",
    "UpdateCustomerProfile",
}
PARTICIPANT_ACTIONS = {
    "ConnectParticipantWithLexBot", "DisconnectParticipant", "GetParticipantInput",
    "MessageParticipant", "MessageParticipantIteratively", "ShowView",
}
ALLOWED_TYPES = (
    CONTACT_ACTIONS | FLOW_CONTROL_ACTIONS | INTERACTION_ACTIONS | PARTICIPANT_ACTIONS
)

# Actions that terminate the flow -> must have empty/transition-less Transitions.
TERMINAL_TYPES = {"DisconnectParticipant", "EndFlowExecution", "TransferContactToAgent"}

OPERATORS = {
    "Equals", "TextStartsWith", "TextEndsWith", "TextContains",
    "NumberGreaterThan", "NumberGreaterOrEqualTo", "NumberLessThan",
    "NumberLessOrEqualTo",
}

# Identifier rules.
DISALLOWED_ID_CHARS = set("%:(\\/)=$,;[]{}")
RESERVED_IDS = {
    "__proto__", "constructor", "__defineGetter__", "__defineSetter__",
    "toString", "hasOwnProperty", "isPrototypeOf", "propertyIsEnumerable",
    "toLocaleString", "valueOf",
}
MAX_ID_LEN = 50
MAX_BLOCKS = 200

# Channel restrictions (verified per-block).
VOICE_ONLY_TYPES = {"GetParticipantInput", "TransferContactToAgent"}
CHAT_ONLY_TYPES = {"Wait"}

# Flow-type restrictions (subset that v1 cares about).
# EndFlowExecution only in whisper/customer-queue; TransferContactToQueue and
# UpdateContactTargetQueue only in inbound/transfer.
FLOW_TYPE_RESTRICTIONS = {
    "EndFlowExecution": {"whisper", "customer-queue"},
    "TransferContactToQueue": {"inbound", "transfer"},
    "UpdateContactTargetQueue": {"inbound", "transfer"},
    "CheckHoursOfOperation": {"inbound", "transfer", "customer-queue"},
}

CFN_FLOW_TYPES = {"AWS::Connect::ContactFlow", "AWS::Connect::ContactFlowModule"}


class Report:
    def __init__(self, label: str) -> None:
        self.label = label
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, msg: str) -> None:
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def ok(self) -> bool:
        return not self.errors


# --- Intrinsic handling -------------------------------------------------------

def coerce_content_to_str(content) -> str | None:
    """Extract the flow JSON string from a CFN Content value.

    Handles a plain string, {"Fn::Sub": "..."} and {"Fn::Sub": ["...", {...}]}.
    """
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        if "Fn::Sub" in content:
            sub = content["Fn::Sub"]
            if isinstance(sub, str):
                return sub
            if isinstance(sub, list) and sub and isinstance(sub[0], str):
                return sub[0]
        # Some templates inline the parsed object directly.
        if "Actions" in content or "StartAction" in content:
            return json.dumps(content)
    return None


def parse_flow_json(text: str, report: Report):
    """Parse a flow JSON string. CFN ${...} tokens live inside string values, so
    standard JSON parsing succeeds; if not, neutralize tokens and retry."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        neutralized = re.sub(r"\$\{[^}]+\}", "INTRINSIC", text)
        try:
            return json.loads(neutralized)
        except json.JSONDecodeError as e:
            report.error(f"Content is not valid JSON: {e}")
            return None


# --- Core flow validation -----------------------------------------------------

def validate_flow(flow: dict, report: Report, channel: str | None,
                  flow_type: str | None) -> None:
    if not isinstance(flow, dict):
        report.error("Flow is not a JSON object.")
        return

    if "Version" not in flow:
        report.warn("Missing 'Version' (use \"2019-10-30\").")
    elif flow.get("Version") == "2019-10-01":
        report.error("Flow 'Version' \"2019-10-01\" is rejected by the Amazon Connect service "
                     "(generic 400). Use \"2019-10-30\". (Verified against a live deploy.)")

    actions = flow.get("Actions")
    if not isinstance(actions, list):
        report.error("Missing or non-list 'Actions'.")
        return
    if len(actions) == 0:
        report.error("'Actions' is empty.")
        return
    if len(actions) > MAX_BLOCKS:
        report.error(f"Flow has {len(actions)} blocks; limit is {MAX_BLOCKS}.")

    # Build identifier index.
    ids: dict[str, dict] = {}
    for i, act in enumerate(actions):
        if not isinstance(act, dict):
            report.error(f"Action #{i} is not an object.")
            continue
        ident = act.get("Identifier")
        if not isinstance(ident, str) or not ident:
            report.error(f"Action #{i} missing string 'Identifier'.")
            continue
        validate_identifier(ident, report)
        if ident in ids:
            report.error(f"Duplicate Identifier: {ident!r}.")
        ids[ident] = act

    # StartAction.
    start = flow.get("StartAction")
    if not isinstance(start, str) or not start:
        report.error("Missing 'StartAction'.")
    elif start not in ids:
        report.error(f"StartAction {start!r} does not reference an existing Identifier.")

    # Per-action validation.
    for act in actions:
        if not isinstance(act, dict) or "Identifier" not in act:
            continue
        validate_action(act, ids, report, channel, flow_type)

    # Reachability (warning only).
    if isinstance(start, str) and start in ids:
        check_reachability(start, ids, report)


def validate_identifier(ident: str, report: Report) -> None:
    if len(ident) > MAX_ID_LEN:
        report.error(f"Identifier {ident!r} exceeds {MAX_ID_LEN} chars.")
    bad = sorted(set(ident) & DISALLOWED_ID_CHARS)
    if bad:
        report.error(f"Identifier {ident!r} contains disallowed chars: {' '.join(bad)}")
    if ident in RESERVED_IDS:
        report.error(f"Identifier {ident!r} is a reserved string.")


def _transition_targets(transitions: dict) -> list[tuple[str, str]]:
    """Return (target_identifier, context) pairs declared in a Transitions obj."""
    targets = []
    nxt = transitions.get("NextAction")
    if isinstance(nxt, str):
        targets.append((nxt, "NextAction"))
    for err in transitions.get("Errors", []) or []:
        if isinstance(err, dict) and isinstance(err.get("NextAction"), str):
            targets.append((err["NextAction"], f"Errors[{err.get('ErrorType')}]"))
    for cond in transitions.get("Conditions", []) or []:
        if isinstance(cond, dict) and isinstance(cond.get("NextAction"), str):
            targets.append((cond["NextAction"], "Conditions"))
    return targets


def validate_action(act: dict, ids: dict, report: Report, channel: str | None,
                     flow_type: str | None) -> None:
    ident = act["Identifier"]
    atype = act.get("Type")
    where = f"[{ident}]"

    if not isinstance(atype, str):
        report.error(f"{where} missing string 'Type'.")
        return
    if atype not in ALLOWED_TYPES:
        report.error(f"{where} unknown block Type {atype!r} (not a valid flow action).")
        return

    transitions = act.get("Transitions")
    if not isinstance(transitions, dict):
        report.error(f"{where} {atype}: missing 'Transitions' object.")
        transitions = {}

    # Terminal-action transition rules.
    targets = _transition_targets(transitions)
    if atype in TERMINAL_TYPES:
        if targets:
            report.error(f"{where} {atype} is terminal but declares transitions "
                         f"({', '.join(c for _, c in targets)}); use empty Transitions {{}}.")
    # Dangling-target check (all types).
    for target, ctx in targets:
        if target not in ids:
            report.error(f"{where} {atype}: {ctx} -> {target!r} is a dangling reference "
                         f"(no such Identifier).")

    # Condition operator validity.
    for cond in transitions.get("Conditions", []) or []:
        if isinstance(cond, dict):
            c = cond.get("Condition", {})
            op = c.get("Operator") if isinstance(c, dict) else None
            if op is not None and op not in OPERATORS:
                report.error(f"{where} {atype}: invalid Condition Operator {op!r}.")

    # Channel restrictions.
    if channel:
        if atype in VOICE_ONLY_TYPES and channel != "voice":
            report.error(f"{where} {atype} is voice-only but channel is {channel!r}.")
        if atype in CHAT_ONLY_TYPES and channel != "chat":
            report.error(f"{where} {atype} is chat-only but channel is {channel!r}.")

    # Flow-type restrictions.
    if flow_type and atype in FLOW_TYPE_RESTRICTIONS:
        allowed = FLOW_TYPE_RESTRICTIONS[atype]
        if flow_type not in allowed:
            report.error(f"{where} {atype} not allowed in flow-type {flow_type!r} "
                         f"(allowed: {', '.join(sorted(allowed))}).")

    # Per-block parameter checks (v1 subset).
    params = act.get("Parameters", {})
    if not isinstance(params, dict):
        report.error(f"{where} {atype}: 'Parameters' must be an object.")
        params = {}
    validate_params(atype, params, transitions, where, report)


def _exactly_one(params: dict, keys: list[str]) -> int:
    return sum(1 for k in keys if k in params and params[k] not in (None, ""))


def validate_params(atype: str, params: dict, transitions: dict, where: str,
                     report: Report) -> None:
    if atype in ("MessageParticipant", "GetParticipantInput", "ConnectParticipantWithLexBot"):
        n = _exactly_one(params, ["PromptId", "Text", "SSML"])
        if atype == "MessageParticipant" and n == 0 and "Media" not in params:
            report.warn(f"{where} {atype}: no prompt (PromptId/Text/SSML/Media) specified.")
        if n > 1:
            report.error(f"{where} {atype}: PromptId, Text, and SSML are mutually exclusive.")

    if atype == "ConnectParticipantWithLexBot":
        if _exactly_one(params, ["LexV2Bot", "LexBot"]) != 1:
            report.error(f"{where} ConnectParticipantWithLexBot: specify exactly one of "
                         f"LexV2Bot or LexBot.")
        v2 = params.get("LexV2Bot")
        if isinstance(v2, dict) and not v2.get("AliasArn"):
            report.error(f"{where} LexV2Bot requires 'AliasArn'.")

    if atype == "InvokeLambdaFunction":
        if not params.get("LambdaFunctionARN"):
            report.error(f"{where} InvokeLambdaFunction requires 'LambdaFunctionARN'.")
        t = params.get("InvocationTimeLimitSeconds")
        if isinstance(t, (int, str)):
            try:
                tv = int(t)
                if not (1 <= tv <= 8):
                    report.error(f"{where} InvocationTimeLimitSeconds must be 1-8 (got {tv}).")
            except ValueError:
                pass
        it = params.get("InvocationType")
        if it is not None and it not in ("SYNCHRONOUS", "ASYNCHRONOUS"):
            report.error(f"{where} InvocationType must be SYNCHRONOUS or ASYNCHRONOUS.")

    if atype == "UpdateContactTargetQueue":
        if _exactly_one(params, ["QueueId", "AgentId"]) != 1:
            report.error(f"{where} UpdateContactTargetQueue: specify exactly one of "
                         f"QueueId or AgentId.")

    if atype == "UpdateContactAttributes":
        tc = params.get("TargetContact")
        if tc is not None and tc not in ("Current", "Related"):
            report.error(f"{where} UpdateContactAttributes: TargetContact must be "
                         f"Current or Related.")

    if atype == "UpdateFlowLoggingBehavior":
        b = params.get("FlowLoggingBehavior")
        if b is not None and b not in ("Enabled", "Disabled"):
            report.error(f"{where} FlowLoggingBehavior must be Enabled or Disabled.")

    if atype == "CheckHoursOfOperation":
        conds = transitions.get("Conditions", []) or []
        operands = set()
        for c in conds:
            cond = c.get("Condition", {}) if isinstance(c, dict) else {}
            if cond.get("Operator") == "Equals":
                for op in cond.get("Operands", []) or []:
                    operands.add(str(op))
        if not ({"True", "False"} <= operands):
            report.warn(f"{where} CheckHoursOfOperation should have exactly one Equals-True "
                        f"and one Equals-False condition.")


def check_reachability(start: str, ids: dict, report: Report) -> None:
    seen = set()
    stack = [start]
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        act = ids.get(cur, {})
        for target, _ in _transition_targets(act.get("Transitions", {}) or {}):
            if target in ids:
                stack.append(target)
    unreachable = set(ids) - seen
    if unreachable:
        report.warn(f"Unreachable blocks (never targeted from StartAction): "
                    f"{', '.join(sorted(unreachable))}.")


# --- Input loading ------------------------------------------------------------

def load_document(path: Path, report: Report):
    text = path.read_text()
    suffix = path.suffix.lower()
    if suffix in (".yaml", ".yml"):
        try:
            import yaml  # type: ignore
            return yaml.safe_load(text)
        except ImportError:
            report.error("YAML template requires PyYAML (pip install pyyaml). "
                         "Convert to JSON or install PyYAML.")
            return None
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        report.error(f"File is not valid JSON: {e}")
        return None


def extract_flows(doc) -> list[tuple[str, object]]:
    """Return (label, content) for each flow to validate."""
    if isinstance(doc, dict) and ("Actions" in doc or "StartAction" in doc):
        return [("flow", doc)]
    if isinstance(doc, dict) and isinstance(doc.get("Resources"), dict):
        out = []
        for name, res in doc["Resources"].items():
            if isinstance(res, dict) and res.get("Type") in CFN_FLOW_TYPES:
                content = (res.get("Properties") or {}).get("Content")
                out.append((name, content))
        return out
    return []


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate Amazon Connect contact flow JSON.")
    ap.add_argument("path", help="Flow JSON file or CloudFormation template (json/yaml).")
    ap.add_argument("--channel", choices=["voice", "chat", "task"],
                    help="Validate channel-specific block restrictions.")
    ap.add_argument("--flow-type",
                    choices=["inbound", "transfer", "customer-queue", "whisper", "hold"],
                    help="Validate flow-type-specific block restrictions.")
    args = ap.parse_args()

    path = Path(args.path)
    if not path.exists():
        print(f"ERROR: file not found: {path}", file=sys.stderr)
        return 1

    load_report = Report("load")
    doc = load_document(path, load_report)
    if load_report.errors:
        for e in load_report.errors:
            print(f"  ERROR: {e}", file=sys.stderr)
        return 1

    flows = extract_flows(doc)
    if not flows:
        print("ERROR: no contact flow found (expected flow JSON with 'Actions', or a "
              "template with AWS::Connect::ContactFlow resources).", file=sys.stderr)
        return 1

    total_errors = 0
    for label, content in flows:
        report = Report(label)
        content_str = coerce_content_to_str(content)
        if content_str is None:
            report.error("Could not extract flow Content (unsupported intrinsic or shape).")
            flow = None
        else:
            flow = parse_flow_json(content_str, report)
        if flow is not None:
            validate_flow(flow, report, args.channel, args.flow_type)

        status = "OK" if report.ok() else "FAILED"
        print(f"\n=== {label}: {status} ===")
        for w in report.warnings:
            print(f"  WARNING: {w}")
        for e in report.errors:
            print(f"  ERROR: {e}")
        total_errors += len(report.errors)

    print()
    if total_errors:
        print(f"Validation FAILED with {total_errors} error(s).")
        return 1
    print("Validation passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
