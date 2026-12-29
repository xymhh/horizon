import { importShared } from './__federation_fn_import-uTt-gqh9.js';
import Config, { _ as _export_sfc } from './__federation_expose_Config-D8yFobk9.js';

const {createElementVNode:_createElementVNode,openBlock:_openBlock,createElementBlock:_createElementBlock,withModifiers:_withModifiers,normalizeClass:_normalizeClass,toDisplayString:_toDisplayString,renderList:_renderList,Fragment:_Fragment,createTextVNode:_createTextVNode,resolveComponent:_resolveComponent,withCtx:_withCtx,createVNode:_createVNode,createCommentVNode:_createCommentVNode,createBlock:_createBlock,createStaticVNode:_createStaticVNode} = await importShared('vue');


const _hoisted_1 = { class: "hz-shell" };
const _hoisted_2 = { class: "hz-sidebar" };
const _hoisted_3 = {
  class: "hz-side-status",
  role: "status",
  "aria-live": "polite"
};
const _hoisted_4 = {
  class: "hz-nav",
  "aria-label": "插件页面"
};
const _hoisted_5 = ["aria-current", "onClick"];
const _hoisted_6 = { class: "hz-main" };
const _hoisted_7 = { class: "hz-topbar" };
const _hoisted_8 = { class: "hz-crumb" };
const _hoisted_9 = ["disabled"];
const _hoisted_10 = {
  key: 0,
  class: "hz-content",
  "aria-labelledby": "overview-title"
};
const _hoisted_11 = { class: "hz-intro" };
const _hoisted_12 = {
  key: 0,
  class: "hz-feedback error",
  role: "alert"
};
const _hoisted_13 = { class: "hz-overview-grid" };
const _hoisted_14 = {
  class: "hz-panel hz-channels-panel",
  "aria-labelledby": "channels-title"
};
const _hoisted_15 = { class: "hz-panel-heading" };
const _hoisted_16 = {
  key: 0,
  class: "hz-count"
};
const _hoisted_17 = {
  key: 1,
  class: "hz-count"
};
const _hoisted_18 = { class: "hz-channel-list" };
const _hoisted_19 = {
  class: "hz-channel-icon",
  "aria-hidden": "true"
};
const _hoisted_20 = { class: "hz-channel-name" };
const _hoisted_21 = {
  class: "hz-panel hz-host-panel",
  "aria-labelledby": "host-title"
};
const _hoisted_22 = { class: "hz-service-list" };
const _hoisted_23 = {
  class: "hz-service-icon",
  "aria-hidden": "true"
};
const _hoisted_24 = {
  key: 0,
  class: "hz-service-status pending"
};
const _hoisted_25 = {
  key: 1,
  class: "hz-service-status pending"
};
const _hoisted_26 = {
  class: "hz-service-icon",
  "aria-hidden": "true"
};
const _hoisted_27 = {
  key: 0,
  class: "hz-service-status pending"
};
const _hoisted_28 = {
  key: 1,
  class: "hz-service-status pending"
};
const _hoisted_29 = {
  class: "hz-capability",
  "aria-labelledby": "capability-title"
};
const _hoisted_30 = {
  class: "hz-capability-mark",
  "aria-hidden": "true"
};
const _hoisted_31 = {
  key: 1,
  class: "hz-settings",
  "aria-label": "连接设置"
};
const _hoisted_32 = {
  key: 0,
  class: "hz-feedback error",
  role: "alert"
};
const _hoisted_33 = {
  key: 2,
  class: "hz-loading",
  role: "status"
};
const _hoisted_34 = {
  class: "hz-bottom-nav",
  "aria-label": "插件页面"
};
const _hoisted_35 = ["aria-current", "onClick"];

const {computed,onMounted,ref} = await importShared('vue');


const _sfc_main = {
  __name: 'Page',
  props: {
  initialConfig: { type: Object, default: null },
  api: { type: Object, default: null },
  initialScreen: { type: String, default: 'overview' },
},
  setup(__props) {

const props = __props;

const screen = ref(props.initialScreen === 'settings' ? 'settings' : 'overview');
const nav = [
  { id: 'overview', label: '连接概览', icon: 'mdi-view-dashboard-outline' },
  { id: 'settings', label: '连接设置', icon: 'mdi-tune-variant' },
];
const currentLabel = computed(() => nav.find(item => item.id === screen.value)?.label || '连接概览');
const status = ref(null);
const statusLoading = ref(true);
const statusError = ref('');
const config = ref(props.initialConfig || null);
const configError = ref('');

function getApi() {
  return props.api || (typeof window !== 'undefined' ? window.MoviePilotAPI : null)
}

async function loadStatus() {
  const api = getApi();
  statusLoading.value = true;
  statusError.value = '';
  if (!api?.get) {
    statusError.value = '无法连接 MoviePilot API。请在宿主中重新打开插件页面。';
    statusLoading.value = false;
    return
  }
  try {
    const response = await api.get('plugin/Horizon/status');
    status.value = response?.data || response || null;
    if (!status.value || typeof status.value.enabled !== 'boolean') throw new Error('invalid status')
  } catch {
    statusError.value = '读取插件状态失败。请检查 MoviePilot 连接后重试。';
  } finally {
    statusLoading.value = false;
  }
}

async function loadConfig() {
  if (config.value) return
  const api = getApi();
  if (!api?.get) {
    configError.value = '无法连接 MoviePilot API，当前无法读取设置。';
    return
  }
  configError.value = '';
  try {
    const response = await api.get('plugin/Horizon');
    config.value = response?.data || response || {};
  } catch {
    configError.value = '读取现有设置失败。为避免覆盖已保存的信息，设置表单暂不显示。';
  }
}

onMounted(async () => {
  await Promise.all([loadStatus(), loadConfig()]);
});

async function onSave(cfg, complete) {
  const api = getApi();
  if (!api?.put) {
    complete(false, 'MoviePilot API 不可用，设置没有保存。');
    return
  }
  try {
    await api.put('plugin/Horizon', cfg);
    config.value = { ...cfg };
    complete(true);
  } catch {
    complete(false, '保存失败，检查连接后重试。当前修改仍保留在表单中。');
  }
}

const host = computed(() => status.value?.host || {});
const pluginEnabled = computed(() => status.value?.enabled);
const channelRows = computed(() => {
  const cfg = config.value || {};
  return [
    { name: '观影 GYING', enabled: cfg.gying_enabled !== false, ready: !!(cfg.gying_cookie || (cfg.gying_username && cfg.gying_password)) },
    { name: 'Re0', enabled: cfg.re0_enabled !== false, ready: !!(cfg.re0_cookie || (cfg.re0_username && cfg.re0_password)) },
    { name: 'dian115', enabled: cfg.dian115_enabled !== false, ready: !!(cfg.dian115_cookie || (cfg.dian115_email && cfg.dian115_password)) },
    { name: 'hdhaven', enabled: !!cfg.hdhaven_enabled, ready: !!(cfg.hdhaven_cookie || (cfg.hdhaven_username && cfg.hdhaven_password)) },
  ]
});
const readyChannels = computed(() => channelRows.value.filter(channel => channel.enabled && channel.ready).length);
const enabledChannels = computed(() => channelRows.value.filter(channel => channel.enabled).length);

return (_ctx, _cache) => {
  const _component_v_icon = _resolveComponent("v-icon");
  const _component_v_progress_circular = _resolveComponent("v-progress-circular");

  return (_openBlock(), _createElementBlock("div", _hoisted_1, [
    _createElementVNode("aside", _hoisted_2, [
      _createElementVNode("a", {
        class: "hz-brand",
        href: "#",
        onClick: _cache[0] || (_cache[0] = _withModifiers($event => (screen.value = 'overview'), ["prevent"]))
      }, [...(_cache[3] || (_cache[3] = [
        _createStaticVNode("<span class=\"hz-brand-mark\" aria-hidden=\"true\" data-v-92ee8fcd><svg viewBox=\"0 0 64 64\" data-v-92ee8fcd><path d=\"M6 32C14 16 24 10 32 10s18 6 26 22C50 48 40 54 32 54S14 48 6 32Z\" data-v-92ee8fcd></path><circle cx=\"32\" cy=\"32\" r=\"7\" data-v-92ee8fcd></circle></svg></span><span class=\"hz-brand-name\" data-v-92ee8fcd>视界 Horizon</span>", 2)
      ]))]),
      _createElementVNode("div", _hoisted_3, [
        _createElementVNode("span", {
          class: _normalizeClass(["hz-dot", statusLoading.value ? 'pending' : pluginEnabled.value ? 'ok' : statusError.value ? 'warn' : 'off'])
        }, null, 2),
        _createElementVNode("span", null, _toDisplayString(statusLoading.value ? '正在读取状态' : statusError.value ? '状态暂不可用' : pluginEnabled.value ? '插件已启用' : '插件未启用'), 1)
      ]),
      _createElementVNode("nav", _hoisted_4, [
        (_openBlock(), _createElementBlock(_Fragment, null, _renderList(nav, (item) => {
          return _createElementVNode("button", {
            key: item.id,
            type: "button",
            class: _normalizeClass({ active: screen.value === item.id }),
            "aria-current": screen.value === item.id ? 'page' : undefined,
            onClick: $event => (screen.value = item.id)
          }, [
            _createVNode(_component_v_icon, {
              size: "20",
              "aria-hidden": "true"
            }, {
              default: _withCtx(() => [
                _createTextVNode(_toDisplayString(item.icon), 1)
              ]),
              _: 2
            }, 1024),
            _createElementVNode("span", null, _toDisplayString(item.label), 1)
          ], 10, _hoisted_5)
        }), 64))
      ]),
      _cache[4] || (_cache[4] = _createElementVNode("p", { class: "hz-sidebar-note" }, [
        _createTextVNode("MoviePilot 插件"),
        _createElementVNode("br"),
        _createTextVNode("资源搜索与转存")
      ], -1))
    ]),
    _createElementVNode("main", _hoisted_6, [
      _createElementVNode("header", _hoisted_7, [
        _cache[7] || (_cache[7] = _createStaticVNode("<div class=\"hz-top-brand\" data-v-92ee8fcd><span class=\"hz-brand-mark sm\" aria-hidden=\"true\" data-v-92ee8fcd><svg viewBox=\"0 0 64 64\" data-v-92ee8fcd><path d=\"M6 32C14 16 24 10 32 10s18 6 26 22C50 48 40 54 32 54S14 48 6 32Z\" data-v-92ee8fcd></path><circle cx=\"32\" cy=\"32\" r=\"7\" data-v-92ee8fcd></circle></svg></span><span data-v-92ee8fcd>视界 Horizon</span></div>", 1)),
        _createElementVNode("h1", _hoisted_8, _toDisplayString(currentLabel.value), 1),
        (screen.value === 'overview')
          ? (_openBlock(), _createElementBlock("button", {
              key: 0,
              class: "hz-refresh",
              type: "button",
              disabled: statusLoading.value,
              onClick: loadStatus
            }, [
              _createVNode(_component_v_icon, {
                size: "17",
                "aria-hidden": "true"
              }, {
                default: _withCtx(() => [...(_cache[5] || (_cache[5] = [
                  _createTextVNode("mdi-refresh", -1)
                ]))]),
                _: 1
              }),
              _cache[6] || (_cache[6] = _createElementVNode("span", null, "刷新状态", -1))
            ], 8, _hoisted_9))
          : _createCommentVNode("", true)
      ]),
      (screen.value === 'overview')
        ? (_openBlock(), _createElementBlock("section", _hoisted_10, [
            _createElementVNode("div", _hoisted_11, [
              _cache[8] || (_cache[8] = _createElementVNode("div", null, [
                _createElementVNode("p", { class: "hz-kicker" }, "MOVIEPILOT 插件"),
                _createElementVNode("h2", { id: "overview-title" }, "连接概览"),
                _createElementVNode("p", { class: "hz-lead" }, "管理资源渠道，并确认搜索与转存所需的宿主服务。")
              ], -1)),
              _createElementVNode("span", {
                class: _normalizeClass(["hz-plugin-state", pluginEnabled.value ? 'is-on' : 'is-off']),
                role: "status"
              }, [
                _createElementVNode("span", {
                  class: _normalizeClass(["hz-dot", pluginEnabled.value ? 'ok' : statusError.value ? 'warn' : 'off'])
                }, null, 2),
                _createTextVNode(" " + _toDisplayString(statusLoading.value ? '正在检查' : statusError.value ? '状态未知' : pluginEnabled.value ? '插件已启用' : '插件未启用'), 1)
              ], 2)
            ]),
            (statusError.value)
              ? (_openBlock(), _createElementBlock("div", _hoisted_12, [
                  _createVNode(_component_v_icon, { "aria-hidden": "true" }, {
                    default: _withCtx(() => [...(_cache[9] || (_cache[9] = [
                      _createTextVNode("mdi-alert-circle-outline", -1)
                    ]))]),
                    _: 1
                  }),
                  _createElementVNode("p", null, _toDisplayString(statusError.value), 1),
                  _createElementVNode("button", {
                    type: "button",
                    onClick: loadStatus
                  }, "重试")
                ]))
              : _createCommentVNode("", true),
            _createElementVNode("div", _hoisted_13, [
              _createElementVNode("section", _hoisted_14, [
                _createElementVNode("div", _hoisted_15, [
                  _cache[10] || (_cache[10] = _createElementVNode("div", null, [
                    _createElementVNode("h3", { id: "channels-title" }, "资源渠道"),
                    _createElementVNode("p", null, "用于聚合搜索的站点账号")
                  ], -1)),
                  (config.value)
                    ? (_openBlock(), _createElementBlock("span", _hoisted_16, _toDisplayString(readyChannels.value) + " / " + _toDisplayString(enabledChannels.value) + " 就绪", 1))
                    : (_openBlock(), _createElementBlock("span", _hoisted_17, "读取中"))
                ]),
                _createElementVNode("ul", _hoisted_18, [
                  (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(channelRows.value, (channel) => {
                    return (_openBlock(), _createElementBlock("li", {
                      key: channel.name
                    }, [
                      _createElementVNode("span", _hoisted_19, [
                        _createVNode(_component_v_icon, { size: "18" }, {
                          default: _withCtx(() => [...(_cache[11] || (_cache[11] = [
                            _createTextVNode("mdi-web", -1)
                          ]))]),
                          _: 1
                        })
                      ]),
                      _createElementVNode("span", _hoisted_20, _toDisplayString(channel.name), 1),
                      _createElementVNode("span", {
                        class: _normalizeClass(["hz-channel-state", !channel.enabled ? 'muted' : channel.ready ? 'ready' : 'needs-config'])
                      }, [
                        _createElementVNode("span", {
                          class: _normalizeClass(["hz-dot", !config.value || !channel.enabled ? 'off' : channel.ready ? 'ok' : 'warn'])
                        }, null, 2),
                        _createTextVNode(" " + _toDisplayString(!config.value ? '读取中' : !channel.enabled ? '已停用' : channel.ready ? '已配置' : '待配置'), 1)
                      ], 2)
                    ]))
                  }), 128))
                ]),
                _createElementVNode("button", {
                  class: "hz-text-action",
                  type: "button",
                  onClick: _cache[1] || (_cache[1] = $event => (screen.value = 'settings'))
                }, [
                  _cache[13] || (_cache[13] = _createTextVNode("管理渠道设置 ", -1)),
                  _createVNode(_component_v_icon, {
                    size: "16",
                    "aria-hidden": "true"
                  }, {
                    default: _withCtx(() => [...(_cache[12] || (_cache[12] = [
                      _createTextVNode("mdi-arrow-right", -1)
                    ]))]),
                    _: 1
                  })
                ])
              ]),
              _createElementVNode("section", _hoisted_21, [
                _cache[18] || (_cache[18] = _createElementVNode("div", { class: "hz-panel-heading" }, [
                  _createElementVNode("div", null, [
                    _createElementVNode("h3", { id: "host-title" }, "MoviePilot 服务"),
                    _createElementVNode("p", null, "插件从宿主读取这些服务配置")
                  ])
                ], -1)),
                _createElementVNode("ul", _hoisted_22, [
                  _createElementVNode("li", null, [
                    _createElementVNode("span", _hoisted_23, [
                      _createVNode(_component_v_icon, { size: "19" }, {
                        default: _withCtx(() => [...(_cache[14] || (_cache[14] = [
                          _createTextVNode("mdi-movie-open-outline", -1)
                        ]))]),
                        _: 1
                      })
                    ]),
                    _cache[15] || (_cache[15] = _createElementVNode("span", { class: "hz-service-copy" }, [
                      _createElementVNode("strong", null, "TMDB"),
                      _createElementVNode("small", null, "媒体信息匹配")
                    ], -1)),
                    (statusLoading.value)
                      ? (_openBlock(), _createElementBlock("span", _hoisted_24, "检查中"))
                      : (statusError.value)
                        ? (_openBlock(), _createElementBlock("span", _hoisted_25, "未知"))
                        : (_openBlock(), _createElementBlock("span", {
                            key: 2,
                            class: _normalizeClass(["hz-service-status", host.value.tmdb_configured ? 'ready' : 'needs-config'])
                          }, _toDisplayString(host.value.tmdb_configured ? '已配置' : '未配置'), 3))
                  ]),
                  _createElementVNode("li", null, [
                    _createElementVNode("span", _hoisted_26, [
                      _createVNode(_component_v_icon, { size: "19" }, {
                        default: _withCtx(() => [...(_cache[16] || (_cache[16] = [
                          _createTextVNode("mdi-cloud-outline", -1)
                        ]))]),
                        _: 1
                      })
                    ]),
                    _cache[17] || (_cache[17] = _createElementVNode("span", { class: "hz-service-copy" }, [
                      _createElementVNode("strong", null, "115 存储"),
                      _createElementVNode("small", null, "由宿主 OAuth 存储提供")
                    ], -1)),
                    (statusLoading.value)
                      ? (_openBlock(), _createElementBlock("span", _hoisted_27, "检查中"))
                      : (statusError.value)
                        ? (_openBlock(), _createElementBlock("span", _hoisted_28, "未知"))
                        : (_openBlock(), _createElementBlock("span", {
                            key: 2,
                            class: _normalizeClass(["hz-service-status", host.value.u115_storage ? 'ready' : 'needs-config'])
                          }, _toDisplayString(host.value.u115_storage ? '已接入' : '未接入'), 3))
                  ])
                ]),
                _cache[19] || (_cache[19] = _createElementVNode("p", { class: "hz-note" }, "115 分享转存还需要在插件设置中单独填写 Cookie。", -1))
              ])
            ]),
            _createElementVNode("section", _hoisted_29, [
              _createElementVNode("span", _hoisted_30, [
                _createVNode(_component_v_icon, { size: "21" }, {
                  default: _withCtx(() => [...(_cache[20] || (_cache[20] = [
                    _createTextVNode("mdi-magnify", -1)
                  ]))]),
                  _: 1
                })
              ]),
              _cache[23] || (_cache[23] = _createElementVNode("div", null, [
                _createElementVNode("h3", { id: "capability-title" }, "当前插件能力"),
                _createElementVNode("p", null, "通过四个资源渠道搜索，并将选中的分享转存到 115 或交给 Gopeed 下载。")
              ], -1)),
              _createElementVNode("button", {
                type: "button",
                onClick: _cache[2] || (_cache[2] = $event => (screen.value = 'settings'))
              }, [
                _cache[22] || (_cache[22] = _createTextVNode("配置转存 ", -1)),
                _createVNode(_component_v_icon, {
                  size: "16",
                  "aria-hidden": "true"
                }, {
                  default: _withCtx(() => [...(_cache[21] || (_cache[21] = [
                    _createTextVNode("mdi-arrow-right", -1)
                  ]))]),
                  _: 1
                })
              ])
            ])
          ]))
        : (_openBlock(), _createElementBlock("section", _hoisted_31, [
            (configError.value)
              ? (_openBlock(), _createElementBlock("div", _hoisted_32, [
                  _createVNode(_component_v_icon, { "aria-hidden": "true" }, {
                    default: _withCtx(() => [...(_cache[24] || (_cache[24] = [
                      _createTextVNode("mdi-alert-circle-outline", -1)
                    ]))]),
                    _: 1
                  }),
                  _createElementVNode("p", null, _toDisplayString(configError.value), 1),
                  _createElementVNode("button", {
                    type: "button",
                    onClick: loadConfig
                  }, "重试")
                ]))
              : _createCommentVNode("", true),
            (config.value)
              ? (_openBlock(), _createBlock(Config, {
                  key: 1,
                  "initial-config": config.value,
                  onSave: onSave
                }, null, 8, ["initial-config"]))
              : (!configError.value)
                ? (_openBlock(), _createElementBlock("div", _hoisted_33, [
                    _createVNode(_component_v_progress_circular, {
                      indeterminate: "",
                      size: "22",
                      width: "2"
                    }),
                    _cache[25] || (_cache[25] = _createElementVNode("span", null, "正在安全读取设置…", -1))
                  ]))
                : _createCommentVNode("", true)
          ]))
    ]),
    _createElementVNode("nav", _hoisted_34, [
      (_openBlock(), _createElementBlock(_Fragment, null, _renderList(nav, (item) => {
        return _createElementVNode("button", {
          key: item.id,
          type: "button",
          class: _normalizeClass({ active: screen.value === item.id }),
          "aria-current": screen.value === item.id ? 'page' : undefined,
          onClick: $event => (screen.value = item.id)
        }, [
          _createVNode(_component_v_icon, {
            size: "21",
            "aria-hidden": "true"
          }, {
            default: _withCtx(() => [
              _createTextVNode(_toDisplayString(item.icon), 1)
            ]),
            _: 2
          }, 1024),
          _createElementVNode("span", null, _toDisplayString(item.label), 1)
        ], 10, _hoisted_35)
      }), 64))
    ])
  ]))
}
}

};
const Page = /*#__PURE__*/_export_sfc(_sfc_main, [['__scopeId',"data-v-92ee8fcd"]]);

export { Page as default };
