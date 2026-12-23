// 仅供离线评审。金额使用整元，正式查询按分核验。每条模拟语音只含一个语义片段。
const VoicePreview = (() => {
  const products = [
    {id:'甲', price:459, wireless:true, art:0},
    {id:'乙', price:479, wireless:true, art:1},
    {id:'丙', price:299, wireless:true, art:2},
    {id:'丁', price:529, wireless:true, art:1},
    {id:'戊', price:399, wireless:false, art:0}
  ];

  function matches({price, wireless}, catalog = products) {
    const hits = catalog.filter(p => (price === null || p.price <= price)
      && (wireless !== 'must' || p.wireless));
    if (wireless === 'prefer') hits.sort((a,b) => Number(b.wireless) - Number(a.wireless));
    return hits;
  }

  // 只接受演示词表里的完整短句。整句匹配失败时，不能因为出现“无线”而强加要求。
  function readCommand(text) {
    const patch = {};
    const parts = text.trim().replace(/\s/g,'').replace(/[。！]$/,'').split(/[，,。]/);
    for (const part of parts) {
      const price = part.match(/^(?:改成|改到|预算)?([0-9]{1,5}|五百|四百五十|四百五)元?以?内$/);
      if (price && !('price' in patch)) {
        patch.price = ({五百:500,四百五十:450,四百五:450})[price[1]] ?? Number(price[1]);
      } else if (/^(取消预算|预算不限|价格不限|取消价格限制)$/.test(part) && !('price' in patch)) {
        patch.price = null;
      } else if (!('wireless' in patch) && /^(必须无线|还要无线|只看无线)$/.test(part)) {
        patch.wireless = 'must';
      } else if (!('wireless' in patch) && /^(取消无线要求|取消无线|无线不是必须|连接不限)$/.test(part)) {
        patch.wireless = null;
      } else if (!('wireless' in patch) && /^(最好无线|无线优先)$/.test(part)) {
        patch.wireless = 'prefer';
      } else return null;
    }
    return patch;
  }

  const same = (a,b) => a.price === b.price && a.wireless === b.wireless;
  class VoiceDraft {
    constructor() {
      this.current = {price:null, wireless:null};
      this.base = this.current;
      this.actions = [];
      this.turn = 0;
      this.revision = 0;
      this.commits = 0;
      this.active = false;
      this.canUndo = false;
    }
    start() {
      if (!this.active) {
        this.turn++;
        this.active = true;
        this.base = this.current;
        this.actions = [];
        this.canUndo = false;
      }
      return this.turn;
    }
    // 保留原语音片段的位置。对旧片段的修订先于后来点击的 × 或手调值重放。
    fragment(turn, slot, revision, patch) {
      if (!this.active || turn !== this.turn) return;
      const prior = this.actions.find(a => a.slot === slot);
      if (prior) {
        if (revision <= prior.revision) return;
        Object.assign(prior, {revision, patch});
      } else {
        if (this.actions.some(a => a.slot > slot)) return;
        this.actions.push({slot, revision, patch});
      }
      this.rebuild();
    }
    change(patch) {
      if (!patch) return;
      this.actions.push({patch});
      this.rebuild();
    }
    undo() {
      if (!this.canUndo) return;
      this.actions.push({undo:true});
      this.rebuild();
    }
    rebuild() {
      const history = [this.base];
      for (const action of this.actions) {
        if (action.undo) {
          if (history.length > 1) history.pop();
        } else if (action.patch) {
          const next = {...history.at(-1), ...action.patch};
          if (!same(next, history.at(-1))) history.push(next);
        }
      }
      const next = history.at(-1);
      this.canUndo = history.length > 1;
      if (!same(next, this.current)) this.revision++;
      this.current = next;
    }
    finish(turn) {
      if (!this.active || turn !== this.turn) return false;
      const valid = this.actions.some(a => a.patch);
      if (valid) this.commits++;
      this.close(this.current);
      return valid;
    }
    cancel() {
      if (this.active) this.close(this.base);
    }
    close(value) {
      if (!same(this.current, value)) this.revision++;
      this.base = this.current = value;
      this.active = this.canUndo = false;
      this.actions = [];
    }
  }
  return {VoiceDraft, readCommand, matches, products};
})();
if (typeof module !== 'undefined') module.exports = VoicePreview;
