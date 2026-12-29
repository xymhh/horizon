# ADR-0002 MP 插件 core 打包方式

状态：已接受（2026-12-29 P1）

## 背景
MP 插件从本地仓库目录（PLUGIN_LOCAL_REPO_PATHS 指向的仓库，含 package.v3.json 与 plugins.v3/<插件id>/）安装，插件代码运行在 MP 进程内，import 路径只有插件目录本身。共享 core 在仓库根 core/，插件运行时够不着；直接叫 core 又太通用，可能与宿主或其它插件的包冲突。

## 决策
构建脚本 `mp-plugin/scripts/build_mp_plugin.py` 把 core/ 复制进插件目录生成 `horizon_core/` 包，复制时把 `core.` 导入改写为 `horizon_core.`。生成物不进 git（.gitignore），改 core 后重跑一条命令重新打包。只打包 P1 需要的子集（domain/ports/app.manual_search/infra 渠道与 gopeed/drive115），频道监控等独立版编排不进插件包，P2 起按需放开排除清单。适配器 adapter.py 先试 horizon_core、回落仓库 core，本地测试不打包也能跑。

## 后果
好处：插件自包含、一条命令可重复打包、包名不冲突、包体积小。代价：打包是复制，装机前必须跑脚本（部署步骤写明）；生成物与源码可能漂移，靠脚本幂等和 CI/测试里跑一次打包冒烟兜底。

## 备选
软链 core 进插件目录（安装复制时软链可能失效/指向仓库路径，否）；把 core 发布成 pip 包（多一套发布流程，否）；插件运行时 sys.path  hack 仓库路径（生产没有仓库，否）。
