# UI 预览流程

目的：UI 改动先在预览环境看真实效果，确认满意才进生产，不再拿线上当试验场。

## 流程

1. UI 改动开分支、提 PR，不直接改 `main`。
2. GitHub Actions（`.github/workflows/preview.yml`）自动用模拟数据构建前端，
   部署到预览站并把链接评论到 PR。主入口是自定义域名
   <https://preview.xymhh.us.ci>（Workers 静态资产，配置 `wrangler.preview.jsonc`）；
   `pages.dev` 在 Howard 的网络下打不开（TLS 被干扰），只作分支历史留档。
   自定义域名每次部署覆盖为最新 PR 的版本。
3. Howard 打开预览链接（手机电脑都行）确认。预览右下角有「预览 · 模拟数据 · 提交号」
   标记，提交号对上 PR 最新提交才算看到新版。
4. 确认后合并 PR，合并后才由 Muse 从 `main` 部署生产。
5. 不满意就继续在分支上改，每次推送都会更新同一个分支的预览链接。

## 模拟数据

- 开关：构建时 `NEXT_PUBLIC_MOCK=1`。接口走 `frontend/src/mock.ts`，数据全是编的，
  不连生产、不带凭据；写操作（保存设置、转存、订阅等）只改内存副本，刷新还原。
- 覆盖探索（电影/剧集/日历/榜单/已订阅）、详情四渠道资源、频道四页签与未匹配识别卡、
  任务下载/上传/失败三组、设置八组状态，数据量按真实规模（长标题、大列表计数）。
- 生产构建不带开关，`vite.config.ts` 会把 `./mock` 指到空占位，模拟数据不进生产包。
- 本地看模拟版：`cd frontend && NEXT_PUBLIC_MOCK=1 pnpm dev`。

## 一次性配置（仓库管理员）

预览部署需要两个 GitHub Actions secret（仓库 Settings → Secrets and variables → Actions）：

- `CLOUDFLARE_API_TOKEN`：在 Cloudflare 控制台创建，只给
  Account → Workers Scripts → Edit 和 Account → Cloudflare Pages → Edit 权限。
  不要把令牌发到聊天或写进仓库。
- `CLOUDFLARE_ACCOUNT_ID`：管 Workers/Pages 的那个 Cloudflare 账号 ID
  （不是管隧道/DNS 的主账号）。

没配 secret 时工作流只构建验证、不部署，并在运行摘要里提示。
