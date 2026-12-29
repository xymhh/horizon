import { importShared } from './__federation_fn_import-uTt-gqh9.js';

const _export_sfc = (sfc, props) => {
  const target = sfc.__vccOpts || sfc;
  for (const [key, val] of props) {
    target[key] = val;
  }
  return target;
};

const {normalizeClass:_normalizeClass,createElementVNode:_createElementVNode,toDisplayString:_toDisplayString,resolveComponent:_resolveComponent,createVNode:_createVNode,createTextVNode:_createTextVNode,renderList:_renderList,Fragment:_Fragment,openBlock:_openBlock,createElementBlock:_createElementBlock,withCtx:_withCtx,createBlock:_createBlock,createCommentVNode:_createCommentVNode} = await importShared('vue');


const _hoisted_1 = { class: "hz-root" };
const _hoisted_2 = { class: "hz-status" };
const _hoisted_3 = { class: "hz-status-text" };
const _hoisted_4 = { class: "hz-status-sub" };
const _hoisted_5 = { class: "hz-group hz-group-channels" };
const _hoisted_6 = { class: "hz-list" };
const _hoisted_7 = { class: "hz-row" };
const _hoisted_8 = ["aria-expanded", "aria-controls", "onClick"];
const _hoisted_9 = { class: "hz-row-text" };
const _hoisted_10 = { class: "hz-row-name" };
const _hoisted_11 = { class: "hz-state" };
const _hoisted_12 = ["id"];
const _hoisted_13 = { class: "hz-fields" };
const _hoisted_14 = { class: "hz-group hz-group-transfer" };
const _hoisted_15 = { class: "hz-list" };
const _hoisted_16 = { class: "hz-row" };
const _hoisted_17 = ["aria-expanded"];
const _hoisted_18 = { class: "hz-row-text" };
const _hoisted_19 = { class: "hz-state" };
const _hoisted_20 = {
  key: 0,
  class: "hz-panel"
};
const _hoisted_21 = { class: "hz-row" };
const _hoisted_22 = ["aria-expanded"];
const _hoisted_23 = {
  key: 0,
  class: "hz-panel"
};
const _hoisted_24 = { class: "hz-fields" };
const _hoisted_25 = { class: "hz-actions" };
const _hoisted_26 = {
  key: 0,
  class: "hz-save-error",
  role: "alert"
};
const _hoisted_27 = {
  key: 1,
  class: "hz-dirty"
};
const _hoisted_28 = {
  key: 2,
  class: "hz-saved"
};
const _hoisted_29 = ["disabled"];
const _hoisted_30 = ["disabled"];

const {computed,reactive,ref} = await importShared('vue');


// 契约（照 MP 内置 hrblocker）：props.initialConfig 进、emit('save', cfg) 出。
// 模板：iOS/独立版设置列表行——渠道一行（名称+状态+开关），点开才展开。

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

const local = reactive({ ...defaults, ...(props.initialConfig || {}) });
const baseline = ref(JSON.stringify(local));
const dirty = computed(() => JSON.stringify(local) !== baseline.value);
const savedAt = ref('');
const saving = ref(false);
const saveError = ref('');
const showSecret = reactive({});
const openRow = ref('');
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

function toggleRow(id) {
  openRow.value = openRow.value === id ? '' : id;
}

function onSave() {
  if (saving.value || !dirty.value) return
  const cfg = JSON.parse(JSON.stringify(local));
  for (const k of ['max_unlock_points', 'dian115_max_unlock_points', 'hdhaven_max_unlock_points']) cfg[k] = Number(cfg[k]) || 0;
  saving.value = true;
  saveError.value = '';
  emit('save', cfg, (ok, message = '') => {
    saving.value = false;
    if (!ok) { saveError.value = message || '保存失败，请检查连接后重试。'; return }
    baseline.value = JSON.stringify(local);
    savedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false });
  });
}
function onReset() {
  Object.assign(local, JSON.parse(baseline.value));
}

return (_ctx, _cache) => {
  const _component_v_switch = _resolveComponent("v-switch");
  const _component_v_icon = _resolveComponent("v-icon");
  const _component_v_text_field = _resolveComponent("v-text-field");

  return (_openBlock(), _createElementBlock("div", _hoisted_1, [
    _createElementVNode("div", _hoisted_2, [
      _createElementVNode("span", {
        class: _normalizeClass(["hz-dot", local.enabled ? 'ok' : 'off'])
      }, null, 2),
      _createElementVNode("div", _hoisted_3, [
        _cache[11] || (_cache[11] = _createElementVNode("div", { class: "hz-status-title" }, "视界 Horizon", -1)),
        _createElementVNode("div", _hoisted_4, _toDisplayString(local.enabled ? '已启用' : '未启用') + " · 已配置 " + _toDisplayString(readyCount.value) + "/" + _toDisplayString(enabledCount.value) + " 个已启用渠道", 1)
      ]),
      _createVNode(_component_v_switch, {
        modelValue: local.enabled,
        "onUpdate:modelValue": _cache[0] || (_cache[0] = $event => ((local.enabled) = $event)),
        color: "#e8b34b",
        "hide-details": "",
        inset: "",
        class: "hz-switch"
      }, null, 8, ["modelValue"])
    ]),
    _createElementVNode("div", _hoisted_5, [
      _cache[12] || (_cache[12] = _createElementVNode("div", { class: "hz-section-title" }, [
        _createTextVNode("资源渠道 "),
        _createElementVNode("span", null, "填写账号密码或 Cookie，保存后用于聚合搜索。")
      ], -1)),
      _createElementVNode("div", _hoisted_6, [
        (_openBlock(), _createElementBlock(_Fragment, null, _renderList(channels, (ch) => {
          return _createElementVNode("div", {
            key: ch.id,
            class: _normalizeClass(["hz-row-wrap", { open: openRow.value === ch.id }])
          }, [
            _createElementVNode("div", _hoisted_7, [
              _createElementVNode("button", {
                type: "button",
                class: "hz-row-main",
                "aria-expanded": openRow.value === ch.id,
                "aria-controls": `channel-${ch.id}-panel`,
                onClick: $event => (toggleRow(ch.id))
              }, [
                _createElementVNode("span", _hoisted_9, [
                  _createElementVNode("span", _hoisted_10, _toDisplayString(ch.name), 1),
                  _createElementVNode("span", _hoisted_11, [
                    _createElementVNode("span", {
                      class: _normalizeClass(["hz-dot sm", channelState(ch).dot])
                    }, null, 2),
                    _createTextVNode(_toDisplayString(channelState(ch).text), 1)
                  ])
                ]),
                _createVNode(_component_v_icon, {
                  size: "20",
                  class: "hz-chevron"
                }, {
                  default: _withCtx(() => [
                    _createTextVNode(_toDisplayString(openRow.value === ch.id ? 'mdi-chevron-up' : 'mdi-chevron-down'), 1)
                  ]),
                  _: 2
                }, 1024)
              ], 8, _hoisted_8),
              _createVNode(_component_v_switch, {
                modelValue: local[ch.enabled],
                "onUpdate:modelValue": $event => ((local[ch.enabled]) = $event),
                color: "#e8b34b",
                "hide-details": "",
                inset: "",
                class: "hz-switch"
              }, null, 8, ["modelValue", "onUpdate:modelValue"])
            ]),
            (openRow.value === ch.id)
              ? (_openBlock(), _createElementBlock("div", {
                  key: 0,
                  id: `channel-${ch.id}-panel`,
                  class: "hz-panel"
                }, [
                  _createElementVNode("div", _hoisted_13, [
                    _createVNode(_component_v_text_field, {
                      modelValue: local[ch.user],
                      "onUpdate:modelValue": $event => ((local[ch.user]) = $event),
                      label: ch.userLabel,
                      variant: "outlined",
                      "hide-details": "",
                      autocomplete: "off",
                      disabled: !local[ch.enabled]
                    }, null, 8, ["modelValue", "onUpdate:modelValue", "label", "disabled"]),
                    _createVNode(_component_v_text_field, {
                      modelValue: local[ch.pass],
                      "onUpdate:modelValue": $event => ((local[ch.pass]) = $event),
                      label: "密码",
                      variant: "outlined",
                      "hide-details": "",
                      autocomplete: "new-password",
                      disabled: !local[ch.enabled],
                      type: showSecret[ch.pass] ? 'text' : 'password',
                      "append-inner-icon": showSecret[ch.pass] ? 'mdi-eye-off' : 'mdi-eye',
                      "onClick:appendInner": $event => (showSecret[ch.pass] = !showSecret[ch.pass])
                    }, null, 8, ["modelValue", "onUpdate:modelValue", "disabled", "type", "append-inner-icon", "onClick:appendInner"]),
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
                          "hide-details": "",
                          disabled: !local[ch.enabled]
                        }, null, 8, ["modelValue", "onUpdate:modelValue", "disabled"]))
                      : _createCommentVNode("", true),
                    _createVNode(_component_v_text_field, {
                      modelValue: local[ch.cookie],
                      "onUpdate:modelValue": $event => ((local[ch.cookie]) = $event),
                      label: "Cookie",
                      variant: "outlined",
                      "hide-details": "",
                      disabled: !local[ch.enabled],
                      type: showSecret[ch.cookie] ? 'text' : 'password',
                      "append-inner-icon": showSecret[ch.cookie] ? 'mdi-eye-off' : 'mdi-eye',
                      "onClick:appendInner": $event => (showSecret[ch.cookie] = !showSecret[ch.cookie])
                    }, null, 8, ["modelValue", "onUpdate:modelValue", "disabled", "type", "append-inner-icon", "onClick:appendInner"])
                  ])
                ], 8, _hoisted_12))
              : _createCommentVNode("", true)
          ], 2)
        }), 64))
      ])
    ]),
    _createElementVNode("div", _hoisted_14, [
      _cache[15] || (_cache[15] = _createElementVNode("div", { class: "hz-section-title" }, [
        _createTextVNode("转存与下载 "),
        _createElementVNode("span", null, "这些目标由插件单独使用，不会更改宿主存储配置。")
      ], -1)),
      _createElementVNode("div", _hoisted_15, [
        _createElementVNode("div", {
          class: _normalizeClass(["hz-row-wrap", { open: openRow.value === 'pan115' }])
        }, [
          _createElementVNode("div", _hoisted_16, [
            _createElementVNode("button", {
              type: "button",
              class: "hz-row-main",
              "aria-expanded": openRow.value === 'pan115',
              onClick: _cache[1] || (_cache[1] = $event => (toggleRow('pan115')))
            }, [
              _createElementVNode("span", _hoisted_18, [
                _cache[13] || (_cache[13] = _createElementVNode("span", { class: "hz-row-name" }, "115 Cookie", -1)),
                _createElementVNode("span", _hoisted_19, [
                  _createElementVNode("span", {
                    class: _normalizeClass(["hz-dot sm", pan115Ready.value ? 'ok' : 'warn'])
                  }, null, 2),
                  _createTextVNode(_toDisplayString(pan115Ready.value ? '已配置' : '未配置'), 1)
                ])
              ]),
              _createVNode(_component_v_icon, {
                size: "20",
                class: "hz-chevron"
              }, {
                default: _withCtx(() => [
                  _createTextVNode(_toDisplayString(openRow.value === 'pan115' ? 'mdi-chevron-up' : 'mdi-chevron-down'), 1)
                ]),
                _: 1
              })
            ], 8, _hoisted_17)
          ]),
          (openRow.value === 'pan115')
            ? (_openBlock(), _createElementBlock("div", _hoisted_20, [
                _createVNode(_component_v_text_field, {
                  modelValue: local.pan115_cookie,
                  "onUpdate:modelValue": _cache[2] || (_cache[2] = $event => ((local.pan115_cookie) = $event)),
                  label: "115 Cookie",
                  variant: "outlined",
                  "hide-details": "",
                  type: showSecret.pan115_cookie ? 'text' : 'password',
                  "append-inner-icon": showSecret.pan115_cookie ? 'mdi-eye-off' : 'mdi-eye',
                  "onClick:appendInner": _cache[3] || (_cache[3] = $event => (showSecret.pan115_cookie = !showSecret.pan115_cookie))
                }, null, 8, ["modelValue", "type", "append-inner-icon"])
              ]))
            : _createCommentVNode("", true)
        ], 2),
        _createElementVNode("div", {
          class: _normalizeClass(["hz-row-wrap", { open: advancedOpen.value }])
        }, [
          _createElementVNode("div", _hoisted_21, [
            _createElementVNode("button", {
              type: "button",
              class: "hz-row-main",
              "aria-expanded": advancedOpen.value,
              onClick: _cache[4] || (_cache[4] = $event => (advancedOpen.value = !advancedOpen.value))
            }, [
              _cache[14] || (_cache[14] = _createElementVNode("span", { class: "hz-row-text" }, [
                _createElementVNode("span", { class: "hz-row-name" }, "高级")
              ], -1)),
              _createVNode(_component_v_icon, {
                size: "20",
                class: "hz-chevron"
              }, {
                default: _withCtx(() => [
                  _createTextVNode(_toDisplayString(advancedOpen.value ? 'mdi-chevron-up' : 'mdi-chevron-down'), 1)
                ]),
                _: 1
              })
            ], 8, _hoisted_22)
          ]),
          (advancedOpen.value)
            ? (_openBlock(), _createElementBlock("div", _hoisted_23, [
                _createElementVNode("div", _hoisted_24, [
                  _createVNode(_component_v_text_field, {
                    modelValue: local.target_115,
                    "onUpdate:modelValue": _cache[5] || (_cache[5] = $event => ((local.target_115) = $event)),
                    label: "115 转存目录",
                    variant: "outlined",
                    "hide-details": ""
                  }, null, 8, ["modelValue"]),
                  _createVNode(_component_v_text_field, {
                    modelValue: local.quark_path,
                    "onUpdate:modelValue": _cache[6] || (_cache[6] = $event => ((local.quark_path) = $event)),
                    label: "夸克下载目录",
                    variant: "outlined",
                    "hide-details": ""
                  }, null, 8, ["modelValue"]),
                  _createVNode(_component_v_text_field, {
                    modelValue: local.cd2_url,
                    "onUpdate:modelValue": _cache[7] || (_cache[7] = $event => ((local.cd2_url) = $event)),
                    label: "CloudDrive2 地址",
                    variant: "outlined",
                    "hide-details": ""
                  }, null, 8, ["modelValue"]),
                  _createVNode(_component_v_text_field, {
                    modelValue: local.gopeed_url,
                    "onUpdate:modelValue": _cache[8] || (_cache[8] = $event => ((local.gopeed_url) = $event)),
                    label: "Gopeed 地址",
                    variant: "outlined",
                    "hide-details": ""
                  }, null, 8, ["modelValue"]),
                  _createVNode(_component_v_text_field, {
                    modelValue: local.gopeed_token,
                    "onUpdate:modelValue": _cache[9] || (_cache[9] = $event => ((local.gopeed_token) = $event)),
                    label: "Gopeed 令牌",
                    variant: "outlined",
                    "hide-details": "",
                    type: showSecret.gopeed_token ? 'text' : 'password',
                    "append-inner-icon": showSecret.gopeed_token ? 'mdi-eye-off' : 'mdi-eye',
                    "onClick:appendInner": _cache[10] || (_cache[10] = $event => (showSecret.gopeed_token = !showSecret.gopeed_token))
                  }, null, 8, ["modelValue", "type", "append-inner-icon"])
                ])
              ]))
            : _createCommentVNode("", true)
        ], 2)
      ])
    ]),
    _createElementVNode("div", _hoisted_25, [
      (saveError.value)
        ? (_openBlock(), _createElementBlock("span", _hoisted_26, [
            _createVNode(_component_v_icon, {
              size: "16",
              "aria-hidden": "true"
            }, {
              default: _withCtx(() => [...(_cache[16] || (_cache[16] = [
                _createTextVNode("mdi-alert-circle-outline", -1)
              ]))]),
              _: 1
            }),
            _createTextVNode(_toDisplayString(saveError.value), 1)
          ]))
        : (dirty.value)
          ? (_openBlock(), _createElementBlock("span", _hoisted_27, [...(_cache[17] || (_cache[17] = [
              _createElementVNode("span", { class: "hz-dot sm warn" }, null, -1),
              _createTextVNode("未保存", -1)
            ]))]))
          : (savedAt.value)
            ? (_openBlock(), _createElementBlock("span", _hoisted_28, [
                _createVNode(_component_v_icon, {
                  size: "16",
                  color: "success"
                }, {
                  default: _withCtx(() => [...(_cache[18] || (_cache[18] = [
                    _createTextVNode("mdi-check-circle", -1)
                  ]))]),
                  _: 1
                }),
                _createTextVNode("已保存 " + _toDisplayString(savedAt.value), 1)
              ]))
            : _createCommentVNode("", true),
      _cache[19] || (_cache[19] = _createElementVNode("span", { class: "hz-spacer" }, null, -1)),
      _createElementVNode("button", {
        type: "button",
        class: "hz-reset",
        disabled: !dirty.value || saving.value,
        onClick: onReset
      }, "还原", 8, _hoisted_29),
      _createElementVNode("button", {
        type: "button",
        class: "hz-save",
        disabled: !dirty.value || saving.value,
        onClick: onSave
      }, _toDisplayString(saving.value ? '正在保存…' : '保存设置'), 9, _hoisted_30)
    ])
  ]))
}
}

};
const Config = /*#__PURE__*/_export_sfc(_sfc_main, [['__scopeId',"data-v-e33c22eb"]]);

export { _export_sfc as _, Config as default };
