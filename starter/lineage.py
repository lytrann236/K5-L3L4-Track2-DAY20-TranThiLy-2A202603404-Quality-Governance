from collections import defaultdict, deque

from lib.runevent import column_lineage_facet, dataset, to_wire
from lib.types import ColumnEdge, ColumnRef, DatasetRef, ImpactResult, RunContext


def reachable(origin: ColumnRef, edges: set[ColumnEdge]) -> dict[ColumnRef, list[ColumnRef]]:
    """Cấp sẵn: duyệt theo chiều rộng, trả {cột tới được: đường đi từ origin}, kể cả origin."""
    neighbors = defaultdict(list)
    for edge in sorted(edges):
        neighbors[edge.source].append(edge.target)
    visited = {origin: [origin]}
    queue = deque([origin])
    while queue:
        node = queue.popleft()
        for child in neighbors[node]:
            if child not in visited:
                visited[child] = visited[node] + [child]
                queue.append(child)
    return visited


def build_run_event(context: RunContext, event_type: str, inputs: list[DatasetRef],
                    outputs: list[DatasetRef], column_edges: list[ColumnEdge]) -> dict:
    """Nhận ngữ cảnh run, loại sự kiện, danh sách dataset vào, ra và cạnh cấp cột.
    Trả đối tượng RunEvent hợp lệ theo schema OpenLineage kèm facet thích hợp.
    FAIL và START không công bố output thành công. Dataset thiếu version bỏ qua facet version.
    Một job thành công có 2 sự kiện chung runId, START và COMPLETE, với input có thể mang delta:14.
    Helper: dataset(ref) hoặc dataset(ref, column_lineage_facet(ref, column_edges)) và
    to_wire(context, event_type, inputs, outputs). dataset tự thêm facet version khi ref.version có giá trị.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58, Ch7 s75–s77 và s96.
    """
    if event_type not in {"START", "COMPLETE", "FAIL"}:
        raise ValueError("Loại sự kiện lineage chưa được hỗ trợ")
    sources = [dataset(ref) for ref in sorted(inputs)]
    if event_type == "COMPLETE":
        # Chỉ run thành công mới công bố output, kèm ánh xạ cột (column lineage).
        sinks = [dataset(ref, column_lineage_facet(ref, column_edges)) for ref in sorted(outputs)]
    else:
        # START: chưa có kết quả; FAIL: không có output thành công (ví dụ Gold bị HOLD).
        sinks = []
    return to_wire(context, event_type, sources, sinks)


def trace_impact(events: list[dict], origin: ColumnRef, run_ids: set[str],
                 expected_edges: set[ColumnEdge]) -> ImpactResult:
    """Nhận RunEvent, cột gốc, tập runId của lô và tập cạnh kỳ vọng.
    Trả ImpactResult(coverage, observed_edges, impacts, paths):
    coverage là chuỗi "n/m"; observed_edges là danh sách ColumnEdge không trùng, đã sắp xếp;
    impacts là {"serving.orders_agent/order_status": "CONFIRMED_IMPACT" hoặc "POSSIBLE_IMPACT"},
    khóa dạng "<dataset>/<field>", không gồm origin; paths cùng khóa, giá trị là list[ColumnRef].
    Hàm reachable ở trên đã cấp phần duyệt đồ thị.
    Bỏ run thiếu terminal thành công. Đồ thị có thể lặp cạnh hoặc có chu trình.
    Quan sát 2 trong 3 cạnh kỳ vọng cho độ phủ 2/3. Đường phụ thuộc cạnh thiếu chỉ có thể là POSSIBLE_IMPACT.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58, Ch7 s75–s77 và s96.
    """
    # 1. Gom event theo runId, chỉ lấy run thuộc lô đang xét.
    runs: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        run_id = event["run"]["runId"]
        if run_id in run_ids:
            runs[run_id].append(event)

    # 2. Chỉ giữ run có đúng START rồi COMPLETE, cùng một job; lấy cạnh từ event COMPLETE.
    observed: set[ColumnEdge] = set()
    for run_events in runs.values():
        ordered = sorted(run_events, key=lambda e: e["eventTime"])
        if [e["eventType"] for e in ordered] != ["START", "COMPLETE"]:
            continue  # thiếu terminal, FAIL, hoặc phát lặp: không tin cạnh của run này
        jobs = {(e["job"]["namespace"], e["job"]["name"]) for e in ordered}
        if len(jobs) != 1:
            continue
        complete = ordered[1]
        for output in complete.get("outputs", []):
            fields = output.get("facets", {}).get("columnLineage", {}).get("fields", {})
            for out_field, info in fields.items():
                target = ColumnRef(output["namespace"], output["name"], out_field)
                for inp in info.get("inputFields", []):
                    source = ColumnRef(inp["namespace"], inp["name"], inp["field"])
                    observed.add(ColumnEdge(source, target))  # set: cạnh lặp chỉ tính một lần

    # 3. Duyệt đồ thị: chỉ cạnh quan sát được -> CONFIRMED; thêm cạnh kỳ vọng -> POSSIBLE.
    confirmed = reachable(origin, observed)
    possible = reachable(origin, observed | set(expected_edges))

    impacts: dict[str, str] = {}
    paths: dict[str, list[ColumnRef]] = {}
    for column, path in possible.items():
        if column == origin:
            continue
        key = f"{column.name}/{column.field}"
        if column in confirmed:
            impacts[key] = "CONFIRMED_IMPACT"
            paths[key] = confirmed[column]
        else:
            impacts[key] = "POSSIBLE_IMPACT"
            paths[key] = path

    # 4. Độ phủ: số cạnh kỳ vọng thực sự quan sát được / tổng số cạnh kỳ vọng.
    coverage = f"{len(set(expected_edges) & observed)}/{len(set(expected_edges))}"
    return ImpactResult(coverage, sorted(observed), impacts, paths)
