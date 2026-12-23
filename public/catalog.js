// 全部为教学用虚构 SKU，价格单位为元。id 一经使用就保持不变。
const catalog = [
  { id: "K01", name: "雾白 75", price: 399, layout: "75%", wireless: true, numpad: false, quiet: true, switchName: "静音线性轴", color: "#c4c9bf" },
  { id: "K02", name: "暮蓝 98", price: 499, layout: "98%", wireless: true, numpad: true, quiet: true, switchName: "静音段落轴", color: "#849db9" },
  { id: "K03", name: "砂岩 65", price: 329, layout: "65%", wireless: true, numpad: false, quiet: false, switchName: "线性轴", color: "#cf997c" },
  { id: "K04", name: "松林 87", price: 500, layout: "TKL", wireless: true, numpad: false, quiet: null, switchName: "段落轴", color: "#659a89" },
  { id: "K05", name: "紫藤 98", price: 299, layout: "98%", wireless: false, numpad: true, quiet: true, switchName: "静音线性轴", color: "#ad9fbf" },
  { id: "K06", name: "炭黑 98", price: 599, layout: "98%", wireless: true, numpad: true, quiet: true, switchName: "静音线性轴", color: "#737d8b" }
];
if (typeof module !== "undefined") module.exports = catalog;
