<script setup>
import { computed, onMounted, ref } from 'vue'
import Config from './Config.vue'

// 照视界独立版外壳：左侧边栏（logo + 导航）+ 右侧内容，手机顶部栏 + 底部导航。
// 主页是频道监控（P2 接入前预留骨架），设置复用 Config 组件。
const props = defineProps({
  initialConfig: { type: Object, default: null },
  api: { type: Object, default: null },
  initialScreen: { type: String, default: 'channels' },
})

const screen = ref(props.initialScreen === 'settings' ? 'settings' : 'channels')
const taskTab = ref('download')
const nav = [
  { id: 'channels', label: '频道监控', icon: 'mdi-radio-tower' },
  { id: 'tasks', label: '任务', icon: 'mdi-download-circle-outline' },
  { id: 'settings', label: '设置', icon: 'mdi-cog-outline' },
]
const currentLabel = computed(() => nav.find(n => n.id === screen.value)?.label || '')

function getApi() {
  return props.api || (typeof window !== 'undefined' ? window.MoviePilotAPI : null)
}

const status = ref(null)
const config = ref(props.initialConfig || null)
const configError = ref('')
const saveError = ref('')

onMounted(async () => {
  const api = getApi()
  if (!api?.get) return
  try {
    const res = await api.get('plugin/Horizon/status')
    status.value = res?.data || res || null
  } catch { status.value = null }
  if (!config.value) {
    try {
      const res = await api.get('plugin/Horizon')
      config.value = res?.data || res || {}
    } catch {
      // 拿不到现有配置就不渲染表单，避免空表单保存覆盖账号
      configError.value = '读取现有配置失败，请刷新重试；为避免覆盖已填账号，设置表单暂不显示。'
    }
  }
})

async function onSave(cfg) {
  const api = getApi()
  saveError.value = ''
  if (!api?.put) { saveError.value = '宿主 API 不可用，保存失败。'; return }
  try {
    await api.put('plugin/Horizon', cfg)
    config.value = cfg
  } catch {
    saveError.value = '保存失败，请重试。'
  }
}

const host = computed(() => status.value?.host || null)
const pluginEnabled = computed(() => status.value?.enabled)
</script>

<template>
  <div class="hz-shell">
    <!-- 左侧边栏（桌面） -->
    <aside class="hz-sidebar">
      <div class="hz-brand">
        <span class="hz-brand-mark">
          <svg viewBox="0 0 64 64" aria-hidden="true"><path d="M6 32C14 16 24 10 32 10s18 6 26 22C50 48 40 54 32 54S14 48 6 32Z" /><circle cx="32" cy="32" r="7" /></svg>
        </span>
        <span class="hz-brand-name">视界 Horizon</span>
      </div>
      <div class="hz-side-status">
        <span class="hz-dot" :class="pluginEnabled ? 'ok' : 'off'"></span>
        <span>{{ pluginEnabled == null ? '状态读取中' : pluginEnabled ? '插件运行中' : '插件未启用' }}</span>
      </div>
      <nav class="hz-nav" aria-label="视界导航">
        <button v-for="item in nav" :key="item.id" type="button"
                :class="{ active: screen === item.id }"
                :aria-current="screen === item.id ? 'page' : undefined"
                @click="screen = item.id">
          <v-icon size="19">{{ item.icon }}</v-icon>
          <span>{{ item.label }}</span>
        </button>
      </nav>
      <div class="hz-side-foot">频道监控由独立版运行<br />插件版 P2 接入</div>
    </aside>

    <!-- 右侧内容 -->
    <section class="hz-main">
      <header class="hz-topbar">
        <div class="hz-top-brand">
          <span class="hz-brand-mark sm">
            <svg viewBox="0 0 64 64" aria-hidden="true"><path d="M6 32C14 16 24 10 32 10s18 6 26 22C50 48 40 54 32 54S14 48 6 32Z" /><circle cx="32" cy="32" r="7" /></svg>
          </span>
          <span>视界 Horizon</span>
        </div>
        <div class="hz-crumb">{{ currentLabel }}</div>
        <span class="hz-online"><span class="hz-dot sm" :class="pluginEnabled ? 'ok' : 'off'"></span>{{ pluginEnabled ? '在线' : '未启用' }}</span>
      </header>

      <!-- 频道监控（主页，P2 预留） -->
      <div v-if="screen === 'channels'" class="hz-content">
        <div class="hz-monitor-line">
          <span class="hz-dot ok"></span>
          <strong>频道监控</strong>
          <span class="hz-muted">独立版运行中 · 插件版待接入</span>
        </div>

        <v-card variant="outlined" class="hz-card hz-status-card">
          <div class="hz-status-head">
            <div>
              <div class="hz-card-title">监控状态</div>
              <p class="hz-card-desc">
                TG 频道监控目前由独立版视界运行，消息入库、TMDB 匹配与自动转存都在独立版完成。
                插件版将在 P2 接入频道监控，接入后频道列表、待确认与最近消息会在这里管理，独立版届时停用避免重复转存。
              </p>
            </div>
            <span class="hz-badge">P2 接入</span>
          </div>
          <div class="hz-chips">
            <span class="hz-chip"><span class="hz-dot sm" :class="pluginEnabled ? 'ok' : 'off'"></span>插件{{ pluginEnabled ? '已启用' : '未启用' }}</span>
            <span class="hz-chip" v-if="host"><span class="hz-dot sm" :class="host.u115_storage ? 'ok' : 'warn'"></span>115 存储{{ host.u115_storage ? '已接入' : '未接入' }}</span>
            <span class="hz-chip"><span class="hz-dot sm warn"></span>频道监控待接入</span>
          </div>
        </v-card>

        <div class="hz-stats">
          <v-card v-for="s in ['待确认', '已匹配', '可转存', '未匹配']" :key="s" variant="outlined" class="hz-card hz-stat">
            <div class="hz-stat-value">—</div>
            <div class="hz-stat-label">{{ s }}</div>
            <div class="hz-stat-sub">P2 接入后统计</div>
          </v-card>
        </div>

        <div class="hz-columns">
          <v-card variant="outlined" class="hz-card">
            <div class="hz-card-title">频道列表</div>
            <div class="hz-skeleton" aria-hidden="true">
              <div v-for="i in 4" :key="i" class="hz-skel-row">
                <span class="hz-skel-avatar"></span>
                <span class="hz-skel-lines"><i class="w60"></i><i class="w40"></i></span>
                <span class="hz-skel-tag"></span>
              </div>
            </div>
            <p class="hz-empty">频道列表将在 P2 接入后显示，届时可在这里启停频道、查看每个频道的匹配情况。</p>
          </v-card>

          <v-card variant="outlined" class="hz-card">
            <div class="hz-card-title">待确认与最近消息</div>
            <div class="hz-skeleton" aria-hidden="true">
              <div v-for="i in 3" :key="i" class="hz-skel-msg">
                <span class="hz-skel-lines"><i class="w80"></i><i class="w50"></i></span>
                <span class="hz-skel-tag"></span>
              </div>
            </div>
            <p class="hz-empty">待确认版本与最近入库消息将在 P2 接入后显示，现在请在独立版视界处理。</p>
          </v-card>
        </div>
      </div>

      <!-- 任务（预留，照独立版三组） -->
      <div v-else-if="screen === 'tasks'" class="hz-content">
        <div class="hz-monitor-line">
          <span class="hz-dot warn"></span>
          <strong>任务</strong>
          <span class="hz-muted">转存与下载任务将在此管理 · 待接入</span>
        </div>
        <v-card variant="outlined" class="hz-card hz-status-card">
          <div class="hz-status-head">
            <div>
              <div class="hz-card-title">任务中心</div>
              <p class="hz-card-desc">
                照独立版分下载、上传、失败三组：夸克走 Gopeed 下载，115 分享直接转存，失败可重试。
                插件版任务列表随频道监控一并接入，接入前转存进度请在独立版视界与 MP 整理记录里看。
              </p>
            </div>
            <span class="hz-badge">待接入</span>
          </div>
          <div class="hz-chips">
            <button v-for="t in [{id:'download',label:'下载'},{id:'upload',label:'上传'},{id:'failed',label:'失败'}]" :key="t.id"
                    type="button" class="hz-chip hz-tab" :class="{ active: taskTab === t.id }" @click="taskTab = t.id">
              {{ t.label }}
            </button>
          </div>
          <div class="hz-skeleton" aria-hidden="true">
            <div v-for="i in 3" :key="i" class="hz-skel-row">
              <span class="hz-skel-avatar"></span>
              <span class="hz-skel-lines"><i class="w60"></i><i class="w40"></i></span>
              <span class="hz-skel-tag"></span>
            </div>
          </div>
          <p class="hz-empty">{{ taskTab === 'download' ? '下载任务' : taskTab === 'upload' ? '上传任务' : '失败任务' }}将在接入后显示，含海报、集号、进度与重试操作。</p>
        </v-card>
      </div>

      <!-- 设置 -->
      <div v-else class="hz-content hz-settings">
        <v-alert v-if="configError" type="warning" variant="tonal" class="hz-alert">{{ configError }}</v-alert>
        <v-alert v-if="saveError" type="error" variant="tonal" class="hz-alert">{{ saveError }}</v-alert>
        <Config v-if="config" :initial-config="config" :api="api" @save="onSave" />
        <div v-else-if="!configError" class="hz-loading">正在读取配置…</div>
      </div>
    </section>

    <!-- 手机底部导航（照独立版悬浮胶囊） -->
    <nav class="hz-bottom-nav" aria-label="视界导航">
      <button v-for="item in nav" :key="item.id" type="button"
              :class="{ active: screen === item.id }"
              :aria-current="screen === item.id ? 'page' : undefined"
              @click="screen = item.id">
        <v-icon size="19">{{ item.icon }}</v-icon>
        <span>{{ item.label }}</span>
      </button>
    </nav>
  </div>
</template>

<style scoped>
.hz-shell {
  --hz-gold: #e8b34b;
  --hz-green: #3ecf8e;
  display: flex; align-items: stretch; min-height: 640px;
  border: 1px solid rgb(var(--v-theme-on-surface), .1);
  border-radius: 18px; overflow: hidden;
  background: rgb(var(--v-theme-surface));
  color: rgb(var(--v-theme-on-surface));
  font-size: 14px; line-height: 1.5;
}
.hz-shell *, .hz-shell *::before, .hz-shell *::after { box-sizing: border-box; }

/* 侧边栏：照独立版 sidebar（深底、品牌行、状态行、金色选中态） */
.hz-sidebar {
  width: 232px; flex: none; display: flex; flex-direction: column; gap: 6px;
  padding: 18px 14px;
  background: rgb(var(--v-theme-on-surface), .035);
  border-right: 1px solid rgb(var(--v-theme-on-surface), .09);
}
.hz-brand { display: flex; align-items: center; gap: 11px; padding: 2px 6px 14px; border-bottom: 1px solid rgb(var(--v-theme-on-surface), .09); }
.hz-brand-name { font-size: 15px; font-weight: 700; letter-spacing: .01em; white-space: nowrap; }
.hz-brand-mark {
  width: 38px; height: 38px; display: grid; place-items: center; flex: none;
  border-radius: 12px; background: linear-gradient(145deg, #343a4a, #202630);
  border: 1px solid #343c49;
}
.hz-brand-mark.sm { width: 34px; height: 34px; border-radius: 11px; }
.hz-brand-mark svg { width: 27px; height: 27px; }
.hz-brand-mark path { fill: none; stroke: var(--hz-gold); stroke-width: 5; stroke-linejoin: round; }
.hz-brand-mark circle { fill: #eef1f6; }
.hz-side-status { display: flex; align-items: center; gap: 8px; padding: 12px 8px 6px; font-size: 12px; opacity: .75; }
.hz-nav { display: flex; flex-direction: column; gap: 4px; margin-top: 8px; }
.hz-nav button {
  display: flex; align-items: center; gap: 12px; min-height: 44px;
  padding: 0 14px; border: 0; border-radius: 10px; background: transparent;
  color: inherit; font-size: 14px; cursor: pointer; text-align: left; opacity: .82;
}
.hz-nav button:hover { background: rgb(var(--v-theme-on-surface), .06); opacity: 1; }
.hz-nav button.active {
  background: rgb(232 179 75 / .15); color: var(--hz-gold); opacity: 1; font-weight: 600;
}
.hz-side-foot { margin-top: auto; padding: 12px 8px 2px; font-size: 12px; line-height: 1.6; opacity: .55; border-top: 1px solid rgb(var(--v-theme-on-surface), .09); }

/* 右侧 */
.hz-main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.hz-topbar {
  display: flex; align-items: center; gap: 14px; min-height: 60px;
  padding: 0 22px; border-bottom: 1px solid rgb(var(--v-theme-on-surface), .09);
}
.hz-top-brand { display: none; align-items: center; gap: 10px; font-size: 15px; font-weight: 700; }
.hz-crumb { font-size: 14px; font-weight: 600; }
.hz-online { margin-left: auto; display: flex; align-items: center; gap: 7px; font-size: 12px; opacity: .75; }
.hz-content { padding: 22px; max-width: 1180px; width: 100%; margin: 0 auto; }
.hz-settings { padding: 6px 10px 18px; }
.hz-alert { margin: 14px 6px 0; border-radius: 12px; }
.hz-loading { padding: 32px; text-align: center; opacity: .65; }

.hz-dot { width: 10px; height: 10px; border-radius: 50%; flex: none; background: rgb(var(--v-theme-on-surface), .3); }
.hz-dot.sm { width: 8px; height: 8px; }
.hz-dot.ok { background: var(--hz-green); box-shadow: 0 0 0 4px rgb(62 207 142 / .16); }
.hz-dot.warn { background: #e8a13a; box-shadow: 0 0 0 4px rgb(232 161 58 / .16); }
.hz-dot.off { background: rgb(var(--v-theme-on-surface), .28); box-shadow: none; }
.hz-muted { opacity: .65; font-size: 13px; }

.hz-monitor-line { display: flex; align-items: center; gap: 9px; margin-bottom: 16px; font-size: 15px; }
.hz-card { border-radius: 16px !important; padding: 20px; }
.hz-status-card { margin-bottom: 14px; }
.hz-status-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.hz-card-title { font-size: 16px; font-weight: 650; }
.hz-card-desc { margin: 8px 0 0; font-size: 13px; line-height: 1.7; opacity: .75; max-width: 760px; }
.hz-badge {
  flex: none; padding: 4px 12px; border-radius: 999px; font-size: 12px; font-weight: 650;
  color: #17130b; background: var(--hz-gold);
}
.hz-chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 16px; }
.hz-chip {
  display: inline-flex; align-items: center; gap: 7px; padding: 6px 12px;
  border: 1px solid rgb(var(--v-theme-on-surface), .13); border-radius: 999px; font-size: 12px;
}
.hz-stats { display: grid; grid-template-columns: repeat(2, 1fr); gap: 14px; margin-bottom: 14px; }
@media (min-width: 900px) { .hz-stats { grid-template-columns: repeat(4, 1fr); } }
.hz-stat { padding: 16px 18px; }
.hz-stat-value { font-size: 24px; font-weight: 700; line-height: 1.15; opacity: .45; }
.hz-stat-label { font-size: 13px; font-weight: 600; margin-top: 4px; }
.hz-stat-sub { font-size: 12px; opacity: .55; margin-top: 2px; }
.hz-columns { display: grid; grid-template-columns: 1fr; gap: 14px; }
@media (min-width: 1024px) { .hz-columns { grid-template-columns: 1fr 1fr; align-items: start; } }
.hz-empty { margin: 14px 0 0; font-size: 13px; line-height: 1.65; opacity: .65; }

/* 骨架屏：预留区域的真实结构，不编造数据 */
.hz-skeleton { margin-top: 16px; display: flex; flex-direction: column; }
.hz-skel-row, .hz-skel-msg {
  display: flex; align-items: center; gap: 14px; padding: 13px 2px;
  border-top: 1px solid rgb(var(--v-theme-on-surface), .08);
}
.hz-skel-row:first-child, .hz-skel-msg:first-child { border-top: 0; padding-top: 2px; }
.hz-skel-avatar { width: 42px; height: 42px; border-radius: 12px; flex: none; background: rgb(var(--v-theme-on-surface), .08); }
.hz-skel-lines { flex: 1; display: flex; flex-direction: column; gap: 8px; }
.hz-skel-lines i { display: block; height: 11px; border-radius: 6px; background: rgb(var(--v-theme-on-surface), .1); }
.hz-skel-lines i.w80 { width: 80%; } .hz-skel-lines i.w60 { width: 60%; }
.hz-skel-lines i.w50 { width: 50%; } .hz-skel-lines i.w40 { width: 40%; opacity: .65; }
.hz-skel-tag { width: 54px; height: 22px; border-radius: 999px; flex: none; background: rgb(232 179 75 / .16); }

/* 手机：侧边栏收起，顶部栏 + 悬浮底部导航（照独立版） */
.hz-bottom-nav { display: none; }
@media (max-width: 859px) {
  .hz-shell { border-radius: 0; border-left: 0; border-right: 0; min-height: 0; }
  .hz-sidebar { display: none; }
  .hz-top-brand { display: flex; }
  .hz-crumb { display: none; }
  .hz-topbar { padding: 0 16px; }
  .hz-content { padding: 16px 14px 104px; }
  .hz-settings { padding: 2px 2px 104px; }
  .hz-bottom-nav {
    display: grid; grid-template-columns: 1fr 1fr; gap: 4px;
    position: fixed; z-index: 40; left: 50%; transform: translateX(-50%);
    bottom: max(12px, env(safe-area-inset-bottom));
    width: min(340px, calc(100vw - 26px)); padding: 7px;
    border: 1px solid rgb(var(--v-theme-on-surface), .16); border-radius: 22px;
    background: rgb(var(--v-theme-surface), .88); backdrop-filter: blur(24px);
    box-shadow: 0 15px 50px rgb(0 0 0 / .35);
  }
  .hz-bottom-nav button {
    display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 3px;
    min-height: 52px; border: 0; border-radius: 16px; background: transparent;
    color: inherit; font-size: 11px; cursor: pointer; opacity: .75;
  }
  .hz-bottom-nav button.active { background: rgb(232 179 75 / .16); color: var(--hz-gold); opacity: 1; font-weight: 600; }
}
.hz-tab { cursor: pointer; background: transparent; }
.hz-tab.active { color: #e8b34b; border-color: rgba(232,179,75,.55); }
</style>
