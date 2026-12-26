"""Small, strict local CSV/TSV summaries. Never evaluate or echo arbitrary cells."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from decimal import Decimal, localcontext
from io import StringIO
from pathlib import Path
import re
import stat


_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")
_KEY = re.compile(r"(?:^|[_ -])(?:id|sku|code|key|identifier)$|[a-z]I[Dd]$|编号$|编码$|单号$|货号$")
_SECRET = re.compile(r"password|passwd|secret|token|credential|api[_ -]?key|auth|private[_ -]?key|"
                     r"email|phone|account|credit.card|ssn|密码|密钥|令牌|电话|邮箱|账号|身份证", re.I)


@dataclass
class _Table:
    name: str
    columns: dict[str, list[str]]
    numbers: dict[str, list[Decimal]]
    keys: dict[str, int]
    rows: int
    duplicates: int


def _read(file: Path) -> _Table:
    suffix = file.suffix.lower()
    info = file.lstat()
    if (suffix not in {".csv", ".tsv"} or not stat.S_ISREG(info.st_mode) or info.st_nlink > 1
            or getattr(info, "st_file_attributes", 0) & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE)
            or info.st_size > 2 << 20 or _SECRET.search(file.name)):
        raise ValueError
    with file.open("rb") as stream:
        raw = stream.read(info.st_size + 1)
    if len(raw) != info.st_size:
        raise ValueError
    try:
        text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("gb18030")
    if "\0" in text:
        raise ValueError
    reader = csv.reader(StringIO(text, newline=""), delimiter="\t" if suffix == ".tsv" else ",", strict=True)
    names = [s.strip() for s in next(reader)]
    headers = [s.casefold() for s in names]
    if not 1 <= len(headers) <= 64 or len(set(headers)) != len(headers) or any(
            not h or not h.isprintable() or len(h) > 48 for h in headers):
        raise ValueError
    rows = []
    for row in reader:
        if not row:
            continue
        if len(row) != len(headers) or len(rows) >= 20000 or len(rows) * len(headers) >= 200000:
            raise ValueError
        rows.append(tuple(cell.strip() for cell in row))
    columns, numbers, keys = {}, {}, {}
    for i, name in enumerate(headers):
        if _SECRET.search(name):
            continue
        cells = [row[i] for row in rows]
        columns[name] = cells
        if _KEY.search(name) or _KEY.search(names[i]):
            keys[name] = len(cells) - len(set(cells))
        elif cells and all(len(s) <= 48 and _NUMBER.fullmatch(s) for s in cells):
            numbers[name] = list(map(Decimal, cells))
    return _Table(file.name, columns, numbers, keys, len(rows), len(rows) - len(set(rows)))


def _summary(table: _Table) -> str:
    out = [f"{table.name}: rows={table.rows}, duplicate rows={table.duplicates}"]
    for key, duplicates in table.keys.items():
        out.append(f"{key} duplicates={duplicates}, blank={table.columns[key].count('')}")
    if len(table.keys) == 1 and table.rows:
        key = next(iter(table.keys))
        if not table.keys[key] and "" not in table.columns[key]:
            out.append(f"candidate key={key}")
    for name, values in table.numbers.items():
        out.append(f"sum({name})={sum(values)}")
    return "; ".join(out)


def _label(value: str) -> str:
    if (re.fullmatch(r"[\w.-]{1,32}", value) and not _SECRET.search(value)
            and not re.match(r"sk-|gh[pousr]_|github_pat_|AKIA|xox[baprs]-", value, re.I)
            and not re.search(r"\d{10}", value)):
        return value
    return "[hidden]"


def _compare(left: _Table, right: _Table, draft: str | None = None):
    common = left.keys.keys() & right.keys.keys()
    if len(common) != 1:
        return ["No unambiguous common identifier. No alignment."]
    key = next(iter(common))
    if any(not t.rows or t.keys[key] or "" in t.columns[key] for t in (left, right)):
        return [f"Empty table, duplicate or blank {key}. No alignment."]
    a, b = ({s: i for i, s in enumerate(t.columns[key])} for t in (left, right))
    shared = [s for s in a if s in b]
    only_a = [s for s in a if s not in b]
    only_b = [s for s in b if s not in a]
    out = [f"By {key}: shared={len(shared)}, left-only={len(only_a)}, right-only={len(only_b)}"]
    exceptions = dict.fromkeys(only_a + only_b)
    totals = []
    supported = {Decimal(0), Decimal(1), Decimal(len(shared)), Decimal(len(only_a)), Decimal(len(only_b))}
    for label, t, index, missing in [("left", left, a, only_a), ("right", right, b, only_b)]:
        for col, nums in t.numbers.items():
            matched_sum = sum(nums[index[s]] for s in shared)
            unmatched_sum = sum(nums[index[s]] for s in missing)
            out.append(f"{label}.{col}: shared sum={matched_sum}, {label}-only sum={unmatched_sum}")
            if draft is not None:
                supported.update(nums)
                supported.update((Decimal(t.rows), sum(nums), matched_sum, unmatched_sum))
        for s in missing[:6]:
            amounts = ", ".join(f"{c}={nums[index[s]]}" for c, nums in t.numbers.items())
            other = right.name if label == "left" else left.name
            out.append(f"{label}-only {_label(s)} {amounts} (in {t.name}, absent from {other})")
        if len(missing) > 6:
            out.append(f"… {len(missing)-6} more {label}-only")
    pairs = [(name, name) for name in left.numbers if name in right.numbers]
    if not pairs and len(left.numbers) == len(right.numbers) == 1:
        pairs = [(next(iter(left.numbers)), next(iter(right.numbers)))]
        out.append("Different column names. Verify units before interpreting differences.")
    for x, y in pairs:
        first, second = left.numbers[x], right.numbers[y]
        changes = [s for s in shared if first[a[s]] != second[b[s]]]
        exceptions.update(dict.fromkeys(changes))
        equal_sum = sum(first[a[s]] for s in shared if first[a[s]] == second[b[s]])
        changed_left = sum(first[a[s]] for s in changes)
        changed_right = sum(second[b[s]] for s in changes)
        delta = changed_left - changed_right
        if draft is not None:
            supported.update(abs(first[a[s]] - second[b[s]]) for s in changes)
            supported.update((abs(delta), abs(sum(first)-sum(second)), Decimal(len(changes)),
                              equal_sum, changed_left, changed_right, Decimal(len(shared)-len(changes))))
        out.append(f"left.{x} minus right.{y}: total delta={sum(first)-sum(second)}, "
                   f"shared delta={delta}, changed={len(changes)}")
        if changes:
            out.append(f"Equal rows sum={equal_sum}. Include changed rows in matched totals: "
                       f"{x}={equal_sum}+{changed_left}={equal_sum+changed_left}, "
                       f"{y}={equal_sum}+{changed_right}={equal_sum+changed_right}.")
        if only_a or only_b:
            for name, other, values, matched in [
                ("Left", "right", first, sum(second[b[s]] for s in shared)),
                ("Right", "left", second, sum(first[a[s]] for s in shared)),
            ]:
                total = sum(values)
                out.append(f"{name} total minus shared {other}: {total} - {matched}={total-matched};")
                totals.append((total, matched, total-matched))
            out.append("Keep left-only, right-only and changed IDs separate.")
        for s in changes[:6]:
            u, v = first[a[s]], second[b[s]]
            out.append(f"{_label(s)}: {x}={u}, {y}={v}, delta={u-v} (present in both files)")
        if len(changes) > 6:
            out.append(f"… {len(changes)-6} more changed")
    warnings = []
    if draft is not None:
        # Hints only. A requested subset may legitimately omit some totals or IDs.
        tokens = set(re.findall(r"[\w.-]+", draft))
        missing = [s for s in exceptions if s not in tokens and _label(s) != "[hidden]"][:8]
        normalized = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", draft)
        values = {Decimal(s) for s in re.findall(r"(?<![a-zA-Z0-9_])\d+(?:\.\d+)?", normalized) if len(s) <= 64}
        absent = [str(n) for total, matched, difference in totals if difference > 0
                  for n in (matched, difference) if total in values and n > 0 and n not in values]
        if missing:
            warnings.append("Absent exception IDs: " + ", ".join(missing))
        if absent:
            warnings.append("Missing matched sums or differences: " + ", ".join(absent[:8]))
        # Even if a correct number appears elsewhere, flag conflicting figures
        # in total lines. Unrelated calculations can legitimately produce others.
        if len(pairs) == 1 and totals:
            supported.update(abs(diff) for _, _, diff in totals)
            stated = {Decimal(value) for line in normalized.splitlines()
                      if re.search(r"合计|总[额计]|匹配|应收|实收|欠款|\b(?:total|matched|balance)\b", line, re.I)
                      for value in re.findall(r"(?<![a-zA-Z0-9_])\d+(?:\.\d+)?", line) if len(value) <= 64}
            unusual = sorted(stated - supported)
            if unusual:
                warnings.append("Totals not found in source values or computed sums: "
                                + ", ".join(map(str, unusual[:6])))
    if warnings:
        out.insert(0, "Check draft. " + ". ".join(warnings) + ". Review only the requested fields.")
    return out


def profile(source: Path, previous: Path | None = None, draft: Path | None = None) -> str:
    """Previous file is left, current file is right. Never calculate on a partial read."""
    try:
        with localcontext() as context:
            context.prec = 120  # 48-digit cells, fractional alignment, up to 20,000 rows.
            right = _read(source)
            if previous is None or previous == source:
                lines = [_summary(right)]
            else:
                left = _read(previous)
                text = None
                if draft and draft.suffix.lower() in {".md", ".txt", ".rst"}:
                    with draft.open("rb") as stream:
                        raw = stream.read(65537)
                    if len(raw) <= 65536:
                        text = raw.decode("utf-8-sig")
                comparison = _compare(left, right, text)
                lines = ["Left " + _summary(left), "Right " + _summary(right), *comparison]
                if comparison[0].startswith("Check draft."):
                    lines.insert(0, lines.pop(2))
            result = "\n".join(lines)
            return result if len(result) <= 2000 else result[:1960] + "\n… partial profile, details omitted"
    except (OSError, ValueError, StopIteration, csv.Error):
        return "Profile unavailable: invalid, sensitive or oversized table. No totals inferred."
