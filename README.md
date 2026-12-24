# 夸克频道监控

视界 Horizon 是中文影视探索与频道任务面板，使用 React、TypeScript、Vite、Tailwind CSS、shadcn/ui 风格组件和 FastAPI。FastAPI 提供密码登录、签名 Cookie 会话、队列与频道状态读取，并代理 ttd 插件设置接口。浏览器端不会接触 `TTD_API_TOKEN`。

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

## 连接 bero 上的 ttd

由部署人员在 compose 环境变量中注入连接配置，不要放入前端构建变量。

| 环境变量                        | 说明                                                                                                                       |
| ------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| `ADMIN_PASSWORD`                | 管理页面登录密码，必须自行设置                                                                                             |
| `SESSION_SECRET`                | Cookie 签名密钥，必须设置为随机长字符串                                                                                    |
| `TTD_BASE_URL`                  | ttd OpenAPI 地址，默认 `http://ttd:12366`                                                                                  |
| `TTD_API_TOKEN`                 | ttd Bearer token，仅由后端读取                                                                                             |
| `TTD_USERNAME` / `TTD_PASSWORD` | 未设置 Bearer token 时用于 ttd 网页会话登录，仅由后端读取                                                                  |
| `GOPEED_BASE_URL`               | Gopeed API 地址，默认 `http://gopeed:9999`                                                                                 |
| `GOPEED_TOKEN`                  | Gopeed API token，仅后端访问下载任务                                                                                       |
| `DOWNLOADS_HOST_PATH`           | 宿主机下载目录，挂载到视界和 CD2 可见的 `/app/Downloads`                                                                     |
| `DOWNLOADS_DIR`                 | 容器内下载目录，默认 `/app/Downloads`                                                                                      |
| `CD2_DOWNLOADS_PATH`            | CD2 容器看到的下载目录，默认 `/app/Downloads`                                                                               |
| `TTD_DB_HOST_PATH`              | 宿主机 ttd db 目录（含 `user.env`、`media_discovery.db`），容器只读挂载到 `/ttd-db`                                          |
| `TTD_DB_DIR`                    | 容器内 ttd db 路径，默认 `/ttd-db`                                                                                         |
| `MOCK_DATA`                     | `true` 使用演示数据，`false` 读取插件数据文件并调用 ttd                                                                    |
| `PLUGIN_DATA_HOST_PATH`         | 宿主机插件 data 目录，本地默认挂载 `./mock-data`，生产请设置为 `/opt/1panel/apps/ttd/db/toolbox/plugins/quark-to-115/data` |
| `COOKIE_SECURE`                 | HTTPS 部署设为 `true`，浏览器只通过安全连接发送会话 Cookie                                                                 |
| `PORT`                          | 宿主机映射端口，默认 `8080`                                                                                                |

生产部署示例。在 `.env` 中设置好管理密码、随机 `SESSION_SECRET`、ttd 地址和令牌，再编辑 compose 配置或设置路径变量。

```dotenv
MOCK_DATA=false
PLUGIN_DATA_HOST_PATH=/opt/1panel/apps/ttd/db/toolbox/plugins/quark-to-115/data
TTD_DB_HOST_PATH=/opt/1panel/apps/ttd/db
TTD_BASE_URL=http://ttd:12366
GOPEED_BASE_URL=http://gopeed:9999
COOKIE_SECURE=true
```

确保容器可访问 `TTD_BASE_URL`，并将插件 data 目录只读挂载。若 ttd 与本项目不在同一 Docker 网络，请把服务加入可互通网络或设置可访问的内部地址。入口反向代理需启用 HTTPS。启动命令为 `docker compose up -d --build`，查看日志用 `docker compose logs -f quark-ui`。

## 页面和数据

桌面和移动端使用悬浮底部导航，包含探索、频道、任务及设置。探索页提供 TMDB 电影/剧集搜索筛选、追剧日历和 TTD 榜单缓存，详情页展示真实频道资源与缺集状态。订阅页的 TMDB 趋势/搜索、ttd 榜单缓存和自填白名单都是真实来源，不提供假数据回退。队列、频道和待比较数据每 10 秒轮询。设置页通过 FastAPI 读写 `/api/toolbox/plugins/quark-to-115/settings`，服务端补齐新增字段默认值，并保留插件接口未知字段后合并回写。

手动频道转存由视界自有任务链处理。后端将夸克链接提交给 Gopeed 扩展，使用 `/app/Downloads`，下载完成后用 ffprobe 检查文件并按 `剧名 (年份) {tmdb-ID} SxxExx` 命名，再直接复制到 CD2 挂载目录 `/CloudNAS/TTD/频道` 并删除本地下载文件。CD2 gRPC 只用于读取上传进度。自有任务存储在 `/secrets/channel_messages.db` 的 `media_transfer_tasks` 表，插件定时自动转存仍保持启用。自有任务优先按 TMDB 剧集集号去重，并结合 Emby 缺集状态避免重复下载。
Gopeed 夸克扩展的 `max_file_count` 若小于 2000，视界会在解析前通过 Gopeed 扩展设置接口只更新此字段；Cookie 和其它扩展设置不读取或覆盖。解析接口返回的完整文件列表为空时不建任务；对验收分享 `094d52802c52`，少于 205 个文件会拒绝创建下载并明确报出解析数量。

API 页面请求需具备登录会话。`POST /api/login`、`POST /api/logout`、`GET /api/session`、`GET /api/dashboard`（兼容别名）、`GET /api/overview`、`GET /api/queues`、`GET /api/channels`、`GET /api/channel-messages`、`POST /api/channel-actions`、`GET /api/pending`、`GET/PUT /api/settings`、`GET /api/integrations`、`GET /api/discover`、`GET /api/discover/genres`、`GET /api/discover/search?q=`、`GET /api/media/{type}/{id}`、`GET /api/calendar`、`GET /api/emby/missing/{type}/{id}`、`GET /api/media-resources/{id}`、`GET /api/rankings`、`POST/DELETE /api/subscriptions`、`GET /api/cd2/uploads`、`GET /api/channel-messages` 和公开的 `GET /rss.xml`。TMDB key 只从 ttd `user.env` 读取并仅由后端用于请求。频道弹窗的“转存到 115”会创建视界自有下载任务。插件 `manual_inbox` 仍保留给插件定时自动转存使用。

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

频道消息数据库位于 `/secrets/channel_messages.db`，由 `quark-ui-secrets` named volume 持久化。表 `channel_messages` 以 `(channel_id, message_id)` 为主键，`channel_sync_state` 保存每个频道的最旧已抓消息 ID、最新消息 ID、入库数量、回填完成状态和错误。首次请求频道消息后，后台复用 TTD 的 Telegram session 开始增量和历史回填，页面请求不会等待整轮回填。

备份时停止或暂停写入后复制 `channel_messages.db` 及其 `-wal`、`-shm` 文件，恢复时一起放回 `/secrets`。RSS 出口为公开只读的 `/rss.xml`，可用 `channel`、`type=quark` 和 `limit` 参数过滤。频道分页接口为登录后的 `/api/channel-messages?channel_id=...&page=1&page_size=20`。

## 动态频道列表

频道列表始终读取 TTD 插件设置中的 `monitor_channels`，每行一个频道标识。新增频道会在下一次读取设置时自动创建同步任务，开始增量抓取和历史回填，并自动出现在频道下拉与 RSS 过滤中。移除频道只从当前页面和 RSS 隐藏，SQLite 历史保留，重新加入同一频道后可恢复查看和继续同步。

数据库升级说明：已有 `channel_sync_state` 数据库启动时只补充 `title` 和 `username` 两列，保留原有消息、游标和回填状态，不会清库。下一次频道同步会把 Telegram entity 的真实频道名与 username 写入这些字段。

探索搜索会并行查询 TMDB 与频道 SQLite。频道搜索按 TMDB ID 聚合分享，模糊搜索使用 SQLite FTS5 trigram 索引；点选频道资源分组进入详情后可查看同一数据库中的分享列表。
