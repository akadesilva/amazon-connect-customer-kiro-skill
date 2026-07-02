#!/usr/bin/env python3
"""Amazon Connect contact flow layout.

Deterministic, stdlib-only auto-layout for contact flow JSON (the
`AWS::Connect::ContactFlow.Content` document). AI-generated flows usually omit
`Metadata.ActionMetadata` positions, so the Connect flow designer renders every
block stacked at (0,0). This script computes a tidy left-to-right layered layout
from the transition graph and writes `Metadata.entryPointPosition` +
`Metadata.ActionMetadata[<id>].position` for every action, so the flow renders
respectably when opened in the designer.

It only sets positions: existing `Metadata` fields and any other per-action
`ActionMetadata` keys are preserved (position is merged in / overwritten).

Layout: columns = longest-path depth from StartAction (so a block sits to the
right of its deepest predecessor); rows = order within a column. Nodes not
reachable from StartAction are laid out in trailing columns.

Usage:
    python3 flow_layout.py <flow.json>                 # prints laid-out JSON to stdout
    python3 flow_layout.py <flow.json> --in-place      # rewrite the file
    python3 flow_layout.py <flow.json> -o out.json
    python3 flow_layout.py <flow.json> --col-spacing 260 --row-spacing 150

Input: a flow JSON document (has "Actions"/"StartAction"). Apply this to the flow
document BEFORE templating it into CloudFormation (the CFN `Content` often carries
Fn::Sub intrinsics and is not plain JSON).

Exit status: 0 on success, 1 on error (e.g. not a flow document).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict, deque
from pathlib import Path

# Layout constants (designer pixels) -----------------------------------------
ENTRY_X, ENTRY_Y = 20, 20
COL0_X, ROW0_Y = 200, 40
DEFAULT_COL_SPACING = 260
DEFAULT_ROW_SPACING = 150


def _transition_targets(transitions: dict) -> list:
    """All NextAction ids referenced by a block's Transitions (in visual order)."""
    out = []
    if not isinstance(transitions, dict):
        return out
    nxt = transitions.get("NextAction")
    if isinstance(nxt, str):
        out.append(nxt)
    for key in ("Conditions", "Errors"):
        for item in transitions.get(key) or []:
            if isinstance(item, dict) and isinstance(item.get("NextAction"), str):
                out.append(item["NextAction"])
    return out


def compute_layout(flow: dict, col_spacing: int, row_spacing: int) -> dict:
    """Return {action_id: (x, y)} for every action in the flow."""
    actions = flow.get("Actions") or []
    ids = [a.get("Identifier") for a in actions if isinstance(a.get("Identifier"), str)]
    id_set = set(ids)
    start = flow.get("StartAction")

    adj = defaultdict(list)
    for a in actions:
        u = a.get("Identifier")
        if u not in id_set:
            continue
        for v in _transition_targets(a.get("Transitions") or {}):
            if v in id_set:
                adj[u].append(v)

    # 1) discovery order (stable within-column ordering) via BFS from start
    order = {}
    reachable = set()
    if start in id_set:
        q = deque([start])
        reachable.add(start)
        order[start] = 0
        i = 1
        while q:
            u = q.popleft()
            for v in adj[u]:
                if v not in reachable:
                    reachable.add(v)
                    order[v] = i
                    i += 1
                    q.append(v)

    # 2) longest-path depth (Bellman-Ford style, capped -> cycle-safe)
    depth = {n: 0 for n in reachable}
    for _ in range(len(reachable)):
        changed = False
        for u in reachable:
            for v in adj[u]:
                if v in reachable and depth[v] < depth[u] + 1:
                    depth[v] = depth[u] + 1
                    changed = True
        if not changed:
            break

    # 3) unreachable nodes: layer among themselves, offset to trailing columns
    unreachable = [n for n in ids if n not in reachable]
    if unreachable:
        base = (max(depth.values()) + 2) if depth else 0
        un_set = set(unreachable)
        un_adj = {u: [v for v in adj[u] if v in un_set] for u in unreachable}
        indeg = {u: 0 for u in unreachable}
        for u in unreachable:
            for v in un_adj[u]:
                indeg[v] += 1
        udepth = {u: 0 for u in unreachable}
        roots = [u for u in unreachable if indeg[u] == 0] or unreachable
        seen = set()
        q = deque(roots)
        for r in roots:
            udepth[r] = 0
            seen.add(r)
            order.setdefault(r, len(order))
        while q:
            u = q.popleft()
            for v in un_adj[u]:
                if udepth[v] < udepth[u] + 1:
                    udepth[v] = udepth[u] + 1
                if v not in seen:
                    seen.add(v)
                    order.setdefault(v, len(order))
                    q.append(v)
        for u in unreachable:
            depth[u] = base + udepth.get(u, 0)

    # 4) group by column, order rows, assign coordinates
    columns = defaultdict(list)
    for n in ids:
        columns[depth.get(n, 0)].append(n)
    positions = {}
    for col, nodes in columns.items():
        nodes.sort(key=lambda n: (order.get(n, 1_000_000), n))
        for row, n in enumerate(nodes):
            positions[n] = (COL0_X + col * col_spacing, ROW0_Y + row * row_spacing)
    return positions


def apply_layout(flow: dict, positions: dict) -> dict:
    md = flow.setdefault("Metadata", {})
    md["entryPointPosition"] = {"x": ENTRY_X, "y": ENTRY_Y}
    am = md.setdefault("ActionMetadata", {})
    if not isinstance(am, dict):
        am = {}
        md["ActionMetadata"] = am
    for action_id, (x, y) in positions.items():
        entry = am.get(action_id)
        if not isinstance(entry, dict):
            entry = {}
            am[action_id] = entry
        entry["position"] = {"x": x, "y": y}
    return flow


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Auto-layout an Amazon Connect contact flow (sets x/y).")
    ap.add_argument("flow", help="Path to the contact flow JSON document.")
    ap.add_argument("--in-place", action="store_true", help="Rewrite the input file.")
    ap.add_argument("-o", "--output", help="Write to this path (default: stdout).")
    ap.add_argument("--col-spacing", type=int, default=DEFAULT_COL_SPACING)
    ap.add_argument("--row-spacing", type=int, default=DEFAULT_ROW_SPACING)
    args = ap.parse_args(argv)

    path = Path(args.flow)
    try:
        flow = json.loads(path.read_text())
    except Exception as e:  # noqa: BLE001
        print(f"error: could not read/parse JSON: {e}", file=sys.stderr)
        return 1

    if not isinstance(flow, dict) or "Actions" not in flow or "StartAction" not in flow:
        print("error: not a contact flow document (need top-level 'Actions' and 'StartAction'). "
              "If this is a CloudFormation template, extract the flow Content first.", file=sys.stderr)
        return 1

    positions = compute_layout(flow, args.col_spacing, args.row_spacing)
    apply_layout(flow, positions)

    n_cols = len({x for x, _ in positions.values()})
    print(f"laid out {len(positions)} action(s) across {n_cols} column(s)", file=sys.stderr)

    out_text = json.dumps(flow, indent=2)
    if args.in_place:
        path.write_text(out_text + "\n")
        print(f"updated {path}", file=sys.stderr)
    elif args.output:
        Path(args.output).write_text(out_text + "\n")
        print(f"wrote {args.output}", file=sys.stderr)
    else:
        print(out_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
