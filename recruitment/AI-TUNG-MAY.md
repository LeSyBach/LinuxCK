# Chọn AI trên từng máy

Hai image trên Docker Hub dùng cho Ubuntu Server `linux/amd64`. Máy 1 dùng `bachcp10/linuxck-jobs-server:0.1.0-rc.3`. Ba máy còn lại dùng chung `bachcp10/linuxck-jobs-worker:0.1.0-rc.2`.

## Cấu hình trên từng VM

Chọn một dòng `AI_MODE` trong `.env` của chính máy đó. Mỗi máy phải chọn **`local`** hoặc **`api`**. Thêm `COMPOSE_PROFILES=${AI_MODE}` để Compose tự bật Ollama khi chọn Local. Các bộ cài mới đã có sẵn dòng này.

| Giá trị | Cách máy đó phân loại |
| --- | --- |
| `AI_MODE=local` | Gọi Ollama trên chính VM. |
| `AI_MODE=api` | Gọi API bằng khóa đặt trên VM đó. |

Ví dụ máy 1 và máy 3 dùng Local, máy 2 và máy 4 dùng API. Cả bốn tiến trình AI nhận tin từ chung một hàng đợi RabbitMQ. Máy nào rảnh có thể lấy việc tiếp theo. Máy 1 lưu kết quả và gửi Telegram, ba worker tiếp tục quét các nguồn được phân công. Khi một máy AI dừng, những máy còn lại tiếp tục nhận việc.

### Máy dùng Local

```dotenv
AI_MODE=local
COMPOSE_PROFILES=${AI_MODE}
```

Trong thư mục Compose của máy đó, tải model một lần rồi bật các dịch vụ.

```bash
docker compose up -d --wait ollama
docker compose exec -T ollama ollama pull qwen3-embedding:0.6b
docker compose up -d
```

### Máy dùng API

Nếu máy đang chạy Ollama, chạy `docker compose stop ollama` trước khi đổi `.env`. Điền khóa API ngay trên VM sử dụng nó.

```dotenv
AI_MODE=api
COMPOSE_PROFILES=${AI_MODE}
AI_API_BASE_URL=https://openrouter.ai/api/v1
AI_API_PROTOCOL=chat
AI_API_MODEL=openai/gpt-4.1-nano
AI_API_KEY=
```

Chạy `docker compose up -d` để áp dụng. Với bản cài tại chỗ, thêm `--no-build` nếu Compose cũ còn khai báo build. Các lần khởi động sau dùng `docker compose start` trên từng máy.

## Nâng cấp các VM đang chạy

Cập nhật máy 1 trước, rồi cập nhật máy 2–4. Khởi động máy 1 bằng image mới để nó phân phối việc qua RabbitMQ trong cả hai chế độ. Máy 1 vẫn nhận được kết quả Local từ worker phiên bản trước trong lúc nâng cấp.

Trên **máy 1**, dùng thư mục server và image sau.

```bash
cd ~/linuxck-server
image=bachcp10/linuxck-jobs-server:0.1.0-rc.3
```

Trên **máy 2–4**, dùng thư mục worker và chung image sau.

```bash
cd ~/linuxck-worker
image=bachcp10/linuxck-jobs-worker:0.1.0-rc.2
```

Sau khi chọn đúng thư mục và image, tải image rồi tạo lớp cấu hình AI ngay trong thư mục đó.

```bash
docker pull "$image" &&
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD:/setup" "$image" python -m recruitment.install "$image" --ai-overlay
```
Bộ cài ghi `compose.ai.yaml`. Thêm `:compose.ai.yaml` vào cuối giá trị `COMPOSE_FILE` trong `.env` để nó đọc sau lớp tuyển dụng hiện có. Nếu đang dùng cặp mặc định `compose.yaml` và `compose.override.yaml`, thêm `COMPOSE_FILE=compose.yaml:compose.override.yaml:compose.ai.yaml`. Sau đó chọn chế độ trên từng máy và thực hiện bước Local hoặc API ở trên.

```bash
docker compose config --quiet
docker compose ps
```

Trên máy 1, kiểm tra `docker compose logs --tail 40 backend`. Trên máy 2–4, kiểm tra `docker compose logs --tail 40 ai-worker`. Dòng `AI consumer ready` cho biết tiến trình đã nối được hàng đợi. Dòng `classified` ghi máy và chế độ đã xử lý một tin.

## Kiểm tra kết quả

Trong PostgreSQL xem kết quả theo máy và chế độ. Dùng tên cơ sở dữ liệu `linuxck` ở bản nâng cấp tại chỗ và `recruitment` ở bản cài mới.

```sql
SELECT ai_worker, ai_mode, count(*)
FROM recruitment_jobs
WHERE group_id IS NOT NULL
GROUP BY ai_worker, ai_mode;
```

Kết quả AI gửi vào `linuxck.jobs.ai.v1.results` có các trường `id`, `group`, `worker`, `model`, `mode`. Kết quả cũ thiếu `mode` được đọc là `local`. Máy 1 chỉ áp dụng kết quả đầu tiên cho mỗi tin còn đang chờ phân loại.
