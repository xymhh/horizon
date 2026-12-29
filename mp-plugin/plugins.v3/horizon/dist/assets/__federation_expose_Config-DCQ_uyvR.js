import { importShared } from './__federation_fn_import-uTt-gqh9.js';

const _export_sfc = (sfc, props) => {
  const target = sfc.__vccOpts || sfc;
  for (const [key, val] of props) {
    target[key] = val;
  }
  return target;
};

const {normalizeClass:_normalizeClass,createElementVNode:_createElementVNode,toDisplayString:_toDisplayString,resolveComponent:_resolveComponent,createVNode:_createVNode,renderList:_renderList,Fragment:_Fragment,openBlock:_openBlock,createElementBlock:_createElementBlock,createTextVNode:_createTextVNode,createBlock:_createBlock,createCommentVNode:_createCommentVNode,withCtx:_withCtx} = await importShared('vue');


const _hoisted_1 = { class: "hz-root" };
const _hoisted_2 = { class: "hz-status" };
const _hoisted_3 = { class: "hz-status-main" };
const _hoisted_4 = { class: "hz-status-sub" };
const _hoisted_5 = { class: "hz-grid" };
const _hoisted_6 = { class: "hz-card-head" };
const _hoisted_7 = { class: "hz-card-heading" };
const _hoisted_8 = { class: "hz-card-name" };
const _hoisted_9 = { class: "hz-state" };
const _hoisted_10 = { class: "hz-fields" };
const _hoisted_11 = ["onClick"];
const _hoisted_12 = {
  key: 0,
  class: "hz-fields"
};
const _hoisted_13 = { class: "hz-actions" };
const _hoisted_14 = {
  key: 0,
  class: "hz-dirty"
};
const _hoisted_15 = {
  key: 1,
  class: "hz-saved"
};

const {computed,reactive,ref} = await importShared('vue');


// 契约（照 MP 内置 hrblocker）：props.initialConfig 进、emit('save', cfg) 出，
// 宿主用 api.put('plugin/Horizon', cfg) 持久化，组件不直接写配置。

const _sfc_main = {
  __name: 'Config',
  props: {
  initialConfig: { type: Object, default: () => ({}) },
  api: { type: Object, default: null },
},
  emits: ['save', 'close'],
  setup(__props, { emit: __emit }) {

const props = __props;
const emit = __emit;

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
};

// 保留 initialConfig 里的未知键（如 Re0 token），保存时原样带回，账号配置不丢
const local = reactive({ ...defaults, ...(props.initialConfig || {}) });
const baseline = ref(JSON.stringify(local));
const dirty = computed(() => JSON.stringify(local) !== baseline.value);
const savedAt = ref('');
const showSecret = reactive({});
const cookieOpen = reactive({});
const advancedOpen = ref(false);

const channels = [
  { id: 'gying', name: '观影 GYING', user: 'gying_username', userLabel: '账号', pass: 'gying_password', cookie: 'gying_cookie', enabled: 'gying_enabled' },
  { id: 're0', points: 'max_unlock_points', name: 'Re0', user: 're0_username', userLabel: '账号', pass: 're0_password', cookie: 're0_cookie', enabled: 're0_enabled' },
  { id: 'dian115', points: 'dian115_max_unlock_points', name: 'dian115', user: 'dian115_email', userLabel: '邮箱', pass: 'dian115_password', cookie: 'dian115_cookie', enabled: 'dian115_enabled' },
  { id: 'hdhaven', points: 'hdhaven_max_unlock_points', name: 'hdhaven', user: 'hdhaven_username', userLabel: '账号', pass: 'hdhaven_password', cookie: 'hdhaven_cookie', enabled: 'hdhaven_enabled' },
];

function channelState(ch) {
  if (!local[ch.enabled]) return { dot: 'off', text: '已停用' }
  const hasAccount = !!(String(local[ch.user] || '').trim() && String(local[ch.pass] || '').trim());
  const hasCookie = !!String(local[ch.cookie] || '').trim();
  if (hasAccount || hasCookie) return { dot: 'ok', text: '已配置' }
  return { dot: 'warn', text: '未配置' }
}
const enabledCount = computed(() => channels.filter(c => local[c.enabled]).length);
const readyCount = computed(() => channels.filter(c => channelState(c).dot === 'ok').length);
const pan115Ready = computed(() => !!String(local.pan115_cookie || '').trim());


function onSave() {
  const cfg = JSON.parse(JSON.stringify(local));
  for (const k of ['max_unlock_points', 'dian115_max_unlock_points', 'hdhaven_max_unlock_points']) cfg[k] = Number(cfg[k]) || 0;
  emit('save', cfg);
  baseline.value = JSON.stringify(local);
  savedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false });
}
function onReset() {
  Object.assign(local, JSON.parse(baseline.value));
}

return (_ctx, _cache) => {
  const _component_v_switch = _resolveComponent("v-switch");
  const _component_v_text_field = _resolveComponent("v-text-field");
  const _component_v_icon = _resolveComponent("v-icon");
  const _component_v_card = _resolveComponent("v-card");
  const _component_v_btn = _resolveComponent("v-btn");

  return (_openBlock(), _createElementBlock("div", _hoisted_1, [
    _createElementVNode("div", _hoisted_2, [
      _createElementVNode("div", _hoisted_3, [
        _createElementVNode("span", {
          class: _normalizeClass(["hz-dot", local.enabled ? 'ok' : 'off'])
        }, null, 2),
        _createElementVNode("div", null, [
          _cache[9] || (_cache[9] = _createElementVNode("div", { class: "hz-status-title" }, "视界 Horizon", -1)),
          _createElementVNode("div", _hoisted_4, _toDisplayString(local.enabled ? '已启用' : '未启用') + " · 渠道 " + _toDisplayString(readyCount.value) + "/" + _toDisplayString(enabledCount.value) + " · 115 转存" + _toDisplayString(pan115Ready.value ? '已配置' : '未配置'), 1)
        ])
      ]),
      _createVNode(_component_v_switch, {
        modelValue: local.enabled,
        "onUpdate:modelValue": _cache[0] || (_cache[0] = $event => ((local.enabled) = $event)),
        color: "#d99a26",
        "hide-details": "",
        density: "compact",
        inset: ""
      }, null, 8, ["modelValue"])
    ]),
    _cache[16] || (_cache[16] = _createElementVNode("div", { class: "hz-section-title" }, [
      _createElementVNode("span", null, "01"),
      _createElementVNode("strong", null, "资源渠道")
    ], -1)),
    _createElementVNode("div", _hoisted_5, [
      (_openBlock(), _createElementBlock(_Fragment, null, _renderList(channels, (ch) => {
        return _createVNode(_component_v_card, {
          key: ch.id,
          variant: "outlined",
          class: _normalizeClass(["hz-card", { 'hz-card-off': !local[ch.enabled] }])
        }, {
          default: _withCtx(() => [
            _createElementVNode("div", _hoisted_6, [
              _createElementVNode("div", _hoisted_7, [
                _createElementVNode("span", _hoisted_8, _toDisplayString(ch.name), 1),
                _createElementVNode("span", _hoisted_9, [
                  _createElementVNode("span", {
                    class: _normalizeClass(["hz-dot sm", channelState(ch).dot])
                  }, null, 2),
                  _createTextVNode(_toDisplayString(channelState(ch).text), 1)
                ])
              ]),
              _createVNode(_component_v_switch, {
                modelValue: local[ch.enabled],
                "onUpdate:modelValue": $event => ((local[ch.enabled]) = $event),
                color: "#d99a26",
                "hide-details": "",
                density: "compact",
                inset: ""
              }, null, 8, ["modelValue", "onUpdate:modelValue"])
            ]),
            _createElementVNode("div", _hoisted_10, [
              _createVNode(_component_v_text_field, {
                modelValue: local[ch.user],
                "onUpdate:modelValue": $event => ((local[ch.user]) = $event),
                label: ch.userLabel,
                variant: "outlined",
                density: "compact",
                "hide-details": "",
                autocomplete: "off",
                disabled: !local[ch.enabled]
              }, null, 8, ["modelValue", "onUpdate:modelValue", "label", "disabled"]),
              _createVNode(_component_v_text_field, {
                modelValue: local[ch.pass],
                "onUpdate:modelValue": $event => ((local[ch.pass]) = $event),
                label: "密码",
                variant: "outlined",
                density: "compact",
                "hide-details": "",
                autocomplete: "new-password",
                disabled: !local[ch.enabled],
                type: showSecret[ch.pass] ? 'text' : 'password',
                "append-inner-icon": showSecret[ch.pass] ? 'mdi-eye-off' : 'mdi-eye',
                "onClick:appendInner": $event => (showSecret[ch.pass] = !showSecret[ch.pass])
              }, null, 8, ["modelValue", "onUpdate:modelValue", "disabled", "type", "append-inner-icon", "onClick:appendInner"])
            ]),
            (ch.points)
              ? (_openBlock(), _createBlock(_component_v_text_field, {
                  key: 0,
                  modelValue: local[ch.points],
                  "onUpdate:modelValue": $event => ((local[ch.points]) = $event),
                  modelModifiers: { number: true },
                  label: "自动解锁上限",
                  suffix: "积分",
                  type: "number",
                  min: "0",
                  variant: "outlined",
                  density: "compact",
                  "hide-details": "",
                  class: "hz-points",
                  disabled: !local[ch.enabled]
                }, null, 8, ["modelValue", "onUpdate:modelValue", "disabled"]))
              : _createCommentVNode("", true),
            _createElementVNode("button", {
              type: "button",
              class: "hz-fold",
              onClick: $event => (cookieOpen[ch.id] = !cookieOpen[ch.id])
            }, [
              _createElementVNode("span", null, "Cookie" + _toDisplayString(String(local[ch.cookie] || '').trim() ? '（已填写）' : ''), 1),
              _createVNode(_component_v_icon, { size: "18" }, {
                default: _withCtx(() => [
                  _createTextVNode(_toDisplayString(cookieOpen[ch.id] ? 'mdi-chevron-up' : 'mdi-chevron-down'), 1)
                ]),
                _: 2
              }, 1024)
            ], 8, _hoisted_11),
            (cookieOpen[ch.id])
              ? (_openBlock(), _createBlock(_component_v_text_field, {
                  key: 1,
                  modelValue: local[ch.cookie],
                  "onUpdate:modelValue": $event => ((local[ch.cookie]) = $event),
                  label: "Cookie",
                  variant: "outlined",
                  density: "compact",
                  "hide-details": "",
                  class: "hz-cookie",
                  type: showSecret[ch.cookie] ? 'text' : 'password',
                  "append-inner-icon": showSecret[ch.cookie] ? 'mdi-eye-off' : 'mdi-eye',
                  "onClick:appendInner": $event => (showSecret[ch.cookie] = !showSecret[ch.cookie])
                }, null, 8, ["modelValue", "onUpdate:modelValue", "type", "append-inner-icon", "onClick:appendInner"]))
              : _createCommentVNode("", true)
          ]),
          _: 2
        }, 1032, ["class"])
      }), 64))
    ]),
    _cache[17] || (_cache[17] = _createElementVNode("div", { class: "hz-section-title" }, [
      _createElementVNode("span", null, "02"),
      _createElementVNode("strong", null, "转存与下载")
    ], -1)),
    _createVNode(_component_v_card, {
      variant: "outlined",
      class: "hz-card"
    }, {
      default: _withCtx(() => [
        _createVNode(_component_v_text_field, {
          modelValue: local.pan115_cookie,
          "onUpdate:modelValue": _cache[1] || (_cache[1] = $event => ((local.pan115_cookie) = $event)),
          label: "115 Cookie",
          variant: "outlined",
          density: "compact",
          "hide-details": "",
          type: showSecret.pan115_cookie ? 'text' : 'password',
          "append-inner-icon": showSecret.pan115_cookie ? 'mdi-eye-off' : 'mdi-eye',
          "onClick:appendInner": _cache[2] || (_cache[2] = $event => (showSecret.pan115_cookie = !showSecret.pan115_cookie))
        }, null, 8, ["modelValue", "type", "append-inner-icon"]),
        _createElementVNode("button", {
          type: "button",
          class: "hz-fold",
          onClick: _cache[3] || (_cache[3] = $event => (advancedOpen.value = !advancedOpen.value))
        }, [
          _cache[10] || (_cache[10] = _createElementVNode("span", null, "高级", -1)),
          _createVNode(_component_v_icon, { size: "18" }, {
            default: _withCtx(() => [
              _createTextVNode(_toDisplayString(advancedOpen.value ? 'mdi-chevron-up' : 'mdi-chevron-down'), 1)
            ]),
            _: 1
          })
        ]),
        (advancedOpen.value)
          ? (_openBlock(), _createElementBlock("div", _hoisted_12, [
              _createVNode(_component_v_text_field, {
                modelValue: local.target_115,
                "onUpdate:modelValue": _cache[4] || (_cache[4] = $event => ((local.target_115) = $event)),
                label: "115 转存目录",
                variant: "outlined",
                density: "compact",
                "hide-details": ""
              }, null, 8, ["modelValue"]),
              _createVNode(_component_v_text_field, {
                modelValue: local.quark_path,
                "onUpdate:modelValue": _cache[5] || (_cache[5] = $event => ((local.quark_path) = $event)),
                label: "夸克下载目录",
                variant: "outlined",
                density: "compact",
                "hide-details": ""
              }, null, 8, ["modelValue"]),
              _createVNode(_component_v_text_field, {
                modelValue: local.gopeed_url,
                "onUpdate:modelValue": _cache[6] || (_cache[6] = $event => ((local.gopeed_url) = $event)),
                label: "Gopeed 地址",
                variant: "outlined",
                density: "compact",
                "hide-details": ""
              }, null, 8, ["modelValue"]),
              _createVNode(_component_v_text_field, {
                modelValue: local.gopeed_token,
                "onUpdate:modelValue": _cache[7] || (_cache[7] = $event => ((local.gopeed_token) = $event)),
                label: "Gopeed 令牌",
                variant: "outlined",
                density: "compact",
                "hide-details": "",
                type: showSecret.gopeed_token ? 'text' : 'password',
                "append-inner-icon": showSecret.gopeed_token ? 'mdi-eye-off' : 'mdi-eye',
                "onClick:appendInner": _cache[8] || (_cache[8] = $event => (showSecret.gopeed_token = !showSecret.gopeed_token))
              }, null, 8, ["modelValue", "type", "append-inner-icon"])
            ]))
          : _createCommentVNode("", true)
      ]),
      _: 1
    }),
    _createElementVNode("div", _hoisted_13, [
      (dirty.value)
        ? (_openBlock(), _createElementBlock("span", _hoisted_14, [...(_cache[11] || (_cache[11] = [
            _createElementVNode("span", { class: "hz-dot sm warn" }, null, -1),
            _createTextVNode("未保存", -1)
          ]))]))
        : (savedAt.value)
          ? (_openBlock(), _createElementBlock("span", _hoisted_15, [
              _createVNode(_component_v_icon, {
                size: "16",
                color: "success"
              }, {
                default: _withCtx(() => [...(_cache[12] || (_cache[12] = [
                  _createTextVNode("mdi-check-circle", -1)
                ]))]),
                _: 1
              }),
              _createTextVNode("已保存 " + _toDisplayString(savedAt.value), 1)
            ]))
          : _createCommentVNode("", true),
      _cache[15] || (_cache[15] = _createElementVNode("span", { class: "hz-spacer" }, null, -1)),
      _createVNode(_component_v_btn, {
        variant: "text",
        disabled: !dirty.value,
        onClick: onReset
      }, {
        default: _withCtx(() => [...(_cache[13] || (_cache[13] = [
          _createTextVNode("还原", -1)
        ]))]),
        _: 1
      }, 8, ["disabled"]),
      _createVNode(_component_v_btn, {
        class: "hz-save",
        disabled: !dirty.value,
        onClick: onSave
      }, {
        default: _withCtx(() => [...(_cache[14] || (_cache[14] = [
          _createTextVNode("保存", -1)
        ]))]),
        _: 1
      }, 8, ["disabled"])
    ])
  ]))
}
}

};
const Config = /*#__PURE__*/_export_sfc(_sfc_main, [['__scopeId',"data-v-a1b91247"]]);

export { _export_sfc as _, Config as default };
