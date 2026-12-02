# Thay bản chứng khoán bằng bản tuyển dụng trên các VM đang dùng

Thực hiện máy 1 trước, sau đó đến máy 2–4. Dùng tiếp Docker, Tailscale, Beszel và hai thư mục cũ. Máy 1 giữ PostgreSQL, RabbitMQ, mật khẩu và cổng `5672`. Ứng dụng mới tạo bảng `recruitment_jobs` trong PostgreSQL. Worker ghi `jobs.sqlite3` trong volume hiện có.

Hướng dẫn áp dụng cho máy đang chạy `docker compose start` với `compose.yaml` và `.env` trong thư mục cũ. Lệnh thêm một tệp cấu hình tuyển dụng. Docker Compose đọc cấu hình khi chạy `up`, `start` hoặc `stop`. Tệp override hiện có được dùng lại trên worker. [Cách Docker Compose đọc tệp override](https://docs.docker.com/compose/how-tos/multiple-compose-files/merge/)

## Máy 1 · Giữ thư mục ~/linuxck-server

Mặc định chọn AI Local. Để dùng AI API, thêm `AI_MODE=api` và `AI_API_KEY` vào `.env` máy 1 trước khi chạy nếu đã có khóa OpenRouter. Tùy chọn khác xem [chế độ AI API](README.md#ai-qua-api). Telegram dùng thiết lập `TELEGRAM_ENABLED` hiện có trong `.env`. Giá trị mặc định là `false`. Khi muốn gửi thật, điền `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` và `TELEGRAM_ENABLED=true` trong `.env` máy 1 rồi chạy `docker compose up -d backend`.

```bash
(
  set -euC
  cd ~/linuxck-server
  test -f compose.yaml && test -f .env || exit 1
  docker compose config --quiet
  docker pull bachcp10/linuxck-jobs-server:0.1.0-rc.2
  cat > compose.override.yaml <<'YAML'
services:
  backend: !override
    image: bachcp10/linuxck-jobs-server:0.1.0-rc.2
    environment:
      POSTGRES_DSN: ${POSTGRES_DSN:?missing POSTGRES_DSN}
      MASTER_ADDRESS: ${MASTER_ADDRESS:?missing MASTER_ADDRESS}
      AI_MODE: ${AI_MODE:-local}
      AI_API_BASE_URL: ${AI_API_BASE_URL:-https://openrouter.ai/api/v1}
      AI_API_MODEL: ${AI_API_MODEL:-openai/gpt-4.1-nano}
      AI_API_PROTOCOL: ${AI_API_PROTOCOL:-chat}
      AI_API_KEY: ${AI_API_KEY:-}
      TELEGRAM_ENABLED: ${TELEGRAM_ENABLED:-false}
      TELEGRAM_BOT_TOKEN: ${TELEGRAM_BOT_TOKEN:-}
      TELEGRAM_CHAT_ID: ${TELEGRAM_CHAT_ID:-}
    depends_on:
      postgres: {condition: service_healthy}
      rabbitmq: {condition: service_healthy}
    restart: unless-stopped
YAML
  docker compose config --quiet
  docker compose up -d --no-build backend
  docker compose ps
)
```

Xem log bằng `docker compose logs --tail 30 backend` trong cùng thư mục. Dòng `Recruitment server ready` xác nhận ứng dụng đã khởi động. Beszel vẫn dùng địa chỉ hiện có. Dashboard giá cũ ở cổng `8080` dừng khi container backend chuyển sang bản tuyển dụng.

### Nếu máy 1 đã có `compose.override.yaml`

Giữ tệp override hiện có. Trong khối lệnh máy 1, ghi nội dung tuyển dụng vào `compose.recruitment.yaml` thay vì `compose.override.yaml`. Nếu `COMPOSE_FILE` đã được đặt trong shell hoặc trong `.env`, kiểm tra danh sách Compose đang dùng trước khi sửa. Nếu đang dùng hai tệp mặc định, kiểm tra cả ba tệp rồi thêm danh sách vào `.env`. Sau đó Compose sẽ đọc cả ba tệp với lệnh thường.

```bash
cd ~/linuxck-server
docker compose -f compose.yaml -f compose.override.yaml -f compose.recruitment.yaml config --quiet &&
  printf '\nCOMPOSE_FILE=compose.yaml:compose.override.yaml:compose.recruitment.yaml\n' >> .env
docker compose config --images backend
```

Khi thấy `bachcp10/linuxck-jobs-server:0.1.0-rc.2`, chạy `docker compose up -d --no-build backend`. Nếu quay lại bản chứng khoán ở máy có ba tệp, bỏ dòng `COMPOSE_FILE` vừa thêm vào `.env` rồi chạy lại lệnh `up` cho `backend`. Tệp override ban đầu sẽ được dùng lại.

### Cập nhật giao diện Telegram trên máy 1

Nếu máy 1 đã chuyển tại chỗ và đang dùng `compose.recruitment.yaml`, chạy khối dưới đây để cập nhật từ `0.1.0-rc.1` lên `0.1.0-rc.2`. Nếu tệp đặt image tuyển dụng là `compose.override.yaml`, dùng tên tệp đó ở dòng `sed`.

```bash
(
  set -e
  cd ~/linuxck-server
  docker pull bachcp10/linuxck-jobs-server:0.1.0-rc.2
  sed -i 's|bachcp10/linuxck-jobs-server:0\.1\.0-rc\.1|bachcp10/linuxck-jobs-server:0.1.0-rc.2|' compose.recruitment.yaml
  docker compose config --images backend | grep -Fx 'bachcp10/linuxck-jobs-server:0.1.0-rc.2'
  docker compose up -d --no-build --no-deps backend
)
```

Kiểm tra `docker compose logs --tail 30 backend` rồi mở liên kết có `?start=jobs` và bấm **Start**. Các worker tiếp tục dùng image hiện có.

## Máy 2, 3, 4 · Giữ thư mục ~/linuxck-worker

Trên từng máy, kiểm tra `WORKER_ID` trong `.env` khớp số máy (`worker-2`, `worker-3`, `worker-4`). Bộ cài tự đọc ID, chọn nguồn từ image và dùng lại `MASTER_ADDRESS`. Giữ `ai_mode=local` khi máy 1 báo `AI=local`. Nếu cài lần đầu trong chế độ API, đổi dòng này thành `ai_mode=api` trước khi chạy.

```bash
(
  set -euC
  cd ~/linuxck-worker
  ai_mode=local
  test -f compose.yaml && test -f .env || exit 1
  docker compose config --quiet
  compose_files=compose.yaml
  files=(-f compose.yaml)
  for extra in compose.override.yaml compose.override.yml; do
    if [ -f "$extra" ]; then
      compose_files="$compose_files:$extra"
      files+=(-f "$extra")
      break
    fi
  done
  compose_files="$compose_files:compose.recruitment.yaml"
  files+=(-f compose.recruitment.yaml)

  configured=$(docker compose config --environment | sed -n 's/^COMPOSE_FILE=//p')
  if [ -n "$configured" ] && [ "$configured" != "$compose_files" ]; then
    echo 'Máy có COMPOSE_FILE tùy chỉnh. Giữ cấu hình hiện có và kiểm tra trước khi chuyển.'
    exit 1
  fi
  worker_id=$(docker compose config --environment | sed -n 's/^WORKER_ID=//p')
  case "$worker_id" in
    worker-2|worker-3|worker-4) ;;
    *) echo 'Kiểm tra WORKER_ID trong .env. Giá trị phải là worker-2, worker-3 hoặc worker-4.'; exit 1 ;;
  esac

  if [ -z "$configured" ]; then
  image=bachcp10/linuxck-jobs-worker:0.1.0-rc.1
  docker pull "$image"
  sources=$(docker run --rm --network none "$image" python -c \
    'import json, sys; from recruitment.install import WORKER_SOURCES; print(json.dumps(",".join(WORKER_SOURCES[sys.argv[1]])))' \
    "$worker_id")
  {
    cat <<'YAML'
services:
  worker: !override
    image: bachcp10/linuxck-jobs-worker:0.1.0-rc.1
    environment:
      MASTER_ADDRESS: ${MASTER_ADDRESS:?missing MASTER_ADDRESS}
YAML
    printf '      JOB_SOURCES: %s\n' "$sources"
    cat <<'YAML'
    volumes: [market-data:/data]
    restart: unless-stopped
YAML
    if [ "$ai_mode" = local ]; then
      cat <<'YAML'
  ai-worker:
    image: bachcp10/linuxck-jobs-worker:0.1.0-rc.1
    command: [python, -m, recruitment.ai_queue]
    environment:
      MASTER_ADDRESS: ${MASTER_ADDRESS:?missing MASTER_ADDRESS}
      AI_LOCAL_URL: http://ollama:11434
      AI_LOCAL_MODEL: qwen3-embedding:0.6b
YAML
      printf '      JOB_WORKER_ID: %s\n' "$worker_id"
      cat <<'YAML'
    depends_on:
      ollama: {condition: service_healthy}
    restart: unless-stopped
  ollama:
    image: ollama/ollama:latest
    environment:
      OLLAMA_NUM_PARALLEL: "1"
      OLLAMA_MAX_LOADED_MODELS: "1"
    healthcheck:
      test: [CMD, ollama, list]
      interval: 5s
      timeout: 4s
      retries: 12
    volumes:
      - ollama-data:/root/.ollama
    restart: unless-stopped
volumes:
  ollama-data:
YAML
    fi
  } > compose.recruitment.yaml
  docker compose "${files[@]}" config --quiet
  printf '\nCOMPOSE_FILE=%s\n' "$compose_files" >> .env
  fi
  docker compose config --quiet
  if [ "$ai_mode" = local ]; then
    docker compose up -d --wait ollama
    docker compose exec -T ollama ollama pull qwen3-embedding:0.6b
    docker compose up -d --no-build worker ai-worker
  else
    docker compose up -d --no-build worker
  fi
  docker compose ps
)
```

Nếu tải model bị gián đoạn, chạy lại cả khối với cùng chế độ AI. Tệp chuyển đổi đã hoạt động được giữ nguyên. Xem log bằng `docker compose logs --tail 40 worker ai-worker` ở chế độ Local. Dòng `new eligible jobs` xác nhận một nguồn đã được quét, `RabbitMQ confirmed` xác nhận broker nhận tin và `classified` xác nhận worker AI đã phân loại một tin.

## Bật và tắt về sau

Vào đúng thư mục cũ trên từng VM. Sau lần chuyển, dùng `docker compose start` để bật container đã dừng. Dùng `docker compose up -d` để áp dụng thay đổi trong `.env`. Để dừng riêng ứng dụng và giữ Beszel đang chạy, dùng `docker compose stop backend` trên máy 1 và `docker compose stop worker ai-worker ollama` trên worker Local. Worker dùng API chỉ có dịch vụ `worker`.

Muốn quay lại bản chứng khoán, dừng `ai-worker` và `ollama` trên các worker Local trước. Nếu đã thêm `COMPOSE_FILE` khi chuyển sang tuyển dụng, bỏ dòng vừa thêm trong `.env` để Compose dùng lại cấu hình gốc và override cũ. Với bản cài dùng riêng `compose.override.yaml` cho tuyển dụng, đổi tên tệp đó thành `compose.jobs.yaml`. Chạy `docker compose up -d --no-build backend` trên máy 1 hoặc `docker compose up -d --no-build worker` trên worker. Các volume giữ dữ liệu của cả hai ứng dụng.
