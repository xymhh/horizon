import { importShared } from './__federation_fn_import-uTt-gqh9.js';
import { _ as _export_sfc } from './_plugin-vue_export-helper-pcqpp-6-.js';

const {openBlock:_openBlock,createElementBlock:_createElementBlock} = await importShared('vue');


const _hoisted_1 = { class: "hz-page-empty" };


const _sfc_main = {
  __name: 'Page',
  setup(__props) {

// 只做设置 UI，不做详情页；保留空 Page 暴露满足联邦契约。

return (_ctx, _cache) => {
  return (_openBlock(), _createElementBlock("div", _hoisted_1, "视界插件只做设置，请在插件设置中配置渠道账号。"))
}
}

};
const Page = /*#__PURE__*/_export_sfc(_sfc_main, [['__scopeId',"data-v-90f478d8"]]);

export { Page as default };
