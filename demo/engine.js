// Demo 1 · 仅解释本地键盘样本中的条件。时间线、确认与写入由调用方管理。
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) {
    Object.defineProperty(api,'factory',{value:factory});
    root.KeyMindEngine = api;
  }
})(typeof window === 'object' ? window : typeof self==='object'?self:null, function () {
  'use strict';
  const initial = () => ({
    minFen:null, maxFen:null, wireless:null, numpad:null, quiet:null, layout:null, colors:null, preferences:[], equalPriorityGroups:[]
  });

  // 语音可能把数字写成“五百”“5百”“五零零”或“500”。先处理整数再拼接角分。
  const digits = '零一二三四五六七八九';
  const units = {十:10, 百:100, 千:1000, 万:10000};
  function money(text) {
    const value = text.replace(/[零一二三四五六七八九]/g, c => String(digits.indexOf(c)));
    const [whole, fraction = ''] = value.split(/[点.]/);
    if (!/^\d{0,2}$/.test(fraction)) return NaN;
    let total = 0, part = '', lastUnit = Infinity;
    for (const ch of whole) {
      const unit = units[ch];
      if (!unit) { part += ch; continue; }
      if (unit >= lastUnit || (!part && unit !== 10)) return NaN;
      total += Number(part || 1) * unit;
      lastUnit = unit;
      part = '';
    }
    // 四百五 = 450，四百零五 = 405。
    const implied = lastUnit < Infinity && part.length === 1 ? lastUnit / 10 : 1;
    return (total + Number(part) * implied) * 100 + Number(fraction.padEnd(2, '0'));
  }

  const numeric = '[0-9零一二三四五六七八九十百千万]';
  const misheardChange = new RegExp('改道(?=' + numeric + ')', 'g');
  const bareNumberEnd = new RegExp(numeric + '$');
  const amount = '(' + numeric + '+(?:[.点]' + numeric + '+)?)(?!' + numeric + '|[.点])(?:元钱?|块钱?)?';
  const priceWord = '(?:预算|价格|价钱|价位|金额)';
  const upper = '(?:最高(?:价|预算)?|上限|最多|不高于|不能超过|不要超过|不超过|至多|不能高于|封顶)';
  const lower = '(?:最低(?:价|预算)?|下限|最少|不低于|至少|不能低于|不要低于|起步价)';
  const change = '(?:改|调|换|降|提|升|设|控制|调整|收紧|放宽)(?:成|为|到|至|在)';
  const between = '(?:改|调整|调|设|控制|限制|降|提|加)?(?:成|为|到|至|在|是|也|就|定|个)*';
  const remove = '(?:取消掉?|撤掉|撤销|去掉|去除|解除|删除|移除|删掉|放开|不用限制|不限制|不考虑)(?:之前的?|刚才的?|上次的?|原来的?|这个|那个|对)*';
  const connection = '(?:无线|无限)';
  const pad = '(?:独立的?)?(?:数字小键盘|数字键区|数字区|小键盘|数字键盘)';
  const modify = '(?:还|也|再)?(?:要|需要|必须|得|只看|只要|一定要|想要|要求)(?:要|有|支持|带|是|用|的)*';
  const priceTarget = '(?:' + priceWord + ')?(?:' + upper + '|' + lower + ')';
  const prefTerms = {quiet:'(?:安静|静音|低噪音?|不太?吵|怕吵|声音小|噪音小|不打扰同事|不想要太吵)',price:'(?:便宜|省钱|低价|价格越?低|实惠|不要太贵)',wireless:connection};
  const budgetIntro = priceWord + '(?:只有|就|是|为|在|控制在|定在|有|给我|大概是)?';
  const exactIntro = '(?:只看|正好|刚好|恰好|精确到|等于)(?:价格|预算)?(?:为|是)?';
  const rangeStart = '(?:' + budgetIntro + '|' + change + '|' + exactIntro + ')?';
  const rangeJoin = '(?:到|至|[-~—–])';

  // 每条表达式只匹配一项操作。先出现的完整短语优先，避免把“不要无线”拆成“要无线”。
  const rules = [];
  function rule(kind, expression) {
    rules.push({kind, regex:new RegExp(expression, 'g')});
  }
  const negated = '(?:不用|不需要|不要|别|不想|不必|不能|不)(?:再)?';
  const condition = '(?:' + connection + '|' + pad + '|' + priceWord + ')(?:要求|限制|条件)?';
  rule('ignore', negated + remove + condition + '|' + negated + '(?:把)?' + condition + remove);
  rule('ignore', connection + '(?:是什么意思|是什么|还是有线|和有线有什么区别)');
  rule('cancel', '(?:取消|放弃|结束并取消)(?:这一?轮|本轮|本次|这次)(?:录音|语音|输入|操作)?');
  rule('reset', '重新开始|从头开始|恢复默认|(?:清空|重置|取消)(?:所有|全部|一切)?(?:筛选)?条件');
  rule('undo', '撤销(?:刚才的操作|上一步|上个操作|上一次|一下)?|退回上一步|回到上一步|撤回上一步');
  rule('ambiguous', '(?:取消|删除|去掉|撤掉)(?:它|那个|这个|上一个|刚才那个)(?:要求|条件)?');
  rule('clearBound', remove + '(' + priceTarget + ')');
  rule('clearBound', '(' + priceTarget + ')(?:不用限制|不限|取消|去掉|不限制)');
  rule('clearPrice', remove + priceWord + '(?:限制|范围|要求)?|(?:' + priceWord + ')(?:不限制|不限|无限制?|无上限|取消|不设限|随意)|不(?:看|限|考虑|设)' + priceWord);
  rule('range', rangeStart + amount + rangeJoin + amount);
  rule('pause', rangeStart + amount + rangeJoin + '$');
  rule('ambiguousPrice', rangeStart + amount + '(?:以内|以下)?[,，]?(?:还是|或者|或)' + amount + '(?:以内|以下)?');
  rule('approximate', '(?:大概|大约|差不多|约)' + amount + '|' + amount + '(?:左右|上下|附近|差不多)');
  rule('invalid', '(?:' + priceWord + '|' + upper + '|' + lower + ')(?:为|是)?(?:负|-)'+amount);
  rule('exact', exactIntro + amount);
  rule('relative', '(' + priceTarget + '|' + priceWord + ')?(?:再|往上|往下)?(加上?|增加|提高|多|少|减去?|调高|调低|降低|升高|降|便宜)(?!一点|到|至|成|为)' + amount);
  rule('bound', '(' + priceTarget + ')' + between + amount + '(?:以内|以下|以上|起)?');
  rule('limit', rangeStart + amount + '(以内|以下|封顶|之内|以上|起步|起|内)');
  rule('budget', '(' + budgetIntro + ')' + amount);
  rule('replace', change + amount);
  rule('clearPad', remove + pad + '|' + pad + '(?:不是必须|不强求|不限|可有可无|无所谓|也可以不要|取消|去掉)');
  rule('noPad', '(?:不想要|不要|不带|没有|不能有|只看无|不要带|不要有|不需要)' + pad);
  rule('pad', modify + pad + '|带' + pad + '|' + pad + '(?:必须有|一定要有)');
  // 仅在确有无线硬条件时处理这类同音转写，缺词“必须无”不推断连接方式。
  rule('ignore', negated + remove + '五线(?:要求|限制|条件)');
  rule('misheardWireless', remove + '五线(?:要求|限制|条件)');
  rule('misheardOptional', '(?:^|(?<=以内|[,。]))诬陷不是必须的?$');
  rule('clearWireless', remove + '(?:必须|需要|要|支持)?' + connection + '(?:连接|要求|限制|条件)?');
  rule('clearWireless', '(?:取消|不限|不限制)(?:连接方式|连接)|(?:连接方式|连接)(?:都行|不限|随意)|有线无线都(?:可以|行)|有线的?(?:也|都)(?:可以|行|能?接受)');
  rule('clearWireless', '不(?:一定(?:非得)?|强制|强求|非得|需要|要求|用管?)(?:要|是|有|用|支持)*' + connection);
  rule('clearWireless', connection + '(?:的)?(?:要求|条件|限制|连接)?(?:也)?(?:不是必须的?|不是硬性要求|不必需|不一定要|不强求|不要求|可有可无|无所谓|可以不要|取消|去掉|删掉|不限)');
  rule('wired', '(?:只要|仅要|只看|只考虑|仅限|只能是|必须是?|必须用|只用|改用)(?:纯)?有线');
  rule('unclearWireless', '(?:别要|不要|不想要|不能要)' + connection + '|(?:要)?无线还是有线|有线还是无线');
  rule('softWireless', '(?:最好|优先|尽量|最好能|倾向于|希望)(?:是|有|要|用|带|支持)*' + connection + '|' + connection + '(?:如果有更好|更好|优先|最好|优先考虑)');
  rule('softWireless', connection + '不是必须(?:的)?[,，、]?(?:但|不过)?最好有');
  rule('must', modify + connection + '|(?:支持|带有?)无线(?:连接|功能|键盘)?|无线(?:是必须的?|必须要|一定要|键盘)');
  rule('must', connection + '(?=(?:和|跟|与|、|以及)' + pad + '都要)');
  rule('pairedPad', '(?<=' + connection + ')(?:和|跟|与|、|以及)' + pad);
  for (const [name, terms] of Object.entries(prefTerms)) {
    rule('remove_' + name, remove + terms + '(?:的)?(?:优先级?|偏好|排序)' + (name==='wireless'?'':'?'));
    if (name !== 'wireless') rule('prefer_' + name, terms);
  }
  rule('prefer_price', '价格(?=第一|优先|更重要|其次|都要|同样重要)|(?<=其次|优先考虑|优先看|先看|再看|先)价格');
  rule('remove_price', remove+'价格(?:排序|优先级?|偏好)');
  rule('pause', '不对|等一下|等等|等一等|说错了');

  function tokenize(text) {
    const hits = [];
    for (const {kind,regex} of rules) {
      for (const m of text.matchAll(regex)) hits.push({kind,m,at:m.index,end:m.index+m[0].length});
    }
    hits.sort((a,b) => a.at-b.at || b.end-a.end);
    let end = 0;
    return hits.filter(token => {
      if (token.at < end) return false;
      end = token.end;
      return true;
    });
  }

  const preferenceOrder = ['quiet','price','wireless'];
  function removePreference(current,key) {
    return {
      preferences:current.preferences.filter(k => k!==key),
      equalPriorityGroups:current.equalPriorityGroups.map(g => g.filter(k=>k!==key)).filter(g => g.length > 1)
    };
  }
  function preferences(tokens,text,current) {
    const keys = tokens.map(t => t.kind.slice(7));
    const primary = tokens.findIndex(t => /^(?:第一|最重要|为主|优先|排第一|更重要)/.test(text.slice(t.end))
      || /(?:优先|首先|先|先看|优先考虑|最在意|先考虑)$/.test(text.slice(0,t.at)));
    const ordered = primary>=0 || /其次|然后才|再考虑|再看/.test(text.slice(tokens[0].at,tokens.at(-1).end+2));
    if (primary>0) keys.unshift(...keys.splice(primary,1));
    // “想安静，也想便宜”断成两段时也并排比较。重复提到一项不等于把它排到最前。
    if (!ordered && keys.length===1) {
      if (current.preferences.includes(keys[0])) {
        return {preferences:current.preferences,equalPriorityGroups:current.equalPriorityGroups};
      }
      keys.push(...current.preferences.filter(k => k!=='wireless'));
    }
    const previous = current.preferences.filter(k => !keys.includes(k));
    const groups = current.equalPriorityGroups.filter(g => !g.some(k => keys.includes(k)));
    let next = [...new Set(keys)];
    if (!ordered && next.length>1) {
      next = preferenceOrder.filter(k=>next.includes(k));
      groups.unshift(next);
    }
    return {preferences:[...next,...previous],equalPriorityGroups:groups};
  }

  function parse(input, criteria = initial(), {partial=false} = {}) {
    const text = String(input || '').normalize('NFKC').replace(/\s+/g,'')
      .replace(/两(?=[百千万十])/g,'二').replace(/〇/g,'零').replace(/(?<!\d)\.|\.(?!\d)/g,'。')
      .replace(misheardChange,'改到')
      .replace(/(?:[。!？?…]+)$/g,'');
    const result = {actions:[]};
    let state = {...initial(),...criteria};
    function add(patch) {
      state = {...state,...patch};
      result.actions.push(patch);
    }
    function setBudget(patch) {
      if (Object.values(patch).some(x => x!==null && (!Number.isSafeInteger(x) || x<0))) {
        result.question = '请说一个非负金额，最多精确到分。';
        return;
      }
      const {minFen,maxFen} = {...state,...patch};
      if (minFen!==null && maxFen!==null && minFen>maxFen) {
        result.question = '最低价高于最高价，要改哪一端？';
        return;
      }
      add(patch);
    }
    const target = s => /最低|下限|至少|低于|最少|起步/.test(s) ? 'minFen' : 'maxFen';
    const tokens = tokenize(text);
    for (let i=0; i<tokens.length; i++) {
      const token = tokens[i], {kind,m,end} = token;
      // 流式识别的“改到四”可能是“四百五十”的开头。单位、后续词或定稿能确定金额边界。
      if (partial && end===text.length && bareNumberEnd.test(m[0])) {
        result.pending = '等你说完金额。';
        continue;
      }
      if (kind.startsWith('prefer_')) {
        const group = [token];
        while (tokens[i+1]?.kind.startsWith('prefer_')) group.push(tokens[++i]);
        add(preferences(group,text,state));
        continue;
      }
      if (kind.startsWith('remove_')) { add(removePreference(state,kind.slice(7))); continue; }
      if (['cancel','reset','undo'].includes(kind)) { result.control = kind; continue; }
      if (['budget','bound','replace','limit','exact'].includes(kind) && /^(?:左右|上下|附近|差不多)/.test(text.slice(end))) {
        result.question = '预算大概在哪个范围？请说出最低价和最高价。';
        continue;
      }
      switch(kind) {
        case 'clearPrice': add({minFen:null,maxFen:null}); break;
        case 'clearBound': add({[target(m[1])]:null}); break;
        case 'range': setBudget({minFen:money(m[1]), maxFen:money(m[2])}); break;
        case 'exact': setBudget({minFen:money(m[1]), maxFen:money(m[1])}); break;
        case 'bound': setBudget({[target(m[1])]:money(m[2])}); break;
        case 'limit': setBudget({[/以上|起/.test(m[2])?'minFen':'maxFen']:money(m[1])}); break;
        case 'budget': case 'replace': {
          const value = money(kind==='budget'?m[2]:m[1]);
          if (state.minFen!==null && state.maxFen!==null) {
            result.question = '最高改为' + value/100 + '元，还是只看' + value/100 + '元？';
          } else setBudget({[state.minFen!==null?'minFen':'maxFen']:value});
          break;
        }
        case 'relative': {
          const key = target(m[1]);
          if (state[key]===null || (!m[1] && state.minFen!==null && state.maxFen!==null)) {
            result.question = '请说明要调最低价还是最高价，以及原来的金额。';
          } else {
            const sign = /加|增|提高|多|调高|升高/.test(m[2]) ? 1 : -1;
            setBudget({[key]:state[key]+sign*money(m[3])});
          }
          break;
        }
        case 'approximate': result.question = '预算大概在哪个范围？请说出最低价和最高价。'; break;
        case 'ambiguousPrice': result.question = '要用哪个金额作为上限？'; break;
        case 'invalid': result.question = '预算不能是负数，请重新说一下。'; break;
        case 'clearPad': add({numpad:null}); break;
        case 'pad': add({numpad:true}); break;
        case 'pairedPad':
          if (tokens[i-1]?.kind==='must' && tokens[i-1].end===token.at) add({numpad:true});
          break;
        case 'noPad': add({numpad:false}); break;
        case 'must': add({wireless:'must'}); break;
        case 'wired': add({wireless:'wiredOnly'}); break;
        case 'misheardOptional':
          if (!partial && state.wireless==='must') add({wireless:null});
          break;
        case 'misheardWireless':
          if (state.wireless==='must') add({wireless:null});
          break;
        case 'clearWireless': add({wireless:null}); break;
        case 'softWireless':
          add({wireless:null,preferences:[...new Set([...state.preferences,'wireless'])]});
          break;
        case 'unclearWireless':
          if (!tokens.some(t => t.kind==='wired')) result.question = '连接方式不限，还是只要有线？';
          break;
        case 'ambiguous': result.question = '要移除哪一项条件？请说出它的名字。'; break;
        case 'pause': if (i===tokens.length-1) result.pending = '等你补充新的条件。'; break;
      }
    }
    const choice = choiceOf(text);
    if (choice) result.choice = choice;
    if (text && !result.actions.length && !result.question && !result.choice && !result.control && !result.pending) {
      result.pending = '请继续说预算、连接方式或偏好。';
    }
    return result;
  }

  // 只在明确选款的句尾解析列或版本。“我要一把键盘”中的数量不能当成列号。
  const aliases = {
    雾屿:['甲','75','七十五'],松岚:['乙','98','九十八'],琥珀:['丙','68','六十八'],
    霞光:['丁','98','九十八'],薄荷:['戊','75','七十五']
  };
  function choiceOf(text) {
    if (/不选|不要选|要不要|还是|别选|先不|不想选|不能选|取消选|不选择/.test(text)) return;
    const command = text.match(/(?:就选|选定|决定选|我选|我要|选|就)(?:择)?(.+?)(?:了|吧)?$/);
    if (!command) return;
    const item = command[1];
    const position = item.match(/^(?:第([一二12])|([左右])(?:边|侧|列|面)?)(?:的)?(?:这|那)?一?(?:个|款|把)?(?:键盘)?$/);
    if (position) return /[左一1]/.test(position[1] || position[2])?'left':'right';
    if (/^[甲乙丙丁戊](?:款)?$/.test(item)) return item[0];
    for (const [name,[id,...models]] of Object.entries(aliases)) {
      if (item===name || models.some(model => item===name+model)) return id;
    }
  }

  // 虚构样本按甲乙丙丁戊编号，其他编号按固定字符串序排列。编号不会成为推荐理由。
  const ids = [...'甲乙丙丁戊己庚辛壬癸'];
  function byId(a,b) {
    if(/^K\d+$/.test(a.id)&&/^K\d+$/.test(b.id)) return Number(a.id.slice(1))-Number(b.id.slice(1));
    const x=ids.indexOf(a.id), y=ids.indexOf(b.id);
    return (x<0?ids.length:x)-(y<0?ids.length:y) || (a.id<b.id?-1:a.id>b.id?1:0);
  }
  const value = {
    quiet:p => p.db, price:p => p.priceFen,
    wireless:p => typeof p.wireless==='boolean' ? Number(!p.wireless) : null
  };
  function eligible(p,{minFen=null,maxFen=null,wireless=null,numpad=null,quiet=null,layout=null,colors=null}) {
    return Number.isSafeInteger(p.priceFen)&&p.priceFen>=0
      && (minFen===null || p.priceFen>=minFen) && (maxFen===null || p.priceFen<=maxFen)
      && (wireless===null || (wireless==='must' ? p.wireless===true : wireless==='wiredOnly' && p.wireless===false))
      && (numpad===null || p.numpad===numpad)
      && (quiet===null || p.quiet===quiet) && (layout===null || p.layout===layout)
      && (!colors?.length || colors.includes(p.colorFamily));
  }
  function rank(products, criteria = initial()) {
    const {preferences:prefs,equalPriorityGroups} = {...initial(),...criteria};
    const seen = new Set();
    const rows = products.filter(p => {
      if(seen.has(p.id)||!eligible(p,criteria))return false;
      seen.add(p.id);
      return true;
    }).sort(byId);
    // 当前目录只有静音轴标签，没有整机测量。同一轮不能混用两种证据。
    const metric = rows.some(p=>Number.isFinite(p.db)) ? value :
      {...value,quiet:p=>p.quiet===undefined?null:Number(p.quiet!==true)};
    const tiers=[];
    for (const key of prefs) {
      const group = equalPriorityGroups.find(g => g.includes(key)) || [key];
      if (prefs.find(k => group.includes(k)) !== key) continue;
      const comparable = group.filter(k => value[k] && rows.every(p => Number.isFinite(metric[k](p))));
      if (!comparable.length) break;
      tiers.push(comparable);
    }
    if (!tiers.length || rows.length<2) return rows;
    // 同级目标有得有失时，两者都保留。后序偏好只在前级完全相等时比较。
    function compare(a,b) {
      for (const tier of tiers) {
        let better=false, worse=false;
        for (const key of tier) {
          const d=metric[key](a)-metric[key](b);
          better ||= d<0;
          worse ||= d>0;
        }
        if (better || worse) return Number(worse)-Number(better);
      }
      return 0;
    }
    if (tiers.every(g => g.length===1)) return rows.sort(compare);
    // 相同排序值只比较一次。保留同层版本，避免每次语音修订都扫描千款的全部配对。
    const buckets = new Map();
    for(const product of rows) {
      const key=tiers.flat().map(k=>metric[k](product)).join('/');
      if(!buckets.has(key))buckets.set(key,[]);
      buckets.get(key).push(product);
    }
    const groups=[...buckets.values()];
    const reps=groups.map(g=>g[0]);
    const losses = reps.map(p => reps.reduce((n,other) => n+Number(compare(other,p)<0),0));
    const ranked=[];
    while (ranked.length < rows.length) {
      const active = reps.filter((p,i) => losses[i]===0);
      const front = groups.filter((_,i)=>losses[i]===0).flat().sort(byId);
      // 两列不足以容纳同层所有版本时，优先让两款合起来覆盖更多同级目标的最佳值。
      if (front.length>2 && !ranked.length) {
        const goals=tiers.find(g => g.length>1);
        const best=goals.map(k => Math.min(...front.map(metric[k])));
        let pair=[], score=-1;
        for (let i=0;i<front.length;i++) for (let j=i+1;j<front.length;j++) {
          const hits=goals.filter((k,n) => metric[k](front[i])===best[n] || metric[k](front[j])===best[n]).length;
          if (hits>score) { score=hits; pair=[front[i],front[j]]; }
        }
        ranked.push(...pair,...front.filter(p=>!pair.includes(p)));
      } else ranked.push(...front);
      reps.forEach((p,i) => {
        if (losses[i]===0) losses[i]=-1;
        else if (losses[i]>0) for (const other of active) if (compare(other,p)<0) losses[i]--;
      });
    }
    return ranked;
  }
  // 没有指定连接方式和排序偏好时，在同等合格的商品中对照无线与有线。
  // 只影响首屏两列。完整排序、筛选命中以及用户自己的左右列都不变化。
  function pair(rows,criteria=initial()) {
    if(rows.length>1&&!criteria.wireless&&!criteria.preferences?.length){
      const other=rows.find(p=>p.wireless!==rows[0].wireless);
      if(other)return [rows[0],other];
    }
    return rows.slice(0,2);
  }
  return {initial, parse, rank, eligible, pair};
});
