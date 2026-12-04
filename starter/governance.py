import re

from lib.types import (AccessRequest, Classification, Decision, GatewayConnection,
                       PiiSpan, PiiType, Principal)
from lib.vn_codes import PROVINCE_CODES

# Mẫu email cấp sẵn. Mẫu điện thoại và CCCD viết theo bảng trong docs/POLICY.md.
_EMAIL = r"[A-Za-z0-9!#$%&'*+/=?^_\x60{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_\x60{|}~-]+)*@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.[A-Za-z]{2,63}"

# Câu lệnh cố định của PEP. Tham số duy nhất là vùng lấy từ Decision.
_QUERY = ("SELECT order_id, region, order_status, amount_vnd, masked_email, delivery_note "
          "FROM serving.orders_agent WHERE region = ? ORDER BY order_id")

# PHONE: tiền tố 0 hoặc +84, rồi đúng 9 chữ số, chữ số đầu là 3/5/7/8/9;
# mỗi vị trí giữa tiền tố và các chữ số cho phép tối đa một dấu cách, '.' hoặc '-'.
_PHONE = r"(?:0|\+84)[ .-]?[35789](?:[ .-]?[0-9]){8}"
# NATIONAL_ID: đúng 12 chữ số liền nhau (mã tỉnh 3 số đầu được kiểm riêng bằng PROVINCE_CODES).
_NATIONAL_ID = r"[0-9]{12}"

# Ranh giới cho span trong văn bản tự do (POLICY.md): match phải đứng độc lập.
#   trước: không phải chữ/số/_/'.' (email thêm '@'; phone thêm '+', '-'; CCCD thêm '-')
#   sau:   không phải chữ/số/_ (email thêm '@', '-'); phone và CCCD không được nối tiếp
#          bằng dấu phân cách rồi chữ số.
_SPANS = re.compile(
    rf"(?<![\w.@])(?P<EMAIL>{_EMAIL})(?![\w@-])"
    rf"|(?<![\w.+-])(?P<PHONE>{_PHONE})(?!\w)(?![ .-][0-9])"
    rf"|(?<![\w.-])(?P<NATIONAL_ID>{_NATIONAL_ID})(?!\w)(?![ .-][0-9])"
)



def detect_pii(value: str | None) -> PiiType | None:
    """Nhận một giá trị chuỗi hoặc None.
    Trả EMAIL, PHONE, NATIONAL_ID khi toàn giá trị khớp, ngược lại trả None.
    Giá trị trống và mã đơn lẫn trong chuỗi được loại. Xét mã tỉnh cho CCCD.
    Số di động có 9 chữ số sau +84 có thể khớp PHONE, còn hotline 1900 6868 thì không.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch7 s67–s82 và s97.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if re.fullmatch(_EMAIL, text):
        return "EMAIL"
    if re.fullmatch(_PHONE, text):
        return "PHONE"
    if re.fullmatch(_NATIONAL_ID, text) and text[:3] in PROVINCE_CODES:
        return "NATIONAL_ID"
    return None


def find_pii_spans(text: str) -> list[PiiSpan]:
    """Nhận văn bản tự do, ví dụ ghi chú giao hàng.
    Trả danh sách PiiSpan theo thứ tự vị trí, offset đầu bao gồm và cuối loại trừ.
    Văn bản rỗng cho danh sách rỗng. Bỏ match nằm giữa mã nghiệp vụ và tránh span chồng lấp.
    Chuỗi `Mã 240000` có 0 span. Chuỗi chứa một email độc lập có 1 span.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch7 s67–s82 và s97.
    """
    if not text:
        return []
    spans: list[PiiSpan] = []
    # finditer quét từ trái sang phải và không trả match chồng lấp.
    for match in _SPANS.finditer(text):
        kind = match.lastgroup
        if kind == "NATIONAL_ID" and match.group(kind)[:3] not in PROVINCE_CODES:
            continue  # 12 chữ số nhưng mã tỉnh không hợp lệ: không phải CCCD
        spans.append(PiiSpan(match.start(kind), match.end(kind), kind))
    return sorted(spans)


def classify_columns(samples: dict[str, list[str | None]],
                     threshold: float = 0.8) -> dict[str, Classification]:
    """Nhận ánh xạ tên cột sang danh sách mẫu và ngưỡng từ 0 đến 1.
    Trả ánh xạ tên cột sang nhãn Classification.
    Bỏ mẫu trống. Cột là restricted khi tỉ lệ giá trị detect_pii nhận ra đạt ngưỡng,
    ngược lại là internal. Khi không có mẫu sử dụng được, mặc định restricted.
    4/5 giá trị khớp ở ngưỡng 0,8 cho nhãn restricted.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch7 s67–s82 và s97.
    """
    labels: dict[str, Classification] = {}
    for column, values in samples.items():
        usable = [v for v in values if isinstance(v, str) and v.strip()]
        if not usable:
            labels[column] = "restricted"  # không có bằng chứng thì coi là nhạy cảm
            continue
        hits = sum(detect_pii(v) is not None for v in usable)
        labels[column] = "restricted" if hits >= threshold * len(usable) else "internal"
    return labels


def decide(principal: Principal | None, request: AccessRequest) -> Decision:
    """Nhận principal từ registry hoặc None và một AccessRequest.
    Trả Decision gồm allow, mã nguyên nhân và vùng tin cậy khi cho phép.
    Thiếu principal, sai danh tính hoặc thiếu vùng bị từ chối. Xét đúng thứ tự lý do.
    Ma trận 8 request fixture có 2 allow và 6 deny, trong đó agent NORTH yêu cầu SOUTH bị từ chối.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch7 s67–s82 và s97.
    """
    # Từ chối mặc định; xét lý do theo đúng thứ tự trong POLICY.md.
    if principal is None or principal.principal_id != request.principal_id:
        return Decision(False, "UNKNOWN_PRINCIPAL")
    if principal.role != "agent":
        return Decision(False, "ROLE_DENIED")
    if request.action != "read":
        return Decision(False, "ACTION_DENIED")
    if request.resource != "orders_agent":
        return Decision(False, "RESOURCE_DENIED")  # agent không được đọc bảng gốc
    if principal.region is None or request.region != principal.region:
        return Decision(False, "REGION_DENIED")
    # Vùng ràng buộc lấy từ registry tin cậy, không lấy từ request tự khai.
    return Decision(True, "ALLOW_REGION", principal.region)


def read_orders(con: GatewayConnection, decision: Decision) -> list[dict]:
    """Nhận kết nối gateway và Decision từ PDP.
    Trả hàng của view agent dưới dạng danh sách dict.
    Deny hoặc không có vùng trả danh sách rỗng và không thực thi SQL.
    Khi cho phép: con.execute(_QUERY, [vùng]) trả cursor; cursor.description cho tên cột
    và cursor.fetchall() cho các hàng.
    Trong fixture, một allow NORTH trả 1 hàng 240.000 VND, một deny thực hiện 0 truy vấn.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch7 s67–s82 và s97.
    """
    if not decision.allow or decision.region is None:
        return []  # deny: không chạy bất kỳ câu SQL nào
    cursor = con.execute(_QUERY, [decision.region])
    columns = [item[0] for item in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]
