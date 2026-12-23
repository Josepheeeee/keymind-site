const filters = document.querySelector("#filters");
const results = document.querySelector("#results");
const compare = document.querySelector("#compare");
const selected = new Set();
const text = (tag, content) => {
  const node = document.createElement(tag);
  node.textContent = content;
  return node;
};
const yesNo = value => value === true ? "支持" : value === false ? "不支持" : "未知";
const sound = item => item.quiet === true ? "静音轴" : item.quiet === false ? "普通轴" : "静音属性未知";

function updateSelection() {
  compare.disabled = selected.size !== 2;
  compare.textContent = "对比 " + selected.size + " / 2";
  results.querySelectorAll("input").forEach(input => {
    input.checked = selected.has(input.value);
    input.disabled = !input.checked && selected.size === 2;
  });
}

function createCard(item) {
  const card = document.createElement("article");
  const art = document.createElement("div");
  art.className = "art";
  art.setAttribute("aria-hidden", "true");
  art.style.setProperty("--case", item.color);
  const board = document.createElement("div");
  for (let i = 0; i < 48; i++) board.append(document.createElement("b"));
  art.append(board);
  const label = text("label", "加入对比");
  const checkbox = document.createElement("input");
  checkbox.type = "checkbox";
  checkbox.value = item.id;
  checkbox.setAttribute("aria-label", "对比" + item.name);
  checkbox.onchange = () => {
    if (checkbox.checked) selected.add(item.id);
    else selected.delete(item.id);
    updateSelection();
  };
  label.prepend(checkbox);
  const info = text("div", "");
  info.className = "info";
  info.append(text("small", item.id + "　/　" + item.layout + "　/　" + sound(item)),
    text("h3", item.name), text("strong", "¥" + item.price),
    text("p", item.switchName + " · " + (item.wireless ? "支持无线" : "仅有线") + " · " + (item.numpad ? "有数字区" : "无数字区")), label);
  card.append(art, info);
  return card;
}

const pageSize = 20;
const pager = document.querySelector("#pager");
const page = document.querySelector("#page");
const previous = document.querySelector("#previous");
const next = document.querySelector("#next");
let matches = [];

function showPage(index) {
  page.selectedIndex = index;
  previous.disabled = index === 0;
  next.disabled = index + 1 >= page.options.length;
  const start = index * pageSize;
  results.replaceChildren(...matches.slice(start, start + pageSize).map(createCard));
  updateSelection();
}

function changePage(index) {
  showPage(index);
  document.querySelector(".bar").scrollIntoView({ block: "start" });
}
previous.onclick = () => changePage(page.selectedIndex - 1);
next.onclick = () => changePage(page.selectedIndex + 1);
page.onchange = () => changePage(page.selectedIndex);

function render() {
  const options = Object.fromEntries(new FormData(filters));
  const { error, rows } = searchKeyboards(catalog, options);
  selected.clear();
  document.querySelector("#status").textContent = error || "符合条件的键盘 · " + rows.length + " 款";
  matches = rows;
  const count = Math.ceil(rows.length / pageSize);
  pager.hidden = count < 2;
  page.replaceChildren(...Array.from({ length: count }, (_, i) => text("option", "第 " + (i + 1) + " / " + count + " 页")));
  showPage(0);
  if (!rows.length && !error) results.append(text("p", "没有符合条件的键盘。试试提高预算，或取消一项必须满足的条件。"));
}

compare.onclick = () => {
  const items = catalog.filter(item => selected.has(item.id));
  const table = document.querySelector("table");
  table.replaceChildren();
  const fields = [
    ["型号", item => item.name], ["售价", item => "¥" + item.price],
    ["配列", item => item.layout], ["无线", item => yesNo(item.wireless)],
    ["数字区", item => yesNo(item.numpad)], ["轴体", item => item.switchName],
    ["静音标记", sound]
  ];
  for (const [name, read] of fields) {
    const row = table.insertRow();
    row.append(text("th", name), ...items.map(item => text("td", read(item))));
  }
  document.querySelector("dialog").showModal();
};
filters.oninput = render;
filters.onsubmit = event => event.preventDefault();
filters.onreset = () => setTimeout(render, 0);
render();
