# 夸克频道监控

视界 Horizon 是中文影视探索与频道任务面板，使用 React、TypeScript、Vite、Tailwind CSS、shadcn/ui 风格组件和 FastAPI。FastAPI 提供密码登录、签名 Cookie 会话、队列与频道状态读取，三渠道（Re0/dian115/hdhaven）直连，资源进 115 后不负责整理。凭据保存在视界自己的配置目录，浏览器端不接触密钥。

[变更记录](CHANGELOG.md) · [AI 批量识别](docs/ai-batch-identification.md) · [运行诊断与构建核验](docs/operations.md)

## 本地演示

需要 Docker 和 Docker Compose。先复制环境模板并设置自己的管理密码和会话密钥。

```sh
cp .env.example .env
# 编辑 .env，设置 ADMIN_PASSWORD 和 SESSION_SECRET
# 保持 MOCK_DATA=true 可直接预览演示数据
docker compose up --build
```

打开 `http://localhost:8080`。首次登录密码取自 `.env` 中的 `ADMIN_PASSWORD`。`ADMIN_PASSWORD` 为空时登录会被拒绝。不要将真实密码、令牌或 `.env` 提交到 Git。正式部署请使用长随机密码，并将 `COOKIE_SECURE=true`（需通过 HTTPS 访问）。

也可分别启动开发服务。

```sh
cd frontend && npm install && npm run dev
# 另一个终端
cd .. && python3 -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements.txt
MOCK_DATA=true ADMIN_PASSWORD='choose-a-private-value' SESSION_SECRET='your-own-secret' \
  uvicorn backend.main:app --reload --port 8000
```

Vite 开发服务器将 `/api` 请求代理到 `localhost:8000`。

## 视界自己的配置目录

由部署人员在 compose 环境变量中注入连接配置，不要放入前端构建变量。

| 环境变量                        | 说明                                                                                                                       |
| ------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| `ADMIN_PASSWORD`                | 管理页面登录密码，必须自行设置                                                                                             |
| `SESSION_SECRET`                | Cookie 签名密钥，必须设置为随机长字符串                                                                                    |
| `GOPEED_BASE_URL`               | Gopeed API 地址，默认 `http://gopeed:9999`                                                                                 |
| `GOPEED_TOKEN`                  | Gopeed API token，仅后端访问下载任务                                                                                       |
| `DOWNLOADS_HOST_PATH`           | 宿主机下载目录，挂载到视界和 CD2 可见的 `/app/Downloads`                                                                     |
| `DOWNLOADS_DIR`                 | 容器内下载目录，默认 `/app/Downloads`                                                                                      |
| `CD2_DOWNLOADS_PATH`            | CD2 容器看到的下载目录，默认 `/app/Downloads`                                                                               |
| `MOCK_DATA`                     | `true` 使用演示数据，`false` 读取视界自己的数据与配置                                                                    |
| `HORIZON_DATA_HOST_PATH` | 宿主机数据目录，挂载到 `/data` |
| `HORIZON_CONFIG_HOST_PATH` | 宿主机配置目录（含 horizon.env、TG 会话、渠道凭据），挂载到 `/config` |
| `COOKIE_SECURE`                 | HTTPS 部署设为 `true`，浏览器只通过安全连接发送会话 Cookie                                                                 |
| `PORT`                          | 宿主机映射端口，默认 `8080`                                                                                                |

生产部署示例。在 `.env` 中设置好管理密码、随机 `SESSION_SECRET`，再编辑 compose 配置或设置路径变量。

```dotenv
MOCK_DATA=false
HORIZON_DATA_HOST_PATH=/opt/1panel/apps/horizon/data
HORIZON_CONFIG_HOST_PATH=/opt/1panel/apps/horizon/config
GOPEED_BASE_URL=http://gopeed:9999
COOKIE_SECURE=true
```

配置目录需包含 horizon.env（TMDB/TG/115/Emby 凭据）与 TG 会话文件；三渠道账号在设置页填写。入口反向代理需启用 HTTPS。启动命令为 `docker compose up -d --build`，查看日志用 `docker compose logs -f quark-ui`。

## 页面和数据

桌面和移动端使用悬浮底部导航，包含探索、频道、任务及设置。探索页提供 TMDB 电影/剧集搜索筛选、追剧日历和 TMDB 榜单，详情页展示真实频道资源与缺集状态。订阅页的 TMDB 趋势/搜索、TMDB 榜单都是真实来源，不提供假数据回退。队列、频道和待比较数据每 10 秒轮询。设置页通过 FastAPI 读写视界自己的设置与渠道凭据（密码只写不读、脱敏返回）。

手动频道转存由视界自有任务链处理。后端将夸克链接提交给 Gopeed 扩展，使用 `/app/Downloads`，下载完成后用 ffprobe 检查文件并按 `剧名 (年份) {tmdb-ID} SxxExx` 命名，再直接复制到 CD2 挂载目录（默认 `/CloudNAS/视界/频道`，设置页可改） 并删除本地下载文件。CD2 gRPC 只用于读取上传进度。自有任务存储在 `/secrets/channel_messages.db` 的 `media_transfer_tasks` 表，自动转存由视界自己的订阅规则触发。自有任务优先按 TMDB 剧集集号去重，并结合 Emby 缺集状态避免重复下载。
Gopeed 夸克扩展的 `max_file_count` 若小于 2000，视界会在解析前通过 Gopeed 扩展设置接口只更新此字段；Cookie 和其它扩展设置不读取或覆盖。解析接口返回的完整文件列表为空时不建任务；对验收分享 `094d52802c52`，少于 205 个文件会拒绝创建下载并明确报出解析数量。

API 页面请求需具备登录会话。`POST /api/login`、`POST /api/logout`、`GET /api/session`、`GET /api/dashboard`（兼容别名）、`GET /api/overview`、`GET /api/queues`、`GET /api/channels`、`GET /api/channel-messages`、`POST /api/channel-actions`、`GET /api/pending`、`GET/PUT /api/settings`、`GET /api/integrations`、`GET /api/discover`、`GET /api/discover/genres`、`GET /api/discover/search?q=`、`GET /api/media/{type}/{id}`、`GET /api/calendar`、`GET /api/emby/missing/{type}/{id}`、`GET /api/media-resources/{id}`、`GET /api/rankings`、`POST/DELETE /api/subscriptions`、`GET /api/cd2/uploads`、`GET /api/channel-messages` 和公开的 `GET /rss.xml`。TMDB key 只从视界配置目录 `horizon.env` 读取并仅由后端用于请求。频道弹窗的“转存到 115”会创建视界自有下载任务。

## 文件结构

```text
frontend/       React + TypeScript + Tailwind + shadcn 风格源码组件
backend/        FastAPI 登录、插件 API 代理和数据适配
Dockerfile      多阶段构建，最终镜像同时提供静态页面和 API
docker-compose.yml
.env.example
```

## shadcn/ui 源码组件

组件源码放在 `frontend/src/components/ui`，包含 Button、Card、Badge、Input、Textarea、Switch、Tabs 和 Progress。主题通过 CSS 变量配置，`frontend/src/lib/utils.ts` 提供 `cn` 工具。下载与上传队列使用响应式卡片列表，避免窄屏表格横向溢出。

## 频道消息数据库

频道消息数据库位于 `/secrets/channel_messages.db`，由 `quark-ui-secrets` named volume 持久化。表 `channel_messages` 以 `(channel_id, message_id)` 为主键，`channel_sync_state` 保存每个频道的最旧已抓消息 ID、最新消息 ID、入库数量、回填完成状态和错误。首次请求频道消息后，后台使用视界配置目录里的 Telegram session 开始增量和历史回填，页面请求不会等待整轮回填。

备份时停止或暂停写入后复制 `channel_messages.db` 及其 `-wal`、`-shm` 文件，恢复时一起放回 `/secrets`。RSS 出口为公开只读的 `/rss.xml`，可用 `channel`、`type=quark` 和 `limit` 参数过滤。频道分页接口为登录后的 `/api/channel-messages?channel_id=...&page=1&page_size=20`。

## 动态频道列表

频道列表读取视界设置中的 `monitor_channels`，每行一个频道标识。新增频道会在下一次读取设置时自动创建同步任务，开始增量抓取和历史回填，并自动出现在频道下拉与 RSS 过滤中。移除频道只从当前页面和 RSS 隐藏，SQLite 历史保留，重新加入同一频道后可恢复查看和继续同步。

数据库升级说明：已有 `channel_sync_state` 数据库启动时只补充 `title` 和 `username` 两列，保留原有消息、游标和回填状态，不会清库。下一次频道同步会把 Telegram entity 的真实频道名与 username 写入这些字段。

探索搜索会并行查询 TMDB 与频道 SQLite。频道搜索按 TMDB ID 聚合分享，模糊搜索使用 SQLite FTS5 trigram 索引；点选频道资源分组进入详情后可查看同一数据库中的分享列表。
