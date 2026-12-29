# 视界 Horizon

多渠道影视资源站：把观影 GYING、Re0、dian115、hdhaven 四个资源渠道和 TG 频道监控的资源送进 115 网盘。文件进 115 后整理不归视界，由 TTD 或 MoviePilot 负责。

一个仓库，三种版本，共享同一份核心库：

| 版本 | 状态 | 说明 |
| --- | --- | --- |
| 独立版 | 运行中 | Docker 部署，探索 / 频道 / 任务 / 设置四导航，全功能 |
| MP 插件版 | 0.4.2 | MoviePilot 插件，补 MP 没有的渠道、频道监控、夸克下载；订阅、整理、命名、通知用 MP 的 |
| TTD 插件版 | 规划中 | 补四渠道聚合与频道监控，整理 / STRM / 反代用 TTD 的 |

## 功能

- **四渠道搜索转存**：观影 GYING、Re0、dian115、hdhaven 按 TMDB 编号搜，只取 115 / 夸克资源；积分渠道各有自动解锁上限，手动转存不受限
- **TG 频道监控**：频道消息全量入库、TMDB 匹配、AI 辅助识别、待确认处理；自动转存只转已订阅的 TMDB 编号，没订阅或没匹配编号一律不转
- **转存链路**：115 分享同盘转存；夸克经 Gopeed 下载、规范命名（带 `{tmdb-id}`）、CD2 上传；同集只留大文件，磁盘预留保护
- **缺集判断**：以 Emby 媒体库缺集为准去重，订阅 `tmdb_id` 全链路透传
- **任务中心**：下载 / 上传 / 失败三组，海报、集号、进度、重试
- **RSS 出口**：频道消息 `/rss.xml` 公开只读

## 架构

模块化单体 + 六边形（端口 / 适配器），详见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) 与 [ADR](docs/adr/)。

```text
core/
  domain/    纯业务规则：命名、标题、任务、订阅、去重
  ports/     接口：渠道、下载器、上传器、网盘、通知、仓储
  app/       用例编排：搜索转存、频道同步、识别、任务中心
  infra/     实现：四渠道、CD2、SQLite、AI 识别
  registry.py  扩展点注册表：加渠道 = 实现接口 + 登记一行
backend/     独立版适配器：FastAPI 路由（main.py 只做组装）
frontend/    独立版前端：React + TypeScript + Tailwind + shadcn/ui
mp-plugin/   MP 插件版：Vue 联邦组件 + core 打包（horizon_core）
docs/        架构、ADR、运维、UI 预览流程
```

依赖只能向内，领域层不碰网络、文件和环境变量，守卫测试自动检查。宿主已有的配置不重复填：MP 版读 MP 的 TMDB 与 115 存储，115 Cookie 因官方开放接口无分享转存能力而单独填。

## 独立版快速开始

需要 Docker 和 Docker Compose。

```sh
cp .env.example .env
# 编辑 .env，设置 ADMIN_PASSWORD 和 SESSION_SECRET
docker compose up -d --build
```

打开 `http://localhost:8080` 登录。正式部署请用长随机密码并开启 HTTPS（`COOKIE_SECURE=true`）。不要把真实密码、令牌或 `.env` 提交到 Git。

主要环境变量：

| 变量 | 说明 |
| --- | --- |
| `ADMIN_PASSWORD` / `SESSION_SECRET` | 登录密码与会话签名密钥，必须自行设置 |
| `MOCK_DATA` | `true` 演示数据，`false` 真实数据 |
| `HORIZON_DATA_HOST_PATH` / `HORIZON_CONFIG_HOST_PATH` | 数据与配置目录（horizon.env、TG 会话、渠道凭据） |
| `GOPEED_BASE_URL` / `GOPEED_TOKEN` | Gopeed 下载器地址与令牌 |
| `DOWNLOADS_HOST_PATH` | 下载目录，视界与 CD2 共同可见 |
| `COOKIE_SECURE` / `PORT` | HTTPS 部署设 `true`；宿主机端口默认 `8080` |

渠道账号、TG 登录、115 Cookie、Emby 连接在设置页填写，凭据只存服务端、脱敏返回。

## MP 插件版

MoviePilot v3 本地插件仓库方式安装：

```sh
python3 mp-plugin/scripts/build_mp_plugin.py   # 打包 core 为 horizon_core
# 将 mp-plugin/package.v3.json 与 mp-plugin/plugins.v3/ 同步到 MP 的本地插件仓库目录
# MP 环境变量 PLUGIN_LOCAL_REPO_PATHS 指向该目录（容器内路径）
```

插件界面：左侧边栏（手机底部导航）频道监控 / 任务 / 设置。设置里填四渠道账号与积分上限、115 Cookie、Gopeed 地址令牌；TMDB 与 115 存储读 MP 宿主配置。频道监控与任务列表接入中，现由独立版运行。

## 开发

```sh
# 后端测试
python3 -m pytest backend/ -q
# 独立版前端
cd frontend && npm install && npm run dev
# 插件前端
cd mp-plugin/frontend && npm install && npm run build
```

UI 改动走分支 + PR + 预览确认，见 [docs/ui-preview.md](docs/ui-preview.md)。合并后删除分支，仓库只留 `main` 与在途分支。

## 文档

- [变更记录](CHANGELOG.md)
- [架构](docs/ARCHITECTURE.md) · [ADR](docs/adr/)
- [运行诊断与构建核验](docs/operations.md)
- [AI 批量识别](docs/ai-batch-identification.md)
- [UI 预览流程](docs/ui-preview.md)
