// 本地术语和站内规则说明。只读知识卡，不访问商品状态、麦克风或网络。
(function (root) {
  'use strict';

  const cards = [
    {
      id: 'wireless', category: '键盘', title: '无线和有线有什么区别？',
      summary: '无线键盘可以不用数据线传输按键输入，常见方式有蓝牙和 2.4G 接收器。',
      body: '蓝牙通常直接和设备配对，使用 2.4G 接收器时要预留相应接口。有线模式通过数据线连接。看到“无线”时，还要查具体版本支持哪些方式、包装里是否带接收器。',
      keywords: ['无线', '无线连接', '有线', '有线连接', '蓝牙', 'Bluetooth', '2.4G', '2.4GHz', '接收器', '连接方式'],
      source: 'KeyMind 术语说明 · 键盘连接方式'
    },
    {
      id: 'layout', category: '键盘', title: '配列里的百分比代表什么？',
      summary: '配列描述键位怎么排。75% 是一种布局叫法，不能直接读成 75 个按键。',
      body: '挑小键盘时先看常用的方向键、功能键和数字区是否独立，再核对机身宽度。即使写着相同的配列，按键数量和位置也可能不同。',
      keywords: ['配列', '键盘布局', '布局', '键数', '键位排列', '百分比', '65%', '75%', '98%', '75配列', '98配列'],
      source: 'KeyMind 术语说明 · 配列与键位图'
    },
    {
      id: 'numpad', category: '键盘', title: '独立数字区在哪里？',
      summary: '独立数字区通常在键盘右侧，数字键按多行排列，方便连续录入数字。',
      body: '主键区上方的一排数字键不算独立数字区。经常录表格时，可以看布局图里有没有单独的数字键、加减号和回车键，再核实它们的位置是否顺手。',
      keywords: ['独立数字区', '数字区', '小键盘', '数字键区', '数字小键盘', '数字键盘', '数字键', 'numpad'],
      source: 'KeyMind 术语说明 · 独立数字区'
    },
    {
      id: 'playback', category: '键盘', title: '为什么调大试听音量，实测分贝没变？',
      summary: '试听用来听音色。页面的分贝数来自另一份测量记录，调整播放器音量不会改写它。',
      body: '录音电平、耳机和播放音量都会影响你听到的响度。想判断声音是否尖锐，可以听同版录音。想比较哪把更安静，还需要测试条件一致的整机声级。',
      keywords: ['试听', '键音', '录音', '音色', '试听音量', '播放音量', '音量', '响度', '听起来', '声音大小'],
      source: 'KeyMind 试听规则 · R22、R23'
    },
    {
      id: 'level', category: '键盘', title: '实测声级 dBA 怎么看？',
      summary: 'dB 就是分贝。看键盘噪声时，同样条件下测得的数值越低，通常越安静。dBA 还考虑了人耳对不同频率的敏感程度。',
      body: '先核对测量距离、设备、环境和敲击方式，再看是不是同一套测试方法。键帽和轴体还要核对测试整机。测量条件不同就分别看，缺实测时应标为未知。',
      keywords: ['声级', '实测声级', '分贝', '实测分贝', '噪声', '噪音', 'dB', 'dBA', '分贝数', '声级测试', 'A计权'],
      source: 'KeyMind 声级比较规则 · R23'
    },
    {
      id: 'budget', category: '键盘', title: '预算按哪个价格算？',
      summary: '按所选版本的官方参考标价和购买数量算小计。“500 元以内”包含正好 500 元。',
      body: '先看品牌官网的同版公开标价。核实官网没有该版标价后，才看品牌官方旗舰店。运费、新人券和会员优惠不参与筛选。没有有效依据时标为待核价，实际成交金额以购买时为准。',
      keywords: ['预算', '预算上限', '价格区间', '官方参考价', '官方标价', '参考小计', '参考价', '运费', '待核价', '计价规则'],
      source: 'KeyMind 核价规则 · R13、R64'
    },
    {
      id: 'material', category: '键帽', title: 'PBT 和 ABS 有什么区别？',
      summary: 'PBT 和 ABS 是两类常用的键帽塑料。材质描述键帽用什么做，字符工艺描述字是怎么做上去的。',
      body: '同一种塑料也能做成不同厚度和表面纹理。比较两套键帽时，把材质、表面处理和字符工艺分开看。仅凭 PBT 或 ABS 标签，无法判断某套键帽的实际手感或寿命。',
      keywords: ['PBT', 'ABS', 'PBT键帽', 'ABS键帽', '材质', '键帽材质', '键帽材料', '塑料'],
      source: 'KeyMind 术语说明 · 键帽材质'
    },
    {
      id: 'profile', category: '键帽', title: '键帽高度指什么？',
      summary: '键帽高度通常描述一套键帽的侧面轮廓，包括各排键帽的高度和倾角。',
      body: '原厂高度和 MDA 是不同的轮廓名称。对照侧视图时，可以先看空格键、字母区和数字行的形状。要确认具体尺寸，还需要相应套件的尺寸说明。',
      keywords: ['键帽高度', '高度', '原厂高度', 'MDA', '侧面轮廓', '倾角', 'profile'],
      source: 'KeyMind 术语说明 · 键帽高度'
    },
    {
      id: 'legends', category: '键帽', title: '热升华和双色注塑有什么区别？',
      summary: '热升华通过加热让染料进入键帽表层。双色注塑用不同颜色的塑料形成字符和帽体。',
      body: '看商品参数时可分别找材质、字符位置和制作工艺。想确认背光能否透过字符，还要查这一版的透光说明，不能只根据“双色”判断。',
      keywords: ['热升华', '双色注塑', '双色', '二色成型', '字符工艺', '键帽字符工艺', '透光', '字符'],
      source: 'KeyMind 术语说明 · 键帽字符工艺'
    },
    {
      id: 'coverage', category: '键帽', title: '键位覆盖图怎么看？',
      summary: '覆盖图列出套件里实际提供的键帽和尺寸。先对照自己的空格、回车和右 Shift 键。',
      body: '基础套和增补套可能分开售卖。即使总数量足够，也可能缺某种长度的空格键。看清 6.25u、7u 等宽度标记和购买清单，上机展示图里的键盘不一定随套件提供。',
      keywords: ['键位覆盖图', '覆盖图', '键位覆盖', '套件', '基础套', '增补套', '空格键', '6.25u', '7u', '键帽套件'],
      source: 'KeyMind 套件核对规则 · R47'
    },
    {
      id: 'feel', category: '轴体', title: '线性轴和段落轴有什么区别？',
      summary: '线性轴按下去时没有明显的段落感。段落轴在行程中会有一段可感知的阻力变化。',
      body: '按键时能否感觉到一处凸起，和实际需要多大力气是两个问题。想了解轻重可继续看触发力和触底力。想知道装上键盘有多响，要看整机测量。',
      keywords: ['线性轴', '段落轴', '线性', '段落', '段落感', '轴体手感', '按键手感'],
      source: 'KeyMind 术语说明 · 轴体手感'
    },
    {
      id: 'force', category: '轴体', title: '触发力和触底力是同一个数吗？',
      summary: '触发力对应按键发出输入信号的位置，触底力对应按到行程末端的位置。两处的力可以不同。',
      body: '规格里的 gf 表示克力。轻按到触发就放手，和每次都按到底，关注的读数不同。比较不同轴体时对齐测量位置和单位，缺少触底力时不能直接拿触发力代替。',
      keywords: ['触发力', '触底力', '触发压力', '触底压力', '按压力', '操作力', '压力克数', '克力', 'gf'],
      source: 'KeyMind 术语说明 · 轴体压力'
    },
    {
      id: 'travel', category: '轴体', title: '触发行程和总行程差在哪里？',
      summary: '从按键起点到触发位置的距离叫触发行程，按到底所走的全部距离叫总行程。',
      body: '假设一颗轴触发行程为 2 mm、总行程为 4 mm，触发后还能继续按下约 2 mm。这些长度描述位移，不能据此判断要用多大的力。',
      keywords: ['触发行程', '总行程', '行程', '触底行程', '键程', '触发距离', '预行程'],
      source: 'KeyMind 术语说明 · 轴体行程'
    },
    {
      id: 'curve', category: '轴体', title: '压力曲线怎么看？',
      summary: '沿着横轴看按键走了多远，再从纵轴读出对应位置需要多大的力。',
      body: '先看图例区分按下和回弹，再对照触发位置与行程末端。只有一个触发压力读数时，中途的阻力变化仍然未知，不能补画整条曲线。',
      keywords: ['压力曲线', '轴体曲线', '力程曲线', '力位移曲线', '回弹曲线', '压力图'],
      source: 'KeyMind 曲线证据规则 · R49'
    },
    {
      id: 'packs', category: '轴体', title: '轴体按整包购买怎么算预算？',
      summary: '先用需要的颗数除以每包颗数，向上取整得到包数，再乘以官方包价。',
      body: '例如需要 87 颗，每包 35 颗、70 元。两包不够，要买 3 包，共 210 元，余 18 颗。每颗折算 2 元只方便比较，不能用 87 乘 2 当作购买小计。',
      keywords: ['整包', '整包计价', '轴体整包', '轴体计价', '每包', '包价', '包数', '整包预算', '每颗单价', '整包小计'],
      source: 'KeyMind 整包计价示例 · R48'
    },
    {
      id: 'silent', category: '轴体', title: '静音轴就一定安静吗？',
      summary: '静音轴指有降噪设计的轴体。装进键盘后的声音还受其他部件和敲击方式影响。',
      body: '先听同版整机录音，尤其留意空格和回车等大键。若要判断实际声级，仍需查同条件实测。只有轴体标签时，整机噪声应当标为未核实。',
      keywords: ['静音轴', '静音线性轴', '静音段落轴', '轴体降噪', '静音键盘'],
      source: 'KeyMind 声音证据规则 · R14、R23'
    }
  ];

  const normalize = value => String(value ?? '').normalize('NFKC').toLowerCase()
    .replace(/d\s*b\s*\(a\)/g, 'dba').replace(/[\s，,。！？?!、:：“”"'（）()]/g, '');
  const index = cards.map(card => {
    Object.freeze(card.keywords);
    Object.freeze(card);
    return { card, title: normalize(card.title), terms: card.keywords.map(normalize) };
  });
  Object.freeze(cards);

  // 搜索可以召回多个相关词条，完全命中的问题或术语排在相邻话题前。
  function search(text) {
    if (!String(text ?? '').trim()) return cards.slice();
    const q = normalize(text);
    if (!q) return [];
    if (['键盘', '键帽', '轴体'].includes(q)) return cards.filter(c => c.category === q);
    const hits = [];
    for (const {card, title, terms} of index) {
      let score = title === q ? 1000 : 0;
      if (q.length >= 2 && title.includes(q)) score += 10;
      for (const term of terms) {
        if (term === q) score += 100;
        else if (q.includes(term)) score += term.length * 2;
        else if (q.length >= 2 && term.includes(q)) score += 1;
      }
      if (score) hits.push({card, score});
    }
    return hits.sort((a,b) => b.score - a.score).map(hit => hit.card);
  }

  // 这些问法需要一句完整的上下文。单说“无线键盘”仍交给筛选处理。
  const questions = [
    ['wireless', /^(?:什么是无线键盘|无线键盘(?:指什么|是什么意思|是什么))$/],
    ['playback', /^为什么听起来(?:轻|小声|安静|更安静)的键盘(?:实测)?(?:声级|分贝)(?:反而)?更高$/],
    ['playback', /^(?:为什么)?(?:调大|调小|改变)(?:试听|播放)?音量(?:后)?(?:实测)?(?:声级|分贝)(?:没变|不变|会变吗)$/],
    ['budget', /^(?:预算|官方参考价|参考小计)(?:里)?(?:包含|含|包括|算|算上)运费吗$/],
    ['silent', /^静音轴(?:就)?(?:一定|真的)?(?:更|很)?安静吗$/],
  ];
  // 自动回答的范围比搜索窄。整句只能包含同一卡的术语和问法，不能截取混合指令。
  function answer(text) {
    if (typeof text !== 'string' || !text.trim()) return null;
    const q = normalize(text).replace(/^(?:我想知道|请问一下|请问|想问一下|请)?(?:帮我)?/, '');
    const exact = index.find(row => row.title === q);
    if (exact) return exact.card;
    const known = questions.find(([,pattern]) => pattern.test(q));
    if (known) return cards.find(card => card.id === known[0]);
    const question = q.replace(/^(?:什么是|什么叫做?|解释一下|解释|介绍一下|说说|讲讲)/, '')
      .replace(/(?:是什么意思|什么意思|是什么东西|是什么|是啥|指什么|指的是啥|怎么理解|怎么回事|怎么看|怎么算|如何计算|怎么计算|有什么区别|有何区别|有什么不同|有区别吗|的?区别(?:是什么)?|差在哪[里儿]?|是?(?:一样|相同)的?吗|吗|呢)$/, '');
    const parts = question.split(/(?:和|跟|与|等于|以及|vs)/);
    if (parts.length > 2 || parts.some(p => !p)) return null;
    const match = index.find(row => parts.every(term => row.terms.includes(term)));
    return match?.card ?? null;
  }

  const api = Object.freeze({cards, search, answer});
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.KeyMindKnowledge = api;
})(typeof window === 'object' ? window : null);
