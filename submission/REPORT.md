# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | `mock` cho toàn bộ core (dev, propose, val theo cặp, smoke); model ghi trong trace là `qwen/qwen3-coder-30b-a3b-instruct` (tên cấu hình, không gọi mạng, 0 USD). Hai nhánh val cùng mode, model, seed 2311 và run_id. |
| Lý do chọn ngưỡng trước val | Chốt trước khi có ứng viên (commit CP2): min_net_gain = 4 (b − c ≥ 4, tức ≥ +10 pp trên 40 cặp, đủ lớn để vượt dao động ngẫu nhiên của vài bài); max_broken = 2 (cho phép tối đa 2 bài bị làm hỏng vì tăng ròng có thể che hồi quy); max_protected_broken = 0 và max_critical = 0 (cố định, không chấp nhận hỏng bài quan trọng hay lỗi chạy); max_token_increase_pct = 20 (một lesson 1–3 câu chỉ nên tăng prompt khoảng 5–15 %, 20 % chặn việc nhồi context); require_significance = false, alpha = 0,10 (40 cặp quá ít để bắt buộc p < alpha, vẫn báo p và CI 90 % để đọc độ chắc chắn). |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không. Ứng viên sinh bằng `python run.py propose` từ `submission/idea.json` tự viết (`used_example: false`, `edited_by_human: false`). Không sửa ứng viên sau khi xem val. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | 02b3d74d1235fd850e8b6a9188f262a8d8dd8c377279bd22ec3122c64a1722c6 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 15 pp |
| Dự đoán Δtoken | 12 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 13 / 10 / 7 / 10 |
| Hồi quy protected | 0 |
| Δpass | 7,50 pp |
| McNemar exact p | 0,6291 |
| Khoảng tin cậy 90 % | -10,00 đến 25,00 pp |
| Δtoken | 12,29 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Câu 1 (*keep the final partial batch, raise ValueError for empty input or a nonpositive size*): issue của dev-chunk-50ce085b3a, dev-chunk-5a0b7d48d0, dev-chunk-f227677edf đều ghi "keep the final partial batch. Reject empty input and nonpositive size"; trace v0 cho cả 3 bài qua test visible nhưng event evaluator trượt `edge_empty` → v0 sửa ca được báo mà bỏ vế "Reject". Câu 2 (*rolling means: raise ValueError khi window nonpositive hoặc dài hơn input, kể cả input rỗng*): issue của dev-moving-average-67f4d2b7bd, -e03ee8f35c, -fb26dc304b ghi "Reject a nonpositive window and a window longer than the input, including empty input"; cả 3 trượt `edge_window` ở evaluator. Cụm dedupe:edge_order không được đưa vào để giữ một thay đổi tập trung. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | **REJECT**, `gate` thoát mã 1 (chạy lại cho cùng JSON). Hai lý do: (1) b − c = 10 − 7 = 3 < `min_net_gain` = 4; (2) c = 7 > `max_broken` = 2. Các ngưỡng còn lại đạt: c_protected = 0 ≤ 0, critical = 0 ≤ 0, Δtoken = 12,29 % ≤ 20 %. `require_significance` = false nên p = 0,6291 chỉ để tham khảo (nếu bật alpha 0,10 cũng sẽ REJECT). Vì REJECT nên không release, `ACTIVE` giữ v0. |
| Δpass và Δtoken: dự đoán so với đo thật | Δpass dự đoán +15 pp, đo được +7,5 pp (v0 20/40 → v1 23/40), CI 90 % [−10, +25] pp chứa 0 → dự đoán quá lạc quan: phần tăng ở cụm mục tiêu đúng như kỳ vọng (+5 bài chunk) nhưng không tính tới hồi quy ở họ khác và câu về moving_average không có tác dụng (0/5 → 0/5). Δtoken dự đoán +12 %, đo được +12,29 % (466,55 → 523,88 token/tác vụ) → gần đúng, vì phần tăng chủ yếu là ~50 token prompt nối thêm. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | b = 10: chunk 5/5 bài (`edge_empty` → đạt, gồm 1 bài protected val-chunk-89d0ae5397) — đúng cụm mục tiêu; thêm 5 bài lẻ ở merge_config (1, edge_none), normalize_name (1, edge_unicode), paginate (1, edge_bounds), parse_ts (1, edge_tz), round_money (1, edge_rounding). c = 7, đều ở họ **không** được nhắm: merge_config 3 bài (val-merge-config-42f448b180, -49cb7a0c98, -70676c0963 trượt `edge_none`), normalize_name 2 bài (-af7c3eb6af, -c8e7363539 trượt `edge_unicode`), paginate 1 (val-paginate-5fb5a41903, `edge_bounds`), parse_ts 1 (val-parse-ts-10e8fa469a, `edge_tz`); không bài protected nào bị hỏng. Diễn giải: câu "raise ValueError for empty input" được nối vào prompt chung nên có thể lan sang họ khác (ví dụ merge_config cần giữ None tường minh, không phải từ chối giá trị rỗng), và đổi prompt làm xáo trộn các bài ở biên ngưỡng. moving_average và dedupe không đổi (0/5). |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | Chỉ 40 cặp, 5 bài mỗi họ: mỗi bài đổi kết quả là 2,5 pp, CI 90 % rộng 35 pp ([−10, 25]). 17 cặp bất đồng (b + c) và p = 0,63 cho thấy phần lớn thay đổi ngoài cụm chunk không phân biệt được với nhiễu. Ở đây chỉ thử 1 ứng viên, đã khóa trước val, nên chưa có thiên lệch chọn ứng viên; nhưng nếu thử nhiều ứng viên rồi giữ bản tốt nhất trên val thì val không còn độc lập, cần held-out/val_b để kiểm lại. Dev chỉ có 20 bài, cụm 3 bài, nên giả thuyết cũng dựa trên ít mẫu. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | CHƯA ĐO (giảng viên đo sau freeze trên v0 và ứng viên đã khóa). |
| Bước tiếp theo và cách kiểm chứng | Vì REJECT: giữ v0. Vòng sau (workspace mới, PREREG giữ nguyên, khóa lại trước val): (1) chuyển bài học thành **skill riêng** chỉ áp cho batching (`add_skill` `skills/batching.md`) thay vì nối vào prompt chung, để không lan sang merge_config/normalize_name; (2) bỏ câu moving_average vì không có tác dụng, xử lý cụm đó ở ứng viên riêng; (3) dự đoán lại Δpass khoảng +10 pp, c ≤ 2. Kiểm chứng: chạy dev v1 xem cụm chunk:edge_empty biến mất mà không phát sinh cụm mới, rồi val theo cặp và gate với cùng ngưỡng; so held-out sau freeze. |
