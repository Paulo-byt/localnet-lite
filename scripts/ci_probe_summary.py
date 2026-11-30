"""Summarize tools/registration_probe.py results as a Markdown table (CI job summary)."""

import json
import pathlib
import sys

print("| run | shielded | RTT median ms | finality lag | landed | attempts | errors |")
print("|---|---|---|---|---|---|---|")
for p in sorted(pathlib.Path(sys.argv[1]).glob("*.json")):
    d = json.loads(p.read_text())
    s = d.get("summary", {})
    rtt = d.get("rtt", {}).get("median_ms", "-")
    lag = d.get("finality_lag_blocks", {}).get("median", "-")
    landed = f"{s.get('landed', '-')}/{s.get('of', '-')}"
    print(
        f"| {d['label']} | {d.get('shielded', '-')} | {rtt} | {lag} | {landed} | "
        f"{s.get('attempts_total', '-')} | {s.get('errors', {})} |"
    )
    if d.get("next_key"):
        nk = d["next_key"]
        print(f"\nNextKey changed {nk['changes']} times in {nk['blocks_sampled']} blocks\n")
