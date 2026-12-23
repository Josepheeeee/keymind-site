// 页面与语音适配器共享的条件草稿。所有编辑均在内存，查询为本地只读。
(function(root, engine) {
  const same = (a,b) => JSON.stringify(a) === JSON.stringify(b);
  class Session {
    constructor(products) {
      this.products = products;
      this.current = this.base = engine.initial();
      this.round = this.revision = 0;
      this.active = false;
      this.history = [];
      this.prior = [];
      this.consumed = 0;
      this.picks = [];
      this.entries = [];
      this.steps = [];
      this.clearHints();
    }
    get canUndo() { return !!this.steps.length || this.prior.length>this.consumed; }
    get matches() {
      if(this.rankedAt!==this.revision) {
        this.ranked=engine.rank(this.products,this.current);
        this.rankedAt=this.revision;
      }
      return this.ranked;
    }
    acceptResults(revision,rows) {
      if(this.revision!==revision)return;
      this.ranked=rows;
      this.rankedAt=revision;
    }
    get text() {
      return this.entries.filter(e=>e.text).map(e=>e.text).join('，').replace(/([。！？，])，/g,'$1');
    }
    clearHints() { this.question=''; this.pending=''; this.choice=null; this.control=null; }
    begin() {
      if (this.active) return this.round;
      this.base=this.current;
      this.active=true;
      this.entries=[];
      this.steps=[];
      this.clearHints();
      return ++this.round;
    }
    segment(round,{id,text,final=false,knowledge=null,interpretation=null}) {
      if (!this.active || round!==this.round) return;
      let entry = this.entries.find(e=>e.id===id);
      if (entry?.final) return;
      if (!entry) {
        entry = {id,skip:new Set()};
        const later=this.entries.findIndex(e=>e.id!==undefined && e.id>id);
        this.entries.splice(later<0?this.entries.length:later,0,entry);
      }
      Object.assign(entry,{text,final,knowledge,interpretation});
      this.rebuild();
    }
    command(text) {
      this.entries.push({text,final:true,skip:new Set()});
      this.rebuild();
    }
    patch(change) {
      if (!this.active) {
        this.base=this.current;this.entries=[];this.steps=[];
      }
      this.entries.push({change,skip:new Set()});
      this.rebuild();
      if (!this.active) this.saveSteps();
    }
    // 确认之前只移动游标，Esc 可以完整恢复轮前的撤销栈。
    saveSteps() {
      this.prior.splice(this.prior.length-this.consumed,this.consumed,...this.steps.map(s=>s.before));
      this.consumed=0;
      this.steps=[];
      this.base=this.current;
    }
    set(next) {
      if (!same(this.current,next)) this.revision++;
      this.current=next;
    }
    rebuild() {
      let state=this.base;
      this.consumed=0;
      this.steps=[];
      this.clearHints();
      for(const entry of this.entries) {
        const p = entry.knowledge ? {actions:[]} : entry.change ? {actions:[entry.change]} : entry.interpretation || engine.parse(entry.text,state,{partial:!entry.final});
        this.question=p.question||'';
        this.pending=p.pending||'';
        this.control=entry.final&&!p.question?p.control:null;
        this.choice=entry.final&&!p.question?p.choice:null;
        const edits=p.question ? [] : (p.actions||[]);
        for(const [i,patch] of edits.entries()) {
          if(entry.skip.has(i)) continue;
          const next={...state,...patch};
          if(next.minFen!==null && next.maxFen!==null && next.minFen>next.maxFen) {
            this.question='最低价高于最高价，请重新说出预算范围。';
            continue;
          }
          if(!same(state,next)) {
            this.steps.push({entry,i,before:state});
            state=next;
          }
        }
        // 转写中的撤销也须绑定动作，重放同一段不能再多撤一步。
        if (this.control==='undo' && !entry.undoApplied) {
          entry.undoApplied=true;
          const last=this.steps.at(-1);
          if (last) {
            last.entry.skip.add(last.i);
            return this.rebuild();
          }
          entry.back=true;
        }
        if(entry.back && this.consumed<this.prior.length) {
          this.consumed++;
          state=this.prior.at(-this.consumed);
        }
      }
      this.set(state);
    }
    undo() {
      if(!this.canUndo) return false;
      const last=this.steps.at(-1);
      if(this.active) {
        if(!last) this.command('撤销上一步');
        else {
          last.entry.skip.add(last.i);
          this.rebuild();
        }
      } else {
        this.set(this.prior.pop()); this.base=this.current;
      }
      return true;
    }
    finish(round) {
      if(!this.active || round!==this.round) return false;
      if(this.question) { this.cancel();return false; }
      const valid=!!this.steps.length || !!this.consumed || !!this.choice;
      this.active=false;
      if(valid) this.history.push({text:this.text||'手动调整',criteria:this.current,
        ids:this.matches.map(p=>p.id),round});
      this.saveSteps();
      this.entries=[];this.clearHints();
      return valid;
    }
    cancel() {
      if(!this.active) return;
      this.set(this.base);this.active=false;this.consumed=0;
      this.entries=[];this.steps=[];this.clearHints();
    }
    reset() {
      this.cancel();
      this.patch(engine.initial());
      this.prior=[];
    }
    toggle(id) {
      if(!this.products.some(p=>p.id===id)) return;
      if(this.picks.includes(id)) this.picks=this.picks.filter(x=>x!==id);
      else if(this.picks.length<2) this.picks.push(id);
    }
  }
  if (typeof module === 'object') module.exports = Session;
  else root.KeyMindSession=Session;
})(globalThis,typeof module==='object'?require('./engine'):globalThis.KeyMindEngine);
