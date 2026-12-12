# Số Hóa Hồ Sơ Tool

Công cụ hỗ trợ tự động bấm nút Lưu máy scan, tạo thư mục theo mã hồ sơ, gom file ảnh/PDF và thống kê năng suất + thu nhập.

## Cấu trúc thư mục

```text
soHoaTool/
├── dist/
│   ├── sohoa_tool_v3.exe  # Bản v3 (Rust): Luồng cố định (→ Enter + 1 nút Lưu)
│   └── sohoa_tool_v4.exe  # Bản v4 (Rust): Tự học luồng thao tác (phím + click), tự chờ cửa sổ mới, nút Tự hủy
├── v1-python-simple/      # v1 (Python): Luồng đơn giản 1 cấp thư mục, 1 phím tắt
├── v2-python/             # v2 (Python): Luồng 2 cấp thư mục, 2 phím tắt, nhận diện ảnh nút Lưu, thống kê
├── v3-rust/               # v3 (Rust): Toàn bộ tính năng v2 viết lại bằng Rust Win32 thuần (siêu nhẹ)
└── v4-rust/               # v4 (Rust): Tự học luồng thao tác 1 lần, xem/xóa bước thừa, chạy thử, nút Tự hủy
```

## Cách dùng nhanh (máy cơ quan không có mạng)

1. Copy file `dist/sohoa_tool.exe` qua USB sang máy cơ quan.
2. Bấm chạy trực tiếp `sohoa_tool.exe` (không cần Python, không cần cài thư viện).
3. Chọn thư mục làm việc → bấm **Học nút Lưu (3s)** hoặc **Chọn ảnh...** → bấm **Bật lắng nghe**.
   - `Ctrl`: tiếp tục mã hồ sơ hiện tại (nhảy thẳng vào ô Tên thư mục con).
   - `F3`: nhập mã hồ sơ mới (gõ đủ 5 số tự nhảy xuống Tên thư mục con → `Enter`).

## Build lại bản Rust (`v3-rust`)

```powershell
cargo build --release --manifest-path v3-rust\Cargo.toml
Copy-Item v3-rust\target\release\sohoa_tool.exe dist\sohoa_tool.exe -Force
```
