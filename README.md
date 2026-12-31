# AI Film

Tool chạy trên máy Windows, gửi tài liệu dự án tới ChatGPT qua Codex bằng gói ChatGPT của bạn, rồi lưu kết quả đúng folder. Không dùng API key. Có đủ 4 bước: MP01 kế hoạch, MP02 ảnh khóa, MP03 ảnh phân cảnh, MP04 prompt video.

1. Bấm đúp `Mo tool.bat`. Lần đầu tool tự cài thư viện, cần có mạng, Python 3 và Node.js.
2. Lần đầu, chạy `Dang nhap ChatGPT.bat` để đăng nhập. Vào **Cài đặt**, kiểm tra các folder rồi bấm **Lưu cài đặt**.
3. Về màn theo dõi, tick file muốn gửi rồi bấm **Bắt đầu bước 1**.
4. Có đủ 3 file kế hoạch thì bấm **Bắt đầu bước 2**. Tool tạo lần lượt từng ảnh khóa vào `02_LOCKS`. Muốn tạo lại ảnh nào thì xóa file đó rồi bấm **Tiếp tục**.
5. Bước 3 và 4 chạy tương tự. Trong **Cài đặt > Cách chạy**, chọn **Duyệt từng bước** (dừng sau mỗi bước) hoặc **Tự động từ bước 1 đến bước 4**.
6. Bước bị lỗi: bấm **Bỏ qua**, tự lưu file đúng tên vào folder của bước đó. Muốn thay file thì bấm **Dừng**, lưu đè, rồi bấm **Tiếp tục**.

Thông tin đăng nhập nằm trong folder `home`, đừng gửi folder này cho người khác. Cài đặt và tiến độ nằm trong `data`.

Chạy thử không tốn hạn mức: `.venv\Scripts\python -m pip install pytest`, sau đó `.venv\Scripts\python -m pytest tests`.
