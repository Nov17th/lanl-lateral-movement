# Capstone Theme 4 – Phát hiện lateral movement từ log đa nguồn (LANL)

Nov 20, 2026 · @Nov17th

**Mục lục**

1. [Tóm tắt và trạng thái](#mey7j68jq2t.91)
2. [Yêu cầu của thầy và cách hiểu](#mey7j68jq2t.880)
3. [Bài toán](#mey7j68jq2t.2559)
   - [Vì sao thiết thực](#mey7j68jq2t.3191) · [Không cần giả lập](#mey7j68jq2t.4178)
4. [Dữ liệu LANL](#mey7j68jq2t.4612)
5. [Người dùng và câu hỏi](#mey7j68jq2t.6474)
6. [Quy trình quản trị dữ liệu](#mey7j68jq2t.7651)
   - [Lưu trữ HDFS](#mey7j68jq2t.9002) · [Governance](#mey7j68jq2t.9501) · [Ghép các nguồn vào auth](#mey7j68jq2t.9693)
7. [Vấn đề chất lượng và cách xử lý](#mey7j68jq2t.10762)
   - [Nhật ký vòng lặp](#mey7j68jq2t.12842) · [Soát tay](#mey7j68jq2t.13531)
8. [Phân tích và phương pháp](#mey7j68jq2t.16178)
9. [Trực quan](#mey7j68jq2t.17782)
10. [Ma trận truy vết](#mey7j68jq2t.19027)
11. [Chia việc và present](#mey7j68jq2t.20065)
    - [Việc cụ thể từng người](#mey7j68jq2t.31465): [TV1](#mey7j68jq2t.31838) · [TV2](#mey7j68jq2t.32538) · [TV3](#mey7j68jq2t.33233) · [TV4](#mey7j68jq2t.33992) · [TV5](#mey7j68jq2t.34772) · [TV6](#mey7j68jq2t.40400)
    - [Báo cáo](#mey7j68jq2t.70048)
12. [Kiểm tra khả thi và luật chốt](#mey7j68jq2t.21562)
    - [Cửa 1](#mey7j68jq2t.21741) · [Cửa 2](#mey7j68jq2t.22009) · [Cửa 3](#mey7j68jq2t.23112) · [Cửa 4](#mey7j68jq2t.23343) · [Luật chốt](#mey7j68jq2t.23597) · [Script tự kiểm tra](#mey7j68jq2t.23845)
13. [Phạm vi, lịch và rủi ro](#mey7j68jq2t.24267)
14. [Phương án dự phòng: CIC-IDS2017](#mey7j68jq2t.25507)
15. [Hỏi thầy và việc tiếp theo](#mey7j68jq2t.26401)
16. [Nguồn](#mey7j68jq2t.27174)

## Tóm tắt và trạng thái

**Đề xuất:** dùng bộ LANL (58 ngày log thật của một mạng doanh nghiệp, 5 nguồn) để xây quy trình dữ liệu và công cụ trực quan giúp đội SOC phát hiện và khoanh vùng lateral movement. **Trạng thái: chưa chốt.** Dữ liệu đã kiểm tra ngày 19/11 và qua mọi mục loại; còn cảnh báo về độ phủ flows/DNS (mục Kiểm tra khả thi) và nhãn chưa đầy đủ (vòng 8). Còn chờ họp nhóm và thầy duyệt; phương án dự phòng là CIC-IDS2017.

## Yêu cầu của thầy và cách hiểu

**Vì sao cần:** mọi phần sau phải truy ngược được về một yêu cầu ở đây; đây cũng là thước để nhóm tự soát trước khi nộp.

| Trụ | Thầy yêu cầu | Nhóm đáp ứng ở đâu | Bài giảng |
| --- | --- | --- | --- |
| 1. Bài toán + dữ liệu | Bài toán cụ thể, người dùng và nhu cầu; kiểm tra dữ liệu có sẵn, chất lượng, độ phủ | Mục Bài toán, Người dùng, Kiểm tra khả thi | 1 |
| 2. Quy trình quản trị dữ liệu | Thu thập, làm sạch, tích hợp, lưu trữ, đảm bảo chất lượng | Mục Quy trình, Chất lượng | 1, 2, 3 |
| 3. Phân tích + trực quan | Mỗi view: ai dùng, trả lời câu gì, hỗ trợ quyết định gì | Mục Phân tích, Trực quan | 4, 5, 6–10, 12 |

Lời dặn thêm (cuối giờ buổi 2) và cách nhóm hiểu:

- **ML:** là công cụ, không phải trọng tâm; không lắp n mô hình rồi so accuracy. Phép thử: bỏ model đi thì bài vẫn đứng.
- **Cán cân:** dữ liệu phức tạp thì trọng tâm là quản trị dữ liệu; trực quan vẫn phải đủ. LANL phức tạp ở khối lượng (1,65 tỷ dòng, không nạp hết vào RAM bằng pandas), ở việc phải ghép 5 nguồn, và ở nhiều vấn đề chất lượng (mục Vấn đề chất lượng); từng dòng thì đơn giản.
- **Vòng lặp:** trong đề tài đã chọn, lấy dữ liệu → kiểm tra có đáp ứng từng câu hỏi không → thiếu hoặc sai thì làm sạch, bổ sung, ghép thêm nguồn → kiểm tra lại; ghi nhật ký từng vòng.
- **"Nodes":** node trong HDFS (NameNode, DataNode), nên dùng HDFS nhiều node (chạy trên một máy) làm kho lưu chính.
- **Present 15–20 phút:** giới thiệu lĩnh vực đủ để lớp hiểu; mỗi người khoảng 3 phút với một điểm nhấn riêng.

Theme 4 có 6 từ khóa; bài phủ 5: modelling (mô hình hành vi bình thường của từng user/máy), methods (robust z-score, độ hiếm, baseline trượt), time series representation (chuỗi theo user-giờ, máy-giờ ở nhiều mức gộp), performance evaluation (đường cong cảnh báo/ngày và scaling theo dung lượng), network attacks detection (lateral movement). Congestion control chủ động không làm để đi sâu 5 từ khóa còn lại.

Bài thuộc network traffic analysis: log xác thực ở đây chủ yếu là các lần đăng nhập qua mạng giữa các máy; lateral movement là tấn công diễn ra trên mạng nội bộ; flows lấy từ router dùng cho nhịp lưu lượng (Q1), hành vi mạng của máy nguồn (Q5) và đánh giá dữ liệu mạng thấy được bao nhiêu (Q7). Vì vậy flows nằm ngay trong mức tối thiểu.

## Bài toán

**Vì sao cần:** trụ 1 đòi hỏi một bài toán thật; phần này chứng minh bài toán có người cần và có dữ liệu thật, không phải bài tập tự đặt ra.

Phát hiện và khoanh vùng **lateral movement** từ log đăng nhập và network flow của một mạng doanh nghiệp thật. Lateral movement là khi kẻ tấn công dùng mật khẩu đánh cắp để đăng nhập từ máy này sang máy khác.

Mỗi bước trông y hệt một lần đăng nhập bình thường và lẫn trong hàng tỷ dòng log. Nhóm xây quy trình dữ liệu và công cụ trực quan giúp SOC làm 4 việc:

1. Hiểu "bình thường" trông như thế nào.
2. Thấy tài khoản hoặc máy nào lệch khỏi bình thường.
3. Lần ra kẻ tấn công đã lan tới đâu.
4. Chọn ngưỡng cảnh báo vừa sức người trực.

Tất cả được kiểm chứng bằng nhật ký của red team (nhóm đóng vai kẻ tấn công trong bài tập).

### Vì sao thiết thực

- **Đã xảy ra ở Việt Nam:** năm 2024, ransomware đánh vào VNDirect (24/3, toàn hệ thống, ngừng giao dịch một tuần), PVOIL (2/4) và Vietnam Post (4/6). Muốn mã hóa cả hệ thống, kẻ tấn công thường phải lan qua nhiều máy trước.
- **Số liệu quốc tế:** Sophos ghi nhận nửa đầu 2023, trong các vụ có dùng RDP, 77% dùng RDP chỉ để truy cập nội bộ và lateral movement. Báo cáo 2025 cho thấy credential bị lộ vẫn là nguyên nhân hàng đầu (39% số vụ).
- **Công cụ thương mại đang làm đúng việc này:** Microsoft Sentinel UEBA so hoạt động với baseline, có truy vấn "Anomalous First-Time Device Logon", tính điểm từ độ hiếm của thực thể cộng chuỗi thời gian, và cần 14–21 ngày để học baseline. Bài của nhóm là **một phiên bản UEBA thu nhỏ, làm minh bạch từng bước và có kiểm chứng**.
- **Dữ liệu cùng loại với ngoài đời:** auth tương ứng Windows Security log (event 4624/4625), flows tương ứng NetFlow từ router, dns tương ứng log DNS server. Pipeline của nhóm đi đúng con đường dữ liệu đi trong một SOC.

### Không cần giả lập

LANL là log của người dùng thật trên mạng thật. Phần tấn công là bài tập red team có cho phép trên chính mạng đó, và nhật ký của họ thành nhãn. Giả lập mạng kiểu NS-3/Mininet chỉ cần cho congestion control, là dạng bài của môn mạng máy tính.

**Giới hạn nói thẳng khi present:** dữ liệu từ 2015, đã ẩn danh, môi trường Windows nội bộ. Nguyên lý "đăng nhập vào máy lần đầu là đáng ngờ" vẫn được các công cụ năm 2026 dùng.

## Dữ liệu LANL

**Vì sao cần:** trụ 1 yêu cầu kiểm tra dữ liệu có sẵn, chất lượng và độ phủ; các đặc điểm dưới đây quyết định cách làm ở mọi bước sau.

[Comprehensive, Multi-Source Cyber-Security Events](https://csr.lanl.gov/data/cyber1/) gồm 58 ngày, 1,65 tỷ sự kiện, 12.425 user, 17.684 máy, khoảng 12 GB nén. Cả 5 file dùng chung một hệ ID ẩn danh. Trong plan, "nguồn" là một trong 5 loại dữ liệu này, đúng cách LANL gọi (five sources): auth thu từ các máy Windows và Active Directory server, flows từ router trung tâm, dns từ DNS server trung tâm, proc là tiến trình trên từng máy, redteam là nhật ký của đội red team. Dữ liệu ngoài LANL (danh mục port, bảng logon type) gọi là nguồn ngoài.

| File | Dung lượng nén | Mỗi dòng là gì | Vai trò trong bài |
| --- | --- | --- | --- |
| auth | 7,2 GB | Một lần xác thực: thời gian, user và máy nguồn/đích, kiểu xác thực, kiểu logon, thành công/thất bại | Xương sống: ai đăng nhập vào đâu |
| flows | 1,1 GB | Một flow: thời gian, thời lượng, máy và port nguồn/đích, giao thức, số gói, số byte | Phần network traffic: nhịp lưu lượng (Q1), hành vi mạng của máy nguồn (Q5); có dữ liệu ngày 1–23 |
| dns | 177 MB | Máy A tra tên máy B | Chỉ dùng để đánh giá dữ liệu (V8): DNS hiếm khi đi trước đăng nhập |
| proc | 2,2 GB | Một tiến trình bật hoặc tắt trên máy | Máy bị chiếm chạy tiến trình gì sau khi bị đăng nhập (bổ sung cho Q4); đủ 58 ngày, 264/301 máy đích của red team có dữ liệu (vòng 10) |
| redteam | 4,8 KB | User, máy nguồn, máy đích của từng bước tấn công | Đáp án để kiểm chứng |

Những đặc điểm quyết định cách làm:

- **Thời gian tương đối:** tính bằng giây từ 1, không có ngày thật. Giờ hành chính phải tự suy ra từ các đỉnh hoạt động.
- **ID ẩn danh thống nhất:** U1 ở file nào cũng là U1, nên ghép được 5 nguồn. Port phổ biến như 80, 443 được giữ nguyên.
- **Red team:** trích từ chính dữ liệu auth, dùng làm ground truth. Toàn bộ 749 sự kiện nằm trong ngày 2–30, nhiều nhất ngày 9 (273) và ngày 13 (209). Nhãn chưa đầy đủ: máy tấn công chính còn chạm nhiều máy không có trong nhãn (vòng 8).
- **Dấu "?"** đánh dấu ô không có giá trị. Ở auth\_type và logon\_type, gần như toàn bộ "?" nằm ở loại sự kiện không có trường đó, tức là "không áp dụng"; chỉ khoảng 90 nghìn dòng LogOn (0,02%) có "?" là thiếu thật (vòng 7); ý nghĩa của "?" ở các cột và file khác chưa kiểm tra.
- **Độ phủ thực tế (đo 19/11):** auth đủ 58 ngày. flows đầy đủ ngày 1–15, còn khoảng 1/6 ở ngày 16–23, gần như không có từ ngày 24. dns thưa ở ngày 1–26 (khoảng 5% mức sau đó), đầy đủ từ ngày 27; proc đủ 58 ngày (đo 21/11). Vì vậy phần dùng flows chỉ làm trên ngày 1–23; sụt lượng flows từ ngày 16 là do thu thập, không phải bất thường.

**Cách lấy:** điền form trên trang dataset (email + mục đích sử dụng). Đã tải đủ ngày 19/11.

## Người dùng và câu hỏi

**Vì sao cần:** thầy yêu cầu mỗi view phải có người dùng và quyết định; 8 câu hỏi này là gốc của mọi bước xử lý và mọi view phía sau.

- **SOC analyst (chính):** mỗi ca lọc cảnh báo, điều tra, quyết định báo lên trên hay cô lập máy.
- **Trưởng nhóm SOC (phụ):** chọn ngưỡng cảnh báo, cân đối số người trực.
- **Kỹ sư dữ liệu/SIEM của SOC:** quyết định nguồn log nào đủ tin để đưa vào cảnh báo.

| # | Câu hỏi | Ai hỏi | Quyết định đi kèm |
| --- | --- | --- | --- |
| Q1 | Nhịp bình thường của mạng theo giờ, theo ngày ra sao? | Analyst, trưởng nhóm | Biết thế nào là "lệch"; chọn khung giờ trực |
| Q2 | Tài khoản nào vào máy mới, vào nhiều máy, hoặc vào giờ lạ so với lịch sử của chính nó? | Analyst | Ưu tiên điều tra tài khoản nào |
| Q3 | Máy nào bỗng nhận đăng nhập từ người lạ? | Analyst | Kiểm tra máy nào |
| Q4 | Từ một tài khoản hoặc máy bị nghi, sự việc lan tới đâu, theo thứ tự nào? | Analyst | Cô lập máy nào trước, đổi mật khẩu của ai |
| Q5 | Máy nguồn của cảnh báo có đang kết nối SMB/RPC tới nhiều máy bất thường không? | Analyst | Nâng mức ưu tiên, cô lập máy nguồn trước |
| Q6 | Với ngưỡng X thì mỗi ngày bao nhiêu cảnh báo, bắt được bao nhiêu % red team, trễ bao lâu? | Trưởng nhóm | Chọn ngưỡng, xếp số người trực |
| Q7 | Dữ liệu có đủ tin để trả lời Q1–Q6 không? | Kỹ sư dữ liệu | Dùng nguồn nào, nêu giới hạn gì |
| Q8 | Log tăng dần thì công cụ và hạ tầng hiện tại còn chạy kịp không? | Kỹ sư dữ liệu | Chọn engine; giữ một máy hay chuyển lên cụm |

## Quy trình quản trị dữ liệu

**Vì sao cần:** trụ 2 yêu cầu quy trình quản trị dữ liệu chuẩn. Mỗi bước dưới đây theo Data Life Cycle (bài 1) và ghi rõ lý do; bước nào bỏ đi mà không câu hỏi nào gãy thì cắt.

&#91;embedded content: luồng dữ liệu · 3 tầng, 1 vòng phản hồi\]

Mỗi tầng ứng với một nhóm bước trong bảng dưới; nét đứt màu là bước user feedback của bài 3.

| Bước | Làm gì | Vì sao phải làm |
| --- | --- | --- |
| Plan | Giữ đủ 58 ngày (đằng nào cũng phải đọc hết file .gz), ước dung lượng, quy ước đặt tên, phân ai giữ bảng nào | 1,65 tỷ dòng: không lên kế hoạch thì hết ổ hoặc hết thời gian trước khi kịp phân tích |
| Collect | Tải về, kiểm tra file không hỏng, cất vào vùng raw chỉ được đọc | Luôn có bản gốc nguyên vẹn để làm lại khi xử lý sai |
| Assure | Chạy bộ kiểm tra chất lượng (mục Chất lượng và cửa 2) | Mỗi lỗi dữ liệu làm sai một câu hỏi cụ thể |
| Describe | Data dictionary, bảng thuật ngữ, ghi chú về thời gian tương đối | Cả nhóm và người xem hiểu đúng ý nghĩa từng trường |
| Preserve | Parquet chia theo ngày, 3 tầng raw → clean → curated; raw và clean trên kho HDFS (block được nhân bản), curated tính lại được từ clean nên để cạnh dashboard, script trên git | Truy vấn nhanh, chạy lại được, truy được nguồn gốc (lineage) |
| Discover | README/catalog: có bảng nào, cột gì, sinh từ script nào | 6 người dùng chung mà không phải hỏi nhau liên tục |
| Integrate | Bảng thực thể user và máy (đoán vai trò máy từ hành vi); gắn hành vi mạng từ flows vào máy theo ngày; bảng đặc trưng user-giờ, máy-giờ; bảng cạnh (user, máy nguồn, máy đích, lần đầu xuất hiện) | Không câu hỏi nào trả lời được chỉ từ một file thô |

### Lưu trữ: HDFS làm kho chính

**Vì sao cần:** log của SOC tăng liên tục, nên kho lưu phải thêm được máy khi dữ liệu vượt quá một máy; HDFS làm đúng việc đó (bài 2.2). Nhóm dựng HDFS gồm 1 NameNode và 3 DataNode bằng Docker trên một laptop, làm kho lưu chính cho tầng raw và clean, hệ số nhân bản 2: vẫn chịu được khi tắt một DataNode, và chỉ tốn khoảng 46 GB ổ cho khoảng 23 GB dữ liệu (để 3 thì khoảng 69 GB, vì cả ba node chung một ổ). DuckDB đọc thẳng từ kho qua extension hdfs (bản cộng đồng); chạy công cụ phân tích trong cùng mạng Docker với cụm để gọi được các DataNode, không được thì lấy Parquet ra bằng hdfs dfs -get.

- **Chịu lỗi (bước Preserve):** mỗi block có bản sao trên DataNode khác. Bằng chứng: tắt một DataNode, file vẫn đọc được.
- **Scaling theo dung lượng:** chạy cùng các truy vấn trên 1, 7, 15, 30, 58 ngày. So 3 engine: pandas đại diện công cụ truyền thống, DuckDB là engine một máy nhóm dùng, Spark là engine chạy được trên cụm khi phải mở rộng.
- **Giới hạn:** các node chạy chung một máy nên không đo tốc độ khi thêm máy; yêu cầu của thầy không đòi hỏi việc này.
- **Cả nhóm dùng chung thế nào:** kho HDFS trên một máy (mặc định của TV2, miễn đủ ổ và RAM) là bản gốc. Trước khi có kho (đầu giai đoạn 2), TV1 chuyển bản Parquet đã convert (khoảng 11 GB, trong đó proc 1,8 GB) cho TV2, TV3, TV6 qua ổ cứng hoặc Drive; ai cần cũng có thể tự tải LANL và chạy convert (khoảng 17 phút, thêm 2 phút cho proc). Mỗi người chép bản Parquet clean/curated về máy mình để làm; code để chung trên repo [lanl-lateral-movement](https://github.com/Nov17th/lanl-lateral-movement), cách làm việc với repo ghi trong file CONTRIBUTING.md; số liệu đưa vào báo cáo và slide thì chạy lại trên kho.

### Governance (bài 1)

LANL phát hành theo CC0 (từ bỏ bản quyền), nên chép dữ liệu cho nhau trong nhóm không vướng điều khoản; báo cáo trích dẫn bài báo mà LANL đề nghị. Vùng raw vẫn chỉ được đọc để luôn còn bản gốc. Mỗi bảng có một người chịu trách nhiệm (owner/steward) để biết ai sửa khi có lỗi.

### Ghép các nguồn vào auth

**Vì sao cần:** auth là xương sống (bảng file ở mục Dữ liệu LANL); mỗi nguồn khác chỉ được ghép vào khi có cầu nối và lấp được một câu hỏi. Các file LANL nối với nhau qua ID ẩn danh chung; nguồn ngoài LANL chỉ nối được qua trường không bị ẩn danh (số port, giá trị logon type), vì tên máy và user đã ẩn danh.

| Nguồn ghép vào auth | Cầu nối | Để làm gì |
| --- | --- | --- |
| flows (LANL) | Tên máy + ngày (Q5); giờ (Q1) | Q5: gắn fan-out SMB/RPC vào máy nguồn của cảnh báo; Q1: đặt nhịp lưu lượng cạnh nhịp đăng nhập |
| redteam (LANL) | User + máy nguồn + máy đích + thời gian | Đáp án để kiểm chứng Q4, Q6; 98% khớp dòng auth (D2) |
| dns (LANL) | Tên máy + khoảng thời gian | Chỉ để đánh giá dữ liệu mạng thấy được bao nhiêu (Q7, V8) |
| proc (LANL) | Tên máy + khoảng thời gian | Việc của TV6: máy bị đăng nhập chạy tiến trình gì |
| Danh mục port của IANA | Số port trong flows | Đổi port thành tên dịch vụ (445 → SMB, 135 → RPC), dùng cho Q5 |
| Bảng logon type / auth type của Microsoft | Giá trị trong cột của auth | Data dictionary, xây đặc trưng |

Không ghép dòng từ dataset khác (tấn công từ bộ X, bình thường từ bộ Y): phương pháp sẽ học khác biệt giữa hai bộ dữ liệu chứ không phải giữa tấn công và bình thường.

## Vấn đề chất lượng và cách xử lý

**Vì sao cần:** dữ liệu sai thì kết luận sai (bài 3). Chất lượng ở đây nghĩa là đủ tốt cho câu hỏi, không phải sạch tuyệt đối: lỗi không sửa được vẫn ổn nếu không làm sập câu hỏi cốt lõi, đã đo ảnh hưởng và đã công bố.

Với mỗi lỗi, thử 5 cách xử lý theo thứ tự:

1. **Sửa:** làm sạch được thì làm.
2. **Giảm tác động:** thiết kế phân tích để lỗi không làm lệch kết luận (chạy lại khi bỏ một yếu tố, đổi đơn vị đánh giá).
3. **Thu hẹp khẳng định:** nói ít hơn nhưng đúng.
4. **Chấp nhận và công bố:** ghi vào phần giới hạn, kèm hướng lệch.
5. **Đổi dữ liệu hoặc đổi câu hỏi:** chỉ khi câu hỏi cốt lõi không trả lời được, hoặc sai mà không đo được sai bao nhiêu.

| Vấn đề | Ảnh hưởng tới | Sửa được? | Cách xử lý |
| --- | --- | --- | --- |
| Log đăng nhập thất bại chỉ giữ cho user từng đăng nhập thành công | Bài toán dò mật khẩu | Không | Thu hẹp: không nhận làm bài dò mật khẩu. Lateral movement bằng mật khẩu đánh cắp là đăng nhập thành công |
| Các bước red team trùng với xác thực NTLM | Kết quả đánh giá bị thổi phồng | Không | Giảm tác động: không lọc theo NTLM; báo cáo kết quả có và không có đặc trưng NTLM |
| Red team chỉ xuất phát từ 4 máy; riêng một máy chiếm 701/749 sự kiện | Phương pháp có thể "học thuộc" 4 máy | Không | Không dùng ID máy làm đặc trưng; chỉ khẳng định "bắt được hành vi của đợt red team này"; báo cáo cả khi có và khi bỏ đặc trưng về máy nguồn |
| flows chỉ có ngày 1–23, dns đầy đủ từ ngày 27 | Q1, Q5 | Không | Thu hẹp: Q1, Q5 chỉ làm trên ngày 1–23 |
| flows và DNS chỉ thấy một phần lưu lượng giữa các máy (chỉ 6% và 9% đăng nhập thường có đi kèm) | Dự định ban đầu của Q5: dùng flow/DNS để xác nhận từng cảnh báo đăng nhập | Không | Đổi câu hỏi: bỏ xác nhận từng lần đăng nhập, xét hành vi mạng theo máy |
| Nhãn không đầy đủ: máy tấn công chính C17693 chạm 534 máy, chỉ 291 máy có trong nhãn (vòng 8) | Một số "báo nhầm" có thể là tấn công thật | Không | Soát riêng ca C17693, rồi soát các báo nhầm đứng đầu từ máy nguồn khác; precision đo được là cận dưới |
| Thời gian tương đối | Q1 (giờ hành chính) | Không | Suy giờ làm việc từ đỉnh hoạt động, ghi rõ là suy luận |
| Tên ẩn danh, không biết máy nào là server | Bước tích hợp, view V6 | Một phần | Suy vai trò máy từ hành vi, ghi là ước đoán |
| proc chỉ có 90 triệu dòng End so với 336 triệu Start (vòng 10) | Thời lượng tiến trình trong tab tiến trình | Không | Chỉ dùng sự kiện Start; không tính thời lượng tiến trình |
| Dữ liệu 2015, Windows nội bộ | Khả năng áp dụng nơi khác | Không | Công bố: phương pháp chuyển được, con số thì không |
| Lỗi thông thường: dòng trùng, tài khoản máy; "?" ở auth\_type, logon\_type gần như toàn bộ là "không áp dụng", chỉ 0,02% dòng LogOn (khoảng 90 nghìn dòng) là thiếu thật (vòng 7) | Mọi câu hỏi | Có | Làm sạch, đo hiệu quả trên một mẫu (bài 3); đổi "?" thành N/A theo loại sự kiện |

Không lỗi nào làm sập câu hỏi cốt lõi: Q2, Q4, Q6 chỉ cần log đăng nhập thành công và file redteam. Đã có công trình bị chỉ ra là thổi phồng kết quả vì chỉ giữ log NTLM; nhóm chủ động tránh cái bẫy này.

### Nhật ký vòng lặp

**Vì sao cần:** thầy yêu cầu lặp vòng trong đề tài: kiểm tra dữ liệu có đáp ứng từng câu hỏi không, thiếu hoặc sai thì xử lý rồi kiểm tra lại. Nhật ký là sổ làm việc của nhóm, không phải một mục riêng trong báo cáo; các vấn đề nó tìm ra đi vào mục chất lượng dữ liệu. Vòng 1–10 đã chạy trên dữ liệu thật ngày 19–21/11; các vòng sau (làm sạch, soát tay) ghi tiếp khi làm.

| Vòng | Câu hỏi cần gì | Kiểm tra | Thấy gì | Xử lý | Kiểm tra lại |
| --- | --- | --- | --- | --- | --- |
| 1 | Q2: đăng nhập của người thật | Tỉ lệ tài khoản máy, SYSTEM, giá trị "?" (D5) | 67,5% sự kiện là tài khoản không phải người; còn 332 triệu đăng nhập thành công của người. 55% auth\_type và 14% logon\_type là "?"; một kiểu xác thực bị ghi hai tên (bản bị cắt cụt) | Lọc nhiễu, chuẩn hóa "?", gộp tên kiểu xác thực bị cắt cụt | Số đăng nhập của người còn lại |
| 2 | Q4: đường đi giữa các máy | auth có đủ để thấy đường đi không | auth đã đủ thấy đường đi (D2 98%); flows chỉ đủ ở ngày 1–15 và chỉ 1% bước red team có flow trong ±5 phút | Dựng đường đi từ auth; không dùng flows để nối từng bước | Không cần |
| 3 | Q5: biết dịch vụ của kết nối | Port có bị ẩn danh không (D8) | Port giữ nguyên: 445 nhiều nhất (26 triệu flow), không thấy 3389 | Ghép danh mục port IANA | Port 445/135/139 đọc được |
| 4 | Q6: nhãn đáng tin | Red team khớp auth (D2), bias NTLM (D7) | 735/749 (98%) red team khớp dòng auth; red team 100% NTLM, sự kiện thường 3% (tính trên mọi loại sự kiện) | Báo cáo kết quả có và không có NTLM | Kết quả còn giữ khi bỏ NTLM |
| 5 | Q5: xác nhận từng cảnh báo bằng flow/DNS | So với đăng nhập thường (P3, P4) | Đăng nhập thường cũng chỉ 6% có flow, 9% có DNS trong 5 phút; red team còn thấp hơn (1%, 0%) | Bỏ cách xác nhận từng lần đăng nhập; thử hành vi mạng của máy nguồn | Fan-out SMB/RPC của máy nguồn red team (P5) |
| 6 | Q5 sau khi đổi ở vòng 5: máy nguồn có lan qua SMB/RPC không | Fan-out so với mọi máy cùng ngày (P5) | Máy nguồn chính (701/749 sự kiện) kết nối SMB/RPC tới 14 máy/ngày vào ngày có red team, cao hơn 99% số máy; ngày khác 0 | Giữ Q5 đã đổi, chỉ coi là ca nghiên cứu: gần như chỉ 1 máy, ngày không có red team phần lớn là cuối tuần | So với ngày thường trong tuần không có red team |
| 7 | Q2, Q3: đặc trưng về kiểu xác thực, kiểu logon | "?" phân bố theo auth\_orient, cả 58 ngày | auth\_type: "?" 100% ở mọi loại trừ LogOn. logon\_type: 100% ở TGS, TGT, AuthMap, ScreenLock/Unlock, 0% ở LogOff. LogOn: 0,02% có "?" (khoảng 90 nghìn dòng, thiếu thật). Khớp 55% và 14% ở vòng 1 | Đổi "?" thành N/A theo loại sự kiện; đặc trưng kiểu xác thực chỉ tính trên LogOn; "?" ở LogOn giữ là thiếu | Thiếu thật chỉ còn 0,02% dòng LogOn (khoảng 90 nghìn dòng); tổng 7 nhóm đúng 1.051.430.459 dòng gốc (lanl\_followup.py) |
| 8 | Q4, Q6: nhãn có đủ để kiểm chứng không | Mọi máy C17693 đăng nhập vào, so với nhãn; hoạt động của C17693 theo ngày | C17693 chạm 534 máy, chỉ 291 có trong nhãn; chỉ đăng nhập ra ngoài 17/58 ngày, 14 ngày có red team; ở 6/14 ngày có red team, máy này đăng nhập ra ngoài trước bước có nhãn đầu tiên từ 18 phút đến 8 giờ 45 phút, không phải do cách cắt ngày (giữa hai ngày hoạt động luôn nghỉ ít nhất 13 giờ); ngày 7 có 239 lần đăng nhập buổi sáng vào không quá 10 máy, còn nhãn chỉ có 1 bước lúc 18 giờ | Precision theo nhãn là cận dưới; soát riêng ca C17693; Q4 thêm bước nhìn ngược | Soát tay ca C17693 (TV3) |
| 9 | Q2: giờ lạ có giúp bắt đợt red team này không | Giờ trong ngày của hoạt động C17693, theo giờ suy ra từ thời gian tương đối (lanl\_lead\_check.py) | Mỗi ngày hoạt động bắt đầu trong khoảng 6,6–16,3 giờ, kết thúc muộn nhất 23,1 giờ: đợt này chủ yếu làm trong giờ làm việc | Không kỳ vọng đặc trưng giờ lạ bắt được đợt này; V2 vẫn giữ cho analyst; TV5 trình bày kết quả này như một phát hiện | Đo đóng góp của đặc trưng giờ lạ trong kết quả Q6 (TV4 b6) |
| 10 | Q4 (phần của TV6): proc có dùng được để xem máy bị chiếm chạy gì không | Độ phủ proc; tiến trình trên máy đích trong 10 phút sau 724 lần đăng nhập của red team, so với 20.000 lần đăng nhập thường (lanl\_proc\_check.py) | proc đủ 58 ngày, 426 triệu dòng; 264/301 máy đích của red team và 220/243 máy C17693 chạm mà ngoài nhãn có dữ liệu. Sau đăng nhập của red team: có tiến trình 82% (thường 48%); có tiến trình lần đầu xuất hiện trên máy 36% (thường 0,6%, gấp 56 lần); tiến trình chạy dưới đúng tài khoản vừa đăng nhập chỉ 10%. Chỉ có 90 triệu dòng End so với 336 triệu Start. Bảng user-giờ cho ML: 6,5 triệu dòng, 282 dòng có red team | Giữ tab tiến trình; thêm đặc trưng tiến trình mới trên máy; không lọc tiến trình theo tài khoản đăng nhập; chỉ dùng Start, không tính thời lượng; dùng proc khi soát máy ngoài nhãn | Đóng góp của đặc trưng tiến trình mới trên V7 (TV6 b6) |

### Soát tay (user feedback, bài 3)

**Vì sao cần:** nhãn có thể thiếu, và máy không tự phân biệt được báo nhầm vô hại với tấn công chưa được gán nhãn. Bài 3 gọi bước này là user feedback.

1. Soạn checklist 6–8 câu (tài khoản máy hay hệ thống? logon type Service/Batch? chạm hàng trăm máy đều đặn? máy dùng chung? chuỗi máy mới ngoài giờ từ máy nguồn hiếm? giao thức khác thói quen của tài khoản? máy nguồn có hay đăng nhập ra ngoài không?).
2. Soát riêng C17693 một lần như một ca, vì 243 máy nó chạm không có nhãn và dễ lấp hết danh sách báo nhầm (vòng 8). Sau đó lấy 30–50 báo nhầm điểm cao nhất từ các máy nguồn khác, gán vào: (a) bình thường nhưng trông lạ, (b) lỗi làm sạch, (c) đáng ngờ chưa xác minh. Với máy ngoài nhãn, xem thêm máy đó có chạy tiến trình mới ngay sau khi bị đăng nhập không (220/243 máy có dữ liệu tiến trình, vòng 10).
3. Hai người gán độc lập cùng 20 cái, đo tỉ lệ đồng ý; thấp thì sửa checklist.
4. Đưa ngược về quy trình: (a) thành luật loại trừ, (b) sửa bước làm sạch, (c) báo cáo riêng.
5. Chạy lại, đo số cảnh báo mỗi ngày và % red team vẫn bắt được.

## Phân tích và phương pháp

**Vì sao cần:** trụ 3 yêu cầu phân tích ra phát hiện có ích; mỗi bước dưới đây trả lời một câu hỏi Q. Thống kê là chính; ML chỉ là công cụ khi cần.

1. **Nhịp bình thường (Q1, bài 4):** đếm số flow, số byte (flows) và số đăng nhập (auth) theo giờ; run sequence plot và tự tương quan để tìm chu kỳ 24 giờ và 7 ngày, từ đó suy ra giờ hành chính.
2. **Đặc trưng (bài 5):** theo user-giờ và máy-giờ: số máy đích, số "cạnh mới" (lần đầu user vào máy đó, hoặc lần đầu đi từ máy nguồn đó), tỉ lệ thất bại, tỉ lệ kiểu xác thực/logon (chỉ tính trên LogOn, vòng 7), hoạt động ngoài giờ, số tài khoản khác nhau đi ra từ cùng một máy; phía flow: số máy mà mỗi máy kết nối tới qua SMB/RPC (fan-out); phía proc: số tiến trình lần đầu xuất hiện trên máy trong 10 phút sau mỗi lần đăng nhập (vòng 10, TV6 làm).
3. **Chấm điểm bất thường (Q2, Q3):** so mỗi user với chính lịch sử của nó (robust z-score, dùng median/MAD), cộng độ hiếm của máy đích. Mỗi điểm kèm lý do đọc được, ví dụ "vào 7 máy lần đầu trong 1 giờ".
4. **Khoanh vùng (Q4, bài 10):** từ tài khoản hoặc máy bị nghi, dựng đồ thị đăng nhập chỉ theo các cạnh xảy ra sau thời điểm nghi, ra "cây lan". Trước đó nhìn ngược vài giờ: máy nguồn đã đăng nhập đi đâu trước cảnh báo, vì ở 6/14 ngày có red team, C17693 đã đăng nhập ra ngoài trước bước có nhãn đầu tiên từ 18 phút đến 8 giờ 45 phút (vòng 8). Kiểm chứng bằng đường đi thật của red team: cây lan tìm ra bao nhiêu máy mà red team đã chạm; máy tìm ra mà nhãn không có thì đưa vào soát tay.
5. **Hành vi mạng của máy nguồn (Q5):** từ flows ngày 1–23, đếm số máy mà máy nguồn của cảnh báo kết nối tới qua SMB/RPC trong ngày, xếp hạng so với mọi máy. Không xác nhận từng lần đăng nhập bằng flow/DNS, vì đăng nhập thường cũng hiếm khi có flow/DNS đi kèm (vòng 5).
6. **Đánh giá (Q6):** redteam làm đáp án, đơn vị là user-ngày. Đường cong "số cảnh báo/ngày ↔ % red team bắt được" và độ trễ phát hiện; báo cáo thêm khi bỏ đặc trưng NTLM. Ngày 31–58 không có red team theo nhãn, dùng để đo số báo nhầm khi nhãn không ghi tấn công nào. Mức sàn phải vượt (đo 25/11): luật "cạnh mới có lần đăng nhập đầu dùng NTLM" cho 158 cảnh báo/ngày và bắt 99,7% cạnh mới của red team, nên kết quả phải so với luật này và báo cả khi bỏ NTLM. 129/440 cặp (user, máy) của red team đã có từ trước khi red team dùng, nên cách nào chỉ dựa vào cạnh mới cũng bỏ sót phần này; báo độ bắt theo sự kiện, không chỉ theo cạnh.

**Hai quyết định phương pháp cần giải thích khi present (TV4 trình bày):**

- Red team bắt đầu từ ngày 2, nên không có giai đoạn "sạch" để học baseline. Cách xử lý: (1) mỗi tài khoản, mỗi máy so với chính nó trong 7 ngày trước, vì dữ liệu có chu kỳ tuần (tự tương quan ở 7 ngày là 0,71); (2) dùng median/MAD để vài bước tấn công lẫn vào lịch sử không kéo lệch baseline; (3) xếp hạng thêm so với mọi máy cùng ngày, vì máy bị chiếm lâu ngày làm nhiễm lịch sử của chính nó (C17693 hoạt động 14 ngày); (4) ngày 1–3 vẫn chấm điểm nhưng không tính vào đánh giá, mất ít nhất 22 bước có nhãn (khoảng 3%). Phương án bị loại: học từ ngày 31–58 rồi kiểm tra trên ngày 2–30, vì như vậy là dùng tương lai để chấm quá khứ.
- Đánh giá bằng thước đo của người dùng (số cảnh báo một analyst xử lý nổi) thay vì chỉ F1.

**ML (việc của TV6):** một Isolation Forest trên cùng bảng đặc trưng, làm "ý kiến thứ hai", chấm bằng cùng đường cong ở bước 6. Lý do chọn: ngoài đời không có nhãn nên cần phương pháp không giám sát. Bảng user-giờ có khoảng 6,5 triệu dòng, chỉ 282 dòng có red team (vòng 10): chạy được trên laptop, nhưng chỉ đánh giá bằng đường cong cảnh báo/ngày, không bằng accuracy. Đo ngày 25/11: một mô hình chỉ học "ai vào máy nào" (ALS) không hơn độ hiếm máy đích (trung vị hạng của cạnh red team 23% so với 6%), vì tín hiệu chủ yếu là máy chưa ai đăng nhập tới; vì vậy Isolation Forest ở đây cần thêm tín hiệu khác, như tiến trình mới (vòng 10).

## Trực quan

**Vì sao cần:** thầy yêu cầu mỗi view phải có người dùng, câu hỏi và quyết định; view nào không điền đủ 3 cột thì bỏ.

| View | Dạng (bài) | Ai dùng | Trả lời | Quyết định |
| --- | --- | --- | --- | --- |
| V1 Nhịp mạng | Đường thời gian theo giờ có dải bình thường (6, 8) | Trưởng nhóm | Hôm nay có lệch không? (Q1) | Có cần thêm người trực |
| V2 Heatmap user/máy × giờ | Heatmap (8) | Analyst | Ai hoạt động giờ lạ? (Q2) | Chọn đối tượng xem kỹ |
| V3 Danh sách cảnh báo | Bảng xếp hạng kèm lý do | Analyst | Xử lý cái nào trước? (Q2, Q3, Q5) | Triage |
| V4 Hồ sơ thực thể | Timeline của một user/máy | Analyst | Tài khoản này đang làm gì? (Q2) | Báo lên trên hay đóng cảnh báo |
| V5 Đường lan | Node-link theo thời gian, có thanh trượt (10) | Analyst | Đã lan tới đâu? (Q4) | Cô lập máy nào trước |
| V6 Cụm máy | Adjacency matrix (10) | Analyst | Tài khoản bị chiếm đã chạm những nhóm máy nào? (Q4) | Cô lập cả nhóm máy, không chỉ từng máy |
| V7 Chọn ngưỡng | Đường cong cảnh báo/ngày ↔ % bắt được (6, 9) | Trưởng nhóm | Ngưỡng nào vừa sức? (Q6) | Đặt ngưỡng, xếp người trực |
| V8 Chất lượng dữ liệu | Scorecard + độ phủ theo ngày từng nguồn | Kỹ sư dữ liệu | Dữ liệu tin được tới đâu? (Q7) | Dùng nguồn nào, nêu giới hạn gì |
| V9 Scaling | Thời gian chạy theo số ngày dữ liệu, mỗi engine một đường (8) | Kỹ sư dữ liệu | Log tăng thì công cụ nào còn kịp? (Q8) | Chọn engine; một máy hay cụm |

Công cụ: DuckDB + pandas, NetworkX, Plotly; dashboard bằng Streamlit; PySpark chỉ dùng cho thí nghiệm scaling. Logic làm sạch và đặc trưng viết bằng SQL thuần, mỗi bước một file .sql, hạn chế hàm chỉ DuckDB có, để chạy lại được trên Spark SQL (V9 và về sau). Mọi hình đều qua checklist thiết kế của bài 9.

**Dashboard (cả app):** SOC analyst dùng trong ca trực để đi từ một cảnh báo đến quyết định cô lập máy nào, đổi mật khẩu tài khoản nào (V3 → V4 → V5, 3 click); trưởng nhóm dùng V7 để chọn ngưỡng. App chạy trên máy bằng `streamlit run`, đọc tầng curated, không cần deploy.

## Ma trận truy vết

**Vì sao cần:** mỗi việc trong bài phải truy ngược được về một nhu cầu. Bảng này dùng để cắt việc thừa (bỏ một bước mà không câu nào gãy thì cắt), đo khối lượng, và trả lời câu "vì sao làm bước này" khi bị hỏi.

| Nhu cầu | Câu hỏi | Dữ liệu + xử lý (lý do) | Phương pháp → View | Quyết định |
| --- | --- | --- | --- | --- |
| Biết thế nào là bình thường | Q1 | flows và auth theo giờ; đổi thời gian tương đối sang giờ trong ngày vì không có ngày thật | Tự tương quan → V1 | Khung giờ trực |
| Phát hiện tài khoản bị lạm dụng | Q2 | auth; loại tài khoản máy `$` vì chúng tạo nhiễu hàng trăm triệu dòng | Cạnh mới + robust z-score → V2, V3, V4 | Khóa hoặc điều tra tài khoản |
| Phát hiện máy bị nhắm tới | Q3 | auth theo máy đích; đếm user nguồn chưa từng vào máy đó, vì kẻ tấn công vào máy bằng tài khoản lạ với máy | Độ hiếm user nguồn + robust z-score theo máy → V3 | Kiểm tra máy nào |
| Khoanh vùng lan rộng | Q4 | auth: bảng cạnh theo thời gian, vì 98% bước red team nằm trong auth (D2) | Ego-graph theo thời gian → V5, V6 | Cô lập máy nào trước |
| Đánh giá máy nguồn | Q5 | flows ngày 1–23: số máy mỗi máy kết nối qua SMB/RPC theo ngày, vì máy đang lan thường kết nối tới nhiều máy; không xác nhận từng lần đăng nhập (vòng 5) | Hạng fan-out so với mọi máy → cột trong V3 | Nâng mức ưu tiên, cô lập máy nguồn trước |
| Cấu hình hệ thống cảnh báo | Q6 | Nhãn redteam làm ground truth; nhãn chưa đầy đủ nên precision là cận dưới (vòng 8) | Đường cong ngân sách cảnh báo → V7 | Chọn ngưỡng |
| Tin được dữ liệu | Q7 | Đếm dòng theo ngày từng nguồn, tỉ lệ "?", bias | Scorecard → V8 | Dùng nguồn nào, nêu giới hạn gì |
| Hạ tầng theo kịp dữ liệu | Q8 | Cùng truy vấn trên 1, 7, 15, 30, 58 ngày, vì log của SOC tăng liên tục | So 3 engine → V9 | Chọn engine; một máy hay cụm |

## Chia việc và present

**Vì sao cần:** thầy chấm đóng góp từng người qua khoảng 3 phút trình bày. Mỗi người giữ một khâu của quy trình và một câu hỏi làm từ dữ liệu đến chart, nên ai cũng có phân tích và hình riêng, việc nào phải chờ người khác thì ghi ở cột Cần từ.

Điểm nhấn phải là **một quyết định kèm bằng chứng**, không phải một việc đã làm: vấn đề → quyết định (và phương án bị loại) → con số hoặc hình → ý nghĩa với người dùng.

| Người | Khâu phụ trách | Câu hỏi phụ trách trả lời | Điểm nhấn 3 phút |
| --- | --- | --- | --- |
| TV1 (có nền tảng security) | Plan, Collect: kiểm tra dữ liệu trước khi họp, proposal; bảng thuật ngữ, checklist soát tay; view V5; mở bài; duyệt cuối báo cáo, ghép slide | Từ một tài khoản hoặc máy bị nghi, kẻ tấn công đã lan tới những máy nào, theo thứ tự nào? (Q4) | Cây lan dựng từ dữ liệu tìm ra bao nhiêu phần đường đi thật của red team và bao nhiêu máy ngoài nhãn; thêm bước nhìn ngược vì ở 6/14 ngày máy tấn công đi trước bước có nhãn đầu tiên; gắn với MITRE ATT&CK |
| TV2 | Preserve, Discover: kho HDFS, README; bảng tra port/logon type; view V1, V9 (scaling); ghép báo cáo | Nhịp bình thường của mạng theo giờ, theo ngày ra sao? (Q1) Log tăng dần thì công cụ và hạ tầng còn chạy kịp không? (Q8) | Đồ thị scaling: tới bao nhiêu ngày dữ liệu thì pandas không chạy nổi, DuckDB một máy còn đủ, khi nào cần Spark trên cụm (chọn engine); kho HDFS tắt một DataNode vẫn đọc được file |
| TV3 | Assure, Describe, Integrate: làm sạch, data dictionary, tầng curated; nhật ký vòng lặp; soát tay (riêng ca C17693); fan-out SMB/RPC cho V3; view V8 | Dữ liệu tin được tới đâu, nguồn nào dùng được? (Q7) Máy nguồn của cảnh báo có đang kết nối SMB/RPC tới nhiều máy bất thường không? (Q5) | Dữ liệu có nhưng không hợp câu hỏi: xác nhận cảnh báo bằng flow sẽ bỏ qua 99% bước red team, và cách nhóm đổi câu hỏi; các bẫy bias |
| TV4 | Đặc trưng, chấm điểm, đánh giá; view V3, V7 | Máy nào bỗng nhận đăng nhập từ người lạ? (Q3) Đặt ngưỡng nào thì mỗi ngày bao nhiêu cảnh báo, bắt được bao nhiêu % red team? (Q6) | Đường cong số cảnh báo/ngày ↔ % red team bắt được để chọn ngưỡng vừa sức người trực, kèm kết quả khi bỏ đặc trưng NTLM; cách chấm điểm khi không có giai đoạn sạch để học baseline |
| TV5 | Khung dashboard, style chung; gắn các view thành luồng điều tra 3 click; view V2, V4; soát checklist bài 9 cho mọi view; kết bài | Tài khoản nào hoạt động lạ so với chính nó (giờ lạ, vào máy mới) và đang làm gì? (Q2) Analyst đi từ một cảnh báo đến quyết định cô lập thế nào trên dashboard? | V2 cho thấy đợt red team này làm trong giờ làm việc nên giờ lạ không đủ (vòng 9), vì vậy hồ sơ V4 đặt các lần vào máy mới lên trước; luồng điều tra 3 click bằng ảnh chụp |
| TV6 | Nạp proc và ghép với auth, model ML (Isolation Forest); view V6, tab tiến trình trong V4, đường ML trên V7 | Sau khi chiếm được tài khoản, kẻ tấn công đã chạm tới những nhóm máy nào và chạy gì trên đó? (bổ sung cho Q4) ML có bắt thêm được gì so với cách thống kê? (Q6) | Tiến trình lần đầu xuất hiện trên máy ngay sau khi bị đăng nhập gặp ở red team nhiều gấp 56 lần đăng nhập thường (vòng 10): căn cứ cô lập cả nhóm máy (V6, tab tiến trình) và soi các máy ngoài nhãn; ML bắt thêm được gì so với cách thống kê (đường thêm trên V7) |

### Việc cụ thể từng người

**Vì sao cần:** để đo và cân khối lượng, và để mỗi người biết dùng gì, ra sản phẩm gì, làm ở giai đoạn nào (xem mục Phạm vi, lịch và rủi ro). Số giờ là ước lượng, chỉnh lại ở buổi họp. Cột “Cần từ” là việc phải chờ người khác; cột “Giao cho” là người đang chờ mình, nên làm trước và báo ngay khi xong; nếu người chờ ở cùng giai đoạn thì hạn giao ghi ở bảng Bàn giao trong cùng giai đoạn (mục Phạm vi, lịch và rủi ro). “TV3 b3” nghĩa là bước 3 của TV3.

| Người | View tự làm từ đầu đến cuối | Tổng giờ (ước lượng) |
| --- | --- | --- |
| TV1 | V5 | 42 |
| TV2 | V1, V9 | 39 |
| TV3 | V8 | 38 |
| TV4 | V3, V7 | 39 |
| TV5 | V2, V4, khung dashboard | 36 |
| TV6 | V6, tab tiến trình trong V4, đường ML trên V7 | 35 |

Không ai chỉ viết report hay làm slide: ai cũng giữ một phần quản trị dữ liệu và ít nhất một view làm từ dữ liệu đến hình; slide chỉ để trình bày phần mình đã làm. Proc và model ML là việc của TV6.

Bốn việc nhiều người chờ nhất, cần làm sớm:

- **TV1 b1, Parquet và báo cáo kiểm tra:** cả nhóm chờ (đã xong 19/11).
- **TV5 b1, khung dashboard và style:** mọi người làm view chờ.
- **TV3 b3, tầng curated:** TV1, TV4, TV5, TV6 chờ.
- **TV4 b3, danh sách cảnh báo:** TV3 (Q5, soát tay) và V3 chờ.

#### TV1: kiểm tra dữ liệu, domain, Q4, V5

| Bước | Việc | Dùng gì | Đầu ra | Giai đoạn | Cần từ | Giao cho | Giờ |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Tải LANL, chạy quick → convert → full, đọc kết quả, ghi vào nhật ký (xong 19–21/11, kể cả convert --only proc, lanl\_probe.py, lanl\_followup.py, lanl\_lead\_check.py, lanl\_proc\_check.py) | `lanl_check.py` | Parquet theo ngày, báo cáo kiểm tra | 1 | — | Cả nhóm | 6 |
| 2 | Proposal tiếng Anh, bản nháp đã có (đầu ra của bước Plan, bài 1) | Doc này, báo cáo kiểm tra | Proposal | 1 | b1 | Thầy | 3 |
| 3 | Bảng thuật ngữ (business glossary, bài 1) | Tài liệu Microsoft, MITRE ATT&CK | Bảng thuật ngữ (36 thuật ngữ) | 2 | — | Cả nhóm | 3 |
| 4 | Soạn checklist soát tay | Checklist | Checklist 6–8 câu | 2 | — | TV3 b6, TV4 b5 | 2 |
| 5 | Q4: đồ thị đăng nhập theo thời gian từ tài khoản/máy bị nghi | DuckDB, NetworkX | Cây lan, bảng cạnh theo thời gian | 4 | TV3 b3 | TV6 b4 | 8 |
| 6 | V5 đường lan: node-link có thanh trượt thời gian (bài 10) | NetworkX, Plotly | View V5 | 4 | b5, TV5 b1 | TV5 b4 | 6 |
| 7 | Kiểm chứng Q4: so cây lan trong V5 với đường đi thật của red team (tìm ra bao nhiêu máy bị chạm, bao nhiêu máy tìm thêm ngoài nhãn), gắn kỹ thuật ATT&CK | File redteam, V5 | Tỉ lệ máy bị chạm tìm ra; hình cho phần Q4 khi present | 6 | b6 | — | 4 |
| 8 | Phần mình trong báo cáo và slide; đầu giai đoạn 6 dựng khung Beamer chung | LaTeX, Beamer | Chương 1–2 và mục Q4; 4–5 slide | 6–7 | — | b10 (slide), TV2 b8 (báo cáo) | 5 |
| 9 | Duyệt cuối báo cáo: đọc toàn bộ, đối chiếu với 8 câu hỏi, số liệu và giới hạn; sửa trước khi nộp | Bản LaTeX đã ghép, doc này | Báo cáo nộp | 7 | TV2 b8 | Thầy | 3 |
| 10 | Ghép và chỉnh slide theo báo cáo đã chốt: thống nhất số liệu, thứ tự theo kịch bản present, slide 2 ghi đóng góp từng thành viên | File Beamer của mọi người, báo cáo đã duyệt | Bộ slide chung | 7 | b8, b9, TV2 b7, TV3 b7, TV4 b8, TV5 b6, TV6 b7 | Cả nhóm (tập dượt) | 2 |

#### TV2: HDFS, Q1, Q8, V1, V9

| Bước | Việc | Dùng gì | Đầu ra | Giai đoạn | Cần từ | Giao cho | Giờ |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Dựng HDFS 1 NameNode + 3 DataNode, nhân bản 2, nạp tầng raw và clean | Docker Compose, image Hadoop | Cụm chạy được, ảnh NameNode UI | 2 | TV1 b1, TV3 b1 | Cả nhóm (kho chung) | 8 |
| 2 | Thử chịu lỗi: tắt 1 DataNode, đọc lại file | Lệnh hdfs | Ảnh chụp trước/sau (NameNode UI, lệnh đọc file) | 2 | b1 | — | 2 |
| 3 | Bổ sung README thành catalog các bảng, lineage (bước Discover) | Markdown | README | 2 | b1 | Cả nhóm | 3 |
| 4 | Bảng tra port IANA và logon type | CSV tham chiếu | Bảng tra | 2 | — | TV3 b3 | 2 |
| 5 | Q1 + V1: lưu lượng theo giờ từ flows (số flow, byte) và auth, run sequence plot, tự tương quan, đường thời gian có dải bình thường | DuckDB, statsmodels, Plotly | View V1 | 3 | TV1 b1, TV5 b1 | TV5 b4 | 7 |
| 6 | Q8 + V9: thí nghiệm scaling 1, 7, 15, 30, 58 ngày | pandas, DuckDB, PySpark, Plotly | View V9 | 4 | TV1 b1 | TV5 b4 | 8 |
| 7 | Phần mình trong báo cáo và slide; đầu giai đoạn 6 dựng khung LaTeX báo cáo (mỗi chương một file, một file .bib chung) | LaTeX, Beamer | Mục lưu trữ, Q1, Q8; 3–4 slide | 6–7 | — | b8 (báo cáo), TV1 b10 (slide) | 6 |
| 8 | Ghép báo cáo (bước Discover): mục lục, thống nhất văn phong, chương giới hạn và kết luận, trích dẫn | Project LaTeX chung | Báo cáo hoàn chỉnh | 7 | b7, TV1 b8, TV3 b7, TV4 b8, TV5 b6, TV6 b7 | TV1 b9 | 3 |

#### TV3: chất lượng, tích hợp, Q5, Q7, V8

| Bước | Việc | Dùng gì | Đầu ra | Giai đoạn | Cần từ | Giao cho | Giờ |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Làm sạch: tài khoản máy, SYSTEM, dòng trùng; đổi "?" thành N/A; kiểm tra "?" ở các cột và file còn lại | DuckDB SQL | Tầng clean | 2 | TV1 b1 | TV2 b1, TV4 b2, TV5 b2, TV6 b2 | 6 |
| 2 | Data dictionary + metadata (bước Describe) | Markdown | Data dictionary | 2 | b1 | Cả nhóm | 3 |
| 3 | Tích hợp: bảng user/máy, gắn fan-out từ flows vào máy theo ngày, bảng cạnh | DuckDB | Tầng curated | 3 | b1, TV2 b4 | TV1 b5, TV4 b2, TV5 b3, TV6 b4 | 8 |
| 4 | Q7 + V8: scorecard chất lượng, độ phủ theo ngày, cặp hình trước/sau làm sạch | DuckDB, Plotly | View V8 | 4 | b1, TV5 b1 | TV5 b4 | 6 |
| 5 | Q5: fan-out SMB/RPC của máy nguồn (ngày 1–23), gắn vào cảnh báo; so với ngày thường không có red team | DuckDB | Cột hạng fan-out trong V3 | 5 | TV4 b3 | TV4 b4 (cột trong V3) | 5 |
| 6 | Soát riêng ca C17693; gán nhãn soát tay cùng TV4, đo tỉ lệ đồng ý, đưa luật loại trừ về bước làm sạch | Bảng tính | Bảng nhãn, luật loại trừ | 5 | TV1 b4, TV4 b3 | TV4 b6 | 4 |
| 7 | Phần mình trong báo cáo và slide | LaTeX, Beamer | Mục quy trình, chất lượng dữ liệu (vấn đề và cách xử lý), Q5, Q7; 3–4 slide | 6–7 | — | TV2 b8 (báo cáo), TV1 b10 (slide) | 6 |

#### TV4: đặc trưng, chấm điểm, đánh giá, Q3, Q6, V3, V7

| Bước | Việc | Dùng gì | Đầu ra | Giai đoạn | Cần từ | Giao cho | Giờ |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Đọc kết quả D6, chốt danh sách đặc trưng | Báo cáo kiểm tra | Danh sách đặc trưng | 2 | TV1 b1 | — | 3 |
| 2 | Bảng đặc trưng user-giờ, máy-giờ: thử trên tầng clean, chạy lại trên tầng curated | DuckDB | Bảng đặc trưng | 3–4 | TV3 b1, TV3 b3 | TV6 b3 | 7 |
| 3 | Chấm điểm theo user và theo máy (Q2, Q3): robust z-score, độ hiếm, baseline trượt, kèm lý do | pandas, NumPy | Danh sách cảnh báo | 4 | b2 | TV3 b5, TV3 b6 | 8 |
| 4 | V3: bảng cảnh báo xếp hạng kèm lý do | Streamlit, Plotly | View V3 | 5 | b3, TV3 b5, TV5 b1 | TV5 b4 | 3 |
| 5 | Gán nhãn soát tay cùng TV3, chạy lại | Bảng tính | Số cảnh báo trước/sau | 5 | b3, TV1 b4 | — | 3 |
| 6 | Q6: đường cong cảnh báo/ngày ↔ % bắt được, độ trễ, có/không NTLM, có/không đặc trưng giờ lạ, báo nhầm ngày 31–58, so với luật cạnh mới + NTLM | pandas | Kết quả đánh giá | 6 | b5, TV3 b6 | — | 6 |
| 7 | V7: đường cong chọn ngưỡng | Plotly | View V7 | 6 | b6 | TV5 b4, TV6 b6 | 3 |
| 8 | Phần mình trong báo cáo và slide | LaTeX, Beamer | Mục phương pháp, đánh giá Q3, Q6; 3–4 slide | 6–7 | — | TV2 b8 (báo cáo), TV1 b10 (slide) | 6 |

#### TV5: khung dashboard, style chung, Q2, V2, V4

| Bước | Việc | Dùng gì | Đầu ra | Giai đoạn | Cần từ | Giao cho | Giờ |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Khung dashboard và style chung (màu, font, bố cục), dùng dữ liệu mẫu | Streamlit, Plotly | App khung, file style | 2 | — | Mọi người làm view | 9 |
| 2 | Q2 + V2: heatmap user/máy × giờ | DuckDB, Plotly | View V2 | 3 | TV3 b1 | — | 5 |
| 3 | V4: hồ sơ thực thể (timeline một user hoặc máy, đánh dấu các lần vào máy mới) | Plotly | View V4 | 4 | TV3 b3 | TV6 b5 | 5 |
| 4 | Gắn view của mọi người vào app, liên kết V3 → V4, V5 | Streamlit | Luồng điều tra 3 click | 6 | TV1 b6, TV2 b5, TV2 b6, TV3 b4, TV4 b4, TV4 b7, TV6 b4, TV6 b5, TV6 b6 | — | 6 |
| 5 | Soát checklist bài 9 cho cả 9 view, viết use case từng view | Checklist bài 9 | 9 view đạt chuẩn | 6 | b4 | Người có view cần sửa | 4 |
| 6 | Ảnh chụp từng bước luồng 3 click; phần mình trong báo cáo và slide | Streamlit, LaTeX, Beamer | Ảnh chụp luồng 3 click; chương trực quan (use case 9 view), mục Q2; 3–4 slide | 7 | b5 | TV2 b8 (báo cáo), TV1 b10 (slide) | 7 |

#### TV6: proc, model ML, V6, tab tiến trình trong V4

Tên tiến trình trong LANL đã ẩn danh, nên chỉ xét được tiến trình hiếm hoặc lần đầu xuất hiện trên máy.

| Bước | Việc | Dùng gì | Đầu ra | Giai đoạn | Cần từ | Giao cho | Giờ |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Làm sạch và nạp proc vào kho từ bản Parquet TV1 đã convert (không chạy lại convert): chỉ giữ dòng Start, bỏ dòng có `?`; dựng thêm bảng lần đầu mỗi tiến trình xuất hiện trên mỗi máy | DuckDB, HDFS | Bảng tiến trình Start, bảng lần đầu xuất hiện theo (máy, tiến trình) | 2 | TV1 b1, TV2 b1 | — | 4 |
| 2 | Ghép proc với auth: tiến trình bắt đầu trong 10 phút sau mỗi lần đăng nhập, dùng lại cách tính trong lanl\_proc\_check.py, đánh dấu tiến trình lần đầu xuất hiện trên máy; đếm trong 220 máy C17693 chạm mà ngoài nhãn, bao nhiêu máy có dấu hiệu này | DuckDB | Bảng sự kiện ghép, đặc trưng tiến trình mới theo máy-giờ, số máy ngoài nhãn có dấu hiệu | 4 | b1, TV3 b1 | — | 6 |
| 3 | Isolation Forest trên bảng đặc trưng của TV4, thêm đặc trưng tiến trình mới (b2), ghi lý do chọn | scikit-learn | Điểm bất thường thứ hai | 5 | b2, TV4 b2 | — | 6 |
| 4 | V6: ma trận tài khoản bị chiếm × nhóm máy | Plotly | View V6 | 5 | TV1 b5, TV3 b3, TV5 b1 | TV5 b4 | 3 |
| 5 | Tab tiến trình trong V4: máy bị chiếm chạy tiến trình hiếm nào | Plotly, Streamlit | Tab trong V4 | 6 | b2, TV5 b3 | TV5 b4 | 5 |
| 6 | Đối chiếu trên V7: ML bắt thêm được gì, báo nhầm thêm bao nhiêu, có và không có đặc trưng tiến trình mới | pandas, Plotly | Một đường thêm trên V7 | 6 | b3, TV4 b7 | TV5 b4 | 5 |
| 7 | Phần mình trong báo cáo và slide | LaTeX, Beamer | Mục proc và ML; 3 slide | 6–7 | — | TV2 b8 (báo cáo), TV1 b10 (slide) | 6 |

Kịch bản present 15–20 phút (tạm, chốt khi ghép slide ở TV1 b10; tổng khoảng 20 phút, tập dượt mà lố thì rút phần mở đầu):

1. TV1, khoảng 2 phút: slide 1 là bìa, slide 2 ghi đóng góp của từng thành viên (lấy từ bảng Chia việc); sau đó là câu chuyện mở đầu, kiến thức security cơ bản, người dùng, câu hỏi, dữ liệu đã kiểm tra ra sao, giới hạn chung của dữ liệu (năm 2015, đã ẩn danh).
2. TV2, khoảng 3 phút: kho HDFS chịu lỗi (hai ảnh chụp: tắt một DataNode, file vẫn đọc được), V1 nhịp mạng, V9 scaling và chọn engine.
3. TV3, khoảng 3 phút: làm sạch, tích hợp, flows có nhưng không hợp để xác nhận cảnh báo và cách đổi câu hỏi, V8.
4. TV4, khoảng 3 phút: chấm điểm và cách xử lý khi không có giai đoạn sạch để học baseline, V3, V7 chọn ngưỡng (có và không có NTLM).
5. TV1, khoảng 3 phút: Q4, cây lan dựng từ dữ liệu so với đường đi thật của red team (tìm ra bao nhiêu máy bị chạm, thêm bao nhiêu máy ngoài nhãn, vì sao cần bước nhìn ngược), gắn MITRE ATT\&CK; giới hạn phần này: nhãn chưa đầy đủ.
6. TV6, khoảng 3 phút: V6 và tab tiến trình (nhóm máy bị chạm chạy gì), ML bắt thêm được gì.
7. TV5, khoảng 3 phút: V2 cho thấy đợt red team này làm trong giờ làm việc nên giờ lạ không đủ (vòng 9), vì vậy V4 đặt các lần vào máy mới lên trước; kết bài bằng luồng điều tra 3 click (ảnh chụp từng bước), gom việc của cả nhóm từ cảnh báo đến quyết định cô lập.

Chia 3 phần, mỗi phần mở bằng một câu hỏi trên slide: dữ liệu có dùng được không (TV1, TV2, TV3), cảnh báo nào đáng xử lý (TV4), kẻ tấn công đã đi đến đâu (TV1, TV6, TV5). Không có phần kết riêng: mỗi người nói giới hạn phần mình trong một câu (TV3: độ phủ flows; TV4: bias NTLM; TV1: nhãn chưa đầy đủ). Mỗi người kết bằng một câu nối sang người sau; dùng một laptop và một clicker, đứng sẵn theo thứ tự nói, tên người nói ghi ở góc slide.

Không demo trực tiếp và không chiếu video trong phần trình bày: mọi hình là ảnh chụp trong slide, người trình bày nói kèm, nên không phụ thuộc vào máy chiếu hay mạng và không kéo dài giờ. Nếu thầy muốn xem app, TV5 chạy sau phần trình bày trên máy đã mở sẵn app.

### Báo cáo

**Vì sao cần:** môn yêu cầu nộp báo cáo. Báo cáo đi theo 3 trụ của yêu cầu để thầy đối chiếu dễ, và dùng lại những gì quy trình đã sinh ra (data dictionary, bảng Chất lượng, ma trận truy vết), nên mỗi người chỉ viết phần mình đã làm.

| Chương | Nội dung | Người viết |
| --- | --- | --- |
| 1. Bài toán và người dùng | Bối cảnh, người dùng SOC, 8 câu hỏi (trụ 1) | TV1 |
| 2. Dữ liệu và kiểm tra khả thi | LANL, kết quả cửa 1–2, độ phủ thực tế (trụ 1) | TV1 |
| 3. Quy trình quản trị dữ liệu | Data Life Cycle, HDFS, Q8 (TV2); làm sạch, tích hợp, chất lượng dữ liệu (vấn đề, cách phát hiện, cách xử lý, ảnh hưởng), Q5, Q7 (TV3) (trụ 2) | TV2, TV3 |
| 4. Phân tích và đánh giá | Q1 (TV2); đặc trưng, chấm điểm, Q3, Q6 (TV4); Q2 giờ lạ (TV5); khoanh vùng và kiểm chứng Q4 (TV1); proc và ML (TV6) (trụ 3) | TV1, TV2, TV4, TV5, TV6 |
| 5. Trực quan | 9 view, mỗi view ghi người dùng, câu hỏi, quyết định; luồng điều tra trên dashboard (trụ 3) | TV5; chủ mỗi view soát use case của view mình |
| 6. Giới hạn và kết luận | Các giới hạn trong bảng Chất lượng, điều làm được và chưa làm được | TV2 viết khi ghép, cả nhóm góp |
| Phụ lục | Data dictionary, bảng thuật ngữ, README, lệnh chạy lại | Đã có từ quy trình |
| Duyệt cuối | Đọc toàn bộ bản đã ghép, đối chiếu với 8 câu hỏi, số liệu và giới hạn; sửa trước khi nộp | TV1 |

Báo cáo và slide viết bằng LaTeX. Báo cáo là một project chung, mỗi chương một file .tex và một file .bib cho trích dẫn; TV2 dựng khung và ghép. Slide dùng Beamer, mỗi người một file phần mình; TV1 dựng khung, rồi ghép và chỉnh sau khi báo cáo đã chốt. Hai khung có từ đầu giai đoạn 6 để mọi người viết thẳng vào phần mình.

## Kiểm tra khả thi và luật chốt

**Vì sao cần:** không chốt đề tài khi chưa có dữ liệu trong tay. 4 cửa dưới đây cho biết sớm nên chốt, thu hẹp hay đổi; mục đánh dấu ⛔ là tiêu chí loại.

### Cửa 1: Tải và hạ tầng

- [x] ⛔ Tải được auth, flows và redteam (file khác thiếu thì chỉ bỏ câu hỏi tương ứng)
- [x] File không hỏng: dung lượng gần đúng trang LANL, `gzip -t` không lỗi
- [x] Ổ trống khoảng 50 GB (ước lượng)
- [x] Chuyển sang Parquet trong vòng một đêm (dưới 24 giờ vẫn chấp nhận)

**Kết quả 19/11:** đạt cả 4. Dung lượng các file khớp trang LANL và convert đọc trọn cả file không có dòng lỗi; ổ còn 333 GB; convert mất 17 phút.

### Cửa 2: Dữ liệu có hợp bài toán không

| Mã | Kiểm tra | Đạt khi | Không đạt thì | Kết quả 19/11 |
| --- | --- | --- | --- | --- |
| D1 ⛔ | Red team đủ để đánh giá | ≥ 20 cặp user-ngày trong phạm vi | Chuyển phương án | Đạt: 181 cặp user-ngày |
| D2 ⛔ | Red team khớp dòng auth | ≥ 95% | Sửa cách ghép; không sửa được thì đánh giá không đáng tin | Đạt: 98% |
| D3 | Độ phủ theo ngày từng nguồn | auth không thủng ngày có red team (⛔) | flows thủng thì Q1, Q5 chỉ làm trên ngày có dữ liệu | auth đạt (đủ 58 ngày); flows chỉ ngày 1–23, dns đủ từ ngày 27 |
| D4 | Nhịp ngày | Tự tương quan ở 24 giờ ≥ 0,3 | Q1 yếu, baseline theo giờ khó dùng | Đạt: 0,70 |
| D5 ⛔ | Còn đủ đăng nhập của người thật sau khi lọc nhiễu | Đủ để phân tích | Không còn gì để phân tích | Đạt: 332 triệu |
| D6 ⛔ | Tín hiệu cốt lõi: red team vào "cạnh mới" nhiều hơn bình thường | Gấp ≥ 3 lần | 1,5–3: thêm đặc trưng; dưới 1,5: xem lại phương pháp | Đạt: gấp hơn 400 lần (xem ghi chú dưới) |
| D7 | Bias NTLM, số máy nguồn red team | Không xét đạt/trượt | Ghi vào giới hạn | NTLM: red team 100%, sự kiện thường 3% (mọi loại sự kiện); 4 máy nguồn, một máy chiếm 701/749 |
| D8 | Port 445/135/139 còn nguyên trong flows | Có: Q5 đếm được kết nối SMB/RPC | Không: Q5 đếm mọi kết nối | Có 445, 135, 139; không có 3389 |
| D9 | Red team có flow đi kèm | ≥ 30% | Bỏ xác nhận từng lần đăng nhập; Q5 chuyển sang hành vi mạng của máy nguồn | Không đạt: 1%; đã xử lý ở vòng 5–6 |

D6 quan trọng nhất: nó là bản rẻ của phương pháp chính, chạy vài phút, cho biết ý tưởng có tín hiệu trước khi bỏ công cả dự án. Các ngưỡng là ngưỡng kinh nghiệm để quyết nhanh.

**Ghi chú kết quả:** dữ liệu qua mọi mục ⛔. D9 không đạt nhưng không phải tiêu chí loại: đăng nhập thường cũng chỉ 6% có flow, nên flows không dùng được để xác nhận từng lần đăng nhập (vòng 5); Q5 chuyển sang hành vi mạng của máy nguồn (vòng 6). D6 cần đọc kỹ: tính theo cặp (tài khoản, máy) thì khoảng một nửa đường red team đi là cạnh mới, nửa còn lại đi qua chỗ tài khoản đã từng vào; còn người dùng bình thường tạo khoảng 4 nghìn cạnh mới mỗi ngày. Nếu chỉ tính đăng nhập LogOn qua mạng của người thì trung vị khoảng 650 cạnh mới/ngày, riêng ngày 4–30 khoảng 1.100 (đo 25/11). Cạnh mới đơn lẻ chưa đủ làm cảnh báo, phải chấm điểm và chọn ngưỡng (Q6).

### Cửa 3: Nhóm và thời gian

- [ ] Mỗi người viết được 1 câu điểm nhấn dạng "quyết định + bằng chứng"; ai không viết được thì chia lại vai
- [ ] Ít nhất 2 người tự chạy được script trên máy mình
- [ ] Mức tối thiểu xong trước hạn nộp ít nhất 3–4 ngày

### Cửa 4: Thầy duyệt

- [ ] ⛔ Thầy không phản đối hướng đề tài sau khi nghe nhóm trình bày (trên lớp hoặc qua proposal). Thầy góp ý thì sửa theo góp ý; thầy bác hẳn thì chuyển CIC-IDS2017.

### Luật chốt

- **Chốt:** qua hết mục ⛔ ở cả 4 cửa.
- **Chốt có điều kiện:** qua hết ⛔ nhưng còn cảnh báo; thu hẹp phạm vi và ghi vào nhật ký vòng lặp.
- **Chuyển CIC-IDS2017:** trượt một mục ⛔ mà 2–3 ngày không sửa được, hoặc sau 3–4 ngày kể từ lúc tải vẫn chưa qua.

### Script tự kiểm tra

`lanl_check.py` chạy toàn bộ cửa 1 và cửa 2, ghi báo cáo PASS / WARN / FAIL. Đã chạy trên dữ liệu thật ngày 19/11, convert mất khoảng 17 phút. lanl\_probe.py dò thêm sau D6, D9 (P1–P5); kết quả ở vòng 5–6 của nhật ký; vòng 7–8 chạy bằng lanl\_followup.py (F1, F2), vòng 9 bằng lanl\_lead\_check.py, vòng 10 bằng lanl\_proc\_check.py (chạy sau convert --only proc). Bốn script này chạy sau bước full, cùng tham số --out; cả năm script nằm trong thư mục checks/ của repo.

```
git clone git@github.com:Nov17th/lanl-lateral-movement.git
cd lanl-lateral-movement
pip install -r requirements.txt
python checks/lanl_check.py quick   --data-dir <thư mục .gz> --out <thư mục kết quả>
python checks/lanl_check.py convert --data-dir <...> --out <...>
python checks/lanl_check.py full    --data-dir <...> --out <...>
python checks/lanl_probe.py       --out <...>
python checks/lanl_followup.py    --out <...>
python checks/lanl_lead_check.py  --out <...>
python checks/lanl_check.py convert --only proc --data-dir <...> --out <...>
python checks/lanl_proc_check.py  --out <...>
```

## Phạm vi, lịch và rủi ro

**Vì sao cần:** chia phạm vi thành 2 mức để luôn có bản nộp được dù gặp sự cố; mức tối thiểu là bắt buộc.

| Mức | Gồm | Khi nào làm |
| --- | --- | --- |
| Tối thiểu | auth + flows + redteam, đủ 58 ngày, lưu trên kho HDFS; Q1–Q8; V1–V5, V7–V9 | Bắt buộc |
| Chuẩn | V6 cụm máy; proc (tab tiến trình trong V4); Isolation Forest (đường thêm trên V7) | Theo phân công; phần nào trễ thì cắt riêng phần đó về mức tối thiểu |

Còn khoảng 5 tuần, làm nhanh nhất có thể. Mỗi giai đoạn ghi việc làm song song và mốc phải có khi kết thúc; việc của giai đoạn sau cần mốc của giai đoạn trước. Độ dài chỉ là gợi ý để tự soát tiến độ. Giai đoạn là khoảng thời gian làm, không phải hạn giao việc: việc có người chờ ngay trong cùng giai đoạn thì giao theo hạn ở bảng Bàn giao trong cùng giai đoạn bên dưới.

| Giai đoạn | Ai làm gì (song song) | Mốc phải có khi xong | Độ dài gợi ý |
| --- | --- | --- | --- |
| 1. Kiểm tra và chốt | TV1 tải, kiểm tra dữ liệu, viết proposal; cả nhóm họp; hỏi thầy | Báo cáo kiểm tra, vai đã nhận, đã hỏi thầy về hướng đề tài | 3–4 ngày |
| 2. Nền tảng | TV2 HDFS, thử chịu lỗi, README, bảng tra; TV3 làm sạch, data dictionary; TV5 khung dashboard, style; TV1 bảng thuật ngữ, checklist soát tay; TV4 chốt danh sách đặc trưng; TV6 nạp proc | Tầng clean, cụm HDFS, app khung, bảng thuật ngữ | 5 ngày |
| 3. Tầng curated | TV3 dựng curated; TV2 Q1/V1; TV5 V2; TV4 thử bảng đặc trưng trên tầng clean | Tầng curated, V1, V2 | 4–5 ngày |
| 4. Đặc trưng và chấm điểm | TV4 bảng đặc trưng, chấm điểm; TV1 Q4/V5; TV5 V4; TV3 V8; TV2 thí nghiệm scaling; TV6 ghép proc với auth | Danh sách cảnh báo, V4, V5, V8, V9 | 5 ngày |
| 5. Soát cảnh báo | TV4 V3; TV3 và TV4 soát tay; TV3 Q5; TV6 V6, Isolation Forest | V3, V6, luật loại trừ | 4 ngày |
| 6. Đánh giá và ghép app | TV4 Q6/V7; TV5 gắn mọi view vào app, soát checklist bài 9; TV1 kiểm chứng Q4; TV6 tab tiến trình, đường ML trên V7 | V7, app đủ 9 view, kết quả kiểm chứng Q4 | 4 ngày |
| 7. Báo cáo và trình bày | Mỗi người viết phần mình trong báo cáo (bắt đầu ngay khi xong việc ở giai đoạn 6) và làm slide phần mình; TV2 ghép báo cáo, TV1 duyệt cuối báo cáo rồi ghép và chỉnh slide theo báo cáo đã chốt; cả nhóm tập dượt | Báo cáo hoàn chỉnh, slide, app chạy ổn | 4–5 ngày |

**Bàn giao trong cùng giai đoạn:** những việc dưới đây có người chờ ngay trong giai đoạn đó, nên không được đợi hết giai đoạn mới giao. Hạn tính từ ngày đầu của giai đoạn.

| Giai đoạn | Giao → nhận | Hạn giao | Người nhận làm gì trong lúc chờ |
| --- | --- | --- | --- |
| 2 | TV3 b1 (tầng clean) → TV2 b1 | Hết ngày 2 | Dựng cụm HDFS, nạp tầng raw trước |
| 2 | TV2 b1 (kho HDFS) → TV6 b1 | Hết ngày 3 | Làm sạch proc trên máy mình |
| 3 | TV3 b3 (tầng curated) → TV4 b2 | Hết ngày 3 | Thử bảng đặc trưng trên tầng clean |
| 5 | TV3 b5 (cột fan-out) → TV4 b4 | Hết ngày 2 | Dựng V3 với các cột còn lại |
| 6 | TV4 b7 (V7) → TV6 b6, TV5 b4 | Hết ngày 2 | TV5 gắn trước các view đã xong từ giai đoạn 3–5 |
| 6 | TV6 b5, b6 (tab tiến trình, đường ML) → TV5 b4 | Hết ngày 3 | Như trên |
| 7 | Phần báo cáo và slide của mọi người → TV2 b8, TV1 b10 | Hết ngày 1 (viết từ giai đoạn 6) | TV2 viết chương giới hạn và kết luận |
| 7 | TV2 b8 (báo cáo đã ghép) → TV1 b9 | Hết ngày 2 | TV1 ghép slide nháp |
| 7 | TV1 b9 (báo cáo đã duyệt) → TV1 b10, cả nhóm | Hết ngày 3 | Ngày 4–5: chỉnh slide, tập dượt |

| Rủi ro | Cách đỡ |
| --- | --- |
| File quá lớn so với máy | Chuyển đổi một lần qua đêm; trong lúc chờ, làm trên mẫu 1–2 ngày |
| flows chỉ có ngày 1–23 (đã xác nhận) | Q1, Q5 chỉ làm trên ngày 1–23; nêu trong giới hạn |
| Kết quả đẹp nhờ bias | Báo cáo thêm khi bỏ đặc trưng NTLM và đặc trưng về máy nguồn |
| Nhóm chưa quen security | Bảng thuật ngữ ngay từ đầu; TV1 giải đáp phần domain; checklist soát tay viết sẵn để người không chuyên vẫn gán nhãn được |
| Máy giữ kho HDFS thiếu ổ hoặc RAM | Kiểm tra ở buổi họp: cần khoảng 50 GB ổ và 6 GB RAM trống; không đủ thì đặt kho trên máy khác bằng cùng file docker-compose |
| Hadoop, Spark khó cài trên Windows | Chạy trong Docker (image có sẵn Hadoop, Spark), cùng mạng với cụm HDFS |

## Phương án dự phòng: CIC-IDS2017

**Vì sao cần:** nếu LANL trượt một tiêu chí loại, nhóm chuyển ngay mà không phải nghĩ lại từ đầu.

[CIC-IDS2017](https://www.unb.ca/cic/datasets/ids-2017.html) gồm 5 ngày (3–7/7/2017), khoảng 2,8 triệu flow, khoảng 80 thuộc tính, có nhãn. Thứ Hai chỉ có traffic bình thường; các ngày sau có brute force, DoS/DDoS, web attack, port scan, botnet.

|  | Giữ nguyên | Thay đổi |
| --- | --- | --- |
| Bài toán | Người dùng SOC, quy trình dữ liệu, cách đánh giá theo số cảnh báo/ngày | Phát hiện DDoS, quét cổng, dò mật khẩu thay cho lateral movement |
| Phương pháp | Baseline + robust z-score | Baseline lấy từ ngày thứ Hai; thêm entropy cổng đích (quét cổng làm entropy tăng vọt) |
| Chất lượng | Khung 5 bậc xử lý lỗi | Lỗi đã công bố: hơn 20% traffic gốc bị dựng lại hoặc gán nhãn lại (Engelen và cộng sự) |
| Nhược điểm |  | Dữ liệu lab giả lập; dễ bị kéo sang lắp model ML |

## Hỏi thầy và việc tiếp theo

**Vì sao cần:** thầy cần nắm bài toán và hướng làm; những gì nhóm tự kiểm tra và tự quyết được thì không hỏi.

Thầy không yêu cầu proposal, nên hỏi ngắn trên lớp (khoảng 30 giây: bài toán, dữ liệu, mỗi nguồn dùng làm gì) xem hướng này có ổn không. Proposal tiếng Anh để sẵn, gửi khi thầy muốn xem chi tiết. Thầy góp ý gì thì xử lý theo góp ý đó.

Việc tiếp theo:

- [x] TV1 tải LANL, chạy `lanl_check.py` (quick → convert → full), ghi kết quả vào nhật ký vòng lặp (xong 19–21/11, kể cả convert --only proc, lanl\_probe.py, lanl\_followup.py, lanl\_lead\_check.py, lanl\_proc\_check.py)
- [x] TV1 tạo repo git chung [lanl-lateral-movement](https://github.com/Nov17th/lanl-lateral-movement): 4 script, các báo cáo kiểm tra, README, CONTRIBUTING (xong 20/11)
- [ ] Họp nhóm: trình bày plan và kết quả kiểm tra dữ liệu, nhận vai TV1–TV6; chọn máy giữ kho HDFS; đổi các giai đoạn thành ngày cụ thể theo hạn nộp
- [ ] TV1 soạn bảng thuật ngữ cho cả nhóm
- [ ] TV1 sửa proposal theo góp ý của nhóm (bản nháp đã có); hỏi thầy trên lớp, gửi proposal nếu thầy cần
- [ ] Chốt theo luật chốt

## Nguồn

- Tài liệu môn học: Project Requirements; bài 1, 2.2, 3, 4, 5, 9, 10, 12.
- [LANL – Comprehensive, Multi-Source Cyber-Security Events](https://csr.lanl.gov/data/cyber1/)
- [Bias NTLM, red team nằm trong 30 ngày đầu (arXiv 2504.13527)](https://arxiv.org/pdf/2504.13527)
- [Red team xuất phát từ 4 máy (Bai et al., LCN 2019)](https://rboutaba.cs.uwaterloo.ca/Papers/Conferences/2019/BaiLCN19.pdf)
- [Mô tả LANL trên COMIDDS: nhãn chưa đầy đủ](https://fkie-cad.github.io/COMIDDS/content/datasets/comp_multi_source_cybersec_events)
- [CIC-IDS2017 (UNB)](https://www.unb.ca/cic/datasets/ids-2017.html)
- [Engelen et al. – Troubleshooting an Intrusion Detection Dataset: the CICIDS2017 Case Study](https://lirias.kuleuven.be/retrieve/713070)
- [VNDirect, PVOIL bị ransomware (Việt Nam News)](https://vietnamnews.vn/economy/business-beat/1653448/enhancing-network-security-critical-to-defend-against-attacks.html)
- [Vietnam Post bị ransomware (VOV)](https://english.vov.vn/en/society/ransomware-attack-partially-interrupts-vietnam-post-operations-post1099425.vov)
- [Sophos: RDP trong 95% vụ nửa đầu 2023 (TechTarget)](https://www.techtarget.com/cybersecurity/news/366549552/Sophos-RDP-played-a-part-in-95-of-attacks-in-H1-2023)
- [Sophos Active Adversary Report 2025: credential bị lộ](https://www.cisocommunity.nl/app.php/theme/cybersecurity-innovation-technology/news/213-compromised-credentials-remain-leading-cause-of-breaches)
- [Microsoft Sentinel UEBA](https://learn.microsoft.com/en-in/azUre/sentinel/identify-threats-with-entity-behavior-analytics)
- [UEBA: Anomalous First-Time Device Logon](https://techcommunity.microsoft.com/blog/MicrosoftSentinelBlog/ueba-solution-power-boost-practical-tools-for-anomaly-detection/4488277)
- [UEBA cần 14–21 ngày học baseline](https://oneuptime.com/blog/post/2026-02-16-how-to-set-up-microsoft-sentinel-incident-investigation-with-entity-behavior-analytics-ueba/view)
- [DuckDB community extension hdfs](https://duckdb.org/community_extensions/extensions/hdfs)