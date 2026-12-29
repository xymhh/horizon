# 视界 Horizon 规范架构（2026-12-29 Howard 定：最规范、可扩展、不能乱）

## 架构风格

模块化单体 + 六边形（端口/适配器）。一个仓库、一个核心、三宿主适配器（独立版 / MP 插件 / TTD 插件）。不拆微服务：单人维护，拆服务只会增加运维和联调成本；模块边界靠依赖规则和自动检查守住，不靠网络隔离。

## 分层与依赖方向（只能向内）

```
适配器层 adapters/     独立版 FastAPI、MP 插件、TTD 插件 —— 只做翻译：宿主 API/配置/页面 ↔ 应用服务
应用层 core/app/       用例编排：搜索转存、频道监控一轮、任务调度、缺集补齐 —— 只依赖领域层和端口
领域层 core/domain/    纯业务规则：订阅判定、去重洗版、命名、标题识别、任务状态机 —— 不依赖任何外部库
端口层 core/ports/     接口定义：渠道、下载器、上传器、网盘、媒体库、通知、时钟、存储
基础设施 core/infra/   端口实现：四渠道站点、Gopeed、CD2、115、Emby、SQLite —— 只实现端口，不反向调用应用层
```

硬规则（自动检查守卫，违反即测试失败）：
1. domain 不 import 任何第三方库、不读环境变量、不碰文件系统和网络
2. app 只 import domain 和 ports，不 import infra 和适配器
3. infra 只 import ports 和 domain 类型，不 import app
4. 适配器只 import app 和 infra 的组装入口（composition root），不直接碰 domain 内部
5. 全局状态禁止：状态归属明确（任务仓储、频道仓储、设置仓储），通过构造注入，不用模块级单例和全局变量
6. 配置只有一个入口：强类型 Settings 对象由适配器构建后注入，核心内不读 env、不读文件

## 扩展点（可扩展性的落点）

| 扩展场景 | 做法 | 不许做的事 |
|---|---|---|
| 新增资源渠道 | 实现 ChannelPort + 注册表登记一行 | 改搜索编排代码、加 if-else 分支 |
| 新增宿主（第四种版本） | 新写一个适配器，复用 app/domain/infra | 复制核心逻辑 |
| 新增下载器/上传器 | 实现 DownloaderPort/UploaderPort | 在任务编排里写死 Gopeed/CD2 |
| 新增识别方式（AI/规则/小模型） | 实现 IdentifierPort，策略可组合 | 把识别逻辑塞进频道监控流程 |
| 新增通知渠道 | 实现 NotifierPort | 业务代码里直接发 TG/微信 |
| 业务规则变化（去重/洗版/命名） | 只改 domain，单测覆盖 | 在适配器或 infra 里打补丁 |

渠道、下载器、上传器、识别器全部走注册表（registry）：配置里启用哪个用哪个，新增实现不改编排代码。这是「后续修改不乱」的关键。

## 模块划分（按业务能力，不按技术角色）

```
core/
├── domain/
│   ├── media.py        # 媒体标识、季集、命名规则
│   ├── subscription.py # 订阅判定、只转已订阅
│   ├── dedupe.py       # 同集去重、留大文件、洗版判定
│   ├── task.py         # 任务状态机与状态流转规则
│   └── title.py        # 标题清洗与识别结果类型
├── ports/
│   ├── channel.py      # 资源渠道端口
│   ├── downloader.py   # 下载器端口
│   ├── uploader.py     # 上传器端口
│   ├── drive.py        # 网盘端口（115 转存/列目录）
│   ├── library.py      # 媒体库端口（Emby 缺集/入库状态）
│   ├── notifier.py     # 通知端口
│   └── repository.py   # 任务/频道/设置仓储端口
├── app/
│   ├── search_transfer.py   # 搜索→选资源→转存用例
│   ├── channel_monitor.py   # 频道一轮监控用例
│   ├── task_scheduler.py    # 下载/上传调度用例
│   └── missing_fill.py      # 缺集补齐用例
├── infra/
│   ├── channels/       # gying/re0/dian115/hdhaven 实现
│   ├── gopeed.py  cd2.py  drive115.py  emby.py
│   └── sqlite_repos.py
└── registry.py         # 扩展点注册表
adapters/
├── standalone/         # 现 backend/ 瘦身：路由拆分到 routes/，main.py 只组装
├── moviepilot/         # MP 插件适配器（P1）
└── tgtodrive/          # TTD 插件适配器（后续）
```

## 演进纪律

- 每个模块有明确对外接口（__init__ 只导出接口），内部文件不许被外部直接 import
- 跨模块只传领域类型和 DTO，不传 dict 裸数据、不传宿主对象
- 新功能先问：属于哪个业务模块、走哪个扩展点；答不上来先补架构再写代码
- 依赖规则、模块大小（单文件超 800 行报警）、循环依赖进 CI 检查
- 架构决策记 ADR（docs/adr/），改架构先写 ADR 说明为什么

## 落地顺序（在 feat/core-extract 分支上继续，不合并浅抽取版）

1. P0.5a 骨架：建 domain/ports/app/infra 目录与注册表，现有 core 模块归位，依赖守卫测试升级
2. P0.5b 编排下沉：main.py 里的任务工人、频道同步、识别流水线拆进 app/ 用例，路由拆 routes/，main.py 降到只组装（目标 < 500 行）
3. P0.5c 状态收口：全局状态进仓储与注入，删 backend 垫片，配置强类型化
4. 每步全量测试失败数不增加、独立版冒烟通过；全部完成才合并部署
