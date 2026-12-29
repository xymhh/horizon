<script setup>
import { computed, onMounted, ref } from 'vue'
import Config from './Config.vue'

// 模板：MP 宿主弹窗规范（<960px 全屏 scrollable dialog）+ Vuetify 移动端
// （v-app-bar / v-bottom-navigation / v-list 行规格）+ 独立版金色品牌。
// 手机优先：顶栏 sticky、底栏 sticky 三等分、中间滚动；桌面左侧边栏。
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
          <v-icon size="20">{{ item.icon }}</v-icon>
          <span>{{ item.label }}</span>
        </button>
      </nav>
    </aside>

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
        <div class="hz-status-line">
          <span class="hz-dot ok"></span>
          <strong>独立版运行中</strong>
          <span class="hz-badge">P2 接入</span>
        </div>
        <div class="hz-chips">
          <span class="hz-chip"><span class="hz-dot sm" :class="pluginEnabled ? 'ok' : 'off'"></span>插件{{ pluginEnabled ? '已启用' : '未启用' }}</span>
          <span class="hz-chip" v-if="host"><span class="hz-dot sm" :class="host.u115_storage ? 'ok' : 'warn'"></span>115 存储{{ host.u115_storage ? '已接入' : '未接入' }}</span>
          <span class="hz-chip"><span class="hz-dot sm warn"></span>频道监控待接入</span>
        </div>

        <div class="hz-stats">
          <div v-for="s in ['待确认', '已匹配', '可转存', '未匹配']" :key="s" class="hz-stat">
            <div class="hz-stat-value">—</div>
            <div class="hz-stat-label">{{ s }}</div>
          </div>
        </div>

        <div class="hz-columns">
          <section class="hz-card">
            <div class="hz-card-title">频道列表</div>
            <div class="hz-skeleton" aria-hidden="true">
              <div v-for="i in 3" :key="i" class="hz-skel-row">
                <span class="hz-skel-avatar"></span>
                <span class="hz-skel-lines"><i class="w60"></i><i class="w40"></i></span>
                <span class="hz-skel-tag"></span>
              </div>
            </div>
            <p class="hz-empty">P2 接入后显示。</p>
          </section>
          <section class="hz-card">
            <div class="hz-card-title">待确认与最近消息</div>
            <div class="hz-skeleton" aria-hidden="true">
              <div v-for="i in 3" :key="i" class="hz-skel-row">
                <span class="hz-skel-lines"><i class="w80"></i><i class="w50"></i></span>
                <span class="hz-skel-tag"></span>
              </div>
            </div>
            <p class="hz-empty">P2 接入后显示，现在在独立版处理。</p>
          </section>
        </div>
      </div>

      <!-- 任务（预留三组） -->
      <div v-else-if="screen === 'tasks'" class="hz-content">
        <div class="hz-status-line">
          <span class="hz-dot warn"></span>
          <strong>任务中心</strong>
          <span class="hz-badge">待接入</span>
        </div>
        <div class="hz-segmented" role="tablist" aria-label="任务分组">
          <button v-for="t in [{id:'download',label:'下载'},{id:'upload',label:'上传'},{id:'failed',label:'失败'}]" :key="t.id"
                  type="button" role="tab" :aria-selected="taskTab === t.id"
                  :class="{ active: taskTab === t.id }" @click="taskTab = t.id">
            {{ t.label }}
          </button>
        </div>
        <section class="hz-card">
          <div class="hz-skeleton" aria-hidden="true">
            <div v-for="i in 3" :key="i" class="hz-skel-row">
              <span class="hz-skel-avatar"></span>
              <span class="hz-skel-lines"><i class="w60"></i><i class="w40"></i></span>
              <span class="hz-skel-tag"></span>
            </div>
          </div>
          <p class="hz-empty">{{ taskTab === 'download' ? '下载' : taskTab === 'upload' ? '上传' : '失败' }}任务接入后显示。</p>
        </section>
      </div>

      <!-- 设置 -->
      <div v-else class="hz-content hz-settings">
        <v-alert v-if="configError" type="warning" variant="tonal" class="hz-alert">{{ configError }}</v-alert>
        <v-alert v-if="saveError" type="error" variant="tonal" class="hz-alert">{{ saveError }}</v-alert>
        <Config v-if="config" :initial-config="config" :api="api" @save="onSave" />
        <div v-else-if="!configError" class="hz-loading">正在读取配置…</div>
      </div>
    </section>

    <!-- 手机底部导航：Vuetify v-bottom-navigation 规格，三等分固定底栏 -->
    <nav class="hz-bottom-nav" aria-label="视界导航">
      <button v-for="item in nav" :key="item.id" type="button"
              :class="{ active: screen === item.id }"
              :aria-current="screen === item.id ? 'page' : undefined"
              @click="screen = item.id">
        <v-icon size="22">{{ item.icon }}</v-icon>
        <span>{{ item.label }}</span>
      </button>
    </nav>
  </div>
</template>

<style scoped>
.hz-shell {
  --hz-gold: #e8b34b;
  --hz-green: #34c759;
  --hz-line: rgb(var(--v-theme-on-surface), .12);
  display: flex; align-items: stretch; min-height: 640px;
  border: 1px solid var(--hz-line); border-radius: 18px; overflow: hidden;
  background: rgb(var(--v-theme-surface));
  color: rgb(var(--v-theme-on-surface));
  font-size: 15px; line-height: 1.4;
  font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC","Microsoft YaHei",sans-serif;
}
.hz-shell *, .hz-shell *::before, .hz-shell *::after { box-sizing: border-box; }

.hz-sidebar {
  width: 232px; flex: none; display: flex; flex-direction: column; gap: 6px;
  padding: 16px 12px;
  background: rgb(var(--v-theme-on-surface), .035);
  border-right: 1px solid var(--hz-line);
}
.hz-brand { display: flex; align-items: center; gap: 9px; padding: 2px 6px 12px; border-bottom: 1px solid var(--hz-line); }
.hz-brand-name { font-size: 15px; font-weight: 600; white-space: nowrap; }
.hz-brand-mark {
  width: 32px; height: 32px; display: grid; place-items: center; flex: none;
  border-radius: 9px; background: linear-gradient(145deg, #343a4a, #202630);
  border: 1px solid #343c49;
}
.hz-brand-mark.sm { width: 28px; height: 28px; border-radius: 8px; }
.hz-brand-mark svg { width: 22px; height: 22px; }
.hz-brand-mark path { fill: none; stroke: var(--hz-gold); stroke-width: 5; stroke-linejoin: round; }
.hz-brand-mark circle { fill: #eef1f6; }
.hz-side-status { display: flex; align-items: center; gap: 8px; padding: 10px 8px 4px; font-size: 12px; opacity: .75; }
.hz-nav { display: flex; flex-direction: column; gap: 4px; margin-top: 8px; }
.hz-nav button {
  display: flex; align-items: center; gap: 10px; min-height: 44px;
  padding: 0 12px; border: 0; border-radius: 10px; background: transparent;
  color: inherit; font-size: 15px; cursor: pointer; text-align: left; opacity: .85; font-family: inherit;
}
.hz-nav button:hover { background: rgb(var(--v-theme-on-surface), .06); opacity: 1; }
.hz-nav button.active { background: rgb(232 179 75 / .15); color: var(--hz-gold); opacity: 1; font-weight: 600; }

.hz-main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.hz-topbar {
  display: flex; align-items: center; gap: 12px; min-height: 52px;
  padding: 0 20px; border-bottom: 1px solid var(--hz-line);
  background: rgb(var(--v-theme-surface));
}
.hz-top-brand { display: none; align-items: center; gap: 8px; font-size: 16px; font-weight: 600; }
.hz-crumb { font-size: 16px; font-weight: 600; }
.hz-online { margin-left: auto; display: flex; align-items: center; gap: 7px; font-size: 12px; opacity: .75; }
.hz-content { padding: 16px 20px 24px; max-width: 1080px; width: 100%; margin: 0 auto; }
.hz-settings { padding: 4px 8px 20px; --hz-save-bottom: 10px; background: rgb(var(--v-theme-on-surface),.045); flex: 1; }
.hz-alert { margin: 14px 6px 0; border-radius: 12px; }
.hz-loading { padding: 32px; text-align: center; opacity: .65; }

.hz-dot { width: 8px; height: 8px; border-radius: 50%; flex: none; background: rgb(var(--v-theme-on-surface), .3); }
.hz-dot.sm { width: 6px; height: 6px; }
.hz-dot.ok { background: var(--hz-green); box-shadow: none; }
.hz-dot.warn { background: #e8a13a; box-shadow: none; }
.hz-dot.off { background: rgb(var(--v-theme-on-surface), .28); box-shadow: none; }

.hz-status-line { display: flex; align-items: center; gap: 8px; min-height: 28px; font-size: 15px; }
.hz-status-line strong { font-weight: 600; }
.hz-badge {
  margin-left: auto; flex: none; padding: 2px 9px; border-radius: 999px;
  font-size: 11px; font-weight: 600; color: #17130b; background: var(--hz-gold);
}
.hz-chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0 16px; }
.hz-chip {
  display: inline-flex; align-items: center; gap: 6px; min-height: 28px; padding: 3px 10px;
  border: 1px solid var(--hz-line); border-radius: 999px; font-size: 12px;
}
.hz-stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 16px; }
.hz-stat {
  padding: 12px 14px; border-radius: 12px;
  background: rgb(var(--v-theme-on-surface), .035);
}
.hz-stat-value { font-size: 20px; font-weight: 600; line-height: 1.15; opacity: .45; }
.hz-stat-label { font-size: 12px; color: rgb(var(--v-theme-on-surface),.55); margin-top: 2px; }
.hz-columns { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; align-items: start; }
.hz-card {
  padding: 14px; border-radius: 12px;
  background: rgb(var(--v-theme-on-surface), .035);
}
.hz-card-title { font-size: 15px; font-weight: 600; }
.hz-empty { margin: 10px 0 0; font-size: 12px; color: rgb(var(--v-theme-on-surface),.55); }
.hz-skeleton { margin-top: 8px; display: flex; flex-direction: column; }
.hz-skel-row {
  display: flex; align-items: center; gap: 10px; min-height: 52px; padding: 8px 0;
  border-top: 1px solid rgb(var(--v-theme-on-surface), .08);
}
.hz-skel-row:first-child { border-top: 0; }
.hz-skel-avatar { width: 36px; height: 36px; border-radius: 9px; flex: none; background: rgb(var(--v-theme-on-surface), .08); }
.hz-skel-lines { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 7px; }
.hz-skel-lines i { display: block; height: 10px; border-radius: 6px; background: rgb(var(--v-theme-on-surface), .1); }
.hz-skel-lines i.w80 { width: 80%; } .hz-skel-lines i.w60 { width: 60%; }
.hz-skel-lines i.w50 { width: 50%; } .hz-skel-lines i.w40 { width: 40%; opacity: .65; }
.hz-skel-tag { width: 44px; height: 20px; border-radius: 999px; flex: none; background: rgb(232 179 75 / .16); }

/* 分段控件：三等分、44px 触摸目标 */
.hz-segmented {
  display: grid; grid-template-columns: repeat(3, 1fr); gap: 4px;
  padding: 3px; margin: 10px 0 16px; border-radius: 10px;
  background: rgb(var(--v-theme-on-surface), .07);
}
.hz-segmented button {
  min-height: 40px; border: 0; border-radius: 8px; background: transparent;
  color: inherit; font-size: 13px; cursor: pointer; opacity: .75; font-family: inherit;
}
.hz-segmented button.active {
  background: rgb(var(--v-theme-surface)); color: var(--hz-gold);
  opacity: 1; font-weight: 600; box-shadow: 0 1px 4px rgb(0 0 0 / .25);
}

.hz-bottom-nav { display: none; }

/* 手机：MP 弹窗 <960px 全屏。顶栏/底栏 sticky，中间滚动。 */
@media (max-width: 959px) {
  .hz-shell {
    flex-direction: column; min-height: 100dvh;
    border: 0; border-radius: 0; overflow: visible; font-size: 15px;
  }
  .hz-sidebar { display: none; }
  .hz-main { flex: 1; }
  .hz-topbar {
    position: sticky; top: 0; z-index: 30; min-height: 52px;
    padding: 0 16px; padding-top: env(safe-area-inset-top);
  }
  .hz-top-brand { display: flex; }
  .hz-crumb { display: none; }
  .hz-content { padding: 16px 16px 20px; }
  .hz-settings { padding: 0 0 12px; --hz-save-bottom: 66px; }
  .hz-stats { grid-template-columns: repeat(2, 1fr); }
  .hz-columns { grid-template-columns: 1fr; }
  .hz-bottom-nav {
    display: grid; grid-template-columns: repeat(3, 1fr);
    position: sticky; bottom: 0; z-index: 30;
    padding-bottom: env(safe-area-inset-bottom);
    border-top: 1px solid var(--hz-line);
    background: rgb(var(--v-theme-surface), .96);
    backdrop-filter: blur(20px);
  }
  .hz-bottom-nav button {
    display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 1px;
    min-height: 54px; border: 0; background: transparent;
    color: inherit; font-size: 11px; cursor: pointer; opacity: .65; font-family: inherit;
    -webkit-tap-highlight-color: transparent;
  }
  .hz-bottom-nav button.active { color: var(--hz-gold); opacity: 1; font-weight: 600; }
}
</style>
