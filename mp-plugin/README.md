# 视界 Horizon MP 插件版

一个仓库三版本之 MP 版：共享 `core/`，本目录是 MP 适配器（只做翻译）。

## 结构
- `package.v3.json` 本地插件仓库清单（MP 的 PLUGIN_LOCAL_REPO_PATHS 指向本目录）
- `plugins.v3/horizon/__init__.py` 插件骨架：设置表单、详情页、API 端点，只走 `app.sdk`
- `plugins.v3/horizon/adapter.py` 组装根：插件配置 → core 用例服务
- `plugins.v3/horizon/horizon_core/` 构建生成物（不进 git），见 `docs/adr/0002`
- `scripts/build_mp_plugin.py` 打包 core 进插件目录

## 打包与安装（真机验收时）
1. `python3 mp-plugin/scripts/build_mp_plugin.py`
2. 把 `mp-plugin/` 同步到 bero，MP 环境变量 `PLUGIN_LOCAL_REPO_PATHS` 指向该目录
3. MP 插件市场出现「视界 Horizon」（本地仓库），安装并启用
4. 设置页填渠道账号与 115 Cookie；115 存储与 TMDB 读宿主已有配置，不重复填

## P1 范围
四渠道聚合手动搜索；115 分享转存进 `/Alist/影视/MP/转存`（MP 目录监控接手整理）；
夸克交 Gopeed 下载到 `mp-incoming`（交接脚本移入监控目录）。
频道监控 P2、STRM/缺集 P3、任务中心 P4。
