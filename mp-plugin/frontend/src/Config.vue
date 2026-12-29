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
      <v-switch v-model="local.enabled" color="primary" hide-details density="comfortable" inset />
    </div>

    <!-- 渠道卡片 -->
    <div class="hz-section-title">资源渠道</div>
    <div class="hz-grid">
      <v-card v-for="ch in channels" :key="ch.id" variant="outlined" class="hz-card" :class="{ 'hz-card-off': !local[ch.enabled] }">
        <div class="hz-card-head">
          <div>
            <div class="hz-card-name">{{ ch.name }}</div>
            <div class="hz-card-desc">{{ ch.desc }}</div>
          </div>
          <v-switch v-model="local[ch.enabled]" color="primary" hide-details density="compact" inset />
        </div>
        <div class="hz-state">
          <span class="hz-dot sm" :class="channelState(ch).dot"></span>
          <span>{{ channelState(ch).text }}</span>
        </div>
        <div class="hz-fields">
          <v-text-field v-model="local[ch.user]" :label="ch.userLabel" variant="outlined" density="comfortable"
                        hide-details autocomplete="off" :disabled="!local[ch.enabled]" />
          <v-text-field v-model="local[ch.pass]" label="密码" variant="outlined" density="comfortable"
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
                      density="comfortable" hide-details class="hz-cookie"
                      :type="showSecret[ch.cookie] ? 'text' : 'password'"
                      :append-inner-icon="showSecret[ch.cookie] ? 'mdi-eye-off' : 'mdi-eye'"
                      @click:append-inner="showSecret[ch.cookie] = !showSecret[ch.cookie]" />
      </v-card>
    </div>

    <!-- 转存与下载 -->
    <div class="hz-section-title">转存与下载</div>
    <v-card variant="outlined" class="hz-card">
      <div class="hz-fields two">
        <v-text-field v-model="local.pan115_cookie" label="115 Cookie" variant="outlined" density="comfortable"
                      class="span2"
                      hint="分享转存只有 Cookie 通道，MP 的 115 存储无此能力，故单独填" persistent-hint
                      :type="showSecret.pan115_cookie ? 'text' : 'password'"
                      :append-inner-icon="showSecret.pan115_cookie ? 'mdi-eye-off' : 'mdi-eye'"
                      @click:append-inner="showSecret.pan115_cookie = !showSecret.pan115_cookie" />
        <v-text-field v-model="local.target_115" label="115 转存目录" variant="outlined" density="comfortable" hide-details class="span2" />
        <v-text-field v-model="local.gopeed_url" label="Gopeed 地址" variant="outlined" density="comfortable" hide-details />
        <v-text-field v-model="local.gopeed_token" label="Gopeed 令牌" variant="outlined" density="comfortable" hide-details
                      :type="showSecret.gopeed_token ? 'text' : 'password'"
                      :append-inner-icon="showSecret.gopeed_token ? 'mdi-eye-off' : 'mdi-eye'"
                      @click:append-inner="showSecret.gopeed_token = !showSecret.gopeed_token" />
        <v-text-field v-model="local.quark_path" label="夸克下载目录（Gopeed 内路径）" variant="outlined" density="comfortable" hide-details />
        <v-text-field v-model="local.cd2_url" label="CD2 地址" variant="outlined" density="comfortable" hide-details />
        <v-text-field v-model.number="local.max_unlock_points" label="自动解锁积分上限" type="number" min="0"
                      variant="outlined" density="comfortable"
                      hint="0 = 手动转存不限，自动转存不解锁" persistent-hint />
      </div>
    </v-card>

    <!-- 保存栏 -->
    <div class="hz-actions">
      <span v-if="dirty" class="hz-dirty"><span class="hz-dot sm warn"></span>有未保存的改动</span>
      <span v-else-if="savedAt" class="hz-saved"><v-icon size="16" color="success">mdi-check-circle</v-icon>已保存 {{ savedAt }}</span>
      <span class="hz-spacer"></span>
      <v-btn variant="text" :disabled="!dirty" @click="onReset">还原</v-btn>
      <v-btn color="primary" :disabled="!dirty" @click="onSave">保存</v-btn>
    </div>
  </div>
</template>

<style scoped>
.hz-root { padding: 16px; max-width: 1080px; margin: 0 auto; box-sizing: border-box; }
.hz-root *, .hz-root *::before, .hz-root *::after { box-sizing: border-box; }
.hz-status {
  display: flex; align-items: center; justify-content: space-between; gap: 16px;
  padding: 16px 20px; border-radius: 16px; margin-bottom: 24px;
  background: rgb(var(--v-theme-primary), .07);
  border: 1px solid rgb(var(--v-theme-primary), .16);
}
.hz-status-main { display: flex; align-items: center; gap: 14px; min-width: 0; }
.hz-status-title { font-size: 17px; font-weight: 650; letter-spacing: .01em; }
.hz-status-sub { font-size: 13px; opacity: .72; margin-top: 3px; line-height: 1.5; }
.hz-dot { width: 11px; height: 11px; border-radius: 50%; flex: none; background: rgb(var(--v-theme-on-surface), .3); }
.hz-dot.sm { width: 8px; height: 8px; display: inline-block; }
.hz-dot.ok { background: #2eaf5f; box-shadow: 0 0 0 4px rgb(46 175 95 / .16); }
.hz-dot.warn { background: #e8a13a; box-shadow: 0 0 0 4px rgb(232 161 58 / .16); }
.hz-dot.off { background: rgb(var(--v-theme-on-surface), .28); box-shadow: none; }
.hz-section-title { font-size: 13px; font-weight: 650; letter-spacing: .08em; opacity: .62; margin: 0 2px 12px; }
.hz-grid { display: grid; grid-template-columns: 1fr; gap: 14px; margin-bottom: 24px; }
@media (min-width: 900px) { .hz-grid { grid-template-columns: 1fr 1fr; } }
.hz-card { border-radius: 16px !important; padding: 18px; }
.hz-card-off .hz-fields, .hz-card-off .hz-fold { opacity: .55; }
.hz-card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.hz-card-name { font-size: 16px; font-weight: 650; }
.hz-card-desc { font-size: 13px; opacity: .68; margin-top: 3px; line-height: 1.45; }
.hz-state { display: flex; align-items: center; gap: 7px; font-size: 13px; opacity: .85; margin: 12px 0 14px; }
.hz-fields { display: grid; grid-template-columns: 1fr; gap: 14px; }
@media (min-width: 560px) {
  .hz-fields { grid-template-columns: 1fr 1fr; }
  .hz-fields .span2 { grid-column: span 2; }
}
.hz-fold {
  display: flex; align-items: center; justify-content: space-between; width: 100%;
  min-height: 44px; padding: 8px 2px 0; background: none; border: 0; cursor: pointer;
  font-size: 13px; color: inherit; opacity: .78;
}
.hz-cookie { margin-top: 6px; }
.hz-actions {
  position: sticky; bottom: 0; display: flex; align-items: center; gap: 10px;
  padding: 14px 4px 6px; margin-top: 20px;
  background: linear-gradient(transparent, rgb(var(--v-theme-surface)) 32%);
}
.hz-spacer { flex: 1; }
.hz-dirty, .hz-saved { display: inline-flex; align-items: center; gap: 7px; font-size: 13px; opacity: .85; }
</style>
