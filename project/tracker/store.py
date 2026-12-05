"""Read immutable snapshots and publish updates through one atomic pointer."""

from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import re
from uuid import uuid4

from src.config import DATA_DIR, END_DATE

from .config import SHANGHAI, runtime_dir


def write_json(path, value):
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                        encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def timestamp():
    return datetime.now(SHANGHAI).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Snapshot:
    id: str
    data_dir: Path
    end_date: str
    updated_at: str | None


class Store:
    def __init__(self, root=None, seed=DATA_DIR):
        self.root = Path(root).resolve() if root is not None else runtime_dir()
        self.seed = Path(seed).resolve()
        if self.root.is_relative_to(self.seed):
            raise ValueError("运行目录应位于原始 data/ 之外")

    def active(self):
        path = self.root / "CURRENT.json"
        if path.exists():
            current = read_json(path)
            snapshot_id = current["id"]
            if not re.fullmatch(r"[0-9a-f]{32}", snapshot_id):
                raise ValueError("数据指针包含无效的快照编号")
            return Snapshot(snapshot_id, self.root / "snapshots" / snapshot_id / "data",
                            current["end_date"], current["updated_at"])
        seed_manifest = self.seed / "etf_snapshot.json"
        original_time = None
        if seed_manifest.exists():
            source_time = read_json(seed_manifest).get("retrieved_at_utc")
            if source_time:
                original_time = datetime.fromisoformat(source_time).astimezone(SHANGHAI).isoformat(timespec="seconds")
        return Snapshot("stage2", self.seed, END_DATE, original_time)

    def prepare(self, attempt_id):
        for directory in ("incoming", "snapshots", "logs"):
            (self.root / directory).mkdir(parents=True, exist_ok=True)
        raw = self.root / "incoming" / attempt_id
        raw.mkdir()
        return raw

    def publish(self, validated_dir, snapshot_id, end_date, diagnostics):
        folder = validated_dir.parent
        current = {"id": snapshot_id, "end_date": end_date, "updated_at": timestamp()}
        write_json(folder / "manifest.json", {**current, "diagnostics": diagnostics})
        folder.replace(self.root / "snapshots" / snapshot_id)
        write_json(self.root / "CURRENT.json", current)
        return self.active()

    def log(self, record):
        write_json(self.root / "logs" / f"{record['id']}.json", record)

    def logs(self, limit=30):
        folder = self.root / "logs"
        files = sorted(folder.glob("*.json"), key=lambda f: f.stat().st_mtime_ns, reverse=True)
        return [read_json(path) for path in files[:limit]]
