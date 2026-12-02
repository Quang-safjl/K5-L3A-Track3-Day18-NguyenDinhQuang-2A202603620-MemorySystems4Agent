# Báo cáo cá nhân — Day18 Track3: Memory Systems for AI Agent

## Thông tin và cách tái hiện

- Họ và tên: Nguyễn Đình Quang
- MSSV: 2A202603620
- Link repo: https://github.com/Quang-safjl/K5-L3A-Track3-Day18-NguyenDinhQuang-2A202603620-MemorySystems4Agent 
- Commit code đã chạy để sinh log trong `lab/results/`: `2db2357` (CP5). Các commit theo checkpoint: `d08562e` (CP1), `f34d648` (CP2), `9d972fe` (CP3), `7c52b21` (CP4).
- Môi trường: Windows, PowerShell, Python 3.13.2, venv `.venv`, pytest 8.4.2, chạy hoàn toàn offline (không API key, `LAB_FORCE_OFFLINE=1` do `test_lab.py` đặt).
- Cài đặt và chạy:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r lab/config/requirements.txt
python lab/tools/check_frozen.py
python lab/tools/test_lab.py lab/tests/autograder -q
python lab/tools/test_lab.py lab/tests/student -q
python lab/src/benchmark.py
```

## Thiết kế CP1–CP3

**Ba lớp memory của Advanced (`lab/src/agent_advanced.py`):**

1. **Short-term (trong thread):** `CompactMemoryManager` giữ nguyên văn `keep_messages` tin gần nhất của từng `thread_id`.
2. **Long-term (`User.md`):** `UserProfileStore` lưu fact ổn định của từng user tại `state/profiles/<user>/User.md`, dạng markdown `- key: value` dưới mục `## Facts`. Câu trả lời được tạo từ fact **đọc lại từ file** (`_offline_response` → `profile_store.facts()`), không dùng biến trong RAM. Vì vậy instance mới vẫn nhớ.
3. **Compact:** khi `token(summary) + token(messages) > compact_threshold_tokens`, phần cũ hơn `keep_messages` được gộp vào summary (`summarize_messages`). Summary kế thừa toàn bộ `Facts:` của summary trước và chỉ giữ 6 ghi chú ngắn (≤ 60 ký tự), nên kích thước bị chặn. Bộ đếm compaction chỉ tăng khi thật sự nén.

**Baseline (`lab/src/agent_baseline.py`):** mỗi lượt gửi lại system prompt cùng toàn bộ lịch sử thread. Nó "nhớ" bằng cách đọc lại tin của user trong chính thread đó, không ghi file nào, nên sang thread mới là quên.

**Estimator (`estimate_tokens`):** chuẩn hóa NFC và gộp khoảng trắng, sau đó tính `ceil(len/4)`. Chuỗi rỗng trả 0. Cả hai agent và benchmark dùng chung hàm này.

**Trích fact (`extract_profile_updates`):**
- Tách câu bằng `split_sentences`. Bỏ câu hỏi: câu có `?` hoặc có cụm hỏi như "là gì", "ở đâu", "hỏi", "phải không".
- **Correction:** giá trị đứng ngay sau "không còn / chứ không / trước đây / từng" bị bỏ qua. Nếu một câu có nhiều địa danh hợp lệ thì lấy địa danh cuối cùng ("lúc đầu ở Huế… giờ ở Đà Nẵng" → Đà Nẵng). Field thường bị ghi đè bởi giá trị mới.
- **Nhiễu:** câu chứa "đùa", "công tác", "đi họp/ra họp", "đừng lấy", "đừng nói" hoặc bắt đầu bằng "nếu" không được đổi nơi ở hay nghề nghiệp.
- `response_style` và `interests` là field **cộng dồn**. Lý do: conv-02 nói "bullet ngắn", "giữ câu trả lời gọn", nếu ghi đè sẽ mất "ngắn gọn" từ conv-01.

**Tách user và đường dẫn (`path_for`):** id gồm `[A-Za-z0-9_-]` được dùng trực tiếp. Id có ký tự lạ (`../`, `\`, `C:/`) bị thay thành `_` và thêm hash SHA-1 của id gốc, nên hai id khác nhau không bao giờ chung file. Cuối cùng kiểm tra `path.is_relative_to(root)`.

## Hai bảng benchmark CP4

Nguồn: `lab/results/benchmark.txt` (cùng với `benchmark_run1.md` và `benchmark_run2.md`). Cấu hình mặc định: `compact_threshold_tokens=600`, `compact_keep_messages=4`, offline.

**Standard benchmark** (10 hội thoại, 101 lượt, 14 câu recall)

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 2645 | 14668 | 0.00 | 1.00 | 0 | 0 |
| Advanced | 2980 | 22555 | 1.00 | 5.00 | 290 | 0 |

**Long-context stress benchmark** (1 hội thoại, 16 lượt, 3 câu recall)

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 2684 | 22712 | 0.00 | 1.00 | 0 | 0 |
| Advanced | 2739 | 9012 | 1.00 | 5.00 | 230 | 9 |

**Định nghĩa đo:**
- **Recall:** chuẩn hóa NFC + `casefold()`. Mỗi câu được 1 nếu có đủ mọi chuỗi expected, 0.5 nếu có một phần, 0 nếu không có hoặc expected rỗng. Lấy trung bình trên các câu hỏi.
- **Quality (0–5, heuristic, không phải đánh giá ngữ nghĩa):** `3 × recall`, +1 nếu câu trả lời dài 10–500 ký tự, +1 nếu không phải câu kiểu "chưa có thông tin / không biết". Câu rỗng được 0. Giới hạn: công thức chỉ đo việc có chuỗi đúng và độ dài, không đo văn phong, độ đúng ngữ pháp hay việc tuân theo style "3 bullet".
- **Phạm vi cộng:** token, prompt token và compaction cộng trên **mọi** thread của suite, gồm thread train và mọi thread recall. Memory growth = tổng kích thước `User.md` cuối suite trừ đầu suite, trên mọi user của suite.
- **State sạch:** mỗi suite và mỗi agent chạy trong một `tempfile.TemporaryDirectory` riêng (`dataclasses.replace(config, state_dir=...)`). Profile giữ nguyên giữa các hội thoại trong cùng suite và bị xóa khi suite kết thúc.
- **Lặp lại:** hai lần chạy (`benchmark_run1.md`, `benchmark_run2.md`) cho kết quả giống hệt nhau (`Compare-Object` không báo khác biệt), vì chế độ offline hoàn toàn deterministic.

## Phân tích và test CP5

- **Recall qua instance mới:** Baseline đạt 0 vì mỗi câu recall nằm ở thread mới, nơi nó không có lịch sử. Advanced đạt 1.0 vì fact nằm trong `User.md`, nên agent mới hay thread mới đều đọc lại được. Các đính chính được áp dụng đúng: Đà Nẵng → Huế, backend → MLOps engineer (Standard) và Huế → Đà Nẵng (Stress). Các câu nhiễu như "product manager chỉ là câu đùa" hay "Hà Nội chỉ là nơi đi họp" không làm đổi profile.
- **Advanced tốn token hơn ở hội thoại ngắn:** ở Standard, prompt tokens của Advanced là 22555, so với 14668 của Baseline (cao hơn khoảng 54%). Lý do: mỗi lượt Advanced gửi thêm toàn bộ `User.md`, trong khi mỗi hội thoại chỉ khoảng 10 lượt ngắn nên chưa bao giờ chạm ngưỡng 600 token (Compactions = 0). Đây là chi phí cố định của long-term memory.
- **Compact ở thread dài:** ở Stress, các lượt rất dài nên prompt của Baseline tăng gần như bậc hai theo số lượt (22712). Advanced nén 9 lần và chỉ xử lý 9012 token, **giảm khoảng 60%** mà recall vẫn đạt 1.0. Kết luận về trade-off: long-term memory đáng giá khi cần nhớ qua phiên hoặc thread dài, còn với chat ngắn một phiên thì nó là chi phí thừa.
- **Memory growth:** `User.md` tăng 290 byte (Standard) và 230 byte (Stress). File không phình theo số lượt vì chỉ ghi khi fact đổi và field cộng dồn được loại trùng. Tuy vậy, nếu người dùng có nhiều sở thích thì các field cộng dồn sẽ tăng dần, và hiện chưa có cơ chế decay.
- **Rủi ro và giới hạn:**
  - Regex chỉ chắc chắn đúng với các mẫu câu trong dataset. Địa danh phải nằm trong `KNOWN_LOCATIONS`, nghề phải có dạng "X engineer/developer/manager".
  - Mọi từ "ngắn" hay "gọn" đều được quy về "ngắn gọn", nên một câu như "đừng trả lời ngắn quá" sẽ bị trích sai.
  - Field cộng dồn không có cách xóa: nếu người dùng nói "không cần bullet nữa", fact cũ vẫn còn.
  - Summary chỉ giữ 6 ghi chú gần nhất, nên chi tiết không phải fact (tin tức, số liệu) bị mất dần.
  - Recall là so khớp chuỗi, nên câu trả lời có thể đúng chuỗi mà sai ngữ cảnh, hoặc đúng nghĩa nhưng sai cách viết và vẫn bị chấm 0.

**Bốn test cá nhân (`lab/tests/student/test_agents.py`, log ở `lab/results/pytest-student.txt`):**

1. `test_user_markdown_read_write_edit`: tạo, đọc lại từ store mới, `edit_text` chỉ thay một lần, `upsert_facts` giữ ghi chú tự do và không ghi lại khi fact không đổi.
2. `test_compact_trigger`: thread dài nén ít nhất 2 lần, giữ đúng 2 tin cuối, summary vẫn còn tên "Hoàng Mai" và ngắn hơn lịch sử gốc, thread khác không bị ảnh hưởng.
3. `test_cross_session_recall`: ca ngoài dataset (Trần Bảo, Cần Thơ → Vũng Tàu, chuyến công tác Singapore). Advanced sau khi restart trả lời đúng và không nhắc Cần Thơ hay Singapore. Baseline nhớ trong cùng thread nhưng quên ở thread mới. User khác không thấy profile.
4. `test_compact_reduces_prompt_load_on_long_thread`: với 30 lượt dài, prompt của Advanced nhỏ hơn một nửa Baseline, trong khi token thuần của user và agent gần bằng nhau.
5. (Thêm) `test_profile_path_stays_inside_root`: các id `../../escape`, `..\escape`, `C:/escape`, `a/b` đều được ghi bên trong `profiles/`.

**Kiểm tra test có thật sự bắt lỗi:** khi cố ý cho `_offline_response` dùng `facts = {}` và tắt điều kiện ngưỡng compaction, 3 test fail (compact trigger, cross-session recall, compact reduces prompt load).

**Lỗi đã tìm và sửa:**
- Autograder qua hết, nhưng khi chạy trên dataset thật thì Advanced chỉ đạt recall khoảng 0.79 (Standard) và 0.33 (Stress). Nguyên nhân: các câu yêu cầu dạng mệnh lệnh như "Nhắc lại giúp mình…", "Tóm tắt ngắn về mình…" không có `?`, nên bị coi là câu kể và agent chỉ đáp "Mình đã ghi nhận." Sửa: thêm `is_recall_request` (nhận diện "nhắc lại", "tóm tắt"…) trong `reply_text`. Sau khi sửa, recall đạt 1.0 ở cả hai suite.
- Regex đồ uống bắt nhầm câu "…đồ uống yêu thích và style trả lời" (conv-10) thành `favorite_drink = "yêu thích và style trả lời"`. Sửa: không coi "uống" đứng sau "đồ" là động từ.

## Bonus và tự đánh giá

- Bonus B1–B3: **không thực hiện** (`confidence_threshold`, decay và live mode chưa làm).
- Tự đánh giá phần bắt buộc (dự kiến, đối chiếu `docs/RUBRIC.md`):

| Mục | Tối đa | Tự chấm | Bằng chứng / ghi chú |
|---|---:|---:|---|
| C1 Estimator | 5 | 5 | `estimate_tokens` dùng chung; test `test_estimator_contract` qua |
| C2 Profile CRUD | 10 | 10 | `UserProfileStore`; test CRUD, tách user, chặn đường dẫn qua |
| C3 Compaction | 15 | 15 | Giữ tin gần nhất, summary kế thừa fact; Stress giảm khoảng 60% prompt token |
| C4 Baseline | 10 | 10 | Nhớ trong thread, quên ở thread mới, không tạo `User.md`; test CP2 qua |
| C5 Persistent recall | 15 | 15 | Trả lời từ `User.md` sau khi restart; recall 1.0 cả hai suite |
| C6 Correction / nhiễu | 10 | 9 | Đính chính và nhiễu đúng trên dataset và ca ngoài dataset; regex vẫn dễ vỡ với cách nói khác |
| C7 Metrics | 10 | 9 | Đủ 6 cột, recall 0/0.5/1, quality 0–5 có công thức; quality chỉ là heuristic |
| C8 Benchmark protocol | 10 | 10 | Thread recall mới, state tạm sạch, không truyền expected; hai lần chạy giống nhau |
| C9 Test cá nhân | 5 | 5 | 4 test và 1 ca thêm; mutation làm 3 test fail |
| C10 Báo cáo và log | 10 | 9 | Đủ mục và log thật; log PowerShell đang ở UTF-16 |
| **Tổng** | **100** | **97** | |

- Bonus B1–B3: 0/10 (không làm).
- Phần còn yếu: quality chỉ là heuristic, chưa có cơ chế xóa hay decay fact, regex chỉ bao phủ các mẫu câu trong dataset.

## AI, tài liệu tham khảo và khó khăn

- **Công cụ AI:** Claude (Anthropic). AI đã đọc đề, test autograder và dataset, sau đó viết phần lớn code `memory_store.py`, `agent_baseline.py`, `agent_advanced.py`, `benchmark.py`
- **Tự kiểm chứng:** chạy `check_frozen.py`, autograder, test cá nhân và benchmark hai lần trên máy của mình. Log nằm trong `lab/results/`.
- **Tài liệu:** `docs/contracts.md`, `docs/RUBRIC.md`, `docs/CHECKPOINTS.md`, `lab/src/vi_text.py`.
- **Khó khăn:** phân biệt đính chính với nhiễu, chọn field cộng dồn hay ghi đè, hiểu vì sao Advanced tốn token hơn ở hội thoại ngắn
