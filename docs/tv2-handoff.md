# Bàn giao TV2: HDFS và dữ liệu raw

## Trạng thái

- Đã dựng 1 NameNode và 3 DataNode, replication = 2.
- Đã nạp 219 file Parquet thuộc auth, flows, dns, proc và redteam vào `/lanl/raw`.
- Tổng dữ liệu: 11.818.299.458 byte; 1.648.275.307 dòng theo metadata Parquet.
- Đã đọc lại đủ 219 file từ HDFS; SHA-256 khớp bản tải về.
- HDFS HEALTHY; không có block thiếu, hỏng hoặc thiếu bản sao.
- Raw chỉ đọc; `/lanl/clean` đang trống, chờ TV3 b1.
- Bài thử tắt một DataNode thuộc TV2 b2 và chưa thực hiện.

Chi tiết: [báo cáo kiểm tra](../reports/hdfs/phase2.md).

## Nhóm dùng kho như thế nào

Theo plan, kho chính đặt trên một laptop của TV2. Các thành viên dùng bản Parquet
clean/curated trên máy mình để phát triển; số liệu dùng trong báo cáo và slide
phải chạy lại trên kho chính. Không bắt buộc mỗi người dựng HDFS riêng.

TV6 có thể làm sạch proc trên máy mình rồi chuyển đầu ra và script chạy lại cho
TV2 để nạp vào kho. Khi có clean từ TV3, TV2 bổ sung riêng vào `/lanl/clean`;
không thay thế dữ liệu raw.

`http://localhost:9870/` mở giao diện trên máy đang chạy cụm. Link này không cho
phép máy khác truy cập từ xa. RPC và DataNode chỉ hoạt động trong mạng Docker.

## Vị trí dữ liệu

[Thư mục dữ liệu trên Drive](https://drive.google.com/drive/folders/1gABleeMqshVsCyWX6HdyugsPwcM6rDuk)
đã có đủ năm thư mục nguồn. Giữ cấu trúc `source/day=N/data_0.parquet` khi chép
về máy, và đặt dữ liệu ngoài repo Git:

```text
Project/
  lanl-lateral-movement/     # code trên GitHub
  lanl-data/
    raw/
      auth/day=1/data_0.parquet
      flows/
      dns/
      proc/
      redteam/
    clean/                  # chờ TV3
    curated/                # dữ liệu cho dashboard
    raw-manifest.json       # metadata đối chiếu do TV2 cung cấp
    download-receipts.json  # SHA-256 của bản tải về do TV2 cung cấp
```

Các file metadata/checksum và bằng chứng kiểm tra được bàn giao kèm riêng với dữ
liệu, ngoài Git. Không dùng file URL tải xuống có hạn thay cho link Drive lâu dài.

## Nếu cần tái hiện cụm trên máy khác

1. Lấy nhánh/PR TV2 từ repo nhóm và cài Docker cùng Python 3.11+.
2. Chuẩn bị dữ liệu và hai file metadata như cấu trúc trên.
3. Tạo `.venv`, cài `requirements.txt`, chép `.env.example` thành `.env` và chỉnh
   đường dẫn theo máy. `.env` và `.venv` không đưa lên Git.
4. Chạy từ thư mục gốc repo:

```bash
./infra/hdfs up -d --wait --wait-timeout 120
./infra/hdfs exec -T namenode hdfs dfsadmin -report
```

5. Nạp và kiểm tra raw bằng lệnh trong [hướng dẫn HDFS](hdfs.md).

Xem [hướng dẫn môi trường](tv2-setup.md) để chuẩn bị Python/Docker. Cần dự trù
ổ đĩa cho cả bản Parquet cục bộ và hai bản sao HDFS. Số dung lượng trong UI cộng
lặp filesystem của các node trên cùng laptop; dùng `df -h` để xem ổ trống thật.

## Tiêu chí xác nhận bàn giao

- Code và hướng dẫn có trên nhánh/PR của repo nhóm.
- Người nhận mở được thư mục dữ liệu và lấy được metadata/checksum cần thiết.
- Trên máy giữ kho, `dfsadmin -report` có 3 DataNode sống; replication là 2.
- `/lanl/raw` có 219 file; các bằng chứng kiểm tra đọc lại đã được cung cấp.
- Ghi rõ phần clean còn chờ TV3; không ghi TV2 b1 hoàn thành toàn bộ trước khi nạp clean.
