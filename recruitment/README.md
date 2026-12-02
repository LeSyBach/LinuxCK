# Thử nghiệm thông báo việc làm CNTT

Bản thử chạy song song với dự án giá trên các VM hiện có. Dùng chung mạng Tailscale và cài đặt Beszel đang chạy trên từng VM. Compose tạo PostgreSQL, RabbitMQ và volume riêng cho dữ liệu tuyển dụng.

```text
Bảng tin → worker thu thập → máy 1 loại trùng → AI → máy 1 gửi Telegram
```

Máy 1 nhận và giao việc phân nhóm tin mới. Khi Telegram được bật, máy 1 đăng ngay sau khi xử lý một tin đạt tiêu chí. Mặc định chỉ ghi bản xem trước vào log. Bản thử lọc Intern/Fresher theo vị trí địa lý và xếp **nhóm công việc**. Tin được phân vào nhóm ngoài CNTT giữ trạng thái `filtered`. Xếp hạng theo hồ sơ sinh viên để dành cho bước sau.

Xem [cấu hình AI theo từng máy](AI-TUNG-MAY.md) cho bản Docker Hub mới. Phần cài đặt bên dưới dùng các tag trước.

## Đổi từ bản chứng khoán trên VM hiện có

Nếu muốn thay hẳn ứng dụng, dùng [hướng dẫn thay tại chỗ](THAY-BAN-CU.md) để giữ nguyên thư mục Compose, thông tin kết nối RabbitMQ và Beszel.

## Cài trên VM mới hoặc chạy thử song song

Cả bốn VM cần Docker Engine và Docker Compose v2. Kết nối Tailscale như hệ thống cũ. Các lệnh dưới đây dùng image tuyển dụng trên Docker Hub cho Ubuntu Server `linux/amd64`. Chạy trên từng VM bằng tài khoản có quyền dùng Docker.

### Máy 1 · Server

Chạy `tailscale ip -4` và lấy địa chỉ IPv4 của máy 1. Sau đó chạy khối lệnh này để tải image và tạo hai tệp `compose.yaml`, `.env` trong `~/linuxck-jobs-server`.

```bash
mkdir -p ~/linuxck-jobs-server
cd ~/linuxck-jobs-server
image=bachcp10/linuxck-jobs-server:0.1.0-rc.2
docker pull "$image"
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD:/setup" "$image" python -m recruitment.install "$image"
nano .env
```

Trong `.env`, đổi `JOB_MASTER_BIND` thành IP Tailscale vừa lấy. Hai mật khẩu đã được tạo tự động. Giữ `JOB_DB_PASSWORD` trên máy 1. Cấp giá trị `JOB_RABBIT_PASSWORD` riêng cho ba thành viên phụ trách worker. Giữ cổng `5673` để chạy song song với hệ thống cũ.

```bash
docker compose up -d
docker compose ps
```

### Máy 2, 3 và 4 · Worker

Mỗi máy chạy khối lệnh sau. Trước khi chạy, chọn đúng `worker_id` theo số máy. Lệnh cài điền sẵn `JOB_WORKER_ID` và các nguồn tương ứng. Tệp đã có từ lần cài trước được giữ nguyên.

```bash
mkdir -p ~/linuxck-jobs-worker
cd ~/linuxck-jobs-worker
image=bachcp10/linuxck-jobs-worker:0.1.0-rc.1
worker_id=worker-2  # Máy 3 dùng worker-3. Máy 4 dùng worker-4.
docker pull "$image"
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD:/setup" "$image" python -m recruitment.install "$image" --worker-id "$worker_id"
nano .env
```

Chỉ cần sửa `JOB_MASTER_ADDRESS`. Thay `YOUR_PASSWORD` bằng giá trị `JOB_RABBIT_PASSWORD` trên máy 1 và `SERVER_TAILSCALE_IP` bằng IP Tailscale máy 1. Giữ `5673/%2F`.

```dotenv
JOB_MASTER_ADDRESS=amqp://linuxck:YOUR_PASSWORD@SERVER_TAILSCALE_IP:5673/%2F
```

Nếu máy 1 dùng `AI_MODE=api`, bật worker thu thập bằng `docker compose up -d`. Nếu máy 1 giữ `AI_MODE=local`, làm theo bước [bật AI Local trên worker](#bật-ai-local-trên-worker).

### Vận hành hằng ngày

Vào thư mục cài đặt trên từng VM rồi chạy các lệnh sau.

| Thao tác | Máy 1 hoặc worker ở chế độ API | Worker ở chế độ Local |
| --- | --- | --- |
| Bật lại container đã dừng | `docker compose start` | `docker compose --profile local start` |
| Dừng | `docker compose stop` | `docker compose --profile local stop` |
| Áp dụng đổi cấu hình | `docker compose up -d` | `docker compose --profile local up -d` |
| Xem trạng thái | `docker compose ps` | `docker compose --profile local ps` |

## Chế độ AI

### AI cục bộ

Giữ `AI_MODE=local` trên máy 1 và chạy Compose máy chủ. Máy 1 ghi tin đã loại trùng vào PostgreSQL rồi gửi mỗi tin mới vào hàng đợi AI chung.

```bash
docker compose up -d
```

Mỗi worker chạy hai tiến trình riêng. Tiến trình thu thập quét các nguồn theo lịch, còn tiến trình phân loại lấy một việc từ RabbitMQ, gọi Ollama của chính VM rồi gửi kết quả về. Xem [cách bật Ollama tại từng worker](#bật-ai-local-trên-worker). Máy 1 lưu kết quả và gửi Telegram. Ba worker chia nhau xử lý các tin, mỗi worker có thể nhận tin từ bất kỳ nguồn nào.

### AI qua API

Sửa `.env` trên máy 1. Điền khóa của riêng bạn trực tiếp vào tệp.

```dotenv
AI_MODE=api
AI_API_BASE_URL=https://openrouter.ai/api/v1
AI_API_MODEL=openai/gpt-4.1-nano
AI_API_PROTOCOL=chat
AI_API_KEY=
```

Các giá trị trên dùng OpenRouter qua `/chat/completions`. Với một nhà cung cấp khác có giao thức Responses, đặt `AI_API_PROTOCOL=responses` và sửa URL cùng tên model. Sau khi đổi cấu hình, chạy `docker compose up -d` để áp dụng. Nếu đã bật AI Local trên worker, dừng tiến trình AI theo hướng dẫn ở phần Worker. API chỉ nhận tiêu đề và mô tả tin tuyển dụng công khai. Nếu gọi lỗi, tin vẫn nằm trong PostgreSQL và chờ thử lại.

### So sánh hai chế độ trên cùng một tin

Hai lệnh dưới đây chỉ in nhóm được gán. Sao chép cùng một chuỗi JSON để thử trên hai máy.

Trên một worker đang chạy Ollama:

```bash
printf '%s\n' '{"title":"Java Intern","description":"Java, Spring Boot, PostgreSQL"}' |
  docker compose --profile local exec -T ai-worker python -m recruitment.ai
```

Trên máy 1 đã điền cấu hình OpenRouter và đang chạy `AI_MODE=api`:

```bash
printf '%s\n' '{"title":"Java Intern","description":"Java, Spring Boot, PostgreSQL"}' |
  docker compose exec -T server python -m recruitment.ai
```

## Worker

Worker ghi SQLite trước và chỉ đánh dấu đã gửi sau khi nhận xác nhận từ RabbitMQ. Máy 1 ACK bản tin sau khi PostgreSQL đã commit. Tin trùng theo ID nguồn hoặc theo công ty, tiêu đề và địa điểm sau chuẩn hóa sẽ chỉ tạo một bản ghi. Khi khởi động lần đầu, các tin phù hợp đang công khai đều được coi là lần đầu nhìn thấy.


Vòng thu thập chạy suốt khi worker còn bật. Các nguồn được quét độc lập, tối đa bốn nguồn đồng thời trên một worker. Mỗi nguồn được quét lại sau khoảng một phút nếu dùng mặc định 60 giây. Nếu nguồn trả HTTP 429 kèm thời gian chờ ở dạng số giây, worker chờ theo yêu cầu. Tin được lưu vào SQLite rồi gửi về RabbitMQ ngay trong lúc các nguồn khác vẫn đang quét. Với API dạng đọc định kỳ, độ trễ phát hiện tin mới phụ thuộc lần quét tiếp theo.

### Bật AI Local trên worker

Trên mỗi VM worker 8 GB, bộ cài đã điền `JOB_WORKER_ID` theo số máy. Giữ `AI_LOCAL_URL=http://ollama:11434` và `AI_LOCAL_MODEL=qwen3-embedding:0.6b`. Trong thư mục `~/linuxck-jobs-worker`, bật Ollama, tải model lần đầu và chạy cả hai tiến trình worker.

```bash
docker compose --profile local up -d ollama
docker compose --profile local exec ollama ollama pull qwen3-embedding:0.6b
docker compose --profile local up -d
docker compose --profile local logs --tail 40 worker ai-worker
```

Việc tải model chỉ cần làm một lần trên mỗi VM. Docker sẽ tải thêm image Ollama nếu máy chưa có. Cấu hình Ollama xử lý một lượt suy luận tại một thời điểm trên từng worker. Khi dùng `AI_MODE=api` trên máy 1, giữ tiến trình thu thập bằng lệnh thường và dừng hai dịch vụ AI tại các worker đã bật:

```bash
docker compose --profile local stop ai-worker ollama
```

### Tin nhắn RabbitMQ cho AI Local

Máy 1 gửi bản ghi tin tuyển dụng đã chuẩn hóa sang `linuxck.jobs.ai.v1`. Worker nhận một bản ghi mỗi lượt và gửi kết quả `id`, `group`, `worker`, `model` vào `linuxck.jobs.ai.v1.results`. Worker xác nhận đã xử lý công việc sau khi RabbitMQ xác nhận nhận kết quả. Máy 1 chỉ áp dụng kết quả đầu tiên cho mỗi tin chưa phân loại. Nếu một worker ngừng chạy giữa chừng, RabbitMQ giao lại việc chưa xác nhận cho worker còn hoạt động.

### Chia nguồn cho ba worker

Dùng cùng image trên cả ba máy. Mỗi máy có một dòng `JOB_SOURCES` riêng trong `.env`. Ba máy quét đồng thời. Mỗi máy quét các bảng tin được giao theo lịch riêng của từng nguồn. Các bảng không có tin đúng bộ lọc được ghi là 0 tin trong log. Giữ phạm vi Intern/Fresher và loại các lời mời nộp hồ sơ chung cho cơ hội tương lai.

**Máy 2**

```dotenv
JOB_SOURCES=lever:geocomply-2:GeoComply,lever:shopback-2:ShopBack,smartrecruiters:KMSTechnology1:KMS Technology,ashby:bjakcareer:Bjak
```

**Máy 3**

```dotenv
JOB_SOURCES=greenhouse:navervietnam:NAVER Vietnam,greenhouse:axon:Axon,smartrecruiters:Gameloft:Gameloft,smartrecruiters:RenesasElectronics:Renesas Electronics,ashby:dedale-intelligence:Dedale Intelligence
```

**Máy 4**

```dotenv
JOB_SOURCES=smartrecruiters:BoschGroup:Bosch Group,smartrecruiters:Grab:Grab,smartrecruiters:Endava:Endava
```

Thêm bảng tin mới bằng cách nối `nhà_cung_cấp:board:tên_công_ty` vào dòng của một worker. Bản thử đọc tin đã đăng qua [Lever](https://github.com/lever/postings-api), [Greenhouse](https://docs.greenhouse.io/job-board.html) [SmartRecruiters](https://developers.smartrecruiters.com/reference/v1listpostings) và [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api). Ashby chỉ lấy mục được đánh dấu hiển thị công khai trên bảng tin. Bộ đọc SmartRecruiters quét các trang kết quả công khai tại Việt Nam rồi lấy mô tả từng tin đạt bộ lọc. ITviec, TopCV và các sàn khác cần API hoặc feed cho mục đích tổng hợp tin của dự án trước khi thêm.
## Kiểm tra trước khi bật Telegram

```bash
docker compose logs --tail 60 server
docker compose exec -T postgres psql -U linuxck -d recruitment \
  -c "SELECT job->>'title' AS title, group_id, ai_mode, ai_worker, model, notify_state FROM recruitment_jobs ORDER BY received_at DESC;"
```

Để gửi thật, dùng kênh Telegram thử nghiệm mà bạn quản lý, cấp quyền đăng bài cho bot, điền `TELEGRAM_BOT_TOKEN` và `TELEGRAM_CHAT_ID` vào `.env` của máy 1 rồi đặt `TELEGRAM_ENABLED=true` và chạy lại lệnh Compose. Các tin đã ở trạng thái `preview` được giữ nguyên để bản xem trước không tự đăng lại hàng loạt. Tin mới hợp lệ được xử lý ngay khi đến. Trạng thái `delivery_unknown` cần đối chiếu trong kênh trước khi gửi lại để tránh đăng trùng.

### Dùng các nút trên tin Telegram

Từ RC.8, bấm **Start → Xem tin gần đây** trong chat riêng, rồi chọn **1 ngày**, **2 ngày** hoặc **7 ngày**. Các mốc tính theo thời điểm hệ thống thu thập, mới nhất trước, tối đa 5 tin mỗi trang. Chọn tiêu đề để mở tin gốc và dùng **Trang sau** để xem thêm. Người dùng có thể chủ động xem trước khi bật nhận tin. Việc xem danh sách không tạo lượt gửi thông báo.

Từ server `0.1.0-rc.4`, mỗi người mở bot bằng tài khoản Telegram của mình. Dùng liên kết dạng `https://t.me/TEN_BOT?start=jobs`, bấm **Start**, rồi chọn **Bật nhận tin**. Telegram hiển thị nút Start trên liên kết này cả khi cuộc trò chuyện đã mở. Người mới nhận các tin phù hợp mà hệ thống thu thập sau khi bật, và có thể chọn **Tắt nhận tin** bất cứ lúc nào.

Từ server `0.1.0-rc.6`, thẻ tin tách tiêu đề, công ty, địa điểm, nhóm công việc và cấp bậc. Phần **Mô tả công việc** hiển thị trích đoạn tiếng Việt, được máy 1 dịch khi nội dung gốc viết bằng tiếng Anh, với các thuật ngữ như Intern, Fresher, Junior, C/C++ và REST API. **Xem tin gốc** là nút xanh ở hàng riêng. Trong chat riêng, **Lưu tin** đổi thành **Bỏ lưu** sau khi lưu, còn **Tin đã lưu** mở danh sách có phân trang của người dùng. Đăng ký và tin đã lưu được lưu trong PostgreSQL.

Nếu bật Telegram, tải model dịch một lần trên máy 1 trong thư mục Compose đang dùng. Lệnh khởi động Ollama chỉ cần khi dịch vụ chưa chạy.

```bash
docker compose --profile local up -d ollama
docker compose exec -T ollama ollama pull qwen3:1.7b
docker compose exec -T ollama ollama list
```

Model dịch dùng `AI_LOCAL_URL` của máy 1, kể cả khi máy 1 dùng API để phân loại. PostgreSQL lưu kết quả theo từng tin để các tài khoản nhận cùng một phần mô tả. Khi Ollama không trả về bản dịch tiếng Việt sử dụng được, bot vẫn gửi thẻ với nút **Xem tin gốc**. Bố cục mới áp dụng cho thông báo gửi sau khi nâng cấp.

Chat hoặc kênh đã cấu hình qua `TELEGRAM_CHAT_ID` tiếp tục nhận thông báo mặc định. Nếu đó là chat riêng, chủ chat cũng có thể tắt nhận tin. Tin gửi vào nhóm hoặc kênh có nút **Xem tin gốc**. Dùng một tiến trình bot trên máy 1 để nhận các sự kiện bấm nút từ Telegram.

## Trang quản trị tuyển dụng

Máy 1 cung cấp trang **Giám sát hệ thống** ở cổng `8080`. Trang chỉ đọc, hiển thị kết quả thu thập, phân loại và gửi Telegram, kèm thời gian phiên hiện tại và tổng thời gian ghi nhận của từng máy. Các chỉ số Telegram đếm theo lượt gửi tới từng tài khoản hoặc kênh.

- Máy 1 đo tiến trình backend. Máy 2–4 đo tiến trình thu thập và hiển thị thêm trạng thái AI riêng.
- Mỗi tiến trình báo khoảng 15 giây một lần. Sau hơn 45 giây không nhận tín hiệu, trang báo **Mất tín hiệu**. Tiến trình chưa báo lần nào được ghi là **Chưa có tín hiệu**.
- Máy 1 và worker cũ được tính thời lượng theo các khoảng nhận tín hiệu liên tiếp. Worker đã cập nhật lưu thời lượng phiên thu thập xuống SQLite khoảng 15 giây một lần và tự gửi bù khi kết nối lại. PostgreSQL cộng cả các phiên đã đồng bộ.
- Worker báo số tin được RabbitMQ xác nhận từ SQLite. PostgreSQL đếm các tin đã phân loại theo máy trả kết quả được chấp nhận.

### Lịch sử tin đã lưu

Trong mục **Nhật ký công việc**, chọn **Tin đã thu thập** để xem biểu đồ số tin theo ngày và danh sách toàn bộ tin còn trong PostgreSQL, gồm cả tin thu thập trước khi có web. Bảng hiển thị riêng giờ worker phát hiện và giờ máy 1 nhận tin, theo giờ Việt Nam. Biểu đồ dùng giờ phát hiện nếu có và dùng giờ máy 1 nhận cho dữ liệu cũ. Nguồn và máy phân loại lấy từ bản ghi gốc. Dùng **Tin cũ hơn** để xem tiếp. Thời lượng phiên và từng lượt quét được ghi riêng từ khi có tín hiệu giám sát.

### Phiên chạy và tổng thời gian

Chọn máy trong mục **Phiên chạy và tổng thời gian** để xem giờ bắt đầu, giờ kết thúc hoặc tín hiệu cuối, cùng thời gian đã ghi nhận của từng phiên. Có 20 phiên mỗi trang. Khi tiến trình khởi động lại, một phiên mới được tạo và tổng thời gian của máy tiếp tục được cộng. Khoảng worker mới tiếp tục chạy khi máy 1 tắt được cộng sau khi đồng bộ. Khoảng thiếu dữ liệu của bản worker cũ chỉ được tính theo tín hiệu đã nhận. Tổng thời gian giữ số liệu đã có từ trước khi bổ sung bảng phiên. Các phiên đang tồn tại lúc nâng cấp hiển thị nhãn **một phần** vì chỉ có dữ liệu thời lượng theo phiên kể từ khi cập nhật.

### Nhật ký công việc và thống kê

Mục **Nhật ký công việc** cho phép chọn máy và khoảng Toàn thời gian (mặc định), 24 giờ hoặc 7 ngày. Bảng hiển thị mốc bắt đầu, kết thúc, thời lượng, số tin và lỗi của từng lượt quét, phân loại hoặc gửi Telegram. Biểu đồ cộng thời lượng các lượt kết thúc theo ngày và dịch vụ, giờ Việt Nam. Các lượt song song được cộng riêng. Biểu đồ và tổng tính trên tất cả lượt trong khoảng được chọn. Bảng chi tiết hiển thị 50 lượt gần nhất. Từ RC.12, cơ sở dữ liệu giữ nhật ký quá 7 ngày. Các lượt trước lúc nâng cấp chưa có dữ liệu thời gian.

Từ RC.13, cột **Kết quả** của lượt quét đếm số tin nguồn trả về đã được xét trong lượt đó. Mỗi tin thuộc đúng một nhóm: trùng theo ID nguồn đã lưu ở worker, không phù hợp bộ lọc thu thập, lưu mới vào SQLite chờ gửi, hoặc không xử lý được (ví dụ tin đã hết hạn hoặc thiếu trường bắt buộc). Một lượt bị gián đoạn chỉ hiện số đã xử lý tới lúc lỗi. AI phân loại sau bước này. Số tin được máy 1 ghi vào PostgreSQL xem ở **Tin đã thu thập**. Các lượt cũ chỉ có số lưu mới.

### Mở trang sau khi cập nhật các VM

Cập nhật image server trước, rồi cập nhật cả `worker` và `ai-worker` trên ba máy. Giữ cấu hình kết nối, volume và AI hiện tại. Với cài đặt mới, Compose kèm image server đã ánh xạ cổng `127.0.0.1:8080:8080`. Với VM chuyển từ bản cũ, dùng mẫu `server.ai.compose.yml` và `worker.ai.compose.yml` làm đối chiếu cho `compose.ai.yaml`. Tiến trình `worker` cần nhận `JOB_WORKER_ID` giống `ai-worker`.

Từ máy cá nhân có kết nối Tailscale, dùng tài khoản SSH đã được cấp quyền trên máy 1. Thay `TAI_KHOAN@IP_TAILSCALE_MAY_1` bằng thông tin của bạn.

```bash
ssh -N -L 18085:127.0.0.1:8080 TAI_KHOAN@IP_TAILSCALE_MAY_1
```

Giữ cửa sổ SSH mở và truy cập [trang quản trị](http://127.0.0.1:18085/). Chọn cổng máy cá nhân khác nếu đang chạy bản thử ở cổng này.

### Dữ liệu giám sát qua RabbitMQ

Queue riêng `linuxck.jobs.monitor.v1` nhận các bản tin tạm từ collector và AI. Bản tin gồm `node`, `service`, `session`, `uptime` cùng trạng thái `stage`. Collector bổ sung số nguồn, tên nguồn đang quét, số tin chờ gửi và số tin đã gửi. Tiến trình AI báo chế độ đang chạy. Worker cũ có thể đính kèm tối đa 256 lượt và máy 1 vẫn tiếp nhận. Trường `local_history: true` trên heartbeat collector cho biết thời lượng phiên được gửi qua hàng đợi lịch sử.

Hàng đợi bền `linuxck.jobs.history.v1` nhận tối đa 100 bản ghi mỗi gói `{node, records}`. Bản ghi `kind=scan` chứa `event` với ID, giờ bắt đầu và kết thúc, kết quả, lỗi và số liệu quét. Bản ghi `kind=session` có `session`, `started`, `ended` (Unix giây) và `seconds` là thời lượng cộng dồn. Tin tuyển dụng qua hàng đợi hiện có bổ sung `collected_at` tùy chọn (Unix giây).

Worker tiếp tục ghi tin và lượt quét xuống volume SQLite khi máy 1 tắt. Worker xóa các bản ghi chờ gửi sau khi RabbitMQ xác nhận đã nhận gói lưu bền. Máy 1 xác nhận nhận gói sau khi PostgreSQL commit. Gói gửi lại được khử trùng theo ID lượt quét, còn thời lượng và mốc cuối của phiên dùng giá trị lớn nhất đã nhận. Khi dừng đột ngột, thời lượng phiên tính đến lần ghi SQLite gần nhất. Tiến trình AI lấy việc từ RabbitMQ và Telegram gửi từ máy 1 sau khi dịch vụ khôi phục.

## Build thử trên máy phát triển

Chạy từ thư mục gốc repo, sau đó dùng các khối cài ở trên với tag `linuxck-jobs-server:local` hoặc `linuxck-jobs-worker:local` và bỏ dòng `docker pull` cho image dự án.

```bash
docker build --target server -t linuxck-jobs-server:local -f recruitment/Dockerfile .
docker build --target worker -t linuxck-jobs-worker:local -f recruitment/Dockerfile .
```
