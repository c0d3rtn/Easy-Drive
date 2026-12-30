# EasyDrive

Ứng dụng Windows để **sao chép file, thư mục Google Drive được chia sẻ công khai vào Drive của bạn**, tải từ Drive về máy
và tải từ máy lên Drive. Giao diện có hai chế độ sáng và tối.

- [Hướng dẫn sử dụng](#hướng-dẫn-sử-dụng)
- [Hướng dẫn build](#hướng-dẫn-build)

---

## Hướng dẫn sử dụng

### 1. Yêu cầu

- Windows 10 hoặc 11.
- Một tài khoản Google.
- Một OAuth client của Google (miễn phí, tạo một lần theo bước 3).

### 2. Mở ứng dụng

Chạy `EasyDrive.exe`, không cần cài Python. Nên đặt file trong một thư mục riêng mà bạn có quyền ghi, vì ứng dụng lưu dữ
liệu vào thư mục `data\` ngay cạnh nó.

Nếu chạy từ mã nguồn, bấm đúp `run.bat` (cần Python 3.10 trở lên). Lần chạy đầu sẽ tự cài thư viện.

### 3. Thiết lập đăng nhập Google (làm một lần)

Google yêu cầu mỗi ứng dụng có một OAuth client. EasyDrive không kèm sẵn, bạn tự tạo:

1. Vào [Google Cloud Console](https://console.cloud.google.com/apis/credentials), tạo một project.
2. Bật **Google Drive API**.
3. Cấu hình **OAuth consent screen**. Khi ứng dụng còn ở chế độ *Testing*, thêm email của bạn vào **Test users**.
4. Chọn **Credentials → Create credentials → OAuth client ID**, loại **Desktop app**, rồi tải file JSON về.

### 4. Thêm tài khoản

1. Mở **Settings → Google accounts → Add account**.
2. Lần đầu, ứng dụng hỏi OAuth client: chọn **Use JSON file…** hoặc dán Client ID và Client secret.
3. Trình duyệt mở ra, bạn đăng nhập và cấp quyền.

Có thể thêm nhiều tài khoản và chọn một tài khoản mặc định. Mật khẩu chỉ nhập trên trang của Google. Token đăng nhập được
mã hoá bằng Windows DPAPI.

### 5. Sao chép từ link chia sẻ

1. Mở **Transfer** (hoặc dùng ô **Quick Transfer** ở Home).
2. Dán link Google Drive và bấm **Analyze**.
3. Chọn file, thư mục cần lấy.
4. Chọn tài khoản và thư mục đích.
5. Bấm **Start transfer**.

Ứng dụng ưu tiên sao chép trực tiếp trên máy chủ Google (dữ liệu không đi qua máy bạn). Nếu không được, ứng dụng tự
chuyển sang truyền qua máy bạn.

### 6. Tải về và tải lên

| Mục | Cách dùng |
| --- | --- |
| **Download** | Dán link, bấm **Analyze**, chọn file, chọn thư mục trên máy, bấm **Start download**. |
| **Upload** | Bấm **Add files…** / **Add folder…** hoặc kéo thả vào cửa sổ, chọn nơi lưu trên Drive, bấm **Start upload**. |

### 7. Theo dõi tiến trình

- **Home** hiển thị các lượt đang chạy: tạm dừng, tiếp tục, huỷ, thử lại.
- **History** lưu các lượt đã xong, lỗi hoặc bị huỷ.
- Lượt bị gián đoạn (tắt máy, mất mạng) có thể chạy tiếp ở lần mở sau.

### 8. Cài đặt

Trong **Settings** có: giao diện sáng/tối, tài khoản và thư mục mặc định, số file truyền cùng lúc, khởi động cùng
Windows, tự chạy tiếp lượt dang dở và xuất log. Mục **Advanced settings** có số lần thử lại, cách truyền, kích thước
chunk, thư mục tạm và Rclone.

**Rclone (không bắt buộc):** giúp tải lên nhanh hơn với cây thư mục rất lớn. Đặt `rclone.exe` cạnh `EasyDrive.exe`, rồi
bật **Use Rclone for uploads from this PC**.

### 9. Phím tắt

| Phím | Chức năng |
| --- | --- |
| `Ctrl+1` … `Ctrl+6` | Chuyển mục |
| `Ctrl+N` | Lượt truyền mới |
| `Ctrl+L` | Đưa con trỏ vào ô link |
| `Ctrl+Enter` | Bắt đầu |
| `Esc` | Huỷ phân tích |
| `F5` | Làm mới |
| `Ctrl+B` | Mở hoặc thu gọn thanh bên |

### 10. Giới hạn

- File mà chủ sở hữu đã tắt quyền tải/sao chép sẽ bị bỏ qua.
- File Google Docs, Sheets, Slides chỉ sao chép được trên máy chủ Google, hoặc xuất sang định dạng Office khi tải về
  (Google giới hạn 10 MB).
- Lối tắt (shortcut) trong thư mục chia sẻ được liệt kê nhưng không đi theo.
- Hạn mức tải của Google (bao gồm 750 GB tải lên mỗi ngày) vẫn áp dụng.

### 11. Dữ liệu và bảo mật

Toàn bộ dữ liệu (tài khoản, lịch sử, log, file tạm) nằm trong `data\` cạnh ứng dụng. Nếu thư mục đó không ghi được, ứng
dụng dùng `%APPDATA%\DriveFlow`.

**Không gửi thư mục `data\` cho người khác**, vì trong đó có thông tin đăng nhập và OAuth client của bạn.

---

## Hướng dẫn build

### Yêu cầu

- Windows 10 hoặc 11.
- Python 3.11 (khuyên dùng; 3.10 trở lên vẫn chạy).
- Git.

### Chạy từ mã nguồn

```powershell
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python main.py
```

Có thể khai báo OAuth client qua file `.env` (xem `.env.example`) thay vì nhập trong ứng dụng. Không commit file `.env`.

### Build file `.exe`

```powershell
.\build_windows.bat
```

Script thực hiện lần lượt:

1. Tạo `.venv` (nếu chưa có) và cài thư viện.
2. Kiểm tra mã bằng ruff, mypy và pytest.
3. Tải Rclone từ `downloads.rclone.org` và kiểm tra SHA-256 (nếu lỗi thì bỏ qua).
4. Đóng gói bằng PyInstaller theo `driveflow.spec`.

Kết quả là `dist\EasyDrive.exe`, chạy được trên máy không cài Python. File build không chứa khoá hay token.

### Kiểm thử

```powershell
ruff check .
mypy app
$env:QT_QPA_PLATFORM="offscreen"; python -m pytest -q
```

Chụp ảnh mọi trang ở cả hai giao diện vào `build\screenshots`:

```powershell
python scripts/screenshots.py
```

### Build tự động trên GitHub

Workflow [build-windows.yml](.github/workflows/build-windows.yml) chạy khi push lên `main`, khi tạo tag `v*`, khi mở pull
request hoặc khi chạy tay. File `EasyDrive.exe` nằm trong phần **Artifacts** của lượt chạy (tab **Actions**).

### Cấu trúc mã nguồn

```
main.py          điểm khởi chạy
app/core/        đăng nhập, Drive API, xử lý link, quét thư mục, truyền file, hàng đợi, Rclone
app/database/    mô hình dữ liệu, migration, truy vấn SQLite
app/services/    cài đặt, tác vụ nền, khởi động cùng Windows
app/themes/      màu sắc, giao diện sáng/tối
app/ui/          cửa sổ, trang, hộp thoại, thành phần giao diện
assets/          biểu tượng ứng dụng và icon
scripts/         tải Rclone, tải icon, tạo icon, chụp màn hình
tests/           kiểm thử, kèm Drive API giả lập
```

## Giấy phép thành phần bên thứ ba

Xem [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
