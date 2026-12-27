import type { Item } from "../features/catalog/types";

type Command =
  | { kind: "compare"; items: Item[] }
  | { kind: "cart" | "play"; item: Item }
  | { kind: "clarify"; text: string };
export const resetFilter = /^(恢复默认|重置筛选|清空筛选)[。！]?$/;
const nonFilterIntent =
  /区别|差别|对比|推荐|选一|选两|帮我选|分贝|音量|解释|为什么|什么|怎么|没看懂|看不懂|听不懂|不懂|啥意思|是啥|介绍一下|讲讲|科普|哪|吗|呢|[?？]|购物车|加购|试听|听听|声音|左右|知识|顺便/;
// “比较”既能发起对比，也能修饰程度。语义模式只拦截指令用法。
const comparisonRequest =
  /(?:^|[，,。；]|帮我|请|想)比较|比较(?:一下|这|那|第|两|$)/;
const offlineExclusion = /适合|比较/;
export function isFilter(text: string, semantic = false) {
  // 数字后的「左右」表示约数。这里只判断意图，服务端仍用原话追问或解析补充的区间。
  const intent = text
    .replace(/\s/g, "")
    .replace(/([0-9零一二两三四五六七八九十百千])元?左右/g, "$1元");
  if (resetFilter.test(intent) || nonFilterIntent.test(intent)) return false;
  if (semantic) return !comparisonRequest.test(intent);
  if (offlineExclusion.test(intent)) return false;
  return (
    /(?:^|\D)(?:61|68|87|104|108)键|全尺寸/.test(intent) ||
    /以内|以下|以上|预算|最[高低]|[上下]限|无线|有线|数字区|静音轴|[0-9零一二两三四五六七八九十百千](元|颗|到|至|起|%|[~～-]\d)|不超过|至少|改到|改为|改成|配列|TKL|优先|安静|便宜|省钱|低价/i.test(
      intent,
    )
  );
}
function ordinal(s: string) {
  if (/^\d+$/.test(s)) return Number(s);
  const n = (v: string) =>
    "零一二三四五六七八九".indexOf(v.replace("两", "二"));
  const [a, b] = s.split("十");
  return b === undefined ? n(a) : (a ? n(a) : 1) * 10 + (b ? n(b) : 0);
}
// 序号只在本轮开始时的页面快照内解析，左右只指向明确展示的双列。
export function resolveCommand(
  raw: string,
  rows: Item[],
  pair: Item[],
  offset = 0,
): Command | undefined {
  const text = raw.replace(/\s/g, "").toUpperCase();
  const cart = /购物车|加购/.test(text),
    play =
      /听|(?:播放|放一下).*(?:打字音|键音|声音)/.test(text) &&
      !/为什么|音量|分贝|解释|听不懂|音色.*吗|怎么|知识|有什么/.test(text);
  const compare = /对比|区别|差别|比较|差异|有什么不同/.test(text);
  const clarify: Command = {
    kind: "clarify",
    text: "请用页面序号或商品编号指明要操作的版本。",
  };
  if (!cart && !play && !compare) return;
  if (
    cart &&
    (!/加购|加入|放入|放进|加到|添加|加进/.test(text) ||
      /不|取消|别|如果|还是|吗|[?？]|移除|删除|假如|不要|先等|暂缓|能否|可以|可否/.test(
        text,
      ))
  )
    return clarify;
  if (play && (cart || /别|不|取消|先等|如果|还是|能否|[?？]/.test(text)))
    return clarify;
  const found: { i: number; item: Item }[] = [];
  const all = [
    ...new Map([...rows, ...pair].map((v) => [v.versionId, v])).values(),
  ];
  // 按名称长度降序并在剩余文本上匹配，避免短前缀型号与完整型号碰撞（如 "雾白 75" 与 "雾白 75 Pro"）。
  const byNameLength = [...all].sort(
    (a, b) =>
      b.name.replace(/\s/g, "").length - a.name.replace(/\s/g, "").length,
  );
  let rest = text;
  for (const item of byNameLength) {
    const name = item.name.replace(/\s/g, "").toUpperCase();
    const i = name ? rest.indexOf(name) : -1;
    if (i >= 0) {
      found.push({ i, item });
      rest = rest.replaceAll(name, " ".repeat(name.length));
    }
  }
  for (const m of rest.matchAll(
    /第([0-9一二两三四五六七八九十]+)|[A-Z]+[0-9]+|[左右](?:边|款|侧|面|手边|方)?/g,
  )) {
    const id = m[0];
    let item;
    if (m[1]) item = rows[ordinal(m[1]) - 1 - offset];
    else if (/^[左右]/.test(id))
      item = pair.length === 2 ? pair[id[0] === "左" ? 0 : 1] : undefined;
    else item = all.find((v) => v.versionId.toUpperCase() === id);
    if (!item) return clarify;
    found.push({ i: m.index!, item });
  }
  const items = [
    ...new Map(
      found.sort((a, b) => a.i - b.i).map((f) => [f.item.versionId, f.item]),
    ).values(),
  ];
  if (cart || play) {
    if (!items.length && !cart && !/[左右第]|试听一下|播放键音/.test(text))
      return;
    return items.length === 1
      ? { kind: cart ? "cart" : "play", item: items[0] }
      : clarify;
  }
  if (!items.length) return;
  return items.length === 2 ? { kind: "compare", items } : clarify;
}
