"""Count the absence checks that still read after a fixed sleep, as a command.

The count of remaining absence checks was carried in a report as "42", then "44", and neither was
reproducible: the scan that produced them was never written down, so the number was a memory
pretending to be a measurement. This script is the rule, so the number is whatever it prints.

What it calls an absence check:

  * the check's value expression asserts that a frame the station could have sent is *not there* -
    `not <collection>`, or a count compared with zero, over the station's frame stream; and
  * the collection is read after a fixed `ctx.settle(`, with no `wait_until`, `no_reboot`,
    `common.absent(` or `station_silence_budget` guard in the twenty lines before the check.

The second half is what makes it a defect rather than a style question: a fixed sleep followed by
"nothing arrived" is a false pass for any station that sends the frame late, and it cannot be
caught by a fault that fires at once. `common.absent()` waits out ABSENCE_WINDOW instead, which is
a bound a reader can see and argue with.

  scripts/absence_audit.py                 # the candidates, one per line, with the count
  scripts/absence_audit.py --check         # fail on a candidate the ledger does not know, or a
                                           # ledger entry that is no longer found (prune it)
  scripts/absence_audit.py --write-ledger  # rewrite the ledger from the current tree

The ledger (scripts/absence_audit.ledger) is keyed by case id and check label rather than by line
number, so it survives edits above it. It may only shrink: a conversion removes its line, and a
new unguarded absence check fails --check until it is either converted or listed with a reason.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
CASES21 = ROOT / "src" / "ocppconform" / "cases21"
LEDGER = pathlib.Path(__file__).with_suffix(".ledger")

GUARD = re.compile(r"wait_until|no_reboot|absent\(|station_silence_budget")
FRAME = re.compile(
    r"cp_calls\(|_calls\(|frames|reports|msgs|messages|sent|events\(|actions\(|notifications|inbox|received"
)
CALL = re.compile(r"ctx\.check(_equal)?\(")
CASE_ID = re.compile(r'id="([A-Za-z0-9_]+)"')
DEF = re.compile(r"^(?:async )?def ([a-z_][a-z0-9_]*)\(")


def calls(text: str):
    """Every ctx.check / ctx.check_equal call: (line, kind, args) with args split at top level."""
    for match in CALL.finditer(text):
        i = match.end()
        depth = 1
        start = i
        while i < len(text) and depth:
            ch = text[i]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif ch in "\"'":
                quote = ch
                i += 1
                while i < len(text) and text[i] != quote:
                    i += 2 if text[i] == "\\" else 1
            i += 1
        body = text[start:i - 1]
        args, depth, current = [], 0, []
        j = 0
        while j < len(body):
            ch = body[j]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif ch == "," and depth == 0:
                args.append("".join(current).strip())
                current = []
                j += 1
                continue
            elif ch in "\"'":
                quote = ch
                current.append(ch)
                j += 1
                while j < len(body) and body[j] != quote:
                    if body[j] == "\\":
                        current.append(body[j])
                        j += 1
                    current.append(body[j])
                    j += 1
                current.append(body[j] if j < len(body) else "")
                j += 1
                continue
            current.append(ch)
            j += 1
        if current:
            args.append("".join(current).strip())
        yield text.count("\n", 0, match.start()) + 1, match.group(1) or "", args


#: A quoted key tested against a received object - `"chargingPeriods" not in report[0]` - is a
#: statement about the content of a message that has already arrived, not about a frame that might
#: arrive late. There is no window that could make it a false pass, so it is not what this audit is
#: for. Without this, TC_I_120_CS's totalUsage check was reported as an unguarded absence check.
CONTENT_ABSENCE = re.compile(r"\"[^\"]+\"\s+not\s+in|\'[^\']+\'\s+not\s+in")


def is_absence(kind: str, args: list[str]) -> bool:
    # Only the value expression, never the message or the citation: the failure message and the
    # fr= text are prose, and prose that happens to contain a frame word and a "not" ("... the
    # request is sent ... the limit is not reported") is not a check. Reading them together turned
    # TC_E_102_CS's citation into a reported absence check the moment the citation was added.
    expression = args[1] if len(args) > 1 else ""
    if not FRAME.search(expression):
        return False
    if CONTENT_ABSENCE.search(expression):
        return False
    if kind == "_equal":
        expected = args[2].strip() if len(args) > 2 else ""
        return expected in ("0", "[]", "None") or bool(re.search(r"==\s*0\b|==\s*\[\]", expression))
    return bool(re.search(r"\bnot\s+[A-Za-z_(\[]", expression)) or bool(
        re.search(r"len\([^)]*\)\s*==\s*0|==\s*0\b|==\s*\[\]", expression)
    )


def label_of(args: list[str]) -> str:
    return args[0].strip().lstrip("f").strip("\"'") if args else ""


def scan() -> list[tuple[str, str, str, int]]:
    """(case id, label, file name, line) for every unguarded absence check in the 2.1 modules."""
    found = []
    for path in sorted(CASES21.glob("*.py")):
        text = path.read_text()
        lines = text.splitlines()
        case_id = ""
        func_name = ""
        func_start = 0
        for line_no, kind, args in calls(text):
            for index, candidate in enumerate(lines[max(0, line_no - 2000): line_no]):
                match = CASE_ID.search(candidate)
                if match:
                    case_id = match.group(1)
                func = DEF.match(candidate)
                if func:
                    func_name = func.group(1)
                    func_start = max(0, line_no - 2000) + index
            # A helper is shared by several cases, and the decorator nearest above it belongs to
            # whichever case happened to be written before it - which is how a check read by C_22,
            # C_23 and C_24 was recorded against C_21. A helper is named as itself, and the cases
            # that call it are found from its call sites.
            helper = func_name.startswith("_")
            owner = (
                f"helper {func_name}()"
                if helper and func_name
                else case_id or (f"helper {func_name}()" if func_name else "unattributed")
            )
            if len(args) < 2 or not is_absence(kind, args):
                continue
            # The guard is looked for from the start of the enclosing function, not in the twenty
            # lines above the check. A fixed window made the answer depend on how many lines sat
            # between the guard and the check: adding a citation to the check above moved a guarded
            # absence check out of its window and reported it as unguarded, which happened twice on
            # 28 Dec 2026 (TC_B_27_CS and the C_15-C_18 offline helper). A guard earlier in the same
            # function is still the bound this check's absence was read over.
            window = lines[func_start: line_no - 1]
            if any(GUARD.search(previous) for previous in window):
                continue
            if not any("ctx.settle(" in previous for previous in window):
                continue
            found.append((owner, label_of(args), path.name, line_no))
    return found


def read_ledger() -> list[str]:
    if not LEDGER.exists():
        return []
    return [
        line.strip()
        for line in LEDGER.read_text().splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def write_ledger(entries: list[str]) -> None:
    body = [
        "# Absence checks that still read after a fixed ctx.settle(). This list may only shrink.",
        "# One entry per line: <case id> :: <check label>. Convert the check to common.absent() and",
        "# delete its line; a new unguarded absence check fails scripts/absence_audit.py --check.",
        "",
    ]
    LEDGER.write_text("\n".join(body + sorted(entry.strip() for entry in entries)) + "\n")



# --------------------------------------------------------------------------------------------
# The second rule: an absence that is expressed through a name or a helper call.
#
# The rule above reads the check's own expression, so it only sees `not ctx.cp_calls(...)`. The
# same defect hides when the collection is read into a name first - `stopped = [... for event in
# ctx.payloads("TransactionEvent")]` then `not stopped` - or behind a helper that reads the
# collection for it, `not _started(ctx)`. Both pass a station that sends the frame late, and the
# first rule cannot see either.
#
# So this rule resolves the operand of the negation: a bare name follows its assignment chain in
# the enclosing function, a helper call reads the helper's body, and a name inside any()/all()
# follows the same chain. If the chain bottoms out in the station's frame stream, the check is an
# absence read at an instant. If it bottoms out in the rig's own state - `ctx.cp.online`,
# `ctx.cp.transactions` - it is a check on our own simulated CP, which no late frame can make
# pass, and it is not this class.
#
# Measured on 28 Dec 2026: 9 checks, 8 owners, 10 cases, 8 of them in block C.

FRAME_READ = re.compile(
    r"cp_calls\(\s*[\"f]|payloads\(\s*[\"f]|_calls\(\s*[\"f]|\.events\b|\.frames\b|"
    r"\.reports\b|\.notifications\b|\.actions\b|\.received\b|\.inbox\b|tx_events\("
)
STRING_LITERAL = re.compile(r'f?"(?:[^"\\\\]|\\\\.)*"|f?\'(?:[^\'\\\\]|\\\\.)*\'')
NEGATION = re.compile(r"\bnot\s+([A-Za-z_][A-Za-z0-9_]*)(\s*\()?")
NOT_A_NAME = {"in", "None", "True", "False", "is", "and", "or", "if", "else", "not"}
ASSIGNMENT = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
OPAQUE_LEDGER = pathlib.Path(__file__).with_suffix(".opaque.ledger")


def _function_body(lines: list[str], def_index: int) -> list[str]:
    indent = len(lines[def_index]) - len(lines[def_index].lstrip())
    body = []
    for line in lines[def_index + 1:]:
        if line.strip() and (len(line) - len(line.lstrip())) <= indent:
            break
        body.append(line)
    return body


def _assignments(lines: list[str]) -> dict[str, str]:
    """name -> right-hand side, joining continuation lines. The last assignment wins."""
    found, index = {}, 0
    while index < len(lines):
        match = ASSIGNMENT.match(lines[index])
        if match:
            name, rhs = match.group(1), match.group(2)
            depth = sum(rhs.count(ch) for ch in "([{") - sum(rhs.count(ch) for ch in ")]}")
            cursor = index + 1
            while depth > 0 and cursor < len(lines):
                rhs += " " + lines[cursor].strip()
                depth += sum(lines[cursor].count(ch) for ch in "([{")
                depth -= sum(lines[cursor].count(ch) for ch in ")]}")
                cursor += 1
            found[name] = rhs
        index += 1
    return found


def _helper_bodies(lines: list[str]) -> dict[str, list[str]]:
    bodies = {}
    for index, line in enumerate(lines):
        definition = DEF.match(line)
        if definition and definition.group(1).startswith("_"):
            bodies[definition.group(1)] = _function_body(lines, index)
    return bodies


def _resolves_to_frame(operand, is_call, call_args, assignments, bodies, seen=None, depth=0):
    """True / False, or None when the operand cannot be resolved from this file."""
    seen = seen or set()
    if depth > 3:
        return False
    if operand in ("any", "all", "bool"):
        if FRAME_READ.search(call_args or ""):
            return True
        for name in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", call_args or ""):
            if name in assignments and _resolves_to_frame(name, False, None, assignments, bodies, seen, depth + 1):
                return True
        return False
    if is_call:
        body = bodies.get(operand)
        if body is None:
            return None
        if FRAME_READ.search("\n".join(body)):
            return True
        for rhs in _assignments(body).values():
            if FRAME_READ.search(rhs):
                return True
        return False
    if operand in seen:
        return False
    seen.add(operand)
    rhs = assignments.get(operand)
    if rhs is None:
        return None
    if FRAME_READ.search(rhs):
        return True
    call = re.match(r"([A-Za-z_][A-Za-z0-9_]*)\(", rhs.strip())
    if call:
        stripped = rhs.strip()
        inner = stripped[stripped.index("(") + 1: stripped.rindex(")")]
        verdict = _resolves_to_frame(call.group(1), True, inner, assignments, bodies, seen, depth + 1)
        if verdict is not None:
            return verdict
    for hop in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", rhs):
        if hop in assignments and hop != operand:
            if _resolves_to_frame(hop, False, None, assignments, bodies, seen, depth + 1):
                return True
    return False


def scan_opaque() -> list[tuple[str, str, str, int, str]]:
    """(owner, label, file name, line, operand) for every opaque absence check."""
    found = []
    for path in sorted(CASES21.glob("*.py")):
        text = path.read_text()
        lines = text.splitlines()
        bodies = _helper_bodies(lines)
        case_id, func_name, func_start = "", "", 0
        for line_no, kind, args in calls(text):
            for index, candidate in enumerate(lines[max(0, line_no - 2000): line_no]):
                match = CASE_ID.search(candidate)
                if match:
                    case_id = match.group(1)
                definition = DEF.match(candidate)
                if definition:
                    func_name = definition.group(1)
                    func_start = max(0, line_no - 2000) + index
            if len(args) < 2:
                continue
            window = lines[func_start: line_no - 1]
            if not any("ctx.settle(" in previous for previous in window):
                continue
            if any(GUARD.search(previous) for previous in window):
                continue
            expression = " ".join(args[1:])
            if is_absence(kind, args):
                continue  # the first rule owns this one
            bare = STRING_LITERAL.sub(" S ", expression)
            assignments = _assignments(window)
            owner = f"helper {func_name}()" if func_name.startswith("_") else case_id
            for match in NEGATION.finditer(bare):
                operand, is_call = match.group(1), bool(match.group(2))
                if operand in NOT_A_NAME:
                    continue
                call_args = ""
                if is_call:
                    start = bare.index("(", match.end() - 1) + 1
                    depth, cursor = 1, start
                    while cursor < len(bare) and depth:
                        if bare[cursor] == "(":
                            depth += 1
                        elif bare[cursor] == ")":
                            depth -= 1
                        cursor += 1
                    call_args = bare[start: cursor - 1]
                if _resolves_to_frame(operand, is_call, call_args, assignments, bodies):
                    found.append(
                        (owner, label_of(args), path.name, line_no, f"not {operand}{'()' if is_call else ''}")
                    )
                    break
    return found


def read_opaque_ledger() -> list[str]:
    if not OPAQUE_LEDGER.exists():
        return []
    return [
        line.strip()
        for line in OPAQUE_LEDGER.read_text().splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def write_opaque_ledger(entries: list[str]) -> None:
    body = [
        "# Absence checks whose negation names a variable or a helper call instead of a collection,",
        "# so the check passes when the frame has not arrived yet. This list may only shrink.",
        "# One entry per line: <case id or helper> :: <check label>.",
        "",
    ]
    OPAQUE_LEDGER.write_text("\n".join(body + sorted(entry.strip() for entry in entries)) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail on drift from the ledger")
    parser.add_argument("--write-ledger", action="store_true", help="rewrite the ledger")
    options = parser.parse_args()

    found = scan()
    entries = sorted({f"{case_id} :: {label}" for case_id, label, _, _ in found})
    opaque = scan_opaque()
    opaque_entries = sorted({f"{case_id} :: {label}" for case_id, label, _, _, _ in opaque})

    if options.write_ledger:
        write_ledger(entries)
        write_opaque_ledger(opaque_entries)
        print(f"ledger written: {len(entries)} absence checks still read after a fixed settle")
        print(f"ledger written: {len(opaque_entries)} opaque absence checks")
        return 0

    if not options.check:
        for case_id, label, name, line_no in found:
            print(f"{name}:{line_no}  {case_id} :: {label}")
        for case_id, label, name, line_no, operand in opaque:
            print(f"{name}:{line_no}  {case_id} :: {label}  <- {operand}")

    ledger = read_ledger()
    opaque_ledger = read_opaque_ledger()
    if options.check:
        new = [entry for entry in entries if entry not in ledger]
        stale = [entry for entry in ledger if entry not in entries]
        new_opaque = [entry for entry in opaque_entries if entry not in opaque_ledger]
        stale_opaque = [entry for entry in opaque_ledger if entry not in opaque_entries]
        if new or stale or new_opaque or stale_opaque:
            for entry in new:
                print(f"NEW unguarded absence check: {entry}")
            for entry in stale:
                print(f"LEDGER entry no longer found (prune it, the conversion landed): {entry}")
            for entry in new_opaque:
                print(f"NEW opaque absence check (the negation names a variable or a helper): {entry}")
            for entry in stale_opaque:
                print(f"OPAQUE LEDGER entry no longer found (prune it, the conversion landed): {entry}")
            print(
                f"absence audit failed: {len(new)} new, {len(stale)} stale, "
                f"{len(new_opaque)} new opaque, {len(stale_opaque)} stale opaque. "
                "Read the absence over common.absent() rather than a fixed sleep."
            )
            return 1

    print(f"{len(entries)} absence checks still read after a fixed ctx.settle()")
    print(f"{len(opaque_entries)} opaque absence checks (negation names a variable or a helper)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
