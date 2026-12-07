"""Verify the 6.3.7-A index and frozen sources. Runs without project dependencies."""
import csv
import hashlib
import json
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = "7f5af31553a5527cd9e533c7eae2fb34431608c0"
STAGE = "06-第六阶段"
D7 = f"{STAGE}/6.3.5-D7"
CLOSE = f"{STAGE}/6.3.6-正式结项"
REVIEW = f"{STAGE}/历史档案/6.3.6正式审查与用户结项原文.md"
FROZEN = "project/results_stage4/frozen_baseline.json"
TECHNICAL = {
    f"{D7}/正式组合维护制度（技术版）.md": "6.3.5",
    f"{CLOSE}/正式产品、策略及阶段准入制度（技术版）.md": "6.3.6",
}
EXPECTED = {
    "F": {f"F{i:02}" for i in range(1, 48)},
    "B": {f"B{j}-{i:02}" for j, n in enumerate((8, 10, 10, 11), 1)
          for i in range(1, n + 1)},
    "C": {f"C{j}-{i:02}" for j, n in enumerate((9, 12, 11), 1)
          for i in range(1, n + 1)},
    "D": {f"D{j}-{i:02}" for j, n in enumerate((10, 13, 13), 1)
          for i in range(1, n + 1)},
}


def read(path):
    return (ROOT / path).read_text(encoding="utf-8-sig")


def git(*argv):
    return subprocess.check_output(
        ["git", "-c", f"safe.directory={ROOT.as_posix()}", *argv], cwd=ROOT
    )


def parameter_rows(path):
    lines = read(path).splitlines()
    head = lines.index("| 参数 | 定稿 |")
    first = []
    for line in lines[head + 2:]:
        if not line.startswith("|"):
            break
        first.append(line)
    return first


def verify_index():
    index = {}
    with (HERE / "正式制度追溯索引.csv").open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            identifier = row["索引ID"]
            assert identifier not in index, identifier
            assert all(row.values()), identifier
            index[identifier] = row
    assert len(index) == 173
    rule_pattern = re.compile(r"^- (F\d\d|[BCD][1-4]-\d\d)：(.+)$")
    actual = {key: set() for key in EXPECTED}
    meanings = {}
    sources = {}
    for path, phase in TECHNICAL.items():
        for number, line in enumerate(read(path).splitlines(), 1):
            if not (match := rule_pattern.match(line)):
                continue
            label, meaning = match.groups()
            assert label not in meanings, label
            meanings[label] = meaning
            actual[label[0]].add(label)
            sources[f"{phase}/{label}"] = (path, number, meaning)
    assert actual == EXPECTED, actual
    assert {i for i in index if i.startswith("6.3.")} == sources.keys()
    for identifier, (path, number, meaning) in sources.items():
        row = index[identifier]
        assert (row["正式来源（仓库根相对路径）"],
                int(row["来源行（基准7f5af31）"]), row["有效含义"]) == (path, number, meaning)
        assert row["采纳状态"] == "正式采纳"
    for row in index.values():
        path = row["正式来源（仓库根相对路径）"]
        content = read(path).splitlines()
        assert 1 <= int(row["来源行（基准7f5af31）"]) <= len(content), row
        assert (ROOT / row["参数表或口径来源"]).is_file(), row
    for label in ("E-R01", "E-R02"):
        row = index[f"前序及补充/{label}"]
        content = read(row["正式来源（仓库根相对路径）"]).splitlines()
        assert content[int(row["来源行（基准7f5af31）"]) - 1].startswith(f"### {label}")
        assert "待完成" in row["实现或验收状态"], label
    mapping = {}
    for line in read(f"{CLOSE}/107项制度最终批准映射.md").splitlines():
        if re.match(r"^\| [BCD][1-4]-\d\d \|", line):
            label, meaning, status, *_ = (part.strip() for part in line.split("|")[1:-1])
            assert status == "正式采纳" and label not in mapping, label
            mapping[label] = meaning
    assert mapping == {key: value for key, value in meanings.items() if not key.startswith("F")}
    return actual, {row["正式来源（仓库根相对路径）"] for row in index.values()}


def verify_frozen():
    data = json.loads(read(FROZEN))
    snapshot = f"project/runtime/snapshots/{data['snapshot_id']}/data/"
    checks = [(snapshot + key, value) for key, value in data["frozen_input_files"].items()]
    for section in ("code_files_sha256", "stage4_files_sha256"):
        checks.extend(("project/" + key, value) for key, value in data[section].items())
    assert len(checks) == 27
    for path, expected in checks:
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == expected, path
    return len(checks)


def main():
    actual, original = verify_index()
    official = parameter_rows(f"{CLOSE}/正式参数与证据表.md")
    assert len(official) == 17 and official == parameter_rows(REVIEW)
    assert sum(line.startswith("| ") for line in read(f"{D7}/正式参数与证据表.md").splitlines()) - 2 == 18
    reference = original | {
        f"{D7}/正式参数与证据表.md", f"{CLOSE}/正式参数与证据表.md",
        f"{CLOSE}/107项制度最终批准映射.md", REVIEW, FROZEN,
    }
    for path in reference:
        assert (ROOT / path).read_bytes() == git("show", f"{BASE}:{path}"), path
    for p in ("E-R01", "E-R02", "E-R03", "E-R04"):
        assert f"| {p} " in read(HERE / "后续实施依赖与遗留事项.md"), p
    assert not git("diff", "--name-only", BASE, "--", "project")
    print("INDEX", {key: len(value) for key, value in actual.items()}, "+19 supplemental")
    print(f"PARAMETERS E=17 D7 table=18; byte-identical sources={len(reference)}")
    print(f"FROZEN {verify_frozen()}/27; project differs from base: no")
    print("TRANSFER E-R01–E-R04 present; detailed interpretation requires document review")


if __name__ == "__main__":
    main()
