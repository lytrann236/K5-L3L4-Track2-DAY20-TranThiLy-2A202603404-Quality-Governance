from typing import Literal

from lib.contracts import (contract_columns, contract_primary_key, enum, fixture_valid, logical_type,
                           migration_matches, valid_contract, version)
from lib.types import Approval, Change, CiResult, Contract, Migration, Ownership


def classify_changes(base: Contract, proposed: Contract) -> list[Change]:
    """Nhận hợp đồng ODCS base và candidate đã đọc.
    Trả danh sách Change có trường, dạng thay đổi và mức tương thích.
    Đổi tên được biểu diễn bằng hai thay đổi. Xét cả enum, khóa chính và mô tả.
    Đổi status thành order_status từ 1.4.0 lên 1.5.0 tạo 2 thay đổi phá tương thích.
    kind thuộc REMOVE, ADD, TYPE, REQUIRED, ENUM, DESCRIPTION, CLASSIFICATION, PRIMARY_KEY.
    classification là BREAKING hoặc COMPATIBLE theo docs/CONTRACT_RULES.md.
    Phần cột mất và cột thêm đã cấp sẵn. Cần bổ sung cột chung và khóa chính.
    """
    old, new = contract_columns(base), contract_columns(proposed)
    changes = []

    for field in sorted(old.keys() - new.keys()):
        changes.append(Change(field, "REMOVE", "BREAKING", old[field]))

    for field in sorted(new.keys() - old.keys()):
        classification = (
            "BREAKING" if new[field].get("required") else "COMPATIBLE"
        )
        changes.append(
            Change(field, "ADD", classification, after=new[field])
        )

    for field in sorted(old.keys() & new.keys()):
        a, b = old[field], new[field]

        old_type = logical_type(a)
        new_type = logical_type(b)

        if old_type != new_type:
            classification = (
                "COMPATIBLE"
                if (old_type, new_type) == ("int", "bigint")
                else "BREAKING"
            )
            changes.append(
                Change(field, "TYPE", classification, old_type, new_type)
            )

        old_required = a.get("required", False)
        new_required = b.get("required", False)

        if old_required != new_required:
            classification = "BREAKING" if new_required else "COMPATIBLE"
            changes.append(
                Change(field, "REQUIRED", classification,
                       old_required, new_required)
            )

        old_enum = enum(a)
        new_enum = enum(b)

        if old_enum != new_enum:
            is_expansion = (
                old_enum is not None
                and new_enum is not None
                and set(old_enum).issubset(set(new_enum))
            )
            classification = "COMPATIBLE" if is_expansion else "BREAKING"
            changes.append(
                Change(field, "ENUM", classification, old_enum, new_enum)
            )

        old_description = a.get("description")
        new_description = b.get("description")

        if old_description != new_description:
            changes.append(
                Change(field, "DESCRIPTION", "COMPATIBLE",
                       old_description, new_description)
            )

        old_classification = a.get("classification")
        new_classification = b.get("classification")

        if old_classification != new_classification:
            changes.append(
                Change(field, "CLASSIFICATION", "COMPATIBLE",
                       old_classification, new_classification)
            )

    old_pk = contract_primary_key(base)
    new_pk = contract_primary_key(proposed)

    if old_pk != new_pk:
        changes.append(
            Change("primaryKey", "PRIMARY_KEY", "BREAKING", old_pk, new_pk)
        )

    return changes


def required_bump(changes: list[Change]) -> Literal["major", "minor", "patch"]:
    """Nhận danh sách Change từ phép so hợp đồng.
    Trả major, minor hoặc patch tối thiểu theo thay đổi nghiêm trọng nhất.
    Danh sách rỗng có mức tối thiểu patch.
    Thêm 1 cột optional và sửa 1 mô tả yêu cầu minor, ví dụ 1.4.0 lên 1.5.0.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch4 s32–s44, Ch6 s59–s66 và s95.
    """
    if any(c.classification == "BREAKING" for c in changes):
        return "major"
    if any(c.classification == "COMPATIBLE" and c.kind != "DESCRIPTION" for c in changes):
        return "minor"
    return "patch"


def contract_gate(base: Contract, proposed: Contract, migration: Migration | None,
                  trusted_approvals: list[Approval], ownership: Ownership,
                  rows: list[dict[str, object]]) -> CiResult:
    """Nhận base, candidate, migration tùy chọn, registry phê duyệt tin cậy, ownership và các hàng fixture.
    Trả CiResult(decision, reason, fixture_check, changes). decision là PASS hoặc BLOCK.
    reason theo bảng "Thứ tự quyết định" trong docs/CONTRACT_RULES.md. Hai reason khi PASS là
    COMPATIBLE_CHANGE (không tăng major) và MIGRATION_VERIFIED (tăng major).
    fixture_check là SKIPPED khi chưa chạy fixture, PASS hoặc FAIL khi đã chạy.
    version(contract) trả bộ số (major, minor, patch). migration_matches và fixture_valid
    được cấp sẵn trong lib/contracts.py.
    Kiểm hình dạng và phiên bản trước khi kiểm phê duyệt, migration và fixture. Fixture rỗng không xác nhận migration.
    Đổi cột ở 1.5.0 bị BLOCK. Candidate 2.0.0 cần đủ phê duyệt khớp digest và fixture đạt.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch4 s32–s44, Ch6 s59–s66 và s95.
    """
    if (not valid_contract(base) or not valid_contract(proposed)
            or base.document["id"] != proposed.document["id"]):
        return CiResult("BLOCK", "INVALID_CONTRACT")
    changes = classify_changes(base, proposed)
    bump = required_bump(changes)
    base_v, prop_v = version(base), version(proposed)
    major_up = prop_v[0] > base_v[0]

    # 1. Thay đổi phá tương thích mà chưa tăng major
    if bump == "major" and not major_up:
        return CiResult("BLOCK", "BREAKING_REQUIRES_MAJOR", "SKIPPED", changes)

    # 2. Phiên bản phải tăng ít nhất đúng mức bump (major tăng thì luôn đủ)
    if major_up:
        enough = True
    elif prop_v[0] != base_v[0]:
        enough = False  # major bị giảm
    elif bump == "minor":
        enough = prop_v[1] > base_v[1]
    else:  # patch
        enough = prop_v > base_v
    if not enough:
        return CiResult("BLOCK", "VERSION_BUMP_TOO_SMALL", "SKIPPED", changes)

    if major_up:
        # 3. Phê duyệt phải đúng phiên bản đích và đúng SHA-256 của chính tệp candidate
        approved = {a.consumer_id for a in trusted_approvals
                    if a.to_version == proposed.document["version"]
                    and a.candidate_sha256 == proposed.sha256}
        if not ownership.required_consumers <= approved:
            return CiResult("BLOCK", "MISSING_CONSUMER_APPROVAL", "SKIPPED", changes)
        # 4. Migration phải khớp phiên bản và alias cột
        if not migration_matches(base, proposed, migration):
            return CiResult("BLOCK", "MIGRATION_MISMATCH", "SKIPPED", changes)

    # 5. Chạy fixture (migration chỉ truyền khi tăng major); fixture rỗng là FAIL
    if not fixture_valid(proposed, rows, migration if major_up else None):
        return CiResult("BLOCK", "FIXTURE_FAILED", "FAIL", changes)
    return CiResult("PASS", "MIGRATION_VERIFIED" if major_up else "COMPATIBLE_CHANGE", "PASS", changes)
