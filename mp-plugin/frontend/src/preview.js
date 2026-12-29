import { createApp, h } from 'vue'
import { createVuetify } from 'vuetify'
import * as components from 'vuetify/components'
import * as directives from 'vuetify/directives'
import 'vuetify/styles'
import '@mdi/font/css/materialdesignicons.css'
import Page from './Page.vue'

const dark = new URLSearchParams(location.search).get('theme') === 'dark'
const vuetify = createVuetify({ components, directives, theme: { defaultTheme: dark ? 'dark' : 'light' }, icons: { defaultSet: 'mdi' } })

const mockConfig = {
  enabled: true,
  gying_username: 'demo_user', gying_password: 'demo-pass', gying_enabled: true,
  re0_username: 'demo@example.com', re0_password: 'demo-pass', re0_cookie: 'demo-cookie', re0_enabled: true,
  dian115_email: 'demo@example.com', dian115_password: 'demo-pass', dian115_enabled: true,
  hdhaven_username: '', hdhaven_password: '', hdhaven_enabled: false,
  pan115_cookie: 'demo-115-cookie', target_115: '/Alist/影视/MP/转存',
  gopeed_url: 'http://gopeed:9999', gopeed_token: 'demo-token',
  quark_path: '/app/Downloads/mp-incoming', cd2_url: 'clouddrive2:19798',
  max_unlock_points: 20,
}
const mockApi = {
  get: async (path) => path.endsWith('/status')
    ? { enabled: true, host: { tmdb_configured: true, u115_storage: true } }
    : mockConfig,
  put: async () => ({ success: true }),
}

createApp({
  render: () => h('v-app', [h(Page, { api: mockApi, initialScreen: new URLSearchParams(location.search).get('screen') || 'channels' })]),
}).use(vuetify).mount('#app')
