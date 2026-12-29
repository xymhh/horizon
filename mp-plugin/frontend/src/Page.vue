<script setup>
import { computed, onMounted, ref } from 'vue'
import Config from './Config.vue'

const props = defineProps({
  initialConfig: { type: Object, default: null },
  api: { type: Object, default: null },
  initialScreen: { type: String, default: 'overview' },
})

const screen = ref(props.initialScreen === 'settings' ? 'settings' : 'overview')
const nav = [
  { id: 'overview', label: '连接概览', icon: 'mdi-view-dashboard-outline' },
  { id: 'settings', label: '连接设置', icon: 'mdi-tune-variant' },
]
const currentLabel = computed(() => nav.find(item => item.id === screen.value)?.label || '连接概览')
const status = ref(null)
const statusLoading = ref(true)
const statusError = ref('')
const config = ref(props.initialConfig || null)
const configError = ref('')

function getApi() {
  return props.api || (typeof window !== 'undefined' ? window.MoviePilotAPI : null)
}

async function loadStatus() {
  const api = getApi()
  statusLoading.value = true
  statusError.value = ''
  if (!api?.get) {
    statusError.value = '无法连接 MoviePilot API。请在宿主中重新打开插件页面。'
    statusLoading.value = false
    return
  }
  try {
    const response = await api.get('plugin/Horizon/status')
    status.value = response?.data || response || null
    if (!status.value || typeof status.value.enabled !== 'boolean') throw new Error('invalid status')
  } catch {
    statusError.value = '读取插件状态失败。请检查 MoviePilot 连接后重试。'
  } finally {
    statusLoading.value = false
  }
}

async function loadConfig() {
  if (config.value) return
  const api = getApi()
  if (!api?.get) {
    configError.value = '无法连接 MoviePilot API，当前无法读取设置。'
    return
  }
  configError.value = ''
  try {
    const response = await api.get('plugin/Horizon')
    config.value = response?.data || response || {}
  } catch {
    configError.value = '读取现有设置失败。为避免覆盖已保存的信息，设置表单暂不显示。'
  }
}

onMounted(async () => {
  await Promise.all([loadStatus(), loadConfig()])
})

async function onSave(cfg, complete) {
  const api = getApi()
  if (!api?.put) {
    complete(false, 'MoviePilot API 不可用，设置没有保存。')
    return
  }
  try {
    await api.put('plugin/Horizon', cfg)
    config.value = { ...cfg }
    complete(true)
  } catch {
    complete(false, '保存失败，检查连接后重试。当前修改仍保留在表单中。')
  }
}

const host = computed(() => status.value?.host || {})
const pluginEnabled = computed(() => status.value?.enabled)
const channelRows = computed(() => {
  const cfg = config.value || {}
  return [
    { name: '观影 GYING', enabled: cfg.gying_enabled !== false, ready: !!(cfg.gying_cookie || (cfg.gying_username && cfg.gying_password)) },
    { name: 'Re0', enabled: cfg.re0_enabled !== false, ready: !!(cfg.re0_cookie || (cfg.re0_username && cfg.re0_password)) },
    { name: 'dian115', enabled: cfg.dian115_enabled !== false, ready: !!(cfg.dian115_cookie || (cfg.dian115_email && cfg.dian115_password)) },
    { name: 'hdhaven', enabled: !!cfg.hdhaven_enabled, ready: !!(cfg.hdhaven_cookie || (cfg.hdhaven_username && cfg.hdhaven_password)) },
  ]
})
const readyChannels = computed(() => channelRows.value.filter(channel => channel.enabled && channel.ready).length)
const enabledChannels = computed(() => channelRows.value.filter(channel => channel.enabled).length)
</script>

<template>
  <div class="hz-shell">
    <aside class="hz-sidebar">
      <a class="hz-brand" href="#" @click.prevent="screen = 'overview'">
        <span class="hz-brand-mark" aria-hidden="true"><svg viewBox="0 0 64 64"><path d="M6 32C14 16 24 10 32 10s18 6 26 22C50 48 40 54 32 54S14 48 6 32Z"/><circle cx="32" cy="32" r="7"/></svg></span>
        <span class="hz-brand-name">视界 Horizon</span>
      </a>
      <div class="hz-side-status" role="status" aria-live="polite">
        <span class="hz-dot" :class="statusLoading ? 'pending' : pluginEnabled ? 'ok' : statusError ? 'warn' : 'off'"></span>
        <span>{{ statusLoading ? '正在读取状态' : statusError ? '状态暂不可用' : pluginEnabled ? '插件已启用' : '插件未启用' }}</span>
      </div>
      <nav class="hz-nav" aria-label="插件页面">
        <button v-for="item in nav" :key="item.id" type="button" :class="{ active: screen === item.id }"
                :aria-current="screen === item.id ? 'page' : undefined" @click="screen = item.id">
          <v-icon size="20" aria-hidden="true">{{ item.icon }}</v-icon><span>{{ item.label }}</span>
        </button>
      </nav>
      <p class="hz-sidebar-note">MoviePilot 插件<br>资源搜索与转存</p>
    </aside>

    <main class="hz-main">
      <header class="hz-topbar">
        <div class="hz-top-brand">
          <span class="hz-brand-mark sm" aria-hidden="true"><svg viewBox="0 0 64 64"><path d="M6 32C14 16 24 10 32 10s18 6 26 22C50 48 40 54 32 54S14 48 6 32Z"/><circle cx="32" cy="32" r="7"/></svg></span>
          <span>视界 Horizon</span>
        </div>
        <h1 class="hz-crumb">{{ currentLabel }}</h1>
        <button v-if="screen === 'overview'" class="hz-refresh" type="button" :disabled="statusLoading" @click="loadStatus">
          <v-icon size="17" aria-hidden="true">mdi-refresh</v-icon><span>刷新状态</span>
        </button>
      </header>

      <section v-if="screen === 'overview'" class="hz-content" aria-labelledby="overview-title">
        <div class="hz-intro">
          <div>
            <p class="hz-kicker">MOVIEPILOT 插件</p>
            <h2 id="overview-title">连接概览</h2>
            <p class="hz-lead">管理资源渠道，并确认搜索与转存所需的宿主服务。</p>
          </div>
          <span class="hz-plugin-state" :class="pluginEnabled ? 'is-on' : 'is-off'" role="status">
            <span class="hz-dot" :class="pluginEnabled ? 'ok' : statusError ? 'warn' : 'off'"></span>
            {{ statusLoading ? '正在检查' : statusError ? '状态未知' : pluginEnabled ? '插件已启用' : '插件未启用' }}
          </span>
        </div>

        <div v-if="statusError" class="hz-feedback error" role="alert">
          <v-icon aria-hidden="true">mdi-alert-circle-outline</v-icon><p>{{ statusError }}</p>
          <button type="button" @click="loadStatus">重试</button>
        </div>

        <div class="hz-overview-grid">
          <section class="hz-panel hz-channels-panel" aria-labelledby="channels-title">
            <div class="hz-panel-heading">
              <div><h3 id="channels-title">资源渠道</h3><p>用于聚合搜索的站点账号</p></div>
              <span v-if="config" class="hz-count">{{ readyChannels }} / {{ enabledChannels }} 就绪</span>
              <span v-else class="hz-count">读取中</span>
            </div>
            <ul class="hz-channel-list">
              <li v-for="channel in channelRows" :key="channel.name">
                <span class="hz-channel-icon" aria-hidden="true"><v-icon size="18">mdi-web</v-icon></span>
                <span class="hz-channel-name">{{ channel.name }}</span>
                <span class="hz-channel-state" :class="!channel.enabled ? 'muted' : channel.ready ? 'ready' : 'needs-config'">
                  <span class="hz-dot" :class="!config || !channel.enabled ? 'off' : channel.ready ? 'ok' : 'warn'"></span>
                  {{ !config ? '读取中' : !channel.enabled ? '已停用' : channel.ready ? '已配置' : '待配置' }}
                </span>
              </li>
            </ul>
            <button class="hz-text-action" type="button" @click="screen = 'settings'">管理渠道设置 <v-icon size="16" aria-hidden="true">mdi-arrow-right</v-icon></button>
          </section>

          <section class="hz-panel hz-host-panel" aria-labelledby="host-title">
            <div class="hz-panel-heading"><div><h3 id="host-title">MoviePilot 服务</h3><p>插件从宿主读取这些服务配置</p></div></div>
            <ul class="hz-service-list">
              <li>
                <span class="hz-service-icon" aria-hidden="true"><v-icon size="19">mdi-movie-open-outline</v-icon></span>
                <span class="hz-service-copy"><strong>TMDB</strong><small>媒体信息匹配</small></span>
                <span v-if="statusLoading" class="hz-service-status pending">检查中</span>
                <span v-else-if="statusError" class="hz-service-status pending">未知</span>
                <span v-else class="hz-service-status" :class="host.tmdb_configured ? 'ready' : 'needs-config'">{{ host.tmdb_configured ? '已配置' : '未配置' }}</span>
              </li>
              <li>
                <span class="hz-service-icon" aria-hidden="true"><v-icon size="19">mdi-cloud-outline</v-icon></span>
                <span class="hz-service-copy"><strong>115 存储</strong><small>由宿主 OAuth 存储提供</small></span>
                <span v-if="statusLoading" class="hz-service-status pending">检查中</span>
                <span v-else-if="statusError" class="hz-service-status pending">未知</span>
                <span v-else class="hz-service-status" :class="host.u115_storage ? 'ready' : 'needs-config'">{{ host.u115_storage ? '已接入' : '未接入' }}</span>
              </li>
            </ul>
            <p class="hz-note">115 分享转存还需要在插件设置中单独填写 Cookie。</p>
          </section>
        </div>

        <section class="hz-capability" aria-labelledby="capability-title">
          <span class="hz-capability-mark" aria-hidden="true"><v-icon size="21">mdi-magnify</v-icon></span>
          <div><h3 id="capability-title">当前插件能力</h3><p>通过四个资源渠道搜索，并将选中的分享转存到 115 或交给 Gopeed 下载。</p></div>
          <button type="button" @click="screen = 'settings'">配置转存 <v-icon size="16" aria-hidden="true">mdi-arrow-right</v-icon></button>
        </section>
      </section>

      <section v-else class="hz-settings" aria-label="连接设置">
        <div v-if="configError" class="hz-feedback error" role="alert">
          <v-icon aria-hidden="true">mdi-alert-circle-outline</v-icon><p>{{ configError }}</p>
          <button type="button" @click="loadConfig">重试</button>
        </div>
        <Config v-if="config" :initial-config="config" @save="onSave" />
        <div v-else-if="!configError" class="hz-loading" role="status"><v-progress-circular indeterminate size="22" width="2"/><span>正在安全读取设置…</span></div>
      </section>
    </main>

    <nav class="hz-bottom-nav" aria-label="插件页面">
      <button v-for="item in nav" :key="item.id" type="button" :class="{ active: screen === item.id }"
              :aria-current="screen === item.id ? 'page' : undefined" @click="screen = item.id">
        <v-icon size="21" aria-hidden="true">{{ item.icon }}</v-icon><span>{{ item.label }}</span>
      </button>
    </nav>
  </div>
</template>

<style scoped>
.hz-shell {
  --hz-gold:#d7a943; --hz-green:#27845b; --hz-red:#a7463f;
  --hz-line:rgb(var(--v-theme-on-surface),.11); --hz-muted:rgb(var(--v-theme-on-surface),.62);
  display:flex; min-height:640px; border:1px solid var(--hz-line); border-radius:16px; overflow:hidden;
  background:rgb(var(--v-theme-surface)); color:rgb(var(--v-theme-on-surface));
  font:400 14px/1.5 -apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC","Microsoft YaHei",sans-serif;
}
.hz-shell *,.hz-shell *::before,.hz-shell *::after{box-sizing:border-box}
.hz-sidebar{width:218px;flex:none;display:flex;flex-direction:column;padding:18px 12px;background:rgb(var(--v-theme-on-surface),.035);border-right:1px solid var(--hz-line)}
.hz-brand{display:flex;align-items:center;gap:10px;padding:2px 8px 18px;color:inherit;text-decoration:none;border-bottom:1px solid var(--hz-line)}
.hz-brand-name{font-size:15px;font-weight:650;white-space:nowrap}
.hz-brand-mark{width:34px;height:34px;display:grid;place-items:center;flex:none;border-radius:10px;background:#27313c;border:1px solid #3a4652}
.hz-brand-mark.sm{width:28px;height:28px;border-radius:8px}.hz-brand-mark svg{width:23px;height:23px}
.hz-brand-mark path{fill:none;stroke:var(--hz-gold);stroke-width:5;stroke-linejoin:round}.hz-brand-mark circle{fill:#edf1f3}
.hz-side-status{display:flex;align-items:center;gap:8px;padding:16px 9px 10px;color:var(--hz-muted);font-size:12px}
.hz-dot{width:8px;height:8px;border-radius:50%;flex:none;background:rgb(var(--v-theme-on-surface),.3)}
.hz-dot.sm{width:6px;height:6px}.hz-dot.ok{background:var(--hz-green)}.hz-dot.warn{background:#bd8730}.hz-dot.off{background:rgb(var(--v-theme-on-surface),.32)}.hz-dot.pending{background:#bd8730}
.hz-nav{display:grid;gap:4px;margin-top:10px}.hz-nav button{display:flex;align-items:center;gap:11px;min-height:44px;padding:0 12px;border:0;border-radius:9px;background:transparent;color:inherit;text-align:left;font:inherit;cursor:pointer}
.hz-nav button:hover{background:rgb(var(--v-theme-on-surface),.055)}.hz-nav button.active{background:rgb(215 169 67/.15);color:var(--hz-gold);font-weight:600}
.hz-sidebar-note{margin:auto 8px 2px;padding-top:14px;border-top:1px solid var(--hz-line);font-size:11px;line-height:1.6;color:var(--hz-muted)}
.hz-main{flex:1;min-width:0;display:flex;flex-direction:column}.hz-topbar{display:flex;align-items:center;gap:12px;min-height:56px;padding:0 28px;border-bottom:1px solid var(--hz-line)}
.hz-top-brand{display:none;align-items:center;gap:8px;font-size:15px;font-weight:600}.hz-crumb{margin:0;font-size:15px;font-weight:600}.hz-refresh{margin-left:auto;display:inline-flex;align-items:center;gap:6px;min-height:36px;padding:0 10px;border:1px solid var(--hz-line);border-radius:8px;background:transparent;color:inherit;font:inherit;font-size:12px;cursor:pointer}.hz-refresh:disabled{opacity:.55;cursor:wait}
.hz-content{width:min(100%,1040px);margin:0 auto;padding:30px 32px 36px}.hz-intro{display:flex;align-items:flex-start;justify-content:space-between;gap:24px;margin-bottom:24px}.hz-kicker{margin:0 0 5px;color:var(--hz-muted);font-size:11px;font-weight:650;letter-spacing:.075em}.hz-intro h2{margin:0;font-size:27px;line-height:1.2;letter-spacing:-.025em}.hz-lead{margin:9px 0 0;color:var(--hz-muted);font-size:14px}
.hz-plugin-state{display:inline-flex;align-items:center;gap:7px;padding:6px 10px;margin-top:5px;border:1px solid var(--hz-line);border-radius:999px;font-size:12px;white-space:nowrap}.hz-plugin-state.is-on{color:var(--hz-green)}.hz-plugin-state.is-off{color:var(--hz-muted)}
.hz-overview-grid{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(280px,.85fr);gap:16px;align-items:start}.hz-panel{min-width:0;border:1px solid var(--hz-line);border-radius:12px;background:rgb(var(--v-theme-on-surface),.018);overflow:hidden}.hz-panel-heading{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:18px 18px 14px}.hz-panel-heading h3,.hz-capability h3{margin:0;font-size:15px;font-weight:650}.hz-panel-heading p{margin:3px 0 0;color:var(--hz-muted);font-size:12px}.hz-count{flex:none;color:var(--hz-muted);font-size:12px}.hz-channel-list,.hz-service-list{list-style:none;margin:0;padding:0}.hz-channel-list li{display:flex;align-items:center;gap:11px;min-height:54px;padding:7px 18px;border-top:1px solid var(--hz-line)}.hz-channel-icon,.hz-service-icon{width:30px;height:30px;display:grid;place-items:center;flex:none;border-radius:8px;background:rgb(var(--v-theme-on-surface),.05);color:var(--hz-muted)}.hz-channel-name{flex:1;min-width:0;font-weight:550}.hz-channel-state{display:inline-flex;align-items:center;gap:6px;font-size:12px;white-space:nowrap}.hz-channel-state.ready,.hz-service-status.ready{color:var(--hz-green)}.hz-channel-state.needs-config,.hz-service-status.needs-config{color:#a27426}.hz-channel-state.muted,.hz-service-status.pending{color:var(--hz-muted)}
.hz-text-action{display:flex;align-items:center;gap:4px;margin:7px 14px 12px auto;padding:6px 4px;border:0;background:transparent;color:#99711f;font:inherit;font-size:12px;font-weight:600;cursor:pointer}.hz-service-list li{display:flex;align-items:center;gap:11px;min-height:62px;padding:9px 18px;border-top:1px solid var(--hz-line)}.hz-service-copy{display:grid;gap:1px;flex:1;min-width:0}.hz-service-copy strong{font-size:13px;font-weight:600}.hz-service-copy small{color:var(--hz-muted);font-size:11px}.hz-service-status{flex:none;font-size:12px}.hz-note{margin:8px 18px 16px;padding:10px 11px;border-left:2px solid var(--hz-gold);background:rgb(215 169 67/.08);color:var(--hz-muted);font-size:11px;line-height:1.55}
.hz-capability{display:flex;align-items:center;gap:13px;margin-top:16px;padding:16px 18px;border-radius:11px;background:rgb(var(--v-theme-on-surface),.035)}.hz-capability-mark{width:36px;height:36px;display:grid;place-items:center;flex:none;border-radius:10px;background:rgb(215 169 67/.16);color:#99711f}.hz-capability div{flex:1;min-width:0}.hz-capability h3{font-size:13px}.hz-capability p{margin:3px 0 0;color:var(--hz-muted);font-size:12px}.hz-capability button{display:inline-flex;align-items:center;gap:3px;flex:none;padding:8px 2px 8px 10px;border:0;background:transparent;color:#99711f;font:inherit;font-size:12px;font-weight:600;cursor:pointer}
.hz-feedback{display:flex;align-items:center;gap:10px;margin:0 0 16px;padding:12px 14px;border-radius:9px;font-size:13px}.hz-feedback.error{border:1px solid rgb(167 70 63/.25);background:rgb(167 70 63/.07);color:var(--hz-red)}.hz-feedback p{flex:1;margin:0}.hz-feedback button{padding:6px 9px;border:1px solid currentColor;border-radius:7px;background:transparent;color:inherit;font:inherit;cursor:pointer}.hz-settings{flex:1;background:rgb(var(--v-theme-on-surface),.025)}.hz-settings>.hz-feedback{width:min(900px,calc(100% - 32px));margin:16px auto 0}.hz-loading{display:flex;justify-content:center;align-items:center;gap:10px;padding:48px 20px;color:var(--hz-muted);font-size:13px}
.hz-bottom-nav{display:none}.hz-shell :focus-visible{outline:2px solid #a57620;outline-offset:3px}.hz-shell button:disabled:focus-visible{outline-color:var(--hz-muted)}
@media(max-width:959px){.hz-shell{flex-direction:column;min-height:100dvh;border:0;border-radius:0;overflow:visible}.hz-sidebar{display:none}.hz-main{flex:1}.hz-topbar{position:sticky;top:0;z-index:20;min-height:54px;padding:env(safe-area-inset-top) 16px 0;background:rgb(var(--v-theme-surface),.96);backdrop-filter:blur(16px)}.hz-top-brand{display:flex}.hz-crumb{display:none}.hz-refresh{margin-left:auto}.hz-content{padding:24px 18px calc(22px + env(safe-area-inset-bottom))}.hz-intro{gap:12px}.hz-intro h2{font-size:24px}.hz-lead{max-width:38ch;font-size:13px}.hz-overview-grid{grid-template-columns:1fr;gap:12px}.hz-capability{align-items:flex-start;flex-wrap:wrap}.hz-capability div{flex-basis:calc(100% - 52px)}.hz-capability button{margin-left:48px;padding-left:0}.hz-settings{padding-bottom:68px}.hz-bottom-nav{display:grid;grid-template-columns:repeat(2,1fr);position:sticky;bottom:0;z-index:25;padding-bottom:env(safe-area-inset-bottom);border-top:1px solid var(--hz-line);background:rgb(var(--v-theme-surface),.96);backdrop-filter:blur(16px)}.hz-bottom-nav button{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;min-height:54px;border:0;background:transparent;color:var(--hz-muted);font:inherit;font-size:11px;cursor:pointer}.hz-bottom-nav button.active{color:#99711f;font-weight:600}}
@media(max-width:520px){.hz-content{padding-right:14px;padding-left:14px}.hz-intro{display:block}.hz-plugin-state{margin-top:13px}.hz-panel-heading{padding-right:14px;padding-left:14px}.hz-channel-list li,.hz-service-list li{padding-right:14px;padding-left:14px}.hz-channel-state{font-size:11px}.hz-count{font-size:11px}.hz-capability{padding:14px}.hz-feedback{align-items:flex-start;flex-wrap:wrap}.hz-feedback p{flex-basis:calc(100% - 34px)}}
@media(prefers-reduced-motion:reduce){.hz-shell *{scroll-behavior:auto!important;transition:none!important}}
</style>
