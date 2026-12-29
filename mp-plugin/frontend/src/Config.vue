<script setup>
import { computed, onMounted, reactive, ref } from 'vue'

// 契约（照 MP 内置 hrblocker）：props.initialConfig 进、emit('save', cfg) 出，
// 宿主用 api.put('plugin/Horizon', cfg) 持久化，组件不直接写配置。
const props = defineProps({
  initialConfig: { type: Object, default: () => ({}) },
  api: { type: Object, default: null },
})
const emit = defineEmits(['save', 'close'])

const defaults = {
  enabled: false,
  gying_username: '', gying_password: '', gying_cookie: '', gying_enabled: true,
  re0_username: '', re0_password: '', re0_cookie: '', re0_enabled: true,
  dian115_email: '', dian115_password: '', dian115_cookie: '', dian115_enabled: true,
  hdhaven_username: '', hdhaven_password: '', hdhaven_cookie: '', hdhaven_enabled: false,
  max_unlock_points: 0,
  pan115_cookie: '', target_115: '/Alist/影视/MP/转存',
  gopeed_url: 'http://gopeed:9999', gopeed_token: '',
  quark_path: '/app/Downloads/mp-incoming', cd2_url: 'clouddrive2:19798',
}

// 保留 initialConfig 里的未知键（如 Re0 token），保存时原样带回，账号配置不丢
const local = reactive({ ...defaults, ...(props.initialConfig || {}) })
const baseline = ref(JSON.stringify(local))
const dirty = computed(() => JSON.stringify(local) !== baseline.value)
const savedAt = ref('')
const showSecret = reactive({})
const cookieOpen = reactive({})
const host = ref(null)

const channels = [
  { id: 'gying', name: '观影 GYING', desc: '账号密码登录，115 / 夸克资源', user: 'gying_username', userLabel: '账号', pass: 'gying_password', cookie: 'gying_cookie', enabled: 'gying_enabled' },
  { id: 're0', name: 'Re0', desc: '按 TMDB 编号搜，积分解锁', user: 're0_username', userLabel: '账号', pass: 're0_password', cookie: 're0_cookie', enabled: 're0_enabled' },
  { id: 'dian115', name: 'dian115', desc: '115 分享聚合', user: 'dian115_email', userLabel: '邮箱', pass: 'dian115_password', cookie: 'dian115_cookie', enabled: 'dian115_enabled' },
  { id: 'hdhaven', name: 'hdhaven', desc: '积分解锁，人机验证时用 Cookie 兜底', user: 'hdhaven_username', userLabel: '账号', pass: 'hdhaven_password', cookie: 'hdhaven_cookie', enabled: 'hdhaven_enabled' },
]

function channelState(ch) {
  if (!local[ch.enabled]) return { dot: 'off', text: '已停用' }
  const hasAccount = !!(String(local[ch.user] || '').trim() && String(local[ch.pass] || '').trim())
  const hasCookie = !!String(local[ch.cookie] || '').trim()
  if (hasAccount || hasCookie) return { dot: 'ok', text: hasCookie && !hasAccount ? 'Cookie 已配置' : '已配置' }
  return { dot: 'warn', text: '未配置账号' }
}
const enabledCount = computed(() => channels.filter(c => local[c.enabled]).length)
const readyCount = computed(() => channels.filter(c => channelState(c).dot === 'ok').length)
const pan115Ready = computed(() => !!String(local.pan115_cookie || '').trim())

function getApi() {
  return props.api || (typeof window !== 'undefined' ? window.MoviePilotAPI : null)
}
onMounted(async () => {
  const api = getApi()
  if (!api?.get) return
  try {
    const res = await api.get('plugin/Horizon/status')
    host.value = res?.data?.host || res?.host || null
  } catch { host.value = null }
})

function onSave() {
  const cfg = JSON.parse(JSON.stringify(local))
  cfg.max_unlock_points = Number(cfg.max_unlock_points) || 0
  emit('save', cfg)
  baseline.value = JSON.stringify(local)
  savedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
}
function onReset() {
  Object.assign(local, JSON.parse(baseline.value))
}
</script>

<template>
  <div class="hz-root">
    <!-- 状态条 -->
    <div class="hz-status">
      <div class="hz-status-main">
        <span class="hz-dot" :class="local.enabled ? 'ok' : 'off'"></span>
        <div>
          <div class="hz-status-title">视界 Horizon</div>
          <div class="hz-status-sub">
            {{ local.enabled ? '插件已启用' : '插件未启用' }} ·
            渠道 {{ readyCount }}/{{ enabledCount }} 已配置 ·
            115 转存{{ pan115Ready ? '已配置' : '未配置 Cookie' }}
            <template v-if="host"> · TMDB {{ host.tmdb_configured ? '已配置' : '未配置' }} · 115 存储{{ host.u115_storage ? '已接入' : '未接入' }}</template>
          </div>
        </div>
      </div>
      <v-switch v-model="local.enabled" color="#d99a26" hide-details density="compact" inset />
    </div>

    <!-- 渠道卡片 -->
    <div class="hz-section-title"><span>01</span><strong>资源渠道</strong><small>{{ readyCount }}/{{ enabledCount }} 已配置</small></div>
    <div class="hz-grid">
      <v-card v-for="ch in channels" :key="ch.id" variant="outlined" class="hz-card" :class="{ 'hz-card-off': !local[ch.enabled] }">
        <div class="hz-card-head">
          <div class="hz-card-heading">
            <span class="hz-card-name">{{ ch.name }}</span>
            <span class="hz-card-desc">{{ ch.desc }}</span>
            <span class="hz-state"><span class="hz-dot sm" :class="channelState(ch).dot"></span>{{ channelState(ch).text }}</span>
          </div>
          <v-switch v-model="local[ch.enabled]" color="#d99a26" hide-details density="compact" inset />
        </div>
        <div class="hz-fields">
          <v-text-field v-model="local[ch.user]" :label="ch.userLabel" variant="outlined" density="compact"
                        hide-details autocomplete="off" :disabled="!local[ch.enabled]" />
          <v-text-field v-model="local[ch.pass]" label="密码" variant="outlined" density="compact"
                        hide-details autocomplete="new-password" :disabled="!local[ch.enabled]"
                        :type="showSecret[ch.pass] ? 'text' : 'password'"
                        :append-inner-icon="showSecret[ch.pass] ? 'mdi-eye-off' : 'mdi-eye'"
                        @click:append-inner="showSecret[ch.pass] = !showSecret[ch.pass]" />
        </div>
        <button type="button" class="hz-fold" @click="cookieOpen[ch.id] = !cookieOpen[ch.id]">
          <span>Cookie 兜底{{ String(local[ch.cookie] || '').trim() ? '（已填写）' : '' }}</span>
          <v-icon size="18">{{ cookieOpen[ch.id] ? 'mdi-chevron-up' : 'mdi-chevron-down' }}</v-icon>
        </button>
        <v-text-field v-if="cookieOpen[ch.id]" v-model="local[ch.cookie]" label="Cookie" variant="outlined"
                      density="compact" hide-details class="hz-cookie"
                      :type="showSecret[ch.cookie] ? 'text' : 'password'"
                      :append-inner-icon="showSecret[ch.cookie] ? 'mdi-eye-off' : 'mdi-eye'"
                      @click:append-inner="showSecret[ch.cookie] = !showSecret[ch.cookie]" />
      </v-card>
    </div>

    <!-- 转存与下载 -->
    <div class="hz-section-title"><span>02</span><strong>转存与下载</strong><small>115 / Gopeed / CD2</small></div>
    <v-card variant="outlined" class="hz-card">
      <div class="hz-fields two">
        <v-text-field v-model="local.pan115_cookie" label="115 Cookie" variant="outlined" density="compact"
                      class="span2"
                      hint="分享转存只有 Cookie 通道，MP 的 115 存储无此能力，故单独填" persistent-hint
                      :type="showSecret.pan115_cookie ? 'text' : 'password'"
                      :append-inner-icon="showSecret.pan115_cookie ? 'mdi-eye-off' : 'mdi-eye'"
                      @click:append-inner="showSecret.pan115_cookie = !showSecret.pan115_cookie" />
        <v-text-field v-model="local.target_115" label="115 转存目录" variant="outlined" density="compact" hide-details />
        <v-text-field v-model.number="local.max_unlock_points" label="自动解锁积分上限" type="number" min="0"
                      variant="outlined" density="compact"
                      hint="0 = 手动转存不限，自动转存不解锁" persistent-hint />
        <v-text-field v-model="local.gopeed_url" label="Gopeed 地址" variant="outlined" density="compact" hide-details />
        <v-text-field v-model="local.gopeed_token" label="Gopeed 令牌" variant="outlined" density="compact" hide-details
                      :type="showSecret.gopeed_token ? 'text' : 'password'"
                      :append-inner-icon="showSecret.gopeed_token ? 'mdi-eye-off' : 'mdi-eye'"
                      @click:append-inner="showSecret.gopeed_token = !showSecret.gopeed_token" />
        <v-text-field v-model="local.quark_path" label="夸克下载目录（Gopeed 内路径）" variant="outlined" density="compact" hide-details />
        <v-text-field v-model="local.cd2_url" label="CD2 地址" variant="outlined" density="compact" hide-details />
      </div>
    </v-card>

    <!-- 保存栏 -->
    <div class="hz-actions">
      <span v-if="dirty" class="hz-dirty"><span class="hz-dot sm warn"></span>有未保存的改动</span>
      <span v-else-if="savedAt" class="hz-saved"><v-icon size="16" color="success">mdi-check-circle</v-icon>已保存 {{ savedAt }}</span>
      <span class="hz-spacer"></span>
      <v-btn variant="text" :disabled="!dirty" @click="onReset">还原</v-btn>
      <v-btn class="hz-save" :disabled="!dirty" @click="onSave">保存设置</v-btn>
    </div>
  </div>
</template>

<style scoped>
/* 密度/卡片对齐独立版设置页：14px 圆角、1px line、panel 淡底、11-13px 辅助字、紧凑字段。 */
.hz-root {
  --hz-gold:#e8b34b; --hz-green:#3ecf8e;
  --hz-line:rgb(var(--v-theme-on-surface),.14);
  --hz-panel:rgb(var(--v-theme-on-surface),.035);
  --hz-raised:rgb(var(--v-theme-on-surface),.065);
  --hz-muted:rgb(var(--v-theme-on-surface),.62);
  padding:14px; max-width:1180px; margin:0 auto; box-sizing:border-box;
  color:rgb(var(--v-theme-on-surface)); font-size:14px; line-height:1.5;
}
.hz-root *, .hz-root *::before, .hz-root *::after { box-sizing:border-box; }
.hz-status {
  display:flex; align-items:center; justify-content:space-between; gap:14px;
  min-height:64px; padding:11px 16px; border-radius:14px; margin-bottom:14px;
  background:linear-gradient(120deg,rgb(232 179 75 / .13),var(--hz-panel) 58%);
  border:1px solid rgb(232 179 75 / .34);
}
.hz-status-main { display:flex; align-items:center; gap:11px; min-width:0; }
.hz-status-title { font-size:16px; font-weight:700; line-height:1.25; }
.hz-status-sub { font-size:12px; color:var(--hz-muted); margin-top:2px; line-height:1.45; }
.hz-dot { width:9px; height:9px; border-radius:50%; flex:none; background:rgb(var(--v-theme-on-surface),.3); }
.hz-dot.sm { width:7px; height:7px; display:inline-block; }
.hz-dot.ok { background:var(--hz-green); box-shadow:0 0 0 3px rgb(62 207 142 / .15); }
.hz-dot.warn { background:#e8a13a; box-shadow:0 0 0 3px rgb(232 161 58 / .15); }
.hz-dot.off { background:rgb(var(--v-theme-on-surface),.3); box-shadow:none; }
.hz-section-title { display:flex; align-items:baseline; gap:9px; margin:0 2px 9px; }
.hz-section-title span { color:var(--hz-gold); font-size:11px; font-variant-numeric:tabular-nums; }
.hz-section-title strong { font-size:14px; font-weight:700; }
.hz-section-title small { margin-left:auto; color:var(--hz-muted); font-size:11px; }
.hz-grid { display:grid; grid-template-columns:1fr; gap:10px; margin-bottom:16px; }
@media (min-width:900px) { .hz-grid { grid-template-columns:1fr 1fr; } }
.hz-card {
  border:1px solid var(--hz-line) !important; border-radius:14px !important;
  background:var(--hz-panel) !important; box-shadow:none !important; padding:13px 14px 11px;
}
.hz-card-off .hz-fields, .hz-card-off .hz-fold { opacity:.52; }
.hz-card-head { display:flex; align-items:center; justify-content:space-between; gap:10px; min-height:34px; margin-bottom:11px; }
.hz-card-heading { display:flex; align-items:baseline; flex-wrap:wrap; gap:3px 9px; min-width:0; }
.hz-card-name { font-size:14px; font-weight:700; white-space:nowrap; }
.hz-card-desc { font-size:11px; color:var(--hz-muted); line-height:1.35; }
.hz-state { display:inline-flex; align-items:center; gap:6px; font-size:11px; color:var(--hz-muted); white-space:nowrap; }
.hz-fields { display:grid; align-items:start; grid-template-columns:1fr; gap:14px 9px; padding-top:7px; }
@media (min-width:560px) {
  .hz-fields { grid-template-columns:1fr 1fr; }
  .hz-fields .span2 { grid-column:span 2; }
}
.hz-root :deep(.v-field) { border-radius:9px; background:rgb(var(--v-theme-on-surface),.025); font-size:13px; }
.hz-root :deep(.v-field__outline) { color:rgb(var(--v-theme-on-surface),.22); }
.hz-root :deep(.v-field--focused .v-field__outline) { color:var(--hz-gold); }
.hz-root :deep(.v-field__input) { font-size:13px; }
.hz-root :deep(.v-label) { font-size:12px; color:rgb(var(--v-theme-on-surface),.72) !important; opacity:1; }
.hz-root :deep(.v-field-label--floating) { opacity:.9; }
.hz-root :deep(.v-field__append-inner .v-icon) { font-size:18px; opacity:.72; }
.hz-root :deep(.v-messages) { min-height:16px; padding-top:3px; font-size:11px; line-height:1.35; }
.hz-root :deep(.v-switch) { flex:none; }
.hz-root :deep(.v-switch .v-selection-control) { min-height:34px; }
.hz-fold {
  display:flex; align-items:center; justify-content:space-between; width:100%;
  min-height:34px; padding:5px 1px 0; background:none; border:0; cursor:pointer;
  font-size:12px; color:var(--hz-muted);
}
.hz-fold:hover { color:rgb(var(--v-theme-on-surface)); }
.hz-cookie { margin-top:2px; }
.hz-actions {
  position:sticky; bottom:10px; z-index:3; display:flex; align-items:center; gap:8px;
  min-height:52px; padding:7px 9px 7px 14px; margin-top:12px;
  border:1px solid var(--hz-line); border-radius:14px; background:rgb(var(--v-theme-surface),.94);
  box-shadow:0 8px 24px rgb(0 0 0 / .28); backdrop-filter:blur(18px);
}
.hz-spacer { flex:1; }
.hz-dirty, .hz-saved { display:inline-flex; align-items:center; gap:7px; font-size:12px; color:var(--hz-muted); }
.hz-save { background:var(--hz-gold) !important; color:#17130b !important; font-weight:700; min-width:104px; }
.hz-save:disabled { opacity:.48; }
@media (max-width:559px) {
  .hz-root { padding:10px; }
  .hz-status { padding:11px 13px; }
  .hz-status-sub { font-size:11px; }
  .hz-card { padding:12px; }
  .hz-card-desc { flex-basis:100%; order:3; }
  .hz-actions { bottom:8px; }
  .hz-save { min-width:92px; }
}
</style>
