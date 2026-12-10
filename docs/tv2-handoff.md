# Bàn giao TV2 b1: HDFS raw và clean

## Trạng thái

TV2 b1 đã hoàn thành trên kho local, kiểm tra lúc 21:55 ngày 10/12/2026 (+07).

- Cụm local: 1 NameNode, 3 DataNode, replication = 2.
- Raw: 219 file, 11.818.299.458 byte, 1.648.275.307 dòng; giữ nguyên và chỉ đọc.
- Clean auth do TV3 cung cấp: 58 file, 3.979.143.273 byte,
  331.860.902 dòng; nạp riêng vào `/lanl/clean/auth`.
- Đủ 58/58 file clean khớp SHA-256 từ Drive và khi đọc lại từ HDFS.
- Cả raw và clean chỉ đọc; HDFS HEALTHY, không thiếu/hỏng block hoặc thiếu bản sao.
- TV2 b2 đã thử tắt datanode1: raw/clean đều đọc được và khớp checksum;
  cụm đã phục hồi đủ ba DataNode. Xem [báo cáo b2](../reports/hdfs/tv2-b2.md).

Chi tiết và bằng chứng: [báo cáo TV2 b1](../reports/hdfs/tv2-b1.md).
[Báo cáo raw ngày 07/12](../reports/hdfs/phase2.md) giữ lại kết quả của đợt trước.

## Nhóm dùng kho như thế nào

Theo plan, kho chính đặt trên một laptop của TV2. Các thành viên dùng bản Parquet
clean/curated trên máy mình để phát triển; số liệu dùng trong báo cáo và slide
phải chạy lại trên kho chính. Không bắt buộc mỗi người dựng HDFS riêng.

`http://localhost:9870/` mở giao diện trên máy đang chạy cụm. RPC và DataNode
hoạt động trong mạng Docker; địa chỉ này không phải đường truy cập từ máy khác.
Dùng lệnh trong [hướng dẫn HDFS](hdfs.md) để kiểm tra hoặc lấy file từ kho.

| Tầng / nguồn | Đường dẫn trên kho TV2 | Cách sử dụng |
|---|---|---|
| Raw, cả năm nguồn | `/lanl/raw/<source>/day=N/data_0.parquet` | Bản gốc chỉ đọc |
| Clean auth | `/lanl/clean/auth/day=N/data_0.parquet` | Sự kiện thành công của tài khoản người dùng sau xử lý của TV3 |
| Clean flows, dns, proc, redteam | `/lanl/raw/<source>/day=N/data_0.parquet` | TV3 xác nhận clean bằng raw; dùng lại, không tạo bản trùng |
| Curated | Parquet ngoài HDFS, cạnh ứng dụng phân tích/dashboard | TV3 cung cấp riêng |

URI trong mạng Docker bắt đầu bằng `hdfs://namenode:9000`, ví dụ
`hdfs://namenode:9000/lanl/clean/auth/day=1/data_0.parquet`.
Nếu TV6 tạo phiên bản proc đã xử lý khác raw, cần bàn giao đầu ra và script
chạy lại để TV2 nạp thành phiên bản riêng sau này.

## Dữ liệu và bằng chứng bàn giao

- [Drive của nhóm](https://drive.google.com/drive/folders/1gABleeMqshVsCyWX6HdyugsPwcM6rDuk): năm thư mục raw và các tầng do TV3 cung cấp.
- [Clean của TV3](https://drive.google.com/drive/folders/1QiAQFovrH2l3LDBj3sR4fFJTpNN0sm7I): `auth/day=1..58/data_0.parquet`.
- Gói metadata đi kèm: manifest, checksum, biên nhận kiểm tra, kết quả `fsck`,
  báo cáo cụm và ảnh NameNode UI. Xem danh sách trong báo cáo b1.

Giữ dữ liệu ngoài Git:

```text
Project/
  lanl-lateral-movement/       # code và hướng dẫn
  lanl-data/
    raw/                      # bản Parquet raw cục bộ, chỉ đọc
      auth/day=1/data_0.parquet
      flows/
      dns/
      proc/
      redteam/
    clean/                    # bộ đệm tải clean, có thể trống sau nhập
    curated/                  # dữ liệu cho dashboard
    raw-manifest.json
    download-receipts.json
    clean-manifest.json
    clean-import-receipts.json
    hdfs-clean-final-checks.json
```

Trên máy giữ kho, clean được tải theo nhóm nhỏ. Chỉ xóa file tải tạm mới tạo
sau khi kiểm tra thành công, đọc lại toàn bộ file trên HDFS, so sánh SHA-256 và
lưu biên nhận. Vì vậy `lanl-data/clean` có thể trống dù HDFS có đủ clean.
Không xóa dữ liệu raw để lấy chỗ trống. Hai bản sao HDFS nằm trong các Docker
volume có lưu dữ liệu qua lần khởi động lại.

## Tái hiện cụm trên máy khác

1. Lấy nhánh/PR TV2 từ repo nhóm, cài Docker và Python 3.11+.
2. Chuẩn bị raw, manifest và checksum theo cấu trúc trên; lấy clean từ Drive TV3.
3. Tạo `.venv`, cài `requirements.txt`, chép `.env.example` thành `.env` và chỉnh
   đường dẫn theo máy. Tạo cả ba thư mục raw/clean/curated ngoài repo.
4. Chạy `./infra/hdfs up -d --wait --wait-timeout 120`, kiểm tra có ba DataNode.
5. Nạp raw và clean theo [hướng dẫn HDFS](hdfs.md), lưu bằng chứng kiểm tra.

TV3 dùng một thư mục `<out>` chung với `auth/`, `clean/` và `curated/`; TV2 dùng
hai gốc raw/clean tách nhau. Nếu chạy lại pipeline tạo clean/curated, dùng một
thư mục làm việc riêng, không ghi vào bản raw chỉ đọc.

Dự trù dung lượng cho raw cục bộ, hai bản sao HDFS của raw và clean, cùng bộ đệm
tải. Số dung lượng trên UI cộng lặp cùng một ổ đĩa laptop; xem dung lượng trống
thật trên máy. Không chạy `down -v` vì lệnh đó xóa dữ liệu trong Docker volume.

## Tiêu chí xác nhận bàn giao

- Code và hướng dẫn có trên nhánh/PR của repo nhóm; thành viên khác review trước khi vào `main`.
- Người nhận mở được Drive và gói metadata/checksum, ảnh UI.
- Kho chính có ba DataNode sống, replication cấu hình và thực tế bằng 2.
- Raw có 219 file; clean auth có 58 file; tổng byte khớp manifest.
- Tất cả file có bằng chứng đọc lại và so sánh checksum; `fsck` báo HEALTHY.
- Raw và clean chỉ đọc; ánh xạ bốn nguồn clean dùng lại raw được ghi rõ.
- TV2 b2 có bằng chứng riêng về việc đọc qua bản sao khi một DataNode dừng;
  phạm vi thử ngắn, không bao gồm chờ node bị đánh dấu dead và tự tạo lại bản sao.
