"""Append-only, hash-chained experiment ledger.

Each line of .honest/ledger.jsonl is a JSON entry that carries the SHA-256 of the previous
line. Editing or deleting any earlier entry breaks the chain, which `hr verify` reports.
This makes the record tamper-evident, not tamper-proof: commit the ledger to a public git
remote (or anchor it with OpenTimestamps) if you need an external clock.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

GENESIS = "0" * 64


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


class Ledger:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.dir = self.root / ".honest"
        self.path = self.dir / "ledger.jsonl"

    def _lines(self) -> list[str]:
        if not self.path.exists():
            return []
        return [l for l in self.path.read_text().splitlines() if l.strip()]

    def entries(self) -> list[dict]:
        return [json.loads(l) for l in self._lines()]

    def append(self, entry: dict) -> dict:
        self.dir.mkdir(parents=True, exist_ok=True)
        lines = self._lines()
        prev = sha256_bytes(lines[-1].encode()) if lines else GENESIS
        entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "seq": len(lines), "prev": prev, **entry}
        line = json.dumps(entry, sort_keys=True, ensure_ascii=False)
        with self.path.open("a") as f:
            f.write(line + "\n")
        entry["entry_hash"] = sha256_bytes(line.encode())
        return entry

    def verify_chain(self) -> tuple[bool, str]:
        prev = GENESIS
        for i, line in enumerate(self._lines()):
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                return False, f"line {i}: not valid JSON"
            if e.get("prev") != prev:
                return False, f"entry {i}: chain broken (an earlier entry was edited, removed or reordered)"
            if e.get("seq") != i:
                return False, f"entry {i}: sequence number {e.get('seq')} != {i}"
            prev = sha256_bytes(line.encode())
        return True, f"{len(self._lines())} entries, chain intact"

    def find(self, **match) -> list[dict]:
        return [e for e in self.entries() if all(e.get(k) == v for k, v in match.items())]
