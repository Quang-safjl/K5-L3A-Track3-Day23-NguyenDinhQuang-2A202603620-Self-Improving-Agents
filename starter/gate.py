# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
import math
from fractions import Fraction

from harness.contracts import TraceRow
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


def _rows_by_id(rows, label: str, expected: set[str]) -> dict[str, dict]:
    if not isinstance(rows, list):
        raise EvidenceError(f"Trace {label} không phải danh sách")
    by_id: dict[str, dict] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise EvidenceError(f"Trace {label} có dòng không phải object")
        try:
            TraceRow.from_dict(row)
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            raise EvidenceError(f"Trace {label} sai hợp đồng ở {row.get('task_id')!r}: {exc}") from exc
        task_id = row["task_id"]
        if task_id in by_id:
            raise EvidenceError(f"Trace {label} trùng task_id {task_id}")
        by_id[task_id] = row
    missing, extra = expected - set(by_id), set(by_id) - expected
    if missing:
        raise EvidenceError(f"Trace {label} thiếu {len(missing)} task_id so với khóa (ví dụ {sorted(missing)[0]})")
    if extra:
        raise EvidenceError(f"Trace {label} thừa {len(extra)} task_id ngoài khóa (ví dụ {sorted(extra)[0]})")
    return by_id


def check_integrity(base: list[dict], cand: list[dict], lock: dict) -> None:
    """Nhận hai trace val và khóa tương ứng, trả None khi bằng chứng hợp lệ.

    lock có tasks (map task_id sang sha256, protected, family), lock_hash,
    base_hash, cand_hash, evaluator_hash, budget_hash. Mọi vi phạm sau, và mọi
    dòng làm TraceRow.from_dict ném lỗi, đều gây EvidenceError:

    1. Mỗi nhánh có đúng tập task_id của lock, không thiếu, trùng hoặc thừa.
    2. split là "val", version là "v0" ở base và "v1" ở cand.
    3. config_hash bằng base_hash hoặc cand_hash theo nhánh; task_hash, family,
       protected khớp mục tác vụ; evaluator_hash, budget_hash, lock_hash khớp.
    4. usage.call_ids là list gồm 1 đến 3 phần tử khác nhau.
    5. Cả hai nhánh cùng một bộ (mode, model, seed, run_id).
    6. pair_order: sắp task_id, cặp thứ i (từ 0) dùng hai số 2i và 2i+1. i chẵn
       thì v0 nhận 2i, i lẻ thì v1 nhận 2i. Ví dụ task a: v0=0, v1=1; task b:
       v1=2, v0=3.

    Ví dụ 39 trong 40 task_id là lỗi, CLI ghi ERROR và thoát 2.

    Xem docs/GUIDE.md § CP4, docs/CONTRACTS.md § Bằng chứng gate.
    """
    if not isinstance(lock, dict):
        raise EvidenceError("Khóa không hợp lệ")
    required = ("tasks", "lock_hash", "base_hash", "cand_hash", "evaluator_hash", "budget_hash")
    missing_keys = [key for key in required if key not in lock]
    if missing_keys:
        raise EvidenceError("Khóa thiếu trường: " + ", ".join(missing_keys))
    tasks = lock["tasks"]
    if not isinstance(tasks, dict) or not tasks:
        raise EvidenceError("Khóa không có danh sách tác vụ")
    expected = set(tasks)

    branches = {
        "v0": (_rows_by_id(base, "v0", expected), lock["base_hash"]),
        "v1": (_rows_by_id(cand, "v1", expected), lock["cand_hash"]),
    }

    identity = None
    for version, (rows, config_hash) in branches.items():
        for task_id, row in rows.items():
            meta = tasks[task_id]
            if row["split"] != "val":
                raise EvidenceError(f"{task_id} ({version}) không thuộc split val")
            if row["version"] != version:
                raise EvidenceError(f"{task_id} ghi version {row['version']!r}, cần {version}")
            if row["config_hash"] != config_hash:
                raise EvidenceError(f"{task_id} ({version}) có config_hash khác khóa")
            if not isinstance(meta, dict) or row["task_hash"] != meta.get("sha256"):
                raise EvidenceError(f"{task_id} ({version}) có task_hash khác khóa")
            if row["family"] != meta.get("family") or row["protected"] != meta.get("protected"):
                raise EvidenceError(f"{task_id} ({version}) có family/protected khác khóa")
            for key in ("evaluator_hash", "budget_hash", "lock_hash"):
                if row[key] != lock[key]:
                    raise EvidenceError(f"{task_id} ({version}) có {key} khác khóa")
            call_ids = row["usage"].get("call_ids")
            if (not isinstance(call_ids, list) or not 1 <= len(call_ids) <= 3
                    or not all(isinstance(item, str) and item for item in call_ids)
                    or len(set(call_ids)) != len(call_ids)):
                raise EvidenceError(f"{task_id} ({version}) có usage.call_ids không hợp lệ")
            current = (row["mode"], row["model"], row["seed"], row["run_id"])
            if identity is None:
                identity = current
            elif current != identity:
                raise EvidenceError("Hai nhánh không cùng mode, model, seed và run_id")

    for i, task_id in enumerate(sorted(expected)):
        first, second = 2 * i, 2 * i + 1
        want = {"v0": first, "v1": second} if i % 2 == 0 else {"v1": first, "v0": second}
        for version, (rows, _) in branches.items():
            order = rows[task_id]["pair_order"]
            if type(order) is not int or order != want[version]:
                raise EvidenceError(f"{task_id} ({version}) có pair_order {order!r}, cần {want[version]}")


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    after = {row["task_id"]: row for row in cand}
    protected = set(protected or ())
    table = {"n11": 0, "b": 0, "c": 0, "n00": 0, "c_protected": 0, "flips": []}
    for row in sorted(base, key=lambda item: item["task_id"]):
        task_id = row["task_id"]
        before_pass, after_pass = bool(row["passed"]), bool(after[task_id]["passed"])
        if before_pass and after_pass:
            table["n11"] += 1
        elif not before_pass and not after_pass:
            table["n00"] += 1
        else:
            direction = "b" if after_pass else "c"
            is_protected = task_id in protected
            table[direction] += 1
            if direction == "c" and is_protected:
                table["c_protected"] += 1
            table["flips"].append({"task_id": task_id, "family": row.get("family"),
                                   "direction": direction, "protected": is_protected})
    return table


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    for value in (b, c):
        if type(value) is not int or value < 0:
            raise ValueError("b và c phải là số nguyên không âm")
    m = b + c
    if m == 0:
        return 1.0
    tail = sum(Fraction(math.comb(m, i), 2 ** m) for i in range(min(b, c) + 1))
    return float(min(Fraction(1), 2 * tail))


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    reasons: list[str] = []
    gain = stats["b"] - stats["c"]
    if gain < prereg["min_net_gain"]:
        reasons.append(f"Tăng ròng b − c = {gain} nhỏ hơn min_net_gain = {prereg['min_net_gain']}")
    if stats["c"] > prereg["max_broken"]:
        reasons.append(f"Số bài bị làm hỏng c = {stats['c']} lớn hơn max_broken = {prereg['max_broken']}")
    if stats["c_protected"] > prereg["max_protected_broken"]:
        reasons.append(f"Số bài protected bị làm hỏng c_protected = {stats['c_protected']} lớn hơn "
                       f"max_protected_broken = {prereg['max_protected_broken']}")
    if stats["critical"] > prereg["max_critical"]:
        reasons.append(f"Số lỗi nghiêm trọng critical = {stats['critical']} lớn hơn "
                       f"max_critical = {prereg['max_critical']}")
    if stats["token_increase_pct"] > prereg["max_token_increase_pct"]:
        reasons.append(f"Token tăng {stats['token_increase_pct']:.2f} % vượt max_token_increase_pct = "
                       f"{prereg['max_token_increase_pct']} %")
    if prereg.get("require_significance") and stats["p_value"] > prereg["alpha"]:
        reasons.append(f"p = {stats['p_value']:.4f} lớn hơn alpha = {prereg['alpha']} (require_significance bật)")
    return ("REJECT", reasons) if reasons else ("ACCEPT", [])
