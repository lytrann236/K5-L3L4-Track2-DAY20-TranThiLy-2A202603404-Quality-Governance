from datetime import datetime

from duckdb import DuckDBPyConnection

from lib.clock import parse_utc
from lib.db import compare_groups, compare_orders
from lib.silver_rules import group_by_key
from lib.types import DedupResult, Event, GateResult


def validate_envelope(raw: object) -> str | None:
    """Nhận một giá trị JSON bất kỳ ở Bronze.
    Trả None khi envelope hợp lệ, ngược lại trả mã lỗi đầu tiên theo thứ tự:
    BAD_OP, MISSING_AFTER, MISSING_SOURCE, EMPTY_ORDER_ID, BAD_SOURCE_SEQ,
    BAD_TIMESTAMP, BAD_INGEST_ID (bảng điều kiện ở docs/CONTRACTS.md).
    Boolean là sai kiểu đối với source_seq. Envelope O-1042 có source_seq 42 hợp lệ.
    Thay 42 bằng true cho BAD_SOURCE_SEQ.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch4 s32–s44.
    """
    if not isinstance(raw, dict) or raw.get("op") not in ("c", "u"):
        return "BAD_OP"

    after = raw.get("after")
    if not isinstance(after, dict):
        return "MISSING_AFTER"

    source = raw.get("source")
    if not isinstance(source, dict):
        return "MISSING_SOURCE"

    # 4. Kiểm tra order_id
    order_id = after.get("order_id")
    if not isinstance(order_id, str) or not order_id.strip():
        return "EMPTY_ORDER_ID"

    # 5. Kiểm tra source_seq
    source_seq = source.get("source_seq")
    if (
        not isinstance(source_seq, int)
        or isinstance(source_seq, bool)
        or not 0 <= source_seq < 2**63
    ):
        return "BAD_SOURCE_SEQ"

    # 6. Kiểm tra timestamp
    try:
        parse_utc(after.get("event_at"))
        parse_utc(raw.get("ingest_ts"))
    except ValueError:
        return "BAD_TIMESTAMP"

    # 7. Kiểm tra ingest_id
    ingest_id = raw.get("ingest_id")
    if not isinstance(ingest_id, str) or not ingest_id.strip():
        return "BAD_INGEST_ID"

    return None


def deduplicate(events: list[Event]) -> DedupResult:
    """Nhận các lần nhận Event đã qua cổng Bronze.
    Trả DedupResult gồm lần nhận đại diện, ID replay và ID cách ly.
    Nhóm cùng khóa nhưng khác payload bị cách ly toàn bộ. Đại diện replay là lần nhận nhỏ nhất theo (ingest_ts, ingest_id), tức khi trùng thời gian nhận thì chọn ingest_id nhỏ hơn (tie-break).
    Hai lần nhận O-1042/42 cùng payload giữ một hàng 240.000 VND.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch4 s32–s44.
    """

    # Khởi tạo 3 danh sách kết quả
    kept = []
    replayed = []
    quarantined = []

    # Nhóm event theo khóa (order_id, source_seq)
    groups = group_by_key(events)

    # Duyệt các nhóm theo thứ tự khóa
    for key in sorted(groups):
        group = groups[key]

        # Sắp xếp theo thời gian nhận và ingest_id
        ordered = sorted(
            group,
            key=lambda e: (e.ingest_ts, e.ingest_id)
        )

        # Kiểm tra số payload khác nhau
        if len({e.payload for e in ordered}) > 1:
            # Xung đột: cách ly toàn bộ nhóm
            quarantined.extend(e.ingest_id for e in ordered)

        else:
            # Replay: giữ lần nhận đầu tiên
            kept.append(ordered[0])

            # Các lần nhận còn lại được đánh dấu replay
            replayed.extend(
                e.ingest_id for e in ordered[1:]
            )

    # Trả kết quả, chuẩn hóa ID theo thứ tự
    return DedupResult(
        kept=kept,
        replayed_ids=sorted(replayed),
        quarantined_ids=sorted(quarantined)
    )


def reconcile(
    con: DuckDBPyConnection,
    candidate_id: str,
    cutoff: datetime
) -> GateResult:
    """Nhận kết nối có dữ liệu Silver và Gold, ID ứng viên và cutoff UTC.
    Trả GateResult với quyết định PUBLISH hoặc HOLD. reason là một trong UPSTREAM_HOLD,
    EMPTY_SILVER, GROUP_MISMATCH (cả khi cutoff lệch) và RECONCILED.
    compare_groups(con, candidate_id, cutoff) trả (upstream_hold, silver_count, group_diffs).
    compare_orders(con, candidate_id, cutoff) trả order_diffs.
    Cổng trước chặn, Silver rỗng, cutoff lệch hoặc nhóm thiếu, dư hay lệch đều giữ Gold.
    O-1042 có 240.000 VND ở Silver và 480.000 VND ở ứng viên nên HOLD.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch4 s32–s44.
    """

    # 1. So sánh dữ liệu theo từng nhóm
    upstream_hold, silver_count, group_diffs = compare_groups(
        con, candidate_id, cutoff
    )

    # 2. Cổng trước đã yêu cầu HOLD
    if upstream_hold:
        return GateResult(
            decision="HOLD",
            reason="UPSTREAM_HOLD",
            group_diffs=group_diffs,
            order_diffs=[]
        )

    # 3. Silver không có dữ liệu
    if silver_count == 0:
        return GateResult(
            decision="HOLD",
            reason="EMPTY_SILVER",
            group_diffs=group_diffs,
            order_diffs=[]
        )

    # 4. Có sai lệch giữa Silver và Gold
    if group_diffs:
        order_diffs = compare_orders(con, candidate_id, cutoff)

        return GateResult(
            decision="HOLD",
            reason="GROUP_MISMATCH",
            group_diffs=group_diffs,
            order_diffs=order_diffs
        )

    # 5. Tất cả điều kiện đều đạt
    return GateResult(
        decision="PUBLISH",
        reason="RECONCILED",
        group_diffs=group_diffs,
        order_diffs=[]
    )
