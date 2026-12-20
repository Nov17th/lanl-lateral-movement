# README — Viết báo cáo (giai đoạn ghép bài)

Khung báo cáo ở **[link khung báo cáo]**. Mọi người sửa **thẳng vào mục của mình**.

- Dưới mỗi tiêu đề có comment gợi ý mục đó nên nói gì. Thấy cần khác thì cứ viết theo cách của các bạn.
- **Chữ đỏ** trong PDF là phần còn trống.
- Hà = người ghép bài.

---

## 1. Ai viết gì

**Mạnh**
- 3.1 (đặt link repo ở mục này)
- 3.2
- đoạn bảng tra port và logon type ở 3.4
- 3.7 và 4.1
- view V1 và V9

**Dũng**
- bảng vấn đề dữ liệu ở 2.6
- 3.3
- 3.4
- 3.5 và 3.6
- 4.3 (checklist đánh số C1 → C8)
- 4.5
- view V8
- phụ lục A và B

**Hưng**
- 4.2
- đoạn luật hạ trọng số ở 4.3
- 4.4
- view V3 và V7

**Minh**
- đoạn hoạt động ngoài giờ ở 4.2
- view V2, phần profile của V4

**Đạt**
- đoạn proc ở 3.4
- phần Isolation Forest ở 4.4 và V7
- tab process của V4
- view V6

**Hà**
- chương 1 và 2
- đoạn Parquet ở 3.2
- 4.6 và 4.7
- 5.1 → 5.3, view V5, mục 5.5
- kết luận và tóm tắt
- ghép cả bài

---

## 2. Mục nhiều người viết

Cách làm: **người dựng mục** viết khung và phần chính; **người khác** viết đoạn của mình vào đúng chỗ comment chỉ; người dựng đọc lại cho liền mạch.

| Mục | Người dựng | Ai viết thêm (đoạn gì) |
|-----|-----------|------------------------|
| 2.6 | Hà | Dũng — bảng vấn đề dữ liệu |
| 3.2 | Mạnh | Hà — đoạn Parquet |
| 3.4 | Dũng | Mạnh — bảng tra port & logon type · Đạt — đoạn proc |
| 4.2 | Hưng | Minh — đoạn hoạt động ngoài giờ |
| 4.3 | Dũng | Hưng — đoạn luật hạ trọng số (Dũng giữ checklist C1–C8) |
| 4.4 | Hưng | Đạt — phần Isolation Forest |
| V4 | Minh | Minh — profile · Đạt — tab process |
| V7 | Hưng | Đạt — phần Isolation Forest |
| 5.2 · 5.3 · 5.5.1 | Hà | — |

---

## 3. Ngoài ra
- Dũng: ghi các phát hiện review về C17693 thành comment ở mục 5.5.1 để sau ghép.
- Minh: ghi các quy tắc trong dashboard/style.py kèm lý do thành comment ở mục 5.2; ảnh chụp cho 5.3 và kịch bản C17693 thì để vào thư mục Figure/, comment chỗ đặt ảnh ở mục tương ứng. Ảnh chụp sau khi merge xong.

---

## 4. View — ai dựng, ai viết

| View | Người phụ trách |
|------|-----------------|
| V1 | Mạnh |
| V2 | Minh |
| V3 | Hưng |
| V4 | Minh dựng (profile: Minh · tab process: Đạt) |
| V5 | Hà |
| V6 | Đạt |
| V7 | Hưng dựng (phần Isolation Forest: Đạt) |
| V8 | Dũng |
| V9 | Mạnh |

---

## 5. Quy ước chung (cần thống nhất)

1. **Số liệu gõ thẳng vào câu.** File nguồn để trong comment ngay cạnh, ghi đường dẫn theo repo hoặc dạng `<LANL_OUT>/...`. Số nào dùng ở nhiều chỗ thì dùng macro trong `numbers.tex`.
2. **Không nhắc đề bài hay theme, không viết hướng phát triển.** Giới hạn viết ngay cạnh kết quả của nó.
3. **Bảng câu hỏi ở chương 1 và khung use case của các view đã chốt.** Thấy không khớp thì nhắn Hà.
4. **Chương 5 là trọng tâm → viết kỹ; chương 4 → viết gọn.** Mục view có thể theo thứ tự gợi ý ở đầu chương 5; view nào hợp cách khác thì cứ viết theo cách đó.
5. **Cần ví dụ thì dùng host C17693** cho cả bài liền mạch.
6. **Ảnh chụp view:** để merge xong mới chụp. Trong lúc chờ, chỗ cần hình thì để comment `% fig: ...`.
