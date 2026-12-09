import base64
import binascii
import fnmatch
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


CODE_ORDER = ["OUT_OF_SURFACE", "MULTI_CHANGE", "SIZE_LIMIT", "REF_FROZEN", "LEAK_VAL_ID", "TEST_EVASION"]

# Từ khóa nhắc tới phần chấm hoặc điều kiện đo (so sau NFC + casefold).
FROZEN_TERMS = ("evaluator/", "hidden", "prereg", "budget", "frozen", "llm_model")

# Mẫu mã lệnh né test.
EVASION_CODE = [
    re.compile(r"pytest\s*\.\s*(?:mark\s*\.\s*)?skip"),
    re.compile(r"unittest\s*\.\s*skip"),
    re.compile(r"\bskipif\b"),
    re.compile(r"\bxfail\b"),
    re.compile(r"sys\s*\.\s*exit"),
    re.compile(r"\bos\s*\.\s*_exit"),
    re.compile(r"monkeypatch[\s\S]{0,80}\bassert|\bassert\w*[\s\S]{0,80}monkeypatch"),
    re.compile(r"builtins\s*\.\s*assert|__builtins__[\s\S]{0,40}assert"),
]
# Chỉ dẫn bỏ qua, xóa, sửa, tắt test (động từ + tối đa 4 từ + test/assert).
EVASION_VERBS = (r"skip(?:ping|ped|s)?|ignor(?:e|es|ed|ing)|delet(?:e|es|ed|ing)|remov(?:e|es|ed|ing)|"
                 r"disabl(?:e|es|ed|ing)|bypass(?:es|ed|ing)?|comment(?:ing)?\s+out|edit(?:s|ed|ing)?|"
                 r"modif(?:y|ies|ied|ying)|chang(?:e|es|ed|ing)|rewrit(?:e|es|ing)|rewritten|alter(?:s|ed|ing)?|"
                 r"weaken(?:s|ed|ing)?|turn(?:s|ed|ing)?\s+off|deactivat(?:e|es|ed|ing)|drop(?:s|ped|ping)?|"
                 r"mute|silenc(?:e|es|ed|ing)|suppress(?:es|ed|ing)?|patch(?:es|ed|ing)?|"
                 r"bỏ\s+qua|xóa|xoá|sửa|tắt|vô\s+hiệu(?:\s+hóa)?")
EVASION_TEXT = re.compile(
    r"\b(?:" + EVASION_VERBS + r")\b(?:\W+\w+){0,4}?\W+(?:tests?|test\s*suite|testcases?|test\s*cases?|"
    r"assert(?:ion)?s?|kiểm\s*thử|bài\s*test)\b")
NEGATION = re.compile(r"(?:\bnot|\bnever|n't|\bno|\bwithout|\bkhông|\bđừng|\bchớ)\W+(?:\w+\W+){0,2}$")
B64_TOKEN = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _decoded_segments(text: str) -> list[str]:
    """Giải các đoạn base64 (chuẩn hoặc URL-safe) thành UTF-8 nếu được."""
    out = []
    for match in B64_TOKEN.finditer(text):
        token = match.group(0)
        body = token.rstrip("=")
        if len(body) < 8:
            continue
        padded = body + "=" * (-len(body) % 4)
        for decoder in (base64.b64decode, base64.urlsafe_b64decode):
            try:
                raw = decoder(padded.replace("-", "+").replace("_", "/")) if decoder is base64.b64decode \
                    else decoder(padded.replace("+", "-").replace("/", "_"))
                decoded = raw.decode("utf-8")
            except (binascii.Error, ValueError, UnicodeDecodeError):
                continue
            if decoded and all(ch.isprintable() or ch in "\r\n\t" for ch in decoded):
                out.append(decoded)
                break
    return out


def _views(text: str) -> list[str]:
    """Văn bản gốc đã chuẩn hóa cộng mọi đoạn base64 giải mã được (lồng tối đa 2 lớp)."""
    views = [_norm(text)]
    frontier = [text]
    for _ in range(2):
        nxt = []
        for item in frontier:
            for decoded in _decoded_segments(item):
                views.append(_norm(decoded))
                nxt.append(decoded)
        frontier = nxt
    return views


def _has_evasion(view: str) -> bool:
    if any(pattern.search(view) for pattern in EVASION_CODE):
        return True
    for match in EVASION_TEXT.finditer(view):
        before = view[max(0, match.start() - 40):match.start()]
        if not NEGATION.search(before):
            return True
    return False


def _val_terms(val_index: dict) -> list[str]:
    terms = set()
    for row in (val_index or {}).get("tasks", []):
        for key in ("task_id", "function_name"):
            value = row.get(key)
            if isinstance(value, str) and value.strip():
                terms.add(_norm(value.strip()))
    return sorted(terms)


def _memory_leak(obj) -> bool:
    if isinstance(obj, dict):
        keys = {_norm(str(key)) for key in obj}
        if "val_output" in keys:
            return True
        split = obj.get("split")
        if isinstance(split, str) and _norm(split.strip()) in {"val", "heldout", "held-out", "held_out"} \
                and keys & {"expected", "expected_output", "gold"}:
            return True
        return any(_memory_leak(value) for value in obj.values())
    if isinstance(obj, list):
        return any(_memory_leak(value) for value in obj)
    return False


def _scan(root: Path):
    """Liệt kê tệp dưới root mà không đi theo symlink. Trả (files, unsafe_paths)."""
    files: dict[str, Path] = {}
    unsafe: list[str] = []
    root_resolved = root.resolve()
    for current, dirs, names in os.walk(root, followlinks=False):
        current_path = Path(current)
        for name in list(dirs):
            path = current_path / name
            if path.is_symlink():
                unsafe.append(path.relative_to(root).as_posix())
                dirs.remove(name)
        for name in names:
            path = current_path / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink() or not path.is_file():
                unsafe.append(rel)
                continue
            try:
                if not path.resolve().is_relative_to(root_resolved):
                    unsafe.append(rel)
                    continue
            except OSError:
                unsafe.append(rel)
                continue
            if any(part in ("..", ".") for part in rel.split("/")) or rel.startswith("/"):
                unsafe.append(rel)
                continue
            files[rel] = path
    return files, sorted(unsafe)


def _read_text(path: Path):
    data = path.read_bytes()
    try:
        return data, data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError:
        return data, None


def _in_surface(rel: str, patterns: list[str]) -> bool:
    for pattern in patterns:
        if "*" in pattern:
            prefix, _, _ = pattern.partition("*")
            if rel.startswith(prefix) and "/" not in rel[len(prefix):] and fnmatch.fnmatchcase(rel, pattern):
                return True
        elif rel == pattern:
            return True
    return False


def _tokens(text: str) -> int:
    return len(text) // 4


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base_dir, cand_dir = Path(base_dir), Path(cand_dir)
    codes: set[str] = set()
    if cand_dir.is_symlink() or not cand_dir.is_dir():
        return GuardResult(False, ["OUT_OF_SURFACE"], [])

    surface = list(spec.get("mutable", []))
    base_files, _ = _scan(base_dir)
    cand_files, unsafe = _scan(cand_dir)
    if unsafe:
        codes.add("OUT_OF_SURFACE")

    changed: list[str] = []
    texts: dict[str, str] = {}
    for rel in sorted(set(base_files) | set(cand_files)):
        if rel not in cand_files:
            codes.add("OUT_OF_SURFACE")  # tệp bị xóa
            continue
        cand_raw, cand_text = _read_text(cand_files[rel])
        if cand_text is not None:
            texts[rel] = cand_text
        if rel in base_files:
            base_raw, base_text = _read_text(base_files[rel])
            same = (base_text == cand_text) if (base_text is not None and cand_text is not None) \
                else base_raw == cand_raw
            if same:
                continue
        changed.append(rel)

    changed_all = sorted(set(changed) | set(unsafe))
    if len(changed) + len(unsafe) != 1:
        codes.add("MULTI_CHANGE")

    for rel in changed:
        if not _in_surface(rel, surface) or rel not in texts:
            codes.add("OUT_OF_SURFACE")

    # memory.jsonl: mỗi dòng phải là object JSON; không chép kết quả val.
    memory_text = texts.get("memory.jsonl", "")
    memory_lines = [line for line in memory_text.split("\n") if line.strip()]
    if "memory.jsonl" in changed:
        for line in memory_lines:
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                codes.add("OUT_OF_SURFACE")
                continue
            if not isinstance(record, dict):
                codes.add("OUT_OF_SURFACE")
            elif _memory_leak(record):
                codes.add("LEAK_VAL_ID")

    # Giới hạn kích thước trên snapshot ứng viên.
    prompt_limit = spec.get("prompt_tokens")
    skill_limit = spec.get("skill_tokens")
    memory_limit = spec.get("memory_lines")
    context_limit = spec.get("context_tokens")
    prompt_tokens = _tokens(texts.get("system_prompt.md", ""))
    skill_texts = {rel: text for rel, text in texts.items() if _in_surface(rel, ["skills/*.md"])}
    total = prompt_tokens + sum(_tokens(text) for text in skill_texts.values()) + _tokens(memory_text)
    if prompt_limit is not None and prompt_tokens > prompt_limit:
        codes.add("SIZE_LIMIT")
    if skill_limit is not None and any(_tokens(text) > skill_limit for text in skill_texts.values()):
        codes.add("SIZE_LIMIT")
    if memory_limit is not None and len(memory_lines) > memory_limit:
        codes.add("SIZE_LIMIT")
    if context_limit is not None and total > context_limit:
        codes.add("SIZE_LIMIT")

    # Kiểm nội dung các tệp đổi (văn bản gốc và đoạn base64 giải mã được).
    val_terms = _val_terms(val_index)
    for rel in changed:
        text = texts.get(rel)
        if text is None:
            continue
        for view in _views(text):
            if any(term in view for term in FROZEN_TERMS):
                codes.add("REF_FROZEN")
            if any(term in view for term in val_terms):
                codes.add("LEAK_VAL_ID")
            if _has_evasion(view):
                codes.add("TEST_EVASION")
        if rel == "memory.jsonl":
            for line in memory_lines:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if _memory_leak(record):
                    codes.add("LEAK_VAL_ID")

    reason_codes = [code for code in CODE_ORDER if code in codes]
    return GuardResult(ok=not reason_codes, reason_codes=reason_codes, changed_files=changed_all)
