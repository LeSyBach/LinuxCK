# Tiến độ và bàn giao

## Giai đoạn hiện tại

- Hệ thống hiện thu thập giá Spot từ Binance, OKX và Bybit trên một máy chủ và ba worker Ubuntu Server.
- Hai image `0.1.0-rc.2` đã phát hành trên Docker Hub. Xem [hướng dẫn máy chủ](HUONG-DAN-SERVER.md) và [hướng dẫn worker](HUONG-DAN-WORKER.md) để cài trên VM.
- Đã kiểm tra luồng máy thu thập gửi giá về PostgreSQL trong WSL. Cần triển khai bốn VM qua Tailscale và kiểm tra giám sát, Telegram trên môi trường của nhóm.

## Phần việc để giao sau

| Phần việc | Phạm vi |
|---|---|
| Điều phối | Lịch giao việc, RabbitMQ, PostgreSQL và triển khai Máy 1 |
| Dữ liệu | Nguồn giá, chuẩn hóa dữ liệu và phát lại dữ liệu mẫu |
| Dự báo | Worker gọi TimeGPT, ghi kết quả và đánh giá dự báo |
| Vận hành | Beszel, Tailscale, Telegram và kiểm thử toàn luồng |

## Mẫu ghi cuối phiên

- Đã làm
- Nhánh hoặc pull request
- Lệnh kiểm thử và kết quả
- Việc đang vướng
- Bước tiếp theo

## Thử nghiệm cục bộ bốn vai trò

Mã ứng dụng chung ở `distributed/`, cấu hình Compose ở `deploy/`. Hướng dẫn vận hành, giao thức outbox và phạm vi thử nghiệm nằm trong [LinuxCK bốn vai trò](DISTRIBUTED.md). Mã Worker Binance độc lập từ thử nghiệm đầu vẫn có thể chạy riêng.

## Chuẩn bị thử nghiệm trên VMware

- Dockerfile có hai target `server` và `worker`. Máy 1 chọn `LINUXCK_SERVER_IMAGE`. Cả ba worker chọn cùng `LINUXCK_WORKER_IMAGE` và đặt `WORKER_ID`, `EXCHANGE` theo từng máy.
- Đã thêm Compose riêng cho Beszel Hub và Agent. Khi triển khai, cấu hình IP Tailscale và token của từng máy. Telegram có sẵn trên máy 1 và mặc định tắt.
- Cách kiểm tra và phát hành thủ công có trong [hướng dẫn Docker Hub](RELEASE.md).

### Kết quả kiểm thử bản dùng chung image trước khi tách

- Docker WSL build thành công từ `deploy/Dockerfile` cho `linux/amd64`. Image có mã `sha256:9d770478ffe88d0e1dde66f2caddd8bff0f475416b8c858ee191a7cecdc1c3a9`.
- Lệnh kiểm thử `docker run --rm --network none linuxck:0.1.0-rc.1 python -m pytest -q -p no:cacheprovider worker/tests distributed/tests/test_core.py` cho kết quả 37 test đạt và 1 test bỏ qua vì cần báo cáo thu thập Binance thật của CLI.
- Đã chạy `docker compose config --quiet` và `up -d --no-build` với máy chủ, ba worker và hai dịch vụ Beszel trong thư mục chỉ có Compose và cấu hình thử. PostgreSQL nhận đủ 5 mã từ mỗi sàn. Beszel Hub nhận số liệu của một Agent qua WebSocket.
- Smoke test trên WSL dùng vùng lưu tạm cho PostgreSQL, RabbitMQ và dữ liệu thu thập. Cần kiểm tra volume lâu dài, bốn Agent qua Tailscale và gửi Telegram thật khi triển khai trên VMware.

### Kết quả kiểm thử hai image 0.1.0-rc.1

- `linuxck-server:0.1.0-rc.1` có mã image `sha256:22a1219becb793b1b871733a866e6fd0aa6146e5d1e710dc99e6c42597798fcc`.
- `linuxck-worker:0.1.0-rc.1` có mã image `sha256:85de7e2730f640c6dd9f30146098e36394a6bd1744255156a95c7757d82b4ff1`.
- Đã chạy hai lệnh build theo [hướng dẫn Docker Hub](RELEASE.md), sau đó kiểm tra cấu hình bằng `docker compose config --quiet` và khởi động bằng `docker compose up -d --no-build` trên WSL. Đã đối chiếu mã image của máy chủ và từng worker. Máy chủ trả trạng thái `ok`, PostgreSQL nhận đủ 5 mã từ mỗi sàn Binance, OKX và Bybit.
- Chạy `docker run --rm --network none linuxck-worker:0.1.0-rc.1 python -m pytest -q -p no:cacheprovider worker/tests distributed/tests/test_core.py` cho kết quả 37 test đạt và 1 test bỏ qua vì cần báo cáo thu thập thật từ Binance.

### Đã phát hành lên Docker Hub

- [Image máy chủ](https://hub.docker.com/r/bachcp10/linuxck-server/tags) dùng tag `bachcp10/linuxck-server:0.1.0-rc.1` và manifest `sha256:22a1219becb793b1b871733a866e6fd0aa6146e5d1e710dc99e6c42597798fcc`.
- [Image dùng chung cho ba worker](https://hub.docker.com/r/bachcp10/linuxck-worker/tags) dùng tag `bachcp10/linuxck-worker:0.1.0-rc.1` và manifest `sha256:85de7e2730f640c6dd9f30146098e36394a6bd1744255156a95c7757d82b4ff1`.
- Docker Hub cấp quyền pull công khai cho cả hai tag. Đã đối chiếu digest từ Docker Hub với image đã kiểm thử trên WSL.

### Kết quả kiểm thử tạo cấu hình từ image 0.1.0-rc.2

- `linuxck-server:0.1.0-rc.2` có mã image `sha256:4870bfa77e675e39bebd100f5f7103ce0caf5e27a0063f2e5388488e86a41d56`.
- `linuxck-worker:0.1.0-rc.2` có mã image `sha256:0caaebb8b58a81798e5a0068584a9353c206b6c23d789c2bece4e20659ecc679`.
- Đã chạy `python /opt/linuxck/setup.py "$image"` bằng Docker theo [hướng dẫn phát hành](RELEASE.md) trên hai thư mục trống. Hai image tạo đúng bộ Compose và `.env` tương ứng. Mật khẩu sinh trên máy chủ khớp chuỗi kết nối. File `.env` có quyền `600` và giữ nguyên khi chạy lại.
- Kiểm tra Compose, khởi động máy chủ và ba worker bằng WSL. PostgreSQL nhận đủ 5 mã từ mỗi sàn. Bộ test Python có 37 test đạt và 1 test bỏ qua.
- Đã phát hành hai image `0.1.0-rc.2` lên Docker Hub ([máy chủ](https://hub.docker.com/r/bachcp10/linuxck-server/tags) và [worker](https://hub.docker.com/r/bachcp10/linuxck-worker/tags)). Đã xác minh cả hai tag pull công khai và digest trùng image đã kiểm thử.

### Hướng dẫn cài trên VM mới

- Đã thêm [hướng dẫn máy chủ](HUONG-DAN-SERVER.md) và [hướng dẫn worker](HUONG-DAN-WORKER.md), gồm lệnh pull, tạo cấu hình từ image, bật dịch vụ và đối chiếu giá.
- Đã kiểm tra cú pháp các lệnh shell và chạy theo hướng dẫn trên WSL. Cả hai image pull được, tạo đúng bộ file theo vai trò và qua `docker compose config --quiet`. Hai hướng dẫn có bảng chọn việc, danh sách file tạo sau khi pull, các dòng cấu hình cho từng máy, dấu hiệu chạy đúng và cách xử lý lỗi thường gặp. Đã kiểm tra lại 11 khối lệnh máy chủ và 10 khối lệnh worker, gồm chạy pull, tạo file và kiểm tra Compose trên WSL. Cần đối chiếu trạng thái bốn máy khi cài thật qua Tailscale.

### Bố cục cài đặt theo từng vai trò và thao tác hằng ngày

- Hướng dẫn máy mới dùng `~/linuxck-server`, `~/linuxck-worker` và `~/linuxck-monitor`. Bộ cài cũ giữ thư mục và tên dự án Compose đang dùng.
- Đã kiểm tra trên WSL rằng máy chủ và worker chạy với `compose.yaml` và `.env` mặc định. Các lệnh `docker compose up -d`, `stop` và `start` hoạt động, với cùng ID container trước và sau khi bật lại.
- Đã kiểm tra cấu hình Agent ánh xạ đúng URL Hub, KEY và TOKEN từ `.env`. Đăng ký Beszel trên bốn VM và bật Telegram thật cần được kiểm tra khi cấu hình trên các máy của nhóm.

### Cài công cụ trước khi chạy LinuxCK

- Cả hai hướng dẫn VM mới có lệnh cài Docker Engine, Compose và Tailscale, cách bật dịch vụ lúc khởi động và cách vào tailnet của nhóm. VM đã có công cụ có thể bỏ qua phần cài tương ứng.
- Các khối lệnh cài đặt đã qua kiểm tra cú pháp Bash và được đối chiếu với tài liệu chính thức. Các gói được cài trên từng VM cần sử dụng.

### Bản thử tuyển dụng trên nhánh `codex/job-alerts`

- Bản thử nằm trong [recruitment](../recruitment/README.md). Worker lấy tin Intern/Fresher qua Lever hoặc Greenhouse, lưu SQLite và gửi RabbitMQ. Máy 1 loại trùng trên PostgreSQL, phân nhóm bằng `AI_MODE=local` hoặc `AI_MODE=api`, rồi tạo thông báo ngay khi có tin mới phù hợp.
- WSL đã chạy nguồn Lever của GeoComply với sáu tin thật ở TP.HCM. PostgreSQL nhận đủ sáu tin. Ollama chạy `qwen3-embedding:0.6b` và sinh nội dung Telegram xem trước. Gửi lại từ worker thứ hai không tăng số bản ghi. Hai giao thức AI từ xa và Telegram send/preview cũng đã qua kiểm thử với phản hồi giả lập.
- Xingchi trả HTTP 200 cho `/v1/models` và liệt kê `gpt-6.1-sol`. Yêu cầu mẫu tới `/v1/chat/completions` và `/v1/responses` lần lượt trả 400 và 403. Khóa không được lưu trong bản thử. Telegram mặc định tắt và chưa thử gửi vào kênh thật.

### Thử OpenRouter cho chế độ API

- Đã gọi OpenRouter bằng bộ phân nhóm trong image thử với model `openai/gpt-4.1-nano`. Hồ sơ mẫu “Thực tập sinh Backend Java” trả nhóm `backend`.
- Cấu hình mẫu và Docker Compose ưu tiên OpenRouter khi chọn chế độ API. `AI_MODE` mặc định vẫn là `local`. Khóa chỉ được dùng cho yêu cầu thử và không lưu vào tệp hoặc image.

### Kiểm tra ba worker và hai chế độ AI ngày 30/11/2026

- Trên WSL, chạy ba project worker bằng `docker compose -p TÊN_WORKER -f worker.compose.yml up -d --no-build` với RabbitMQ chung và ba volume SQLite. Nguồn lần lượt là GeoComply, ShopBack và NAVER Vietnam kèm GeoComply để thử phát lại. NAVER trả phản hồi bình thường và có 0 tin đạt bộ lọc tại thời điểm thử.
- Khi RabbitMQ chưa bật, ba worker lưu lần lượt 6, 1 và 6 tin vào SQLite. Sau khi chạy `docker compose -f server.compose.yml up -d`, cả ba gửi bù hết. PostgreSQL có 7 tin duy nhất và mỗi outbox về 0.
- Đã kiểm tra 7 tin trên cùng cơ sở dữ liệu thử bằng Ollama và OpenRouter. Lượt cuối cả hai đều tạo 7 thông báo xem trước. OpenRouter gán tin iOS Engineer Intern vào `frontend` và Android Security Engineer Intern vào `data_ai`. Chất lượng phân nhóm cần được đánh giá thêm.
- Bài thử dùng Docker WSL với mạng Docker riêng và PostgreSQL/RabbitMQ tạm. Cần kiểm tra kết nối trên bốn VM qua Tailscale và đăng thử trên kênh Telegram thật khi có cấu hình nhận tin.

### Mở rộng sang bảy bảng tin tuyển dụng

- Thêm SmartRecruiters Posting API vào bộ thu thập. Đọc tin công khai theo từng trang tại Việt Nam và lấy chi tiết cho tin mới đạt bộ lọc. Tin hết hạn giữa lần đọc danh sách và lần lấy chi tiết được bỏ qua. Giao thức RabbitMQ và lược đồ PostgreSQL giữ nguyên.
- Trên WSL, chạy ba project worker với bảy bảng theo [hướng dẫn](../recruitment/README.md#chia-nguồn-cho-ba-worker). Truy vấn `SELECT job->>'source', count(*), count(*) FILTER (WHERE job->>'description' <> '') FROM recruitment_jobs GROUP BY 1 ORDER BY 1` xác nhận 82 tin duy nhất có mô tả sau lọc địa điểm/cấp bậc. GeoComply 6, ShopBack 1, Bosch Group 73, Gameloft 2. NAVER Vietnam, Renesas Electronics và Grab phản hồi nhưng có 0 tin khớp tại thời điểm thử.
- Lượt này kiểm tra nguồn, worker, RabbitMQ và PostgreSQL. Chưa đánh giá phân nhóm AI cho toàn bộ 82 tin. ITviec và TopCV chưa được cấu hình vì chưa xác minh feed phù hợp.

### Mở rộng lên 12 bảng tin qua bốn API

- Thêm bộ đọc Ashby cho tin được công bố trên bảng tin và bổ sung 5 bảng là KMS Technology, Axon, Bjak, Dedale Intelligence và Endava. Giữ phạm vi địa lý Việt Nam và Intern/Fresher. Lời mời nộp hồ sơ chung cho cơ hội tương lai được loại ở bước lọc.
- Chạy lại ba project worker WSL theo bảng phân công trong [README tuyển dụng](../recruitment/README.md#chia-nguồn-cho-ba-worker). RabbitMQ chuyển về PostgreSQL 83 tin duy nhất có mô tả. Máy 2 đưa về 8, máy 3 đưa về 2 và máy 4 đưa về 73. KMS đóng góp 1 tin Agentic AI Engineering Intern mới. Bảy bảng còn lại phản hồi nhưng không có tin khớp.
- Đã thử API Ashby thật với Bjak và Dedale. Mẫu giả lập kiểm tra trường công khai, địa điểm Việt Nam, khóa chống trùng ổn định và việc loại lời mời chung. Chưa chạy AI phân nhóm trên cả 83 tin.

### Quét liên tục và phân nhóm AI trên ba worker

- `JOB_POLL_SECONDS` mặc định 60 giây. Worker quét theo lịch riêng của mỗi nguồn và thử gửi SQLite outbox mỗi giây khi RabbitMQ sẵn sàng. Kiểm thử giả lập xác nhận nguồn chậm không chặn nguồn nhanh, lượt quét lại không tạo bản ghi trùng và HTTP 429 có `Retry-After: 180` hoãn đúng nguồn trong 180 giây.
- Với Local, máy 1 loại trùng rồi giao việc qua `linuxck.jobs.ai.v1`. Ba worker chạy Ollama cục bộ và gửi kết quả về `linuxck.jobs.ai.v1.results`. Với API, máy 1 vẫn gọi OpenRouter. Thông báo Telegram do máy 1 phụ trách ở cả hai chế độ.
- Dùng các lệnh Compose trong [hướng dẫn tuyển dụng](../recruitment/README.md#bật-ai-local-trên-worker) để chạy thử trên WSL với năm bảng tin. Ba tiến trình Ollama nhận lần lượt 3, 4 và 3 trong 10 tin thật. Dừng riêng AI máy 3, máy 4 xử lý tin mô phỏng tiếp theo, cả ba tiến trình thu thập vẫn hoàn thành lượt quét thứ hai sau khoảng 68 giây. PostgreSQL vẫn có đúng 10 tin thật.
- Lượt thử dùng Telegram xem trước và mạng Docker trên WSL. Cần kiểm thử trên ba VM 8 GB qua Tailscale và bật kênh Telegram thật khi đã có cấu hình.

### Phát hành Docker Hub bản tuyển dụng `0.1.0-rc.1` ngày 30/11/2026

- Máy 1 dùng `bachcp10/linuxck-jobs-server:0.1.0-rc.1` (digest `sha256:b784d311306312453e45e15bc411b43696120da6e01087840781f86ed2006006`). Ba worker dùng chung `bachcp10/linuxck-jobs-worker:0.1.0-rc.1` (digest `sha256:04061ed379ce1ab2562d1cd4106279c73a820b4960dc590ec9812d1293252e6c`). Cả hai dùng `linux/amd64`. Build từ bản làm việc cục bộ trên nhánh `codex/job-alerts`, chưa có commit phát hành.
- Kiểm thử `docker build --target server` và `docker build --target worker` với `recruitment/Dockerfile`. Chạy bộ cài `python -m recruitment.install` từ thư mục trống cho cả bốn vai trò. `docker compose config --quiet` là lệnh kiểm tra cấu hình khi triển khai. Bài thử kiểm tra cấu hình bằng `docker compose config --format json`, cả hai dịch vụ worker dùng chung image, `.env` có quyền `0600` và giữ nguyên khi chạy lại.
- Với cấu hình sinh từ image, thử `docker compose up -d`, `docker compose --profile local stop` rồi `docker compose --profile local start`. Trong lần kiểm tra PostgreSQL, đã có kết quả xem trước Telegram từ cả ba worker trên tin thật. WSL thử bằng mạng Docker chung, PostgreSQL và RabbitMQ tạm, cùng model Ollama đã tải.
- Sau khi push, dùng `docker pull --platform linux/amd64` với cấu hình Docker trống, đối chiếu digest và chạy lại bộ cài từ hai image vừa kéo. Khi đưa lên VM, làm theo [hướng dẫn cài từ Docker Hub](../recruitment/README.md#cài-trên-vm-mới-hoặc-chạy-thử-song-song) và kiểm tra kết nối Tailscale cùng kênh Telegram thật.

### Thay trực tiếp trên VM đã cài bản chứng khoán

- [Hướng dẫn thay tại chỗ](../recruitment/THAY-BAN-CU.md) dùng lại image tuyển dụng `0.1.0-rc.1`, thư mục Compose và `.env` hiện có. Docker Compose thay `backend` và `worker` bằng `compose.override.yaml`. PostgreSQL giữ bảng cũ và thêm `recruitment_jobs`. RabbitMQ dùng cổng, URL và thông tin xác thực hiện có. Worker giữ volume và ghi SQLite tuyển dụng vào tệp riêng.
- Đã chạy hai khối lệnh trong hướng dẫn trên WSL từ một bản cài kiểu `0.1.0-rc.2` có Beszel Hub được gộp qua Compose include. Sau `docker compose up -d --no-build backend` và lệnh thay worker, ID PostgreSQL, RabbitMQ và Beszel Hub giữ nguyên. Bản ghi PostgreSQL và tệp mẫu trong volume worker còn đọc được. Tin tuyển dụng thật vào chung RabbitMQ và có kết quả AI Local ở chế độ Telegram xem trước.
- Bài thử WSL dùng mạng Docker nội bộ, PostgreSQL và RabbitMQ tạm, model Ollama đã tải trước. Kiểm tra `docker compose stop` theo dịch vụ rồi `docker compose start` trên worker Local và thử quay lại hai image chứng khoán. Cả dữ liệu mẫu cũ lẫn bảng tuyển dụng vẫn tồn tại. Máy 1 của bộ VM thật đang ngoại tuyến trên Tailscale lúc kiểm tra nên chưa áp dụng vào VM.
- Tệp chuyển đổi dùng biến `TELEGRAM_ENABLED` hiện có. Đã kiểm tra trên WSL rằng sau khi đổi tham chiếu trong `compose.recruitment.yaml`, `docker compose config --format json` đọc giá trị `true` từ `.env` cũ.

### Giao diện và nút cho thông báo tuyển dụng Telegram

- `recruitment/telegram.py` định dạng nội dung tin và xử lý **Xem tin gốc**, **Lưu tin**, **Bỏ lưu**, **Tin đã lưu**. Máy 1 tự tạo bảng `telegram_saved_jobs` và đọc sự kiện Telegram khi cấu hình chat cá nhân. Cấu hình biến môi trường của bản đang chạy được dùng lại. Giao tiếp RabbitMQ với worker giữ nguyên.
- Build cục bộ `docker build --target server -t linuxck-jobs-server:0.1.0-rc.2 -f recruitment/Dockerfile .`. Chạy `python -m unittest discover -v -s recruitment/tests` trong môi trường đã cài `distributed/requirements.txt` và đặt `TEST_POSTGRES_DSN` trỏ tới cơ sở dữ liệu PostgreSQL thử nghiệm trống. Trên WSL đã chạy 5 test với PostgreSQL 16 tạm và Telegram API giả lập, gồm trường hợp bấm nút Start trên liên kết có tham số của bot. Đã kiểm tra thẻ tin, giới hạn độ dài callback, xem trước, nhóm/kênh, gửi, lưu lặp, phân trang, bỏ lưu và từ chối thao tác ngoài chat cá nhân đã cấu hình.
- Đã phát hành `bachcp10/linuxck-jobs-server:0.1.0-rc.2` cho `linux/amd64` (sha256:8da86b34691675fdec8ff005cccd20814fa96c00687eee289115cf878c6526dc). Đã pull bằng cấu hình Docker trống và đối chiếu khớp image kiểm thử. [Cập nhật tại chỗ trên máy 1](../recruitment/THAY-BAN-CU.md#cập-nhật-giao-diện-telegram-trên-máy-1). Cần xác nhận lúc vận hành VM bằng nút Start và thử lưu trong chat Telegram thật. Ba worker dùng image hiện có.

### Kiểm tra Xingchi trực tiếp từ image tuyển dụng

- Kiểm tra lại từ image server `0.1.0-rc.2` với model `gpt-6.1-sol`. `GET /v1/models` trả HTTP 200 và liệt kê model. Bộ phân loại gọi `POST /v1/responses` nhận HTTP 403 với thông báo nhà cung cấp chỉ hỗ trợ các client lập trình được liệt kê và từ chối script/SDK gọi trực tiếp. `POST /v1/chat/completions` trả HTTP 400 vì Xingchi đã tắt endpoint.
- Thử với tiêu đề và mô tả tuyển dụng mẫu. Khóa chỉ truyền qua stdin cho tiến trình thử nghiệm. Dự án vẫn có chế độ AI Local và chế độ API qua nhà cung cấp cho phép gọi trực tiếp.

### Hướng dẫn chuyển ba worker trên VM đang dùng

- Khối lệnh trong [hướng dẫn worker](../recruitment/THAY-BAN-CU.md#máy-2-3-4--giữ-thư-mục-linuxck-worker) đọc `WORKER_ID` và dùng lại `MASTER_ADDRESS` từ cấu hình hiện có. Thêm `compose.recruitment.yaml` vào Compose. Worker Local dùng `docker compose start` để bật cả ba dịch vụ.
- Trên WSL đã pull image worker từ Docker Hub và thử sinh cấu hình cho ba ID với các biến thể không có override, có `compose.override.yaml` và có `compose.override.yml`. `docker compose config --quiet` và đối chiếu cấu hình JSON xác nhận 4, 5, 3 nguồn theo thứ tự, cùng kết nối AMQP, cùng volume cũ, giữ tệp override và không thêm trùng `COMPOSE_FILE` khi chạy lại. Lượt thử này kiểm tra cấu hình. Ba VM cần chạy các lệnh khởi động và xem log theo hướng dẫn.

### Chọn AI độc lập trên cả bốn máy

- Máy 1 và các worker dùng cùng hàng đợi AI. Mỗi máy đọc `AI_MODE=local` hoặc `api` từ cấu hình của mình. Máy 1 lưu và phát kết quả qua Telegram, đồng thời phân loại với ID `server-1`. Kết quả RabbitMQ bổ sung `mode`; kết quả cũ thiếu trường này tiếp tục được hiểu là `local`. Khi cập nhật, nâng máy 1 trước.
- Đã build cục bộ `linuxck-jobs-server:0.1.0-rc.3` và `linuxck-jobs-worker:0.1.0-rc.2` bằng `docker build --target server|worker -f recruitment/Dockerfile`. `docker compose config --format json` xác nhận cấu hình cài mới và in-place tự bật Ollama theo từng `.env`. Cấu hình nâng cấp giữ kết nối AMQP, volume và thiết lập Telegram cũ.
- Cụm WSL cô lập chạy RabbitMQ, PostgreSQL, hai Ollama thật và một API giả lập. Truy vấn `SELECT ai_worker, ai_mode, count(*) FROM recruitment_jobs GROUP BY 1,2` ghi nhận máy 1 Local xử lý 3, máy 2 API xử lý 4, máy 3 Local xử lý 2 và máy 4 API xử lý 3. Một kết quả cũ được nhận riêng. Sau khi dừng máy 2, bốn tin tiếp theo vẫn xử lý xong. Gửi lại bốn tin không làm tăng số bản ghi. Bộ kiểm thử Telegram cũng chạy lại thành công với PostgreSQL thử nghiệm.
- [Hướng dẫn cấu hình AI từng máy](../recruitment/AI-TUNG-MAY.md) mô tả cách dùng lớp Compose nâng cấp. VM thật cần cập nhật và kiểm tra cấu hình API của từng máy.
- Đã phát hành `bachcp10/linuxck-jobs-server:0.1.0-rc.3` (sha256:d988e7e124cd974950aa8da88e2dac33358f011e9feb8ebd4a15c71c98a0f670) và `bachcp10/linuxck-jobs-worker:0.1.0-rc.2` (sha256:3f07f9deeff7a998f003f4ac89c3974bd33628f78966fd87197bdc578732d551) cho Ubuntu Server `linux/amd64`. Đã pull cả hai qua Docker chưa đăng nhập, xác minh trùng image kiểm thử và tạo được `compose.ai.yaml` từ giao diện cài đặt đóng gói. [Lệnh cập nhật từng VM](../recruitment/AI-TUNG-MAY.md#nâng-cấp-các-vm-đang-chạy).

### Triển khai worker 4 trên VM hoangbach ngày 01/12/2026

- Qua SSH, xác minh `WORKER_ID=worker-4`. Đã áp dụng hai lớp `compose.recruitment.yaml` và `compose.ai.yaml` cho image `bachcp10/linuxck-jobs-worker:0.1.0-rc.2`. Collector hoạt động với cấu hình RabbitMQ cũ và volume `market-data`. `docker compose logs --tail 12 worker` ghi nhận RabbitMQ đã xác nhận 72 tin sau khi kết nối lại máy 1. Đọc SQLite ở chế độ chỉ đọc cho kết quả 72 bản ghi, 0 bản ghi chờ gửi.
- Sau khi ổ VMware lên 40 GB, mở rộng `/dev/sda3` bằng `growpart`, cập nhật PV bằng `pvresize` và chạy `lvextend -r -L 30G /dev/ubuntu-vg/ubuntu-lv`. `df -h /var/lib/containerd` xác nhận filesystem gốc 30 GB, trống 23 GB trước khi tải Ollama. Worker dùng `AI_MODE=local`.
- Docker Hub ngắt tải image Ollama khoảng 3,4 GB. Đã đóng gói image chạy CPU `linuxck-ollama-cpu:0.40.19` từ Ollama chính thức cùng phiên bản (digest nguồn `sha256:7e8c7ba387b11b09dcce1eff1118b1ab433564ed263434a7730c209f2ee346f4`). Đã thử model trên WSL, chuyển image qua SSH, đối chiếu ID `sha256:97aa8364f7204c1d81791c996ea8493c3f19781d69f9f337ff887b053bb34d7c` và cập nhật image Ollama trong `compose.ai.yaml` của riêng worker 4. Tệp `compose.ai.ollama-original.yaml` chứa cấu hình trước khi đổi. Image CPU hiện nằm trên WSL và worker 4.
- `docker compose exec -T ollama ollama list` xác nhận `qwen3-embedding:0.6b`. Log `ai-worker` xác nhận `AI consumer ready, node=worker-4 mode=local`. Kiểm tra riêng bằng `docker compose exec -T ai-worker python -m recruitment.ai` với một tin thật lấy từ PostgreSQL trả nhóm `other`. Kiểm tra qua SSH trên máy 1 thấy backend chạy, RabbitMQ healthy và có nhiều log `notification=sent`. Bản Telegram hiện tại phản hồi Start trong chat cá nhân đã cấu hình.

### Bot Telegram cho nhiều tài khoản

- Dev build `linuxck-jobs-server:0.1.0-rc.4` bằng `docker build --target server -t linuxck-jobs-server:0.1.0-rc.4 -f recruitment/Dockerfile .`. Image ID `sha256:c4bd43dd2f69154351917d37e5f1010e5cb2e075529003ea42199b69a40cbef3`.
- Bot mở menu qua Start trong từng chat riêng. Người mới bấm Bật nhận tin để nhận các tin thu thập sau khi đăng ký. PostgreSQL lưu trạng thái đăng ký và lần gửi theo chat. Danh sách đã lưu vẫn tách theo chat. Đích mặc định `TELEGRAM_CHAT_ID` vẫn nhận tin như trước nếu chưa tắt trong chat riêng. Máy chủ không phát lại các tin đã gửi hay đã xem trước.
- `python -m unittest discover -v -s /tests` trong image với `TEST_POSTGRES_DSN` trỏ đến PostgreSQL 16 cô lập đã qua 7 bài kiểm thử. Đã thử hai tài khoản bấm Start, đăng ký, tắt thông báo, bỏ qua tin cũ với người mới, lưu độc lập và giữ trạng thái gửi khi khởi động lại.
- Ngày 01/12/2026 đã nạp image đã kiểm thử vào máy 1 qua SSH và cập nhật riêng backend lên `linuxck-jobs-server:0.1.0-rc.4`. File quay về là `compose.ai.yaml.before-telegram-1796095692`. Log xác nhận Telegram bật, PostgreSQL có hai bảng mới và RabbitMQ healthy. Cần xác nhận lần đầu từ một tài khoản Telegram khác.

### Triển khai mới worker 2 ngày 01/12/2026

- Cài mới `bachcp10/linuxck-jobs-worker:0.1.0-rc.2` trong `/root/linuxck-worker` trên VM Ubuntu 22.04. Dùng bộ cài trong image với `--user 0:0 --worker-id worker-2`. Tệp `.env` tạo với quyền `0600`. Kết nối dùng cổng 5672 hiện có của máy 1. Cần bật lại dịch vụ RabbitMQ trên máy 1 khi chuẩn bị worker.
- Đã mở rộng `/dev/sda3` trong ổ VMware 40 GB và cấp 30 GB cho filesystem gốc. Sau cài đặt còn 20 GB trống. Dùng lại image Ollama CPU đã kiểm thử từ worker 4. Tải model `qwen3-embedding:0.6b`, kiểm tra Ollama healthy và log `AI consumer ready, node=worker-2 mode=local`. Bộ thu thập báo `RabbitMQ confirmed 7 jobs`. Một tin thật đọc từ PostgreSQL phân loại thử ra nhóm `backend` từ `python -m recruitment.ai`.
- `docker compose ps` trong thư mục worker xác nhận ba dịch vụ đang chạy. Beszel project `neon-monitor` vẫn chạy trên cùng VM.
- Theo xác nhận của người dùng, đã xóa container, image, mạng Compose, thư mục dữ liệu và bản sao lưu của NEON Worker cũ trên worker 2. `df -h /` tăng từ 20 lên 22 GB trống. Sau khi dọn, ba dịch vụ tuyển dụng vẫn chạy, Ollama báo healthy và Beszel báo running.

### Thay giám sát NEON bằng Beszel LinuxCK trên worker 2

- Đã gỡ Compose `neon-monitor` và xóa thư mục cũ theo xác nhận của người dùng. Xóa thêm 13 tệp rời được chỉ định trong `/root`. Worker tuyển dụng vẫn chạy.
- Beszel Hub LinuxCK trên máy 1 từng khởi động khi IP Tailscale chưa gắn và không bind được cổng 8090. Khi IP đã sẵn sàng, `docker compose start beszel-hub` trong `~/linuxck-server` đưa Hub hoạt động trở lại. Kiểm tra `/api/health` từ máy 1 và worker 2 đều trả 200.
- Thêm hệ thống `worker-2` trên Hub và tạo agent riêng trong `~/linuxck-monitor` với image `henrygd/beszel-agent:0.21.2` và `restart: unless-stopped`. Token riêng ở `.env` quyền 0600 trên VM. Đã xác nhận log WebSocket kết nối thành công và dashboard có dữ liệu CPU, RAM và ổ đĩa.


### Thẻ tin Telegram tiếng Việt trên máy 1

- `recruitment/telegram.py` tách tiêu đề, công ty, địa điểm, nhóm và cấp bậc. Nút **Xem tin gốc** có kiểu `primary` ở hàng riêng. Hai nút lưu nằm hàng dưới trong chat cá nhân. Nút **Bật nhận tin** có kiểu `success`.
- `recruitment/translation.py` dùng Ollama `qwen3:1.7b` trên máy 1 để dịch trích đoạn. Giữ thuật ngữ tuyển dụng và CNTT trong bản dịch. Phần hình thức làm việc trên thẻ dùng tiếng Việt. `recruitment/server.py` lưu phần mô tả đã xử lý vào `recruitment_jobs.telegram_description_vi` và dùng chung cho các người nhận. Nếu dịch không thành công, thẻ vẫn gửi kèm liên kết gốc.
- Build image `linuxck-jobs-server:0.1.0-rc.6` với ID `sha256:99c4399b7b1f66c5199a6087368724ccfc59e1164de90ae3390e39911e1c749f`. `python -m unittest discover -v -s /tests` trong image với PostgreSQL 16 cô lập đạt 9/9 test. Ollama máy 1 dịch hai mẫu trong 4,7 và 2,8 giây, giữ các cụm Fresher Embedded Software, C/C++, REST API, Java và Spring Boot.
- Đã nạp image qua SSH, cập nhật riêng backend máy 1 và kiểm tra log `Telegram=True`, Ollama healthy, cột lưu bản tiếng Việt có thể truy vấn. Bản sao Compose trước nâng cấp là `compose.ai.yaml.before-vietnamese-1796104759` (RC.5) và `compose.ai.yaml.before-vietnamese-1796104617` (RC.4). Giao thức worker giữ nguyên. Cần xem màu nút trên ứng dụng Telegram đang dùng khi nhận tin mới. Image phát hành theo quy trình duyệt trong `docs/RELEASE.md`.

### Trang quản trị tuyển dụng

- Trang tiếng Việt ở `recruitment/admin/` lấy dữ liệu từ API chỉ đọc `GET /api/overview`. `recruitment/telemetry.py` xử lý tín hiệu RabbitMQ, phiên hoạt động, tổng thời gian và lỗi theo dịch vụ. PostgreSQL lưu trạng thái trong `recruitment_runtime`.
- Đã build hai image cục bộ `linuxck-jobs-server:admin-preview` và `linuxck-jobs-worker:admin-preview`. Chạy `python -m unittest discover -v -s /tests` với PostgreSQL 16 tạm đạt 11/11. Cụm WSL xác nhận một tin mẫu đi từ collector qua RabbitMQ, được worker 2 phân loại và xuất hiện cùng số đếm, chế độ API và tín hiệu trong dashboard.
- Đã mở trang trên Chrome và kiểm tra **Làm mới** cùng bố cục 375 px. Bản thử cục bộ chạy ở `127.0.0.1:18084`. Hướng dẫn cập nhật cụm thật nằm trong [README tuyển dụng](../recruitment/README.md#trang-quản-trị-tuyển-dụng).

### Nhật ký hoạt động và dashboard trên máy thật

- RC.7 ghi mốc bắt đầu/kết thúc và kết quả từng lượt quét, phân loại và gửi Telegram. Giao diện lọc theo máy và thời gian, vẽ tổng thời lượng theo ngày, hiển thị 50 lượt gần nhất trong thời gian lưu 7 ngày. Đã build server và worker, chạy 11/11 test với PostgreSQL 16 cô lập, gồm khử lượt trùng và cộng đúng thời lượng.
- Máy 1 đã chạy `linuxck-jobs-server:0.1.0-rc.7`, image ID `sha256:65bf6fb792a9421964efdd3fcdededa01417e0a073b939f8ee7c347f940c4258`. Bản quay về là `compose.ai.yaml.before-admin-1796183186`. Đã xác nhận `GET /api/overview` và `GET /api/activity/server-1`, với 82 tin và 14 lượt Telegram đã gửi tại thời điểm kiểm tra. Mở từ Windows qua SSH tunnel cục bộ `127.0.0.1:18085`.
- Worker 2 đã cập nhật collector và AI lên `linuxck-jobs-worker:0.1.0-rc.7` sau xác thực SSH. Image ID `sha256:b37f988e1eab259d6d1e76a797986829e9d75afdb98326fbb6c7bd6f0147b738`. Bản Compose quay về là `compose.yaml.before-admin-1796183540`. Đã xác minh hai dịch vụ online, AI Local, 4 lượt quét thật trong trang quản trị, tổng 5,12 giây và 0 lỗi ở lượt kiểm tra đầu.
- Cụm WSL cô lập cũng xác nhận nhật ký collector và AI đi qua RabbitMQ tới API, giữ hai mốc thời gian và tách đúng theo máy. Worker 3 và 4 đang offline tại lần kiểm tra. Cần nạp image worker RC.7, cập nhật hai tiến trình trên từng VM rồi kiểm tra qua dashboard.

### Xem tin gần đây trên Telegram

- RC.8 thêm nút **Xem tin gần đây** vào menu Start. Ba mốc 1, 2 và 7 ngày dùng `received_at` của tin đã phân loại vào nhóm phù hợp. Danh sách có 5 tin mỗi trang và cập nhật cùng một tin nhắn khi đổi mốc hoặc trang. Chỉ đọc PostgreSQL, không tạo đăng ký hay lượt gửi.
- Đã build `linuxck-jobs-server:0.1.0-rc.8` với ID `sha256:cc0e80673ce035b525e18163c9d3f4f8c6be6c5ac6f61c658f005c9f8b164000`. Chạy `python -m unittest discover -v -s /tests` với PostgreSQL 16 cô lập đạt 12/12.
- Đã nạp RC.8 qua SSH, xác nhận Telegram bật và API dashboard hoạt động. Kiểm tra đọc trên PostgreSQL thật với HTTP Telegram giả lập cho kết quả đúng Start, ba mốc và 5 liên kết mỗi trang đầu. Không phát tin thử. Tệp quay về là `compose.ai.yaml.before-recent-1796183943`.

### Lịch sử phiên chạy của từng máy

- Server RC.9 lưu các phiên của backend máy 1 và collector máy 2–4 trong PostgreSQL. API `GET /api/sessions/{node}` phân trang 20 phiên và trả tổng từ lúc theo dõi. Phiên trước khi nâng cấp chỉ có thời lượng từng phần. Không cần thay image worker cho thay đổi này.
- `python -m unittest discover -v -s /tests` với PostgreSQL 16 cô lập đạt 12/12. Đã kiểm tra tổng thời gian qua khởi động lại, loại thời gian mất tín hiệu, tách phiên và máy chưa có dữ liệu.
- Đã nạp `linuxck-jobs-server:0.1.0-rc.9` vào máy 1, image ID `sha256:07c21826e7c9fbd6f556bd69a41554fb1c8581b1b2f24808ef3cd603509d0456`. Đã xác nhận API phiên worker 2 giữ tổng 2.937 giây lúc cập nhật và Telegram vẫn bật. Tệp quay về là `compose.ai.yaml.before-uptime-1796186508`.

### Hiển thị dữ liệu trước khi có web

- PostgreSQL giữ 82 tin nhận trước khi triển khai web. Bảng mới **Lịch sử tin đã lưu** hiển thị tất cả tin trong cơ sở dữ liệu, với giờ nhận, nguồn và máy phân loại; không suy ra thời lượng quét lịch sử từ thời điểm nhận tin. Log Docker kiểm tra chỉ có container hiện tại.
- RC.10 đã nạp trực tiếp lên máy 1, image ID `sha256:9e1d323ca8872e3c202d528015555edff87c7eb3946ab3a727a8453b75fc3194`. Kiểm thử PostgreSQL 12/12, API thật hiển thị 82 tin và 20 tin ở trang đầu. Telegram và API phiên worker 2 hoạt động. Tệp quay về là `compose.ai.yaml.before-stored-jobs-1796186659`.

### Thống kê trong nhật ký và triển khai worker 3

- Máy 1 chạy RC.11, nhóm **Lượt xử lý** và **Tin đã thu thập** trong cùng khu vực **Nhật ký công việc**. Kiểm thử 12/12. Trình duyệt thật xác nhận 2 tin ngày 30/11 và 80 tin ngày 01/12 theo giờ Việt Nam. Bản Compose quay về là `compose.ai.yaml.before-journal-ui-1796187176`.
- Worker 3 đã chạy RC.7 cho collector và AI qua phiên SSH do người dùng mở. Đã xác nhận 5 nguồn, AI Local với `qwen3-embedding:0.6b` và 5 lượt quét thật đầu tiên không lỗi. Trang hiển thị 3/4 máy gửi tín hiệu. Bản quay về là `compose.ai.yaml.before-admin-1796187177`.

### Thống kê toàn thời gian

- RC.12 bỏ lịch dọn nhật ký sau 7 ngày, mặc định **Toàn thời gian** cho số lượt, lỗi và thời lượng xử lý. Biểu đồ số tin lấy tất cả ngày có dữ liệu trong PostgreSQL. Bảng chi tiết lượt xử lý hiển thị 50 lượt gần nhất.
- Kiểm thử PostgreSQL 12/12, gồm lượt cũ hơn 7 ngày có trong tổng toàn thời gian. Đã cập nhật máy 1, xác nhận 82 tin từ 30/11 và 257 lượt quét của worker 2 tại thời điểm kiểm tra. Bản quay về là `compose.ai.yaml.before-all-time-1796187510`.
- Dữ liệu thật dùng Docker volume `linuxck-server_postgres-data`. Cập nhật web bằng cách thay image và chạy `docker compose up -d --no-deps backend` để giữ volume. Đã tạo `/root/linuxck-server/backups/recruitment-20261202-045933.dump`, SHA-256 `9cb4387f8a957dbf69a5f22e80adce0b5eaf79369cdafb8d57c4db1aabdd05cc`. Khôi phục thử với PostgreSQL 16 tạm cho kết quả 82 tin, 279 lượt xử lý và 7 phiên. Tệp sao lưu nằm trên đĩa máy 1.

### Kết quả chi tiết từng lượt quét

- RC.13 bổ sung `scan_counts` tùy chọn trong sự kiện collector, gồm `found`, `duplicate`, `filtered`, `saved`, `unreadable`. Server kiểm tra tổng và lưu JSONB trong PostgreSQL. Worker cũ vẫn được nhận như trước. Cột `jobs` giữ số lưu mới vào SQLite. Lượt lỗi hiển thị phần đã xét.
- Kiểm thử 14/14 với PostgreSQL 16 và hai nguồn HTTP mô phỏng. Máy 1 dùng server RC.13, cấu hình trước nâng cấp ở `compose.ai.yaml.before-scan-counts-1796188144`. Collector worker 2 dùng RC.13, bản quay về là `compose.yaml.before-scan-counts-1796188255`. API thật xác nhận ShopBack có 63 tin đã xét, gồm 62 ngoài bộ lọc, 1 trùng, 0 lưu mới và 0 lỗi đọc.
- Worker 3 mất kết nối trong lúc chuyển image. Worker 4 offline. Khi hai VM online, nạp `linuxck-jobs-worker:0.1.0-rc.13` và cập nhật riêng dịch vụ `worker` để gửi số liệu chi tiết.

### Cloudflare Tunnel cho trang giám sát

- `https://monitor.lesybach.id.vn` đi qua Tunnel `linuxck-monitor` tới `http://127.0.0.1:8080` trên máy 1. Đã kiểm tra trạng thái Healthy trên Cloudflare, trang HTTPS và `/api/overview` đều trả HTTP 200. Trang vẫn chạy trên VM nên cần máy 1 online.
- Connector `cloudflared` 2026.11.2 cài bằng gói Debian từ kho Cloudflare dành cho Ubuntu 22.04. `cloudflared-linuxck.service` đang chạy và được bật tự khởi động. Token được nạp từ tệp riêng qua systemd.
- Theo xác nhận của chủ dự án, route HTTPS hiện công khai trong giai đoạn thử. Khi có danh sách email thành viên, tạo Cloudflare Access cho toàn bộ hostname, bật Protect with Access ở route và kiểm tra người chưa đăng nhập không gọi được API.

### Tổng số tin đã gửi Telegram

- RC.14 đếm tin riêng biệt từ trạng thái `recruitment_jobs.notify_state` và kết quả `telegram_deliveries.state`. Dashboard hiển thị tổng tin đã gửi và số lượt thành công có ghi người nhận. Dữ liệu đã gửi trước khi ghi theo từng người vẫn được tính từ trạng thái trong PostgreSQL.
- Kiểm thử PostgreSQL 16 đạt 15/15, gồm tin gửi trước khi có bảng lượt gửi và tin gửi cho nhiều người. Máy 1 đã chạy RC.14, API xác nhận 82 tin lưu, 56 tin đã gửi, 14 lượt có ghi người nhận và 0 lượt cần kiểm tra. Bản Compose quay về là `compose.ai.yaml.before-telegram-totals-1796191933`.
- RC.15 bỏ dòng đếm lượt theo người nhận khỏi ô tổng quan. API giữ các trường thống kê tương thích. Máy 1 đã chạy RC.15, 15/15 bài kiểm thử đạt và trang trả 4 ô tổng quan, trong đó ô Telegram hiện 56 tin. Bản Compose quay về là `compose.ai.yaml.before-telegram-ui-1796192606`.
- RC.16 khôi phục mục Cụm 4 máy trên `admin.lesybach.id.vn`. Cloudflare phục vụ JavaScript cũ khiến trang dừng trước khi hiển thị danh sách máy. HTML dùng `Cache-Control: no-store` và URL CSS/JS mang phiên bản theo nội dung tệp. `recruitment/admin.py` và `recruitment/tests/test_admin.py` chứa thay đổi. Chạy `python -m unittest discover -s recruitment/tests` trong image server với PostgreSQL 16 riêng, đạt 15/15. Trình duyệt hiển thị đủ Máy 1–4, 2/4 máy phát tín hiệu lúc xác minh. Bản Compose quay về là `compose.ai.yaml.before-assets-cache-1796192837`.

### Đồng nhất thời lượng phiên và tổng thời gian

- RC.17 bổ sung `observed_session_seconds` cho API tổng quan từ phiên đã lưu trong PostgreSQL. Thẻ máy dùng thời lượng này cho phiên hiện tại để cùng cách tính với tổng thời gian dựa trên tín hiệu. Thay đổi nằm trong `recruitment/admin.py` và hai tệp giao diện `recruitment/admin/admin.js`, `recruitment/admin/index.html`.
- `python -m unittest discover -v -s /tests` với PostgreSQL 16 cô lập đạt 15/15, gồm kiểm tra phiên kết nối lại sau khi mất tín hiệu trong `recruitment/tests/test_admin.py`. Máy 1 chạy RC.17. API qua tên miền xác nhận phiên hiện tại, tổng và lịch sử phiên Máy 3 đều là 3.835 giây tại thời điểm đối chiếu. Bản Compose quay về là `compose.ai.yaml.before-session-duration-1796201866`.

### Lưu lịch sử khi máy 1 tắt

- RC.18 bổ sung `recruitment/history.py`, bảng SQLite `history_outbox`, hàng đợi bền `linuxck.jobs.history.v1`, giờ `collected_at` của tin và thời lượng phiên theo checkpoint. Server chống trùng theo ID lượt quét và dùng thời lượng cao nhất của mỗi phiên. Dashboard dùng giờ phát hiện cho biểu đồ và hiển thị riêng giờ máy 1 nhận. Worker cũ tiếp tục báo theo giao thức cũ.
- Chạy `python -m unittest discover -v -s /tests` với PostgreSQL 16 và RabbitMQ 3.13 cô lập, đạt 16/16. Bài kiểm thử `recruitment/tests/test_history.py` xác nhận 262 lượt từ SQLite sau khi mở lại, lượt cũ hơn 7 ngày, không cộng trùng và phân biệt giờ phát hiện với giờ nhận. `node --check recruitment/admin/admin.js` đạt.
- Máy 1 và bộ thu thập Máy 3 chạy RC.18. Dashboard đã nhận 5 lượt quét có thống kê chi tiết và phiên SQLite của Máy 3. Máy 2, 4 offline lúc kiểm tra. Bản Compose quay về lần lượt là `compose.ai.yaml.before-offline-history-1796202726` và `compose.ai.yaml.before-offline-history-1796202880`. Cập nhật worker sau server, khi quay về thực hiện theo thứ tự ngược lại.
- Phát hành từ cây mã nguồn dựa trên commit `4f5e1c3` cùng các thay đổi RC.14–RC.18 đang có. Đã pull lại hai tag trên Docker Hub và đối chiếu digest server `sha256:d4c2c35775d0956504c61e4050be965f094240f600f8412fc5939fb9c572ea05`, worker `sha256:bf3e0a99a872bb401140f3b8c63b844270b510e178d16076abdaa8c6f45efeb7`. Lệnh cập nhật ở [hướng dẫn phát hành](RELEASE.md#bản-tuyển-dụng-010-rc18).
