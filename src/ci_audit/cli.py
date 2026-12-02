from __future__ import annotations

import argparse
import json
import sys

from .audit import audit_text, SEVERITY_ORDER


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="ci-audit", description="Audit a .gitlab-ci.yml file offline.")
    p.add_argument("file", help="path to a .gitlab-ci.yml, or - for stdin")
    p.add_argument("--json", action="store_true", help="print JSON")
    p.add_argument("--min-severity", choices=list(SEVERITY_ORDER), default="info")
    args = p.parse_args(argv)

    try:
        if args.file == "-":
            text = sys.stdin.read()
        else:
            with open(args.file, encoding="utf-8") as fh:
                text = fh.read()
        findings = audit_text(text)
    except Exception as exc:  # unreadable file or bad YAML
        print(f"ci-audit: cannot read file: {exc}", file=sys.stderr)
        return 2
    limit = SEVERITY_ORDER[args.min_severity]
    findings = [f for f in findings if SEVERITY_ORDER[f.severity] <= limit]

    if args.json:
        print(json.dumps([f.to_dict() for f in findings], indent=2))
    elif not findings:
        print("No findings.")
    else:
        for f in findings:
            print(f"{f.severity.upper():7} {f.rule:18} {f.job}: {f.message}")
        counts = {s: sum(1 for f in findings if f.severity == s) for s in SEVERITY_ORDER}
        print(f"\n{counts['error']} error(s), {counts['warning']} warning(s), {counts['info']} info")
    return 1 if any(f.severity == "error" for f in findings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
