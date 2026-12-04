# Báo cáo công bố orders

Trả lời năm câu R7 bằng kết quả của chính lần chạy đã nộp. Mỗi câu 3–6 câu văn, toàn báo cáo tối đa 2 trang. Nêu số đo hoặc ID, đường dẫn và cơ chế tạo kết quả.

Giữ các tiêu đề và viết câu trả lời ngay dưới dòng nguồn số liệu.

## R1 · Chất lượng và đối soát

Trên dữ liệu tích hợp, từng chiều có bao nhiêu đơn vị lỗi và action nào được áp dụng? Rule nào dùng `WARN` thay cho `HOLD`, và điều gì xảy ra nếu đổi mức? Vì sao Gold so theo nhóm? Dẫn chênh lệch O-1042.

Nguồn số liệu: `results/quality.json` (khóa `integration`), `results/integration.json`, `results/gate.json` (`hold.order_diffs`).

Trên 4.262 envelope tích hợp (`results/integration.json`): Q01 accuracy 32/4.054 khóa `(order_id, source_seq)` lỗi → `HOLD`; Q02 consistency 8/2.000 đơn tại cutoff → `HOLD`; Q03 completeness 9/4.252 lần nhận → `QUARANTINE`; Q04 validity 27/4.252 → `QUARANTINE`; Q05 uniqueness 162/4.090 khóa lặp → `WARN`; Q06 timeliness 60/4.252 (đạt 98,6% ≥ ngưỡng 95%) → `PASS`. Action của lô là `HOLD` (`intake_action`), nên Gold ngây thơ bị giữ (`naive_decision = HOLD`); sau khi cách ly 107 lần nhận (10 Bronze, 24 xung đột Silver, 20 Q01, 17 Q02, 9 Q03, 27 Q04) và bỏ 150 replay, Silver còn 1.992 đơn, đối soát khớp và công bố đúng 1 lần (`silver_decision = PUBLISH`, 1.630 hàng, 42 nhóm, 358.429.000 VND). Q05 và Q06 dùng `WARN` vì nhận lặp là bình thường với at-least-once và đã được dedup xử lý, còn nhận trễ không làm sai số tiền; nếu nâng Q05 lên `HOLD`, gần như mọi lô có replay sẽ bị chặn dù Silver đã đúng, ngược lại hạ Q01 xuống `WARN` thì số tiền sai lệch ledger sẽ lọt vào Gold. Gold so theo nhóm `(cutoff_utc, order_date_utc, region, currency)` vì tổng cả lô có thể che sai lệch bù trừ (nhóm này dư, nhóm kia thiếu cùng số tiền). Ca hold trong `results/gate.json`: nhóm NORTH 2026-12-03 có Silver 2 hàng / 460.000 VND nhưng ứng viên 3 hàng / 700.000 VND; `order_diffs` chỉ ra O-1042 Silver 240.000 so với ứng viên 480.000 (replay `i-003` bị cộng lặp), nên `GROUP_MISMATCH` giữ con trỏ ở `gold-prev` (`pointer_changed = false`).

## R2 · Nguồn đối chứng

Chỉ ra một đơn cụ thể bị Q01 bắt nhưng qua Q04. Vì sao validity chưa đủ để bảo đảm accuracy và hệ thật cần nguồn đối chứng gì?

Nguồn số liệu: `results/quarantine.jsonl` (dòng `rule_id` = `Q01`), `data/integration/order_events.jsonl` (đọc dòng theo `raw_ref`), `data/integration/payments_ledger.csv`.

Dòng quarantine `ingest_id = orders:0:816`, `raw_ref = order_events.jsonl#L817`, `rule_id = Q01`, `code = ACCURACY_MISMATCH`: đơn O-00141, `source_seq = 2`, `status = paid`, `amount_vnd = 261500`. Q04 cho qua vì số tiền là số nguyên, không âm và `paid` thuộc miền hợp lệ; nhưng `payments_ledger.csv` ghi O-00141 seq 2 là 261.000 VND, lệch 500 VND nên Q01 bắt. Validity chỉ kiểm giá trị có nằm trong miền cho phép hay không, không biết giá trị đó có đúng với thực tế; muốn biết accuracy phải so với một nguồn độc lập. Hệ thật cần ledger thanh toán hoặc sao kê từ cổng thanh toán/ngân hàng làm nguồn đối chứng cho số tiền, và snapshot trạng thái của hệ thống đơn hàng tại cùng cutoff cho Q02, nối theo đúng khóa `(order_id, source_seq)` và `(order_id, cutoff_utc)`.

## R3 · Hợp đồng và RACI

Giải thích ba kết quả bằng reason trong JUnit. Đề xuất version, thời gian giữ song song hai cột và người duyệt khi đổi `status` sang `order_status`. Ghi một dòng RACI từ ownership, có đúng một A. Nếu làm S2, đối chiếu với datacontract-cli.

Nguồn số liệu: `results/ci/results.xml`, `results/ci/summary.json`, `contracts/ownership.yaml`.

`results/ci/results.xml` có 3 testcase, 2 failure. `minor_rename` → `BREAKING_REQUIRES_MAJOR`: đổi tên được phân loại thành `status REMOVE BREAKING` và `order_status ADD BREAKING` nhưng chỉ tăng 1.4.0 → 1.5.0, nên bị chặn trước khi chạy fixture (`SKIPPED`). `major_unapproved` → `MISSING_CONSUMER_APPROVAL`: đã tăng 2.0.0 nhưng registry phê duyệt lấy từ base không có đủ consumer bắt buộc với đúng `to_version` và SHA-256 của tệp candidate. `major_approved` → `MIGRATION_VERIFIED` với `fixture_check = PASS`: đủ phê duyệt gắn digest, migration khớp alias `status → order_status` và fixture qua schema. Đề xuất: phát hành `orders` **2.0.0**, trong giai đoạn chuyển tiếp giữ song song `status` và `order_status` (đề xuất một chu kỳ phát hành, khoảng 30 ngày, tới khi cả ba consumer xác nhận đã chuyển), rồi mới bỏ `status` ở bản sau; người duyệt là ba consumer `approval_required: true` trong `contracts/ownership.yaml`: `revenue_dashboard`, `cancel_training_set`, `orders_agent`. Dòng RACI cho thay đổi hợp đồng: `orders_owner` **A**, `orders_steward` R, `platform_custodian` R, `privacy_officer` C, ba consumer C — đúng một A. Không làm S2.

## R4 · Lineage và độ phủ

Nêu run ID thật của `normalize_orders` và đường tới `serving.orders_agent/order_status`. Coverage 2/3 cho phép kết luận gì về view và cần sự kiện nào để xác nhận?

Nguồn số liệu: `results/lineage/deck/events.jsonl`, `results/lineage/deck/impact.json`, `results/lineage/full/impact.json`.

Trong `results/lineage/deck/events.jsonl`, `normalize_orders` có runId `7924f02e-8cad-5692-bb04-7b3993fccb16` với START rồi COMPLETE; input `bronze.order_events` mang facet version `delta:14` từ manifest Day 19, và các hàng Silver mang cùng giá trị này ở `_ol_run_id`. Ca deck có 6 sự kiện của 3 run (`normalize_orders`, `publish_gold`, `serve_orders_agent`), quan sát được 2 cạnh `bronze.order_events/after.status → silver.orders/status → serving.orders_agent/order_status`; thiếu cạnh `source.orders/status → bronze.order_events/after.status` vì job ingest không phát lineage, nên coverage là 2/3. Kết luận: truy từ Bronze thì `serving.orders_agent/order_status` là `CONFIRMED_IMPACT`, nhưng truy từ nguồn chỉ được `POSSIBLE_IMPACT` — chỉ có thể nói view *có thể* bị ảnh hưởng khi `source.orders.status` đổi, chưa chứng minh được. Để xác nhận cần cặp START/COMPLETE của job ingest có column lineage nối `source.orders/status` vào `bronze.order_events/after.status`; ca full (`results/lineage/full/impact.json`) có thêm sự kiện đó, đạt 3/3 và mọi tác động từ nguồn chuyển thành `CONFIRMED_IMPACT`. Ở ca hold, `publish_gold` phát FAIL không có output nên không tạo cạnh tới Gold.

## R5 · Quyền đọc và lưu giữ

Đối chiếu một allow và một deny theo request ID. Nêu một ca detector báo nhầm hoặc bỏ sót, hoặc ghi rõ kết quả quan sát nếu không có lỗi. Nhãn hợp đồng bảo vệ gì khi detector bỏ sót? Dựa trên Luật 91/2025/QH15 và Nghị định 356/2025/NĐ-CP, trường nào cần bảo vệ, view đáp ứng đến đâu và đề xuất giữ quarantine bao lâu? Dẫn điều khoản theo [LEGAL_NOTES](../docs/LEGAL_NOTES.md).

Nguồn số liệu: `results/audit.jsonl`, `results/access.json`, `results/pii.json` (`errors`), `docs/LEGAL_NOTES.md`.

`req-01` (agent_north, read `orders_agent`, NORTH) → `ALLOW / ALLOW_REGION`, 1 lần SQL, trả 1 hàng O-1042 với `masked_email = n***@orders.invalid` và ghi chú `Gọi [PHONE] trước khi giao.`; `req-03` (agent_north xin vùng SOUTH) → `DENY / REGION_DENIED`, 0 lần SQL, 0 hàng (`results/access.json`). Cả 8 request có đúng 1 dòng audit kèm reason: 2 allow, 6 deny (`REGION_DENIED` ×2, `RESOURCE_DENIED` khi đọc `silver.orders`, `ACTION_DENIED` khi write, `ROLE_DENIED` với analyst, `UNKNOWN_PRINCIPAL`). Trên 120 câu công khai, detector không có lỗi (`results/pii.json`: 78 TP, 0 FP, 0 FN, `errors` rỗng); giới hạn còn lại là detector theo mẫu chỉ nhận email, số điện thoại và CCCD Việt Nam, không nhận ra họ tên trong văn bản tự do. Vì vậy nhãn hợp đồng mới là lớp bảo vệ chính: `full_name`, `email`, `phone`, `national_id` là `restricted` theo ý nghĩa cột, nên không đưa vào projection dù detector bỏ sót. Theo Luật 91/2025/QH15 Điều 2 khoản 1 và Nghị định 356/2025/NĐ-CP Điều 3 khoản 1, 7, các trường cần bảo vệ là họ tên, số điện thoại, số định danh và email; `customer_id` vẫn liên kết được với người cụ thể (khoản 11) nên để `internal`. View đáp ứng nguyên tắc đúng mục đích và phạm vi (Luật 91 Điều 3 khoản 2–4): bỏ họ tên, điện thoại, CCCD, che email, thay span trong ghi chú bằng `[PHONE]`/`[EMAIL]`/`[NATIONAL_ID]` và lọc theo vùng lấy từ registry; tuy vậy email đã che kèm mã đơn vẫn có thể hỗ trợ liên kết nên chưa phải khử nhận dạng theo khoản 11. Đề xuất giữ quarantine tối đa 30 ngày phục vụ đối soát và phát lại như ghi chú vận hành trong LEGAL_NOTES, xóa sớm khi hết mục đích (Luật 91 Điều 3 khoản 4, Điều 14 khoản 1, 3; Nghị định 356 Điều 9 khoản 2 điểm b–c), ngoại lệ lưu lâu hơn phải ghi lý do và người có thẩm quyền; thời hạn cuối cùng cần pháp chế xác nhận.
