# Mấy vấn đề cần thống nhất cho dashboard

Các link code bên dưới trỏ đúng commit trên GitHub ngày 15/12/2026, nên số dòng không bị lệch khi nhánh đổi.

## 1. Dashboard chắc nên mô phỏng real-time: có một mốc "now" chung, và analyst trực ca chỉ nhìn được những gì đã xảy ra từ "now" trở về trước

**Vì sao**

- Dashboard là cho analyst trực ca. Tức là tại một thời điểm, người ta nhìn dashboard rồi quyết định kiểm tra hay cô lập máy nào, và các view là để trả lời, hỗ trợ cho quyết định đó.
- Nếu chỉ hiển thị cả 58 ngày kiểu tổng kết sau sự việc, thì view nào cũng "biết trước" chuyện chưa xảy ra: cây có cả máy bị chạm sau đó, hồ sơ có cả các ngày sau, điểm dùng cả các giờ sau. Nhìn thì đầy đủ, nhưng đó không phải thứ analyst có trong tay lúc phải quyết định.
- Nên chắc chọn một mốc "now" (ngày, giờ đang trực) rồi mọi thứ chỉ tính tới đó. Mà đã thế thì cảnh báo cũng phải có sớm: muộn quá thì lan đi xa rồi, không còn mấy tác dụng với user mình đang target.
- Ví dụ C17693 có bước red team đầu tiên lúc day 2 17:54. Có cảnh báo lúc 18:00 thì cây lan mới có 3 máy. Đợi tới nửa đêm thì cây đã 19 máy, và 3 máy trong đó đã lan tiếp.

**Nếu thế thì cần**

- Một mốc "now" chung cho mọi view. Mình có viết tạm [`dashboard/clock.py`](https://github.com/Nov17th/lanl-lateral-movement/blob/6cec892943b368199866836de5c7d9e3cc029259/dashboard/clock.py) trên nhánh `hacm/q4-spread`: khung gọi `clock.sidebar()` để vẽ nó một lần ở thanh bên (chọn ngày, giờ, cho chạy), view nào cũng lấy mốc bằng `clock.ensure()`. Mọi người xem có ổn không nhé.
- Các view dùng khi điều tra (V2 đến V6) chỉ lấy dữ liệu tới "now".
- Điểm bất thường (score) của mỗi giờ chỉ so với quá khứ, và chấm xong ngay khi giờ đó hết. Cảnh báo có từ lúc hết giờ đầu tiên vượt ngưỡng. Ngưỡng nên đặt trước theo số cảnh báo mỗi ngày mà ca trực xem kịp (V7), chứ không xếp hạng trong ngày, vì muốn xếp hạng thì phải đợi hết ngày.
- Các view tổng quan và đánh giá (V1, V7, V8, V9) thì nhìn cả giai đoạn là đúng việc của chúng, không cần theo "now".

**Chỗ đang thấy**

- **V3:** `s_peer` xếp hạng mỗi giờ trong số mọi giờ của cùng ngày, kể cả những giờ chưa tới ([`score_anomalies.py`](https://github.com/Nov17th/lanl-lateral-movement/blob/57d5308e0aea819534c9384186660bcd34b31d8c/analysis/score_anomalies.py#L83-L88)). Hàng đợi thì gộp theo tài khoản–ngày, lấy giờ cao nhất của ngày ([dòng 223](https://github.com/Nov17th/lanl-lateral-movement/blob/57d5308e0aea819534c9384186660bcd34b31d8c/analysis/score_anomalies.py#L223)), rồi xếp hạng trên cả khoảng ngày được chọn ([`alert_queue.py`](https://github.com/Nov17th/lanl-lateral-movement/blob/57d5308e0aea819534c9384186660bcd34b31d8c/dashboard/views/alert_queue.py#L122-L139)). Các bước này đều phải đợi hết ngày mới có. Chắc nên cho peer rank so với các giờ của 7 ngày trước (đúng cửa sổ z-score đang dùng), và mỗi dòng trong hàng đợi hiện ngay khi giờ đầu tiên vượt ngưỡng kết thúc.
- **V2, V4:** khoảng ngày mặc định là 1–58 ([`activity_heatmap.py`](https://github.com/Nov17th/lanl-lateral-movement/blob/3f6a0188b726594b47aea40630db6ebf791bb8de/dashboard/views/activity_heatmap.py#L28), [`entity_profile.py`](https://github.com/Nov17th/lanl-lateral-movement/blob/3f6a0188b726594b47aea40630db6ebf791bb8de/dashboard/views/entity_profile.py#L30)), nên mở từ một cảnh báo ngày 2 vẫn thấy các ngày sau.
- **V6:** cây cho xem tới 24 h, 3 ngày, 7 ngày hoặc hết ngày 58 sau gốc ([`host_groups.py`](https://github.com/Nov17th/lanl-lateral-movement/blob/c0faa4fe5eddc403c7529c2b00582522c58f76d9/dashboard/views/host_groups.py#L23)). Nhóm máy thì dựng từ cả 58 ngày ([`machine_groups.py`](https://github.com/Nov17th/lanl-lateral-movement/blob/c0faa4fe5eddc403c7529c2b00582522c58f76d9/analysis/machine_groups.py#L45)); cái này nếu coi như danh mục máy có sẵn thì chắc vẫn ổn, chỉ cần ghi rõ.
- **V5 của mình:** trên nhánh hiện cũng đang chiếu cả đợt lan, mình đang sửa lại theo hướng này.

## 2. Mọi quyết định lẫn tham số chọn từ lập luận về bài toán, còn nhãn red team của data chỉ để đánh giá

**Vì sao**

Bài toán là phát hiện lateral movement cho SOC nói chung, còn bộ LANL chỉ là minh họa với một đợt red team. Nếu tinh chỉnh mọi thứ cho khớp nhãn của bộ này mà không giải thích được căn cứ theo bài toán thì cảm giác không ổn: sang mạng khác hay đợt tấn công khác chưa chắc còn đúng. Lấy chính nhãn đó để báo kết quả thì số đẹp mà không chứng minh được gì.

**Nên là nếu thế thì cần**

Mỗi tham số có căn cứ đặt trước, từ một trong ba nguồn:

- mô hình của bài toán;
- nghiệp vụ SOC (ví dụ số cảnh báo mỗi ngày ca trực xem kịp);
- dữ liệu nhưng không dùng nhãn (ví dụ nhịp ngày của mạng ở Q1).

Nhãn chỉ dùng sau đó, để đo và kiểm xem kết quả có nhạy với tham số không. Chỗ nào lỡ chọn theo nhãn thì ghi rõ ra.

**Chỗ đang thấy**

- Ban đầu prototype [`checks/lanl_spread_check.py`](https://github.com/Nov17th/lanl-lateral-movement/blob/0abb0875c707d94e6563326122dd66668c282ad6/checks/lanl_spread_check.py#L24-L31) của mình có nhìn lùi 9 h, đọc từ nhãn của C17693 (bước đi đầu sớm hơn nhãn đầu tiên 8 h 45). Con số này thực tế chỉ để kiểm xem có cần nhìn lùi không. Câu trả lời là có, vì bước bị báo thường không phải bước đi đầu tiên từ máy đó. Nhưng nó không phải để quyết định lùi bao xa.
- Cơ mà hình như V6 đang dùng lại con số này ([`LOOKBACK_S` trong `dashboard/group_data.py`](https://github.com/Nov17th/lanl-lateral-movement/blob/c0faa4fe5eddc403c7529c2b00582522c58f76d9/dashboard/group_data.py#L23)).
- Mình nghĩ nên lấy theo lập luận, ví dụ lùi 24 h, bằng đúng cửa sổ lan:
  - Cửa sổ lan 24 h là một chu kỳ nhịp ngày của mạng (Q1). Người vận hành làm việc theo ngày, nên một máy vừa bị chạm coi như còn lan tiếp được trong một ngày.
  - Vậy nếu máy bị báo cũng là máy bị chạm trong một đợt lan, thì nó bị chạm muộn nhất 24 h trước bước bị báo. Mọi bước đi ra từ nó trong cùng đợt đều nằm trong 24 h đó.
  - Như vậy không phải thêm tham số mới nào.

## 3. Mấy cái khái niệm, cách tính chắc cũng cần thống nhất lại

**Vì sao**

Mỗi view tự tính sẽ lệch nhau. Analyst đi từ view này sang view khác với cùng một cảnh báo thì phải thấy cùng máy, cùng số.

**Nếu thế thì cần**

Mỗi khái niệm có một định nghĩa ghi trong docs và một chỗ tính dùng chung. Có hai khái niệm đang dùng ở nhiều view:

- **Cạnh mới:** trên main, [`docs/data_dictionary.md`](https://github.com/Nov17th/lanl-lateral-movement/blob/0abb0875c707d94e6563326122dd66668c282ad6/docs/data_dictionary.md#L138) đang ghi là lần đầu user đăng nhập vào máy đó từ bất kỳ đâu, tính trên mọi dòng, kể cả đăng nhập tại chỗ. Mình nghĩ nên là lần đầu đăng nhập từ xa (chỉ các dòng `NOT is_local`), vì:
  - Lateral movement là đăng nhập từ xa. Một người ngồi tại máy của họ không nên làm lần đăng nhập từ xa đầu tiên vào máy đó mất chữ "mới".
  - Data dictionary cũng đã ghi để `is_local` ra ngoài các số đếm lateral movement.
  - Feature của V3 vốn đã chỉ tính đăng nhập từ xa.

  Mình đã sửa docs theo vậy trên nhánh `hacm/q4-spread` (commit [`c14fdd9`](https://github.com/Nov17th/lanl-lateral-movement/commit/c14fdd9c00daf707d22874cb37fed542142b51e9)).
- **Cây lan (Q4):** mình đề xuất thế này:
  - Bước 1 là mọi lần đăng nhập từ xa từ máy bị báo (hoặc bằng tài khoản bị báo).
  - Từ bước 2 chỉ đi theo cạnh mới, trong 24 h sau khi máy nguồn bị chạm.
  - Mỗi máy chỉ tính lần bị chạm sớm nhất.

  Bước 2 chỉ đi theo cạnh mới vì người dùng thường của máy trung gian vẫn đăng nhập đi nơi khác hằng ngày. Còn cạnh mới chỉ chiếm 0,14% số lần đăng nhập từ xa (138.909 trên 100,9 triệu), nên bám dấu hiệu lan hơn. Code ở [`analysis/spread.py`](https://github.com/Nov17th/lanl-lateral-movement/blob/817c61f500e2aae6d3b9d187626fc4e72b823aa9/analysis/spread.py) trên nhánh `hacm/q4-spread`. Mọi người xem định nghĩa này ổn không. Nếu ổn thì view nào cần cây thì dùng chung, cần thêm đầu ra gì thì mình sửa trong đó.

**Chỗ đang thấy**

- **V4:** "first observed" ([`dashboard/lanl_data.py`](https://github.com/Nov17th/lanl-lateral-movement/blob/3f6a0188b726594b47aea40630db6ebf791bb8de/dashboard/lanl_data.py#L83-L85)) đang tính trên mọi dòng, tức theo định nghĩa cạnh mới cũ.
- **V6:** dựng cây bằng biến thể "2 hops, 24 h" trong prototype của mình, nên từ bước 2 lấy mọi lần đăng nhập. Với cảnh báo trên tài khoản thì V6 lấy máy mà tài khoản đó dùng nhiều nhất trong giờ làm gốc ([`group_data.py`](https://github.com/Nov17th/lanl-lateral-movement/blob/c0faa4fe5eddc403c7529c2b00582522c58f76d9/dashboard/group_data.py#L114-L132)). Như vậy cây bỏ qua các lần tài khoản đăng nhập từ máy khác, mà lại tính thêm các tài khoản khác dùng chung máy đó.

## 4. Đánh giá chắc cũng nên đo đúng cái analyst nhận được

**Vì sao**

Theo bài toán, độ trễ là từ lúc red team bắt đầu trên một tài khoản tới lúc analyst thật sự có cảnh báo về tài khoản đó. "Bắt được" là có cảnh báo về chính hoạt động đó.

**Nếu thế thì cần**

- Nếu chấm theo giờ như vấn đề 1 thì cảnh báo có lúc hết giờ được chấm; còn xếp hạng theo cả ngày như hiện tại thì phải tới nửa đêm. Nên bắt được trong cùng giờ thì vẫn trễ từ vài phút tới gần 1 h, chứ không phải 0 h. Ví dụ C17693 bắt đầu lúc 17:54, nếu cảnh báo có lúc 18:00 thì trễ 6 phút.
- Cảnh báo của những giờ trước khi red team bắt đầu thì chưa phải là bắt được hoạt động đó, vì lúc ấy theo nhãn chưa có gì để thấy. Nên chắc không tính là trễ 0 h, và cũng không tính vào tỉ lệ bắt được.
- Có điều nhãn không ghi hết mọi việc red team làm, nên vài cảnh báo sớm có thể là bắt được thật mà mình không kiểm được. Chắc nên đếm riêng có bao nhiêu trường hợp như vậy để người đọc thấy.

**Chỗ đang thấy**

- [`compute_latency_hours`](https://github.com/Nov17th/lanl-lateral-movement/blob/57d5308e0aea819534c9384186660bcd34b31d8c/analysis/evaluate_q6.py#L83-L120) (`analysis/evaluate_q6.py`) lấy hiệu số giờ, nên bắt được trong cùng giờ thì tính là 0 h. Nó cũng gán 0 h khi tài khoản có cảnh báo sớm hơn giờ red team đầu tiên trong ngày.
- Tỉ lệ bắt được theo tài khoản–ngày dựa trên giờ cao nhất của ngày ([`score_anomalies.py`](https://github.com/Nov17th/lanl-lateral-movement/blob/57d5308e0aea819534c9384186660bcd34b31d8c/analysis/score_anomalies.py#L223)), nên vẫn có thể tính là bắt được dù mọi giờ vượt ngưỡng đều nằm trước lúc red team bắt đầu.
- Hưng có lý do gì cho cách tính hiện tại thì bổ sung giúp mình nhé.

---

Mọi người nhiều việc nên không cần gấp đâu, cố gắng được lúc nào thì làm lúc đó, xong thì báo mình để xem rồi merge nhé.
