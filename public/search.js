// 纯函数只负责判断和排序，浏览器与自动化测试共用这一份逻辑。
function searchKeyboards(items, { budget, wireless, numpad, preferQuiet }) {
  if (!/^[1-9]\d{0,4}$/.test(String(budget).trim())) {
    return { error: "请输入 1 到 99999 之间的整数金额。", rows: [] };
  }
  const rows = items.filter(item =>
    item.price <= Number(budget) &&
    (!wireless || item.wireless === true) &&
    (!numpad || item.numpad === true)
  );
  rows.sort((a, b) =>
    (preferQuiet ? Number(b.quiet === true) - Number(a.quiet === true) : 0)
    || a.price - b.price || a.id.localeCompare(b.id)
  );
  return { error: null, rows };
}
if (typeof module !== "undefined") module.exports = searchKeyboards;
