import type { Criteria, Highlight } from "../catalog/types";

type Mark = {
  field: string;
  index: number;
  word: string;
  source?: Highlight["source"];
};
const negated =
  /(?:取消|去掉|移除|删除|放弃|不用|不要|不想|不必|不需要?|不考虑|不是|不选|不|别|无需|没有|没)(?:一下)?(?:再)?(?:要|用|选|考虑|限制|要求)?(?:预算|配列|连接)?$/;
const amount = String.raw`[零一二两三四五六七八九十百千万\d]+(?:\.\d+)?`;
const numbers = new RegExp(
  String.raw`((?:最低|最高|上限|下限|预算|至少|不超过)?(?:的?(?:改到|改成|改为|为|是))?)\s*(${amount})(?:\s*[元块])?(?:\s*[到至~～-]\s*(${amount})(?:\s*[元块])?)?(?:\s*(以内|以下|以上|起|颗|%))?`,
  "g",
);

// 改口或歧义时，已生效的数值可能仍来自前一句。中文数字的归一化交给服务端。
function matchesNumber(word: string, value?: number | null, unit = 100) {
  return (
    value != null &&
    (Number.isNaN(Number(word)) || Math.round(Number(word) * unit) === value)
  );
}

// 这里只给已生效的字段定位原词，条件和金额始终由服务端解析。
export function transcriptMarks(
  text: string,
  draft: Criteria,
  locked: string[],
  highlights?: Highlight[],
): Mark[] {
  if (highlights?.length) {
    // 后端使用 Unicode 码点，现有渲染器使用 JS 字符串偏移。只接纳定稿范围内的原词。
    const points = Array.from(text);
    return highlights
      .flatMap(({ field, start, end, spanText, source }) => {
        if (
          locked.includes(field) ||
          !Number.isInteger(start) ||
          !Number.isInteger(end) ||
          start < 0 ||
          end <= start ||
          end > points.length
        )
          return [];
        const word = points.slice(start, end).join("");
        if (word !== spanText) return [];
        return [
          {
            field,
            index: points.slice(0, start).join("").length,
            word,
            source,
          },
        ];
      })
      .sort((a, b) => a.index - b.index);
  }
  const latest = new Map<string, Mark>();
  function add(
    field: keyof Criteria,
    match?: RegExpMatchArray,
    key: string = field,
  ) {
    if (!match || draft[field] == null || locked.includes(field)) return;
    const word = match[0].trimStart();
    const index = match.index! + match[0].length - word.length;
    const before = text
      .slice(Math.max(0, index - 24), index)
      .replace(/\s/g, "");
    if (negated.test(before) || (word === "无线" && before.endsWith("预算")))
      return;
    latest.set(key, { field, word, index });
  }
  for (const match of text.matchAll(numbers)) {
    const [, prefix, first, last, suffix] = match;
    if (suffix === "%") {
      if (draft.layout === first + "%" && /^(60|65|75|98|100)$/.test(first))
        add("layout", match);
    } else if (suffix === "颗") {
      if (
        draft.requiredQty !== 1 &&
        matchesNumber(first, draft.requiredQty, 1) &&
        !/(?:每|一)包\s*$/.test(text.slice(0, match.index))
      )
        add("requiredQty", match);
    } else if (last) {
      // 区间是一整段，任一端锁定都不能把整段标为语音结果。
      if (
        !locked.includes("minFen") &&
        matchesNumber(first, draft.minFen) &&
        matchesNumber(last, draft.maxFen)
      )
        add("maxFen", match);
    } else if (/以上|起/.test(suffix) || /最低|下限|至少/.test(prefix)) {
      if (matchesNumber(first, draft.minFen)) add("minFen", match);
    } else if (prefix || suffix || /[元块]$/.test(match[0])) {
      if (matchesNumber(first, draft.maxFen)) add("maxFen", match);
    }
  }
  function last(pattern: RegExp) {
    return [...text.matchAll(pattern)].at(-1);
  }
  if (draft.layout === "TKL") add("layout", last(/TKL/gi));
  if (draft.wireless === "must")
    add("wireless", last(/(?:必须|一定要|要)?无线/g));
  if (draft.wireless === "wired_only")
    add("wireless", last(/(?:仅|只要|纯)?有线/g));
  if (draft.quiet) add("quiet", last(/(?:必须|要)?静音轴/g));
  if (draft.numpad) add("numpad", last(/(?:独立)?数字区/g));
  for (const [name, pattern] of [
    ["quiet", /安静|静音优先/g],
    ["price", /便宜|省钱|低价/g],
  ] as const) {
    if (draft.equalPriorityGroups?.some((group) => group.includes(name)))
      add("equalPriorityGroups", last(pattern), "preference-" + name);
    else if (draft.preference === name) add("preference", last(pattern));
  }
  return [...latest.values()].sort((a, b) => a.index - b.index);
}
