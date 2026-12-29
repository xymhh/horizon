<script setup>
import { computed, reactive, ref } from 'vue'

// 契约（照 MP 内置 hrblocker）：props.initialConfig 进、emit('save', cfg) 出。
// 模板：iOS/独立版设置列表行——渠道一行（名称+状态+开关），点开才展开。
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
  max_unlock_points: 0, dian115_max_unlock_points: 0, hdhaven_max_unlock_points: 0,
  pan115_cookie: '', target_115: '/Alist/影视/MP/转存',
  gopeed_url: 'http://gopeed:9999', gopeed_token: '',
  quark_path: '/app/Downloads/mp-incoming', cd2_url: 'clouddrive2:19798',
}

const local = reactive({ ...defaults, ...(props.initialConfig || {}) })
const baseline = ref(JSON.stringify(local))
const dirty = computed(() => JSON.stringify(local) !== baseline.value)
const savedAt = ref('')
const saving = ref(false)
const saveError = ref('')
const showSecret = reactive({})
const openRow = ref('')
const advancedOpen = ref(false)

const channels = [
  { id: 'gying', name: '观影 GYING', user: 'gying_username', userLabel: '账号', pass: 'gying_password', cookie: 'gying_cookie', enabled: 'gying_enabled' },
  { id: 're0', points: 'max_unlock_points', name: 'Re0', user: 're0_username', userLabel: '账号', pass: 're0_password', cookie: 're0_cookie', enabled: 're0_enabled' },
  { id: 'dian115', points: 'dian115_max_unlock_points', name: 'dian115', user: 'dian115_email', userLabel: '邮箱', pass: 'dian115_password', cookie: 'dian115_cookie', enabled: 'dian115_enabled' },
  { id: 'hdhaven', points: 'hdhaven_max_unlock_points', name: 'hdhaven', user: 'hdhaven_username', userLabel: '账号', pass: 'hdhaven_password', cookie: 'hdhaven_cookie', enabled: 'hdhaven_enabled' },
]

function channelState(ch) {
  if (!local[ch.enabled]) return { dot: 'off', text: '已停用' }
  const hasAccount = !!(String(local[ch.user] || '').trim() && String(local[ch.pass] || '').trim())
  const hasCookie = !!String(local[ch.cookie] || '').trim()
  if (hasAccount || hasCookie) return { dot: 'ok', text: '已配置' }
  return { dot: 'warn', text: '未配置' }
}
const enabledCount = computed(() => channels.filter(c => local[c.enabled]).length)
const readyCount = computed(() => channels.filter(c => channelState(c).dot === 'ok').length)
const pan115Ready = computed(() => !!String(local.pan115_cookie || '').trim())

function toggleRow(id) {
  openRow.value = openRow.value === id ? '' : id
}

function onSave() {
  if (saving.value || !dirty.value) return
  const cfg = JSON.parse(JSON.stringify(local))
  for (const k of ['max_unlock_points', 'dian115_max_unlock_points', 'hdhaven_max_unlock_points']) cfg[k] = Number(cfg[k]) || 0
  saving.value = true
  saveError.value = ''
  emit('save', cfg, (ok, message = '') => {
    saving.value = false
    if (!ok) { saveError.value = message || '保存失败，请检查连接后重试。'; return }
    baseline.value = JSON.stringify(local)
    savedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  })
}
function onReset() {
  Object.assign(local, JSON.parse(baseline.value))
}
</script>

<template>
  <div class="hz-root">
    <div class="hz-status">
      <span class="hz-dot" :class="local.enabled ? 'ok' : 'off'"></span>
      <div class="hz-status-text">
        <div class="hz-status-title">视界 Horizon</div>
        <div class="hz-status-sub">{{ local.enabled ? '已启用' : '未启用' }} · 已配置 {{ readyCount }}/{{ enabledCount }} 个已启用渠道</div>
      </div>
      <v-switch v-model="local.enabled" color="#e8b34b" hide-details inset class="hz-switch" />
    </div>

    <div class="hz-group hz-group-channels">
    <div class="hz-section-title">资源渠道 <span>填写账号密码或 Cookie，保存后用于聚合搜索。</span></div>
    <div class="hz-list">
      <div v-for="ch in channels" :key="ch.id" class="hz-row-wrap" :class="{ open: openRow === ch.id }">
        <div class="hz-row">
          <button type="button" class="hz-row-main" :aria-expanded="openRow === ch.id" :aria-controls="`channel-${ch.id}-panel`" @click="toggleRow(ch.id)">
            <span class="hz-row-text">
              <span class="hz-row-name">{{ ch.name }}</span>
              <span class="hz-state"><span class="hz-dot sm" :class="channelState(ch).dot"></span>{{ channelState(ch).text }}</span>
            </span>
            <v-icon size="20" class="hz-chevron">{{ openRow === ch.id ? 'mdi-chevron-up' : 'mdi-chevron-down' }}</v-icon>
          </button>
          <v-switch v-model="local[ch.enabled]" color="#e8b34b" hide-details inset class="hz-switch" />
        </div>
        <div v-if="openRow === ch.id" :id="`channel-${ch.id}-panel`" class="hz-panel">
          <div class="hz-fields">
            <v-text-field v-model="local[ch.user]" :label="ch.userLabel" variant="outlined"
                          hide-details autocomplete="off" :disabled="!local[ch.enabled]" />
            <v-text-field v-model="local[ch.pass]" label="密码" variant="outlined"
                          hide-details autocomplete="new-password" :disabled="!local[ch.enabled]"
                          :type="showSecret[ch.pass] ? 'text' : 'password'"
                          :append-inner-icon="showSecret[ch.pass] ? 'mdi-eye-off' : 'mdi-eye'"
                          @click:append-inner="showSecret[ch.pass] = !showSecret[ch.pass]" />
            <v-text-field v-if="ch.points" v-model.number="local[ch.points]" label="自动解锁上限" suffix="积分"
                          type="number" min="0" variant="outlined" hide-details
                          :disabled="!local[ch.enabled]" />
            <v-text-field v-model="local[ch.cookie]" label="Cookie" variant="outlined"
                          hide-details :disabled="!local[ch.enabled]"
                          :type="showSecret[ch.cookie] ? 'text' : 'password'"
                          :append-inner-icon="showSecret[ch.cookie] ? 'mdi-eye-off' : 'mdi-eye'"
                          @click:append-inner="showSecret[ch.cookie] = !showSecret[ch.cookie]" />
          </div>
        </div>
      </div>
    </div>

    </div>
    <div class="hz-group hz-group-transfer">
    <div class="hz-section-title">转存与下载 <span>这些目标由插件单独使用，不会更改宿主存储配置。</span></div>
    <div class="hz-list">
      <div class="hz-row-wrap" :class="{ open: openRow === 'pan115' }">
        <div class="hz-row">
          <button type="button" class="hz-row-main" :aria-expanded="openRow === 'pan115'" @click="toggleRow('pan115')">
            <span class="hz-row-text">
              <span class="hz-row-name">115 Cookie</span>
              <span class="hz-state"><span class="hz-dot sm" :class="pan115Ready ? 'ok' : 'warn'"></span>{{ pan115Ready ? '已配置' : '未配置' }}</span>
            </span>
            <v-icon size="20" class="hz-chevron">{{ openRow === 'pan115' ? 'mdi-chevron-up' : 'mdi-chevron-down' }}</v-icon>
          </button>
        </div>
        <div v-if="openRow === 'pan115'" class="hz-panel">
          <v-text-field v-model="local.pan115_cookie" label="115 Cookie" variant="outlined" hide-details
                        :type="showSecret.pan115_cookie ? 'text' : 'password'"
                        :append-inner-icon="showSecret.pan115_cookie ? 'mdi-eye-off' : 'mdi-eye'"
                        @click:append-inner="showSecret.pan115_cookie = !showSecret.pan115_cookie" />
        </div>
      </div>
      <div class="hz-row-wrap" :class="{ open: advancedOpen }">
        <div class="hz-row">
          <button type="button" class="hz-row-main" :aria-expanded="advancedOpen" @click="advancedOpen = !advancedOpen">
            <span class="hz-row-text"><span class="hz-row-name">高级</span></span>
            <v-icon size="20" class="hz-chevron">{{ advancedOpen ? 'mdi-chevron-up' : 'mdi-chevron-down' }}</v-icon>
          </button>
        </div>
        <div v-if="advancedOpen" class="hz-panel">
          <div class="hz-fields">
            <v-text-field v-model="local.target_115" label="115 转存目录" variant="outlined" hide-details />
            <v-text-field v-model="local.quark_path" label="夸克下载目录" variant="outlined" hide-details />
            <v-text-field v-model="local.cd2_url" label="CloudDrive2 地址" variant="outlined" hide-details />
            <v-text-field v-model="local.gopeed_url" label="Gopeed 地址" variant="outlined" hide-details />
            <v-text-field v-model="local.gopeed_token" label="Gopeed 令牌" variant="outlined" hide-details
                          :type="showSecret.gopeed_token ? 'text' : 'password'"
                          :append-inner-icon="showSecret.gopeed_token ? 'mdi-eye-off' : 'mdi-eye'"
                          @click:append-inner="showSecret.gopeed_token = !showSecret.gopeed_token" />
          </div>
        </div>
      </div>
    </div>

    </div>
    <div class="hz-actions">
      <span v-if="saveError" class="hz-save-error" role="alert"><v-icon size="16" aria-hidden="true">mdi-alert-circle-outline</v-icon>{{ saveError }}</span>
      <span v-else-if="dirty" class="hz-dirty"><span class="hz-dot sm warn"></span>未保存</span>
      <span v-else-if="savedAt" class="hz-saved"><v-icon size="16" color="success">mdi-check-circle</v-icon>已保存 {{ savedAt }}</span>
      <span class="hz-spacer"></span>
      <button type="button" class="hz-reset" :disabled="!dirty || saving" @click="onReset">还原</button>
      <button type="button" class="hz-save" :disabled="!dirty || saving" @click="onSave">{{ saving ? '正在保存…' : '保存设置' }}</button>
    </div>
  </div>
</template>

<style scoped>
/* Apple HIG grouped list：字号 15/13/12、行高 52、分组间距 20、边距 16。 */
.hz-root {
  --hz-gold:#e8b34b; --hz-green:#34c759;
  --hz-line:rgb(var(--v-theme-on-surface),.09);
  --hz-card:rgb(var(--v-theme-surface));
  --hz-muted:rgb(var(--v-theme-on-surface),.55);
  padding:16px; max-width:900px; margin:0 auto; box-sizing:border-box;
  background:transparent;
  color:rgb(var(--v-theme-on-surface)); font-size:15px; line-height:1.4;
  font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC","Microsoft YaHei",sans-serif;
}
.hz-root *, .hz-root *::before, .hz-root *::after { box-sizing:border-box; }
.hz-status {
  display:flex; align-items:center; gap:10px; min-height:52px;
  padding:6px 8px 6px 14px; border-radius:12px; margin-bottom:20px;
  background:var(--hz-card);
}
.hz-status-text { flex:1; min-width:0; }
.hz-status-title { font-size:15px; font-weight:600; line-height:1.3; }
.hz-status-sub { font-size:12px; color:var(--hz-muted); margin-top:1px; }
.hz-dot { width:8px; height:8px; border-radius:50%; flex:none; background:rgb(var(--v-theme-on-surface),.25); }
.hz-dot.sm { width:6px; height:6px; display:inline-block; }
.hz-dot.ok { background:var(--hz-green); }
.hz-dot.warn { background:#e8a13a; }
.hz-dot.off { background:rgb(var(--v-theme-on-surface),.25); }
.hz-section-title { display:flex; align-items:baseline; flex-wrap:wrap; gap:2px 9px; font-size:13px; color:var(--hz-muted); margin:0 0 6px 14px; }
.hz-section-title span { font-size:11px; opacity:.82; }
.hz-list { border-radius:12px; overflow:hidden; background:var(--hz-card); margin-bottom:20px; }
.hz-row-wrap + .hz-row-wrap { border-top:.5px solid var(--hz-line); margin-left:14px; }
.hz-row-wrap + .hz-row-wrap .hz-row-main { padding-left:0; }
.hz-row { display:flex; align-items:center; min-height:52px; padding-right:10px; }
.hz-row-main {
  flex:1; min-width:0; display:flex; align-items:center; gap:6px;
  min-height:52px; padding:6px 2px 6px 14px; border:0; background:transparent;
  color:inherit; cursor:pointer; text-align:left; font:inherit;
  -webkit-tap-highlight-color:transparent;
}
.hz-row-text { flex:1; min-width:0; display:flex; flex-direction:column; gap:0; }
.hz-row-name { font-size:15px; font-weight:400; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.hz-state { display:inline-flex; align-items:center; gap:5px; font-size:12px; color:var(--hz-muted); }
.hz-chevron { flex:none; opacity:.4; }
.hz-panel { padding:2px 14px 14px; }
.hz-fields { display:grid; grid-template-columns:1fr; gap:12px; padding-top:6px; }
@media (min-width:640px) { .hz-fields { grid-template-columns:1fr 1fr; } }
.hz-root :deep(.v-field) { border-radius:10px; background:rgb(var(--v-theme-on-surface),.04); }
.hz-root :deep(.v-field__outline) { color:rgb(var(--v-theme-on-surface),.16); }
.hz-root :deep(.v-field--focused .v-field__outline) { color:var(--hz-gold); }
.hz-root :deep(.v-field__input) { font-size:16px; min-height:44px; padding-top:6px; padding-bottom:6px; }
@media (min-width:960px) { .hz-root :deep(.v-field__input) { font-size:15px; } }
.hz-root :deep(.v-label) { font-size:12px; color:var(--hz-muted) !important; opacity:1; }
.hz-root :deep(.v-field__append-inner) { align-items:center; }
.hz-root :deep(.v-field__append-inner .v-icon) { font-size:18px; opacity:.55; }
.hz-switch { flex:none; }
.hz-root :deep(.hz-switch .v-selection-control) { min-height:44px; min-width:51px; justify-content:center; }
.hz-root :deep(.hz-switch .v-switch__track) { width:51px; height:31px; border-radius:999px; opacity:1; background:rgb(var(--v-theme-on-surface),.16); }
.hz-root :deep(.hz-switch .v-selection-control--dirty .v-switch__track) { background:var(--hz-gold); }
.hz-root :deep(.hz-switch .v-switch__thumb) { width:27px; height:27px; background:#fff; box-shadow:0 1px 3px rgb(0 0 0/.25); }
.hz-actions {
  position:sticky; bottom:var(--hz-save-bottom, 10px); z-index:3;
  display:flex; align-items:center; gap:6px;
  min-height:52px; padding:6px 8px 6px 14px; border-radius:12px;
  background:rgb(var(--v-theme-surface),.96);
  box-shadow:0 4px 16px rgb(0 0 0/.14); backdrop-filter:blur(18px);
}
.hz-spacer { flex:1; }
.hz-save-error { display:inline-flex; align-items:center; gap:5px; color:#a7463f; font-size:12px; max-width:55%; }
.hz-dirty, .hz-saved { display:inline-flex; align-items:center; gap:6px; font-size:13px; color:var(--hz-muted); }
.hz-reset, .hz-save {
  border:0; cursor:pointer; font:inherit; font-size:15px; min-height:40px;
  padding:0 16px; border-radius:10px; -webkit-tap-highlight-color:transparent;
}
.hz-reset { background:transparent; color:var(--hz-muted); }
.hz-reset:disabled { opacity:.45; cursor:default; }
.hz-save { background:var(--hz-gold); color:#241a05; font-weight:600; min-width:88px; }
.hz-save:disabled { background:rgb(215 169 67/.45); color:rgb(36 26 5/.55); cursor:default; }
.hz-root :focus-visible { outline:2px solid #a57620; outline-offset:2px; }

/* 桌面 ≥960：铺满弹窗、双列（左渠道 / 右状态+转存）、保存栏紧凑无空卡。 */
@media (min-width:960px) {
  .hz-root {
    max-width:none; margin:0; padding:20px 28px 24px;
    display:grid; grid-template-columns:minmax(0,1.15fr) minmax(0,.85fr);
    column-gap:20px; align-items:start;
    grid-template-areas:"channels status" "channels transfer" "actions actions";
  }
  .hz-status { grid-area:status; margin-bottom:20px; }
  .hz-group-channels { grid-area:channels; }
  .hz-group-transfer { grid-area:transfer; }
  .hz-group .hz-list { margin-bottom:0; }
  .hz-actions {
    grid-area:actions; margin-top:16px; min-height:0; padding:0;
    background:transparent; box-shadow:none; backdrop-filter:none;
  }
  .hz-reset, .hz-save { min-height:36px; font-size:14px; border-radius:9px; }
  .hz-save { min-width:80px; }
}
@media (max-width:959px) { .hz-root { padding:14px 16px 16px; } .hz-actions { flex-wrap:wrap; } .hz-save-error { max-width:100%; flex-basis:100%; } }
</style>
