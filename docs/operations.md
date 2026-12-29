# Horizon 运行诊断与构建核验

## 构建与版本核对

在仓库根目录运行 `scripts/build-horizon.sh`。需要 Git、Bash 和可用的 Docker。脚本只从当前提交的归档构建本地镜像，不包含未提交的改动，也不会启动容器或推送镜像。

默认镜像名为 `horizon-horizon:<完整提交号>`，可通过 `HORIZON_IMAGE` 更改仓库名。脚本核对 OCI 标签 `org.opencontainers.image.revision`，并将 UTC 时间、提交号、镜像名、本地镜像 ID 和 `RepoDigests` 追加到 `.git/horizon-builds/images.tsv`。CI 产物 `horizon-image-record` 也包含这份记录。

仅本地构建时 `RepoDigests` 通常为空。本地镜像 ID 和仓库清单摘要用途不同。如果另行发布至镜像仓库，发布后还应记录仓库名和 `@sha256` 摘要。可用下面的只读命令核对运行中的镜像。

```sh
image_id=$(docker inspect --format '{{.Image}}' horizon)
docker image inspect --format '{{.Id}} {{index .Config.Labels "org.opencontainers.image.revision"}} {{json .RepoDigests}}' "$image_id"
```

保留现有 Compose 工作流时，可在干净工作区执行 `HORIZON_GIT_SHA=$(git rev-parse HEAD) docker compose build horizon`。这个命令会读取工作区文件，版本标记由调用者提供。没有传入版本号的构建会显示 `unknown`。不要在运行环境中覆盖 `HORIZON_GIT_SHA`。核验时应对照构建记录、运行中镜像 ID、标签和应用报告的 `revision`。

## 诊断接口

`GET /api/health` 保持公开，返回 `{"ok":true}`，只用于确认 API 能响应。登录管理界面后，在同一站点访问 `GET /api/diagnostics`。未经登录返回 401。该接口按需查询本地 SQLite 并读取进程内统计，不主动探测外部服务。

| 字段 | 用途 |
| --- | --- |
| `revision`、`sampled_at` | 应用报告的源码版本和本次采样时间 |
| `workers` | `media` 媒体同步循环、`download_scheduler` 下载调度循环、`channels` 频道循环。`running` 说明后台任务仍存活，睡眠等待期间也为真 |
| `dependencies` | `gopeed_tasks` 任务快照、`cd2_uploads` 上传列表、`115_uploads` 上传状态查询，包括内部分页在内的一次完整调用计一次 |
| `tasks` | 按 `stage` 和 `status` 汇总非终态任务。`oldest_age_seconds` 从创建时刻起算，`longest_idle_seconds` 从最后一次记录更新起算。记录更新不保证文件有进展 |

`workers` 和 `dependencies` 都返回开始、最近成功和最近失败时间、在途数、已结束调用数、失败次数、失败率、最近一次和累计耗时。`duration_buckets` 是以毫秒为单位的非累积直方图，键为区间上界，`inf` 表示超过 15 秒。尚无样本时失败率为空，取消不计入失败。统计按进程独立，重启后清零。工作循环可能捕获依赖错误后正常结束，因此需要同时观察依赖和积压。独立的界面进度刷新不计入 Gopeed 对账统计。

## 上线后观察与回退

1. 部署前保存旧镜像 ID、当前配置和一致的 SQLite 备份。首次启动会建立调度和剧集查询索引，大库应先在副本上测量初始化时间。
2. 部署后核对版本，检查后台最近成功时间和依赖失败次数。若 `submit` 长时间滞留，先核对 Gopeed 任务列表是否完整、有无多个匹配，避免直接重建任务。
3. 建议采集至少一周且覆盖业务高峰。按相邻样本的计数差计算区间失败率和耗时分布，单独处理重启。结合容器 CPU、内存、磁盘和积压变化决定是否调整轮询或并发。
4. 需要回退时切回已核验的旧镜像和配置，保留当前任务库和下载目录。新增索引可保留。恢复旧数据库会丢失新任务，应先核对在途任务和备份时间。

## 本地验证

在隔离 Python 环境中，从仓库根目录运行以下命令。CI 使用 Python 3.12 和 Node.js 22。

```sh
python -m pip install -r backend/requirements-test.txt
python -m pytest -q backend
(cd frontend && npm ci && npm run build)
```
