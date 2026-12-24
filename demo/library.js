// 浏览页与总览摘要共用本地知识卡。只在当前视图上绑定事件，切换页面后不保留查询。
(function (root) {
  'use strict';

  const {cards, search} = root.KeyMindKnowledge;
  const categories = ['', ...new Set(cards.map(card => card.category))];
  const escape = value => String(value).replace(/[&<>"']/g, ch =>
    ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[ch]);

  function icon(name, size = 18) {
    const paths = {
      search: '<circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/>',
      mic: '<rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3"/>',
      book: '<path d="M12 6Q7 3 2 5v15q5-2 10 1 5-3 10-1V5q-5-2-10 1v15"/>',
      next: '<path d="m9 6 6 6-6 6"/>',
      close: '<path d="M6 6l12 12M18 6 6 18"/>',
      键盘: '<rect x="1" y="5" width="22" height="14" rx="2"/><path d="M5 9h.2M10 9h.2M14 9h.2M19 9h.2M5 12h.2M10 12h.2M14 12h.2M19 12h.2M8 15h8"/>',
      键帽: '<path d="M5 6l7-3 7 3-7 3zM5 6 2 16l10 5 10-5-3-10M12 9v12"/>',
      轴体: '<path d="M5 9 2 11v6l10 5 10-5v-6l-3-2M2 11l10 5 10-5M12 16v6M10 2h4v3h3v4h-3v3h-4V9H7V5h3z"/>'
    };
    return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name]}</svg>`;
  }

  function matches(query) {
    if (!String(query ?? '').trim()) return '';
    const hits = search(query).slice(0, 2);
    if (!hits.length) return '';
    return `<section class="library-matches" aria-label="相关知识">
      <strong>${icon('book')}相关知识</strong>
      ${hits.map(card => `<button type="button" data-library="${escape(card.id)}">
        <span><b>${escape(card.title)}</b><span>${escape(card.summary)}</span></span>${icon('next', 16)}
      </button>`).join('')}
    </section>`;
  }

  function render() {
    return `<section class="library" aria-label="选购知识库">
      <div class="lib-title">
        <h1>选购知识库</h1>
        <button type="button" class="primary" data-act="guide">${icon('mic')}问选购助手</button>
      </div>
      <div class="lib-tools">
        <div class="lib-search" role="search">
          ${icon('search', 20)}
          <input type="search" autocomplete="off" aria-label="搜索知识库" placeholder="搜索配列、PBT、触发力等">
          <button type="button" data-lib-clear hidden aria-label="清空搜索">${icon('close')}</button>
        </div>
        <div class="lib-filters" role="group" aria-label="知识分类">
          ${categories.map(category => `<button type="button" data-lib-category="${escape(category)}">${escape(category || '全部')}</button>`).join('')}
        </div>
        <span class="lib-count" role="status"></span>
      </div>
      <div class="lib-layout">
        <div class="lib-index" role="group" aria-label="问题列表"></div>
        <article class="lib-article" tabindex="-1" aria-live="polite" aria-atomic="true"></article>
      </div>
      <div class="lib-empty" hidden>
        <h2>没有找到相关的知识卡</h2>
        <p>试试更短的关键词，或换一个分类。</p>
        <button type="button" data-lib-reset>查看全部知识</button>
      </div>
    </section>`;
  }

  function mount(query = '') {
    const view = document.querySelector('#store .library');
    if (!view) return;
    const input = view.querySelector('input');
    const list = view.querySelector('.lib-index');
    const article = view.querySelector('.lib-article');
    const direct = cards.find(card => card.id === query);
    let category = direct?.category ?? '';
    let results;
    input.value = direct ? '' : query;

    function read(card) {
      list.querySelectorAll('[data-read]').forEach(button => {
        button.setAttribute('aria-current', String(button.dataset.read === card.id));
      });
      const related = results.filter(other => other.category === card.category && other !== card).slice(0, 2);
      article.innerHTML = `<div class="lib-kind">${icon(card.category, 22)}${escape(card.category)}</div>
        <h2>${escape(card.title)}</h2>
        <p class="lib-summary">${escape(card.summary)}</p>
        <p>${escape(card.body)}</p>
        <div class="lib-source">${icon('book', 16)}<span>来源　${escape(card.source)}</span></div>
        ${related.length ? `<div class="lib-related"><h3>继续阅读</h3>
          ${related.map(other => `<button type="button" data-read="${escape(other.id)}">${escape(other.title)}${icon('next', 15)}</button>`).join('')}
        </div>` : ''}`;
    }

    function refresh(preferred) {
      results = search(input.value).filter(card => !category || card.category === category);
      view.querySelector('[data-lib-clear]').hidden = !input.value;
      view.querySelectorAll('[data-lib-category]').forEach(button => {
        button.setAttribute('aria-pressed', String(category === button.dataset.libCategory));
      });
      view.querySelector('.lib-count').textContent = `${results.length} 条知识`;
      view.querySelector('.lib-layout').hidden = !results.length;
      view.querySelector('.lib-empty').hidden = !!results.length;
      list.innerHTML = results.map(card => `<button type="button" data-read="${escape(card.id)}">
        <span>${escape(card.category)}</span>${escape(card.title)}${icon('next', 15)}
      </button>`).join('');
      if (results.length) read(preferred || results[0]);
      else article.replaceChildren();
    }

    input.oninput = () => refresh();
    view.onclick = event => {
      const button = event.target.closest('button');
      if (!button) return;
      const data = button.dataset;
      if (data.libCategory !== undefined) {
        category = data.libCategory;
        refresh();
      } else if (data.libReset !== undefined || data.libClear !== undefined) {
        if (data.libReset !== undefined) category = '';
        input.value = '';
        refresh();
        input.focus();
      } else if (data.read) {
        const fromArticle = article.contains(button);
        const stacked = article.getBoundingClientRect().top < list.getBoundingClientRect().top;
        read(results.find(card => card.id === data.read));
        if (fromArticle || stacked) {
          article.focus({preventScroll: true});
          article.scrollIntoView({block: stacked ? 'start' : 'nearest'});
        }
      }
    };
    refresh(direct);
  }

  root.KeyMindLibrary = Object.freeze({render, mount, matches});
})(window);
