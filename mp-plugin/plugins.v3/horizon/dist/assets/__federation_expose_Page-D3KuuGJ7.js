import { importShared } from './__federation_fn_import-uTt-gqh9.js';
import Config, { _ as _export_sfc } from './__federation_expose_Config-C6q2oquA.js';

const {createElementVNode:_createElementVNode,openBlock:_openBlock,createElementBlock:_createElementBlock,normalizeClass:_normalizeClass,toDisplayString:_toDisplayString,renderList:_renderList,Fragment:_Fragment,createTextVNode:_createTextVNode,resolveComponent:_resolveComponent,withCtx:_withCtx,createVNode:_createVNode,createCommentVNode:_createCommentVNode,createBlock:_createBlock,createStaticVNode:_createStaticVNode} = await importShared('vue');


const _hoisted_1 = { class: "hz-shell" };
const _hoisted_2 = { class: "hz-sidebar" };
const _hoisted_3 = { class: "hz-side-status" };
const _hoisted_4 = {
  class: "hz-nav",
  "aria-label": "视界导航"
};
const _hoisted_5 = ["aria-current", "onClick"];
const _hoisted_6 = { class: "hz-main" };
const _hoisted_7 = { class: "hz-topbar" };
const _hoisted_8 = { class: "hz-crumb" };
const _hoisted_9 = { class: "hz-online" };
const _hoisted_10 = {
  key: 0,
  class: "hz-content"
};
const _hoisted_11 = { class: "hz-chips" };
const _hoisted_12 = { class: "hz-chip" };
const _hoisted_13 = {
  key: 0,
  class: "hz-chip"
};
const _hoisted_14 = { class: "hz-stats" };
const _hoisted_15 = { class: "hz-stat-label" };
const _hoisted_16 = { class: "hz-columns" };
const _hoisted_17 = {
  class: "hz-skeleton",
  "aria-hidden": "true"
};
const _hoisted_18 = {
  class: "hz-skeleton",
  "aria-hidden": "true"
};
const _hoisted_19 = {
  key: 1,
  class: "hz-content"
};
const _hoisted_20 = { class: "hz-chips" };
const _hoisted_21 = ["onClick"];
const _hoisted_22 = {
  class: "hz-skeleton",
  "aria-hidden": "true"
};
const _hoisted_23 = { class: "hz-empty" };
const _hoisted_24 = {
  key: 2,
  class: "hz-content hz-settings"
};
const _hoisted_25 = {
  key: 3,
  class: "hz-loading"
};
const _hoisted_26 = {
  class: "hz-bottom-nav",
  "aria-label": "视界导航"
};
const _hoisted_27 = ["aria-current", "onClick"];

const {computed,onMounted,ref} = await importShared('vue');

// 照视界独立版外壳：左侧边栏（logo + 导航）+ 右侧内容，手机顶部栏 + 底部导航。
// 主页是频道监控（P2 接入前预留骨架），设置复用 Config 组件。

const _sfc_main = {
  __name: 'Page',
  props: {
  initialConfig: { type: Object, default: null },
  api: { type: Object, default: null },
  initialScreen: { type: String, default: 'channels' },
},
  setup(__props) {

const props = __props;

const screen = ref(props.initialScreen === 'settings' ? 'settings' : 'channels');
const taskTab = ref('download');
const nav = [
  { id: 'channels', label: '频道监控', icon: 'mdi-radio-tower' },
  { id: 'tasks', label: '任务', icon: 'mdi-download-circle-outline' },
  { id: 'settings', label: '设置', icon: 'mdi-cog-outline' },
];
const currentLabel = computed(() => nav.find(n => n.id === screen.value)?.label || '');

function getApi() {
  return props.api || (typeof window !== 'undefined' ? window.MoviePilotAPI : null)
}

const status = ref(null);
const config = ref(props.initialConfig || null);
const configError = ref('');
const saveError = ref('');

onMounted(async () => {
  const api = getApi();
  if (!api?.get) return
  try {
    const res = await api.get('plugin/Horizon/status');
    status.value = res?.data || res || null;
  } catch { status.value = null; }
  if (!config.value) {
    try {
      const res = await api.get('plugin/Horizon');
      config.value = res?.data || res || {};
    } catch {
      // 拿不到现有配置就不渲染表单，避免空表单保存覆盖账号
      configError.value = '读取现有配置失败，请刷新重试；为避免覆盖已填账号，设置表单暂不显示。';
    }
  }
});

async function onSave(cfg) {
  const api = getApi();
  saveError.value = '';
  if (!api?.put) { saveError.value = '宿主 API 不可用，保存失败。'; return }
  try {
    await api.put('plugin/Horizon', cfg);
    config.value = cfg;
  } catch {
    saveError.value = '保存失败，请重试。';
  }
}

const host = computed(() => status.value?.host || null);
const pluginEnabled = computed(() => status.value?.enabled);

return (_ctx, _cache) => {
  const _component_v_icon = _resolveComponent("v-icon");
  const _component_v_card = _resolveComponent("v-card");
  const _component_v_alert = _resolveComponent("v-alert");

  return (_openBlock(), _createElementBlock("div", _hoisted_1, [
    _createElementVNode("aside", _hoisted_2, [
      _cache[0] || (_cache[0] = _createStaticVNode("<div class=\"hz-brand\" data-v-1dd4d539><span class=\"hz-brand-mark\" data-v-1dd4d539><svg viewBox=\"0 0 64 64\" aria-hidden=\"true\" data-v-1dd4d539><path d=\"M6 32C14 16 24 10 32 10s18 6 26 22C50 48 40 54 32 54S14 48 6 32Z\" data-v-1dd4d539></path><circle cx=\"32\" cy=\"32\" r=\"7\" data-v-1dd4d539></circle></svg></span><span class=\"hz-brand-name\" data-v-1dd4d539>视界 Horizon</span></div>", 1)),
      _createElementVNode("div", _hoisted_3, [
        _createElementVNode("span", {
          class: _normalizeClass(["hz-dot", pluginEnabled.value ? 'ok' : 'off'])
        }, null, 2),
        _createElementVNode("span", null, _toDisplayString(pluginEnabled.value == null ? '状态读取中' : pluginEnabled.value ? '插件运行中' : '插件未启用'), 1)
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
            _createVNode(_component_v_icon, { size: "19" }, {
              default: _withCtx(() => [
                _createTextVNode(_toDisplayString(item.icon), 1)
              ]),
              _: 2
            }, 1024),
            _createElementVNode("span", null, _toDisplayString(item.label), 1)
          ], 10, _hoisted_5)
        }), 64))
      ]),
      _cache[1] || (_cache[1] = _createElementVNode("div", { class: "hz-side-foot" }, [
        _createTextVNode("频道监控由独立版运行"),
        _createElementVNode("br"),
        _createTextVNode("插件版 P2 接入")
      ], -1))
    ]),
    _createElementVNode("section", _hoisted_6, [
      _createElementVNode("header", _hoisted_7, [
        _cache[2] || (_cache[2] = _createStaticVNode("<div class=\"hz-top-brand\" data-v-1dd4d539><span class=\"hz-brand-mark sm\" data-v-1dd4d539><svg viewBox=\"0 0 64 64\" aria-hidden=\"true\" data-v-1dd4d539><path d=\"M6 32C14 16 24 10 32 10s18 6 26 22C50 48 40 54 32 54S14 48 6 32Z\" data-v-1dd4d539></path><circle cx=\"32\" cy=\"32\" r=\"7\" data-v-1dd4d539></circle></svg></span><span data-v-1dd4d539>视界 Horizon</span></div>", 1)),
        _createElementVNode("div", _hoisted_8, _toDisplayString(currentLabel.value), 1),
        _createElementVNode("span", _hoisted_9, [
          _createElementVNode("span", {
            class: _normalizeClass(["hz-dot sm", pluginEnabled.value ? 'ok' : 'off'])
          }, null, 2),
          _createTextVNode(_toDisplayString(pluginEnabled.value ? '在线' : '未启用'), 1)
        ])
      ]),
      (screen.value === 'channels')
        ? (_openBlock(), _createElementBlock("div", _hoisted_10, [
            _cache[13] || (_cache[13] = _createElementVNode("div", { class: "hz-monitor-line" }, [
              _createElementVNode("span", { class: "hz-dot ok" }),
              _createElementVNode("strong", null, "频道监控"),
              _createElementVNode("span", { class: "hz-muted" }, "独立版运行中 · 插件版待接入")
            ], -1)),
            _createVNode(_component_v_card, {
              variant: "outlined",
              class: "hz-card hz-status-card"
            }, {
              default: _withCtx(() => [
                _cache[4] || (_cache[4] = _createElementVNode("div", { class: "hz-status-head" }, [
                  _createElementVNode("div", null, [
                    _createElementVNode("div", { class: "hz-card-title" }, "监控状态"),
                    _createElementVNode("p", { class: "hz-card-desc" }, " TG 频道监控目前由独立版视界运行，消息入库、TMDB 匹配与自动转存都在独立版完成。 插件版将在 P2 接入频道监控，接入后频道列表、待确认与最近消息会在这里管理，独立版届时停用避免重复转存。 ")
                  ]),
                  _createElementVNode("span", { class: "hz-badge" }, "P2 接入")
                ], -1)),
                _createElementVNode("div", _hoisted_11, [
                  _createElementVNode("span", _hoisted_12, [
                    _createElementVNode("span", {
                      class: _normalizeClass(["hz-dot sm", pluginEnabled.value ? 'ok' : 'off'])
                    }, null, 2),
                    _createTextVNode("插件" + _toDisplayString(pluginEnabled.value ? '已启用' : '未启用'), 1)
                  ]),
                  (host.value)
                    ? (_openBlock(), _createElementBlock("span", _hoisted_13, [
                        _createElementVNode("span", {
                          class: _normalizeClass(["hz-dot sm", host.value.u115_storage ? 'ok' : 'warn'])
                        }, null, 2),
                        _createTextVNode("115 存储" + _toDisplayString(host.value.u115_storage ? '已接入' : '未接入'), 1)
                      ]))
                    : _createCommentVNode("", true),
                  _cache[3] || (_cache[3] = _createElementVNode("span", { class: "hz-chip" }, [
                    _createElementVNode("span", { class: "hz-dot sm warn" }),
                    _createTextVNode("频道监控待接入")
                  ], -1))
                ])
              ]),
              _: 1
            }),
            _createElementVNode("div", _hoisted_14, [
              (_openBlock(), _createElementBlock(_Fragment, null, _renderList(['待确认', '已匹配', '可转存', '未匹配'], (s) => {
                return _createVNode(_component_v_card, {
                  key: s,
                  variant: "outlined",
                  class: "hz-card hz-stat"
                }, {
                  default: _withCtx(() => [
                    _cache[5] || (_cache[5] = _createElementVNode("div", { class: "hz-stat-value" }, "—", -1)),
                    _createElementVNode("div", _hoisted_15, _toDisplayString(s), 1),
                    _cache[6] || (_cache[6] = _createElementVNode("div", { class: "hz-stat-sub" }, "P2 接入后统计", -1))
                  ]),
                  _: 2
                }, 1024)
              }), 64))
            ]),
            _createElementVNode("div", _hoisted_16, [
              _createVNode(_component_v_card, {
                variant: "outlined",
                class: "hz-card"
              }, {
                default: _withCtx(() => [
                  _cache[8] || (_cache[8] = _createElementVNode("div", { class: "hz-card-title" }, "频道列表", -1)),
                  _createElementVNode("div", _hoisted_17, [
                    (_openBlock(), _createElementBlock(_Fragment, null, _renderList(4, (i) => {
                      return _createElementVNode("div", {
                        key: i,
                        class: "hz-skel-row"
                      }, [...(_cache[7] || (_cache[7] = [
                        _createElementVNode("span", { class: "hz-skel-avatar" }, null, -1),
                        _createElementVNode("span", { class: "hz-skel-lines" }, [
                          _createElementVNode("i", { class: "w60" }),
                          _createElementVNode("i", { class: "w40" })
                        ], -1),
                        _createElementVNode("span", { class: "hz-skel-tag" }, null, -1)
                      ]))])
                    }), 64))
                  ]),
                  _cache[9] || (_cache[9] = _createElementVNode("p", { class: "hz-empty" }, "频道列表将在 P2 接入后显示，届时可在这里启停频道、查看每个频道的匹配情况。", -1))
                ]),
                _: 1
              }),
              _createVNode(_component_v_card, {
                variant: "outlined",
                class: "hz-card"
              }, {
                default: _withCtx(() => [
                  _cache[11] || (_cache[11] = _createElementVNode("div", { class: "hz-card-title" }, "待确认与最近消息", -1)),
                  _createElementVNode("div", _hoisted_18, [
                    (_openBlock(), _createElementBlock(_Fragment, null, _renderList(3, (i) => {
                      return _createElementVNode("div", {
                        key: i,
                        class: "hz-skel-msg"
                      }, [...(_cache[10] || (_cache[10] = [
                        _createElementVNode("span", { class: "hz-skel-lines" }, [
                          _createElementVNode("i", { class: "w80" }),
                          _createElementVNode("i", { class: "w50" })
                        ], -1),
                        _createElementVNode("span", { class: "hz-skel-tag" }, null, -1)
                      ]))])
                    }), 64))
                  ]),
                  _cache[12] || (_cache[12] = _createElementVNode("p", { class: "hz-empty" }, "待确认版本与最近入库消息将在 P2 接入后显示，现在请在独立版视界处理。", -1))
                ]),
                _: 1
              })
            ])
          ]))
        : (screen.value === 'tasks')
          ? (_openBlock(), _createElementBlock("div", _hoisted_19, [
              _cache[16] || (_cache[16] = _createElementVNode("div", { class: "hz-monitor-line" }, [
                _createElementVNode("span", { class: "hz-dot warn" }),
                _createElementVNode("strong", null, "任务"),
                _createElementVNode("span", { class: "hz-muted" }, "转存与下载任务将在此管理 · 待接入")
              ], -1)),
              _createVNode(_component_v_card, {
                variant: "outlined",
                class: "hz-card hz-status-card"
              }, {
                default: _withCtx(() => [
                  _cache[15] || (_cache[15] = _createElementVNode("div", { class: "hz-status-head" }, [
                    _createElementVNode("div", null, [
                      _createElementVNode("div", { class: "hz-card-title" }, "任务中心"),
                      _createElementVNode("p", { class: "hz-card-desc" }, " 照独立版分下载、上传、失败三组：夸克走 Gopeed 下载，115 分享直接转存，失败可重试。 插件版任务列表随频道监控一并接入，接入前转存进度请在独立版视界与 MP 整理记录里看。 ")
                    ]),
                    _createElementVNode("span", { class: "hz-badge" }, "待接入")
                  ], -1)),
                  _createElementVNode("div", _hoisted_20, [
                    (_openBlock(), _createElementBlock(_Fragment, null, _renderList([{id:'download',label:'下载'},{id:'upload',label:'上传'},{id:'failed',label:'失败'}], (t) => {
                      return _createElementVNode("button", {
                        key: t.id,
                        type: "button",
                        class: _normalizeClass(["hz-chip hz-tab", { active: taskTab.value === t.id }]),
                        onClick: $event => (taskTab.value = t.id)
                      }, _toDisplayString(t.label), 11, _hoisted_21)
                    }), 64))
                  ]),
                  _createElementVNode("div", _hoisted_22, [
                    (_openBlock(), _createElementBlock(_Fragment, null, _renderList(3, (i) => {
                      return _createElementVNode("div", {
                        key: i,
                        class: "hz-skel-row"
                      }, [...(_cache[14] || (_cache[14] = [
                        _createElementVNode("span", { class: "hz-skel-avatar" }, null, -1),
                        _createElementVNode("span", { class: "hz-skel-lines" }, [
                          _createElementVNode("i", { class: "w60" }),
                          _createElementVNode("i", { class: "w40" })
                        ], -1),
                        _createElementVNode("span", { class: "hz-skel-tag" }, null, -1)
                      ]))])
                    }), 64))
                  ]),
                  _createElementVNode("p", _hoisted_23, _toDisplayString(taskTab.value === 'download' ? '下载任务' : taskTab.value === 'upload' ? '上传任务' : '失败任务') + "将在接入后显示，含海报、集号、进度与重试操作。", 1)
                ]),
                _: 1
              })
            ]))
          : (_openBlock(), _createElementBlock("div", _hoisted_24, [
              (configError.value)
                ? (_openBlock(), _createBlock(_component_v_alert, {
                    key: 0,
                    type: "warning",
                    variant: "tonal",
                    class: "hz-alert"
                  }, {
                    default: _withCtx(() => [
                      _createTextVNode(_toDisplayString(configError.value), 1)
                    ]),
                    _: 1
                  }))
                : _createCommentVNode("", true),
              (saveError.value)
                ? (_openBlock(), _createBlock(_component_v_alert, {
                    key: 1,
                    type: "error",
                    variant: "tonal",
                    class: "hz-alert"
                  }, {
                    default: _withCtx(() => [
                      _createTextVNode(_toDisplayString(saveError.value), 1)
                    ]),
                    _: 1
                  }))
                : _createCommentVNode("", true),
              (config.value)
                ? (_openBlock(), _createBlock(Config, {
                    key: 2,
                    "initial-config": config.value,
                    api: __props.api,
                    onSave: onSave
                  }, null, 8, ["initial-config", "api"]))
                : (!configError.value)
                  ? (_openBlock(), _createElementBlock("div", _hoisted_25, "正在读取配置…"))
                  : _createCommentVNode("", true)
            ]))
    ]),
    _createElementVNode("nav", _hoisted_26, [
      (_openBlock(), _createElementBlock(_Fragment, null, _renderList(nav, (item) => {
        return _createElementVNode("button", {
          key: item.id,
          type: "button",
          class: _normalizeClass({ active: screen.value === item.id }),
          "aria-current": screen.value === item.id ? 'page' : undefined,
          onClick: $event => (screen.value = item.id)
        }, [
          _createVNode(_component_v_icon, { size: "19" }, {
            default: _withCtx(() => [
              _createTextVNode(_toDisplayString(item.icon), 1)
            ]),
            _: 2
          }, 1024),
          _createElementVNode("span", null, _toDisplayString(item.label), 1)
        ], 10, _hoisted_27)
      }), 64))
    ])
  ]))
}
}

};
const Page = /*#__PURE__*/_export_sfc(_sfc_main, [['__scopeId',"data-v-1dd4d539"]]);

export { Page as default };
