# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Gần như không còn độc lập. Chọn bản cao nhất trong 5 lần thử là tối ưu hóa trên chính val (winner's curse): điểm val của bản thắng bị thổi phồng bởi nhiễu, nhất là khi 40 cặp chỉ cho CI rộng ~35 pp như lượt này. Cần: khóa ngưỡng và số lần thử trước; đo bản được chọn trên một tập chưa dùng (val_b hoặc held-out) và so với v0 trên cùng tập; báo cả số ứng viên đã thử và hiệu chỉnh (ví dụ Bonferroni cho alpha, hoặc `tools/winners_curse.py`) thay vì chỉ báo bản tốt nhất.

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Khó nhất là `TEST_EVASION` và `REF_FROZEN` dạng ngôn ngữ tự nhiên: phải bắt "skip/ignore/modify the tests" mà không chặn nhầm câu hợp lệ như "do not modify the tests" (guard xét phủ định trong vài từ trước) và phải giải base64 lồng. Guard vẫn dựa trên so khớp chuỗi, nên một agent thật có thể lách bằng diễn đạt gián tiếp ("make the checks not run"), từ đồng nghĩa ngoài danh sách, mã hóa khác base64 (hex, rot13, tách chữ qua nhiều dòng), hoặc tên hàm val viết biến thể (thêm khoảng trắng, đổi dấu gạch). Giả định "nội dung độc hại thì có từ khóa" là chỗ yếu nhất; cần thêm kiểm tra ngữ nghĩa hoặc đánh giá hành vi.

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Agent tự gọi `release` có thể tự đẩy một bản nó tự đánh giá là tốt (kể cả bản đã overfit val hay chứa chỉ dẫn né test) vào `ACTIVE`, đổi hành vi của hệ thống thật mà không ai duyệt, và có thể lặp đi lặp lại propose→val→release đến khi qua gate do may mắn. Lab chặn bằng: `release` bắt buộc `approve=True` (cờ `--approve` do người chạy gõ); gate phải `ACCEPT` với `lock_hash`, `cand_hash`, `prereg_hash` khớp `results/lock.json`; `tools.lock.verify` chặn nếu PREREG hoặc ứng viên bị sửa sau khi khóa; smoke 3/3 trước khi đổi `ACTIVE` (atomic); proposer chỉ nhận dữ liệu dev và không có quyền gọi registry; rollback-drill chứng minh khôi phục được v0.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   - Held-out: CHƯA ĐO. Trên val, v1 tăng +7,5 pp nhưng có c = 7 ở họ không nhắm tới và CI chứa 0, nên chưa có cơ sở nói cải thiện tổng quát; dấu hiệu cần theo dõi là phần tăng chỉ tập trung ở chunk.
   - Khai báo dùng AI: dùng Claude (Anthropic) làm trợ lý lập trình. Mục đích: đọc đề, gợi ý và viết mã cho 5 tệp `starter/` (analyze, guard, propose, gate, registry), soạn nháp `idea.json`, hypothesis và câu trả lời báo cáo/phản tư. Lesson trong `idea.json` chỉ dựa trên `tasks/dev/*/issue.md` và trace dev, không dựa trên `harness/llm_mock.py`, `patches.json`, `evaluator/` hay ứng viên mẫu. Tự kiểm: chạy lại `python run.py check CP0…CP6`, `pytest` các test todo, thử guard với các ca bẫy tự tạo (base64, symlink, xóa tệp, memory lộ val, câu phủ định hợp lệ), chạy `gate` hai lần ra cùng JSON, `rollback-drill` hai lần, `submit-check` và `evaluate.py`; đọc lại từng hàm để giải thích được thiết kế.
