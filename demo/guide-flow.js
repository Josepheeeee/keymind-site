// Globex 风格工具只读当前已确认的页面事实。不要把型号、整段历史或录音当作分类提示。
(function(root){
  'use strict';
  const names={fact:'核对商品参数',filter:'筛选商品',question:'需要确认',lookup:'查知识库',explain:'解释当前参数',
    recall:'回查本次对话',value:'核对差价',select:'选定商品',add:'加入对比',remove:'移出对比',
    compare:'比较商品',swap:'交换位置',clear:'清空对比',back:'回到候选',next:'换一批',
    finish:'语音结束',cancel:'取消',undo:'撤销筛选',reset:'重置筛选'};
  const valid=key=>Object.hasOwn(names,key);
  function context(mark,picks,selected,last){
    return {focus:mark.context?.field||'',visible:Math.min(2,mark.ids.length),picked:picks.length,
      selected:!!selected,last:valid(last)?last:''};
  }
  function intent(entry){
    if(entry?.knowledge)return 'lookup';
    const result=entry?.interpretation;
    if(result?.question)return 'question';
    if(valid(result?.command))return result.command;
    return result?.actions?.length||entry?.change?'filter':'';
  }
  function stage(kind,combined=false){
    return combined?'筛选商品 · 查知识库':valid(kind)?names[kind]:'';
  }
  function localCard(text,knowledge){
    const card=knowledge.answer(text);
    if(!card)return null;
    // “无线”“静音轴”单独出现时，可能是选购条件，交给带会话信息的模型判断。
    const term=text.normalize('NFKC').toLowerCase().replace(/[\s。，！？?!]/g,'');
    const exact=card.keywords.some(k=>k.toLowerCase().replace(/\s/g,'')===term);
    if(exact&&['wireless','numpad','silent','layout','budget','feel'].includes(card.id))return null;
    return card;
  }
  function recall(topic,{tags,picks,selected,comparing}){
    const pair=picks.length?'对比栏里有 '+picks.join(' 和 ')+'。':'对比栏还是空的。';
    if(topic==='selection'){
      const choice=selected?'当前选中的是 '+selected+'。':'这次还没单独选定商品。';
      return comparing&&picks.length===2?pair+choice:choice;
    }
    if(topic==='picks')return pair;
    if(topic==='budget'){
      const amount=tags.filter(([key])=>key==='minFen'||key==='maxFen').map(([,value])=>value);
      return amount.length?'你现在的预算是'+amount.join('、')+'。':'这次还没限定预算。';
    }
    return tags.length?'你现在的要求是'+tags.map(([,value])=>value).join('、')+'。':'目前没有筛选条件。';
  }
  function productFact(pair,target,topic,selected,focus){
    const item=target==='selected'?selected:target==='left'?pair[0]:target==='right'?pair[1]:
      pair.length===1?pair[0]:pair.find(p=>p.name===focus?.name);
    if(!item)return '你问的是哪一款？可以打开详情，或说一下位置。';
    const {numpad,wireless,layout,switchName,priceFen,priceExpired}=item;
    const facts={
      numpad:typeof numpad==='boolean'?(numpad?'有':'没有')+'独立数字区':null,
      wireless:typeof wireless==='boolean'?(wireless?'支持无线，具体协议还未核实':'只支持有线连接'):null,
      layout:layout&&'用的是 '+layout+' 配列',
      switch:switchName&&'用的是'+switchName,
      price:!priceExpired&&Number.isSafeInteger(priceFen)&&priceFen>0?'的示例报价为 '+priceFen/100+' 元':null,
    };
    return item.name+' '+(facts[topic]||'的这项参数还未核实')+'。\n依据 · 当前页面的商品详情，使用演示数据。';
  }
  // 双列模型协议把“第二款”与“右边”都编码为 right。三列总览需要区分序号和方位。
  function positions(mark,target,text){
    const row=mark.visibleIds||mark.ids;
    if(target==='named')return row;
    const q=text.normalize('NFKC').replace(/\s/g,'');
    if(row.length>2&&target==='right'&&(q.includes('第二')||q.includes('第2'))){
      return q.includes('右')?[]:row.slice(0,2);
    }
    return mark.ids;
  }
  // tools/build-pronunciations.cjs 从审核词卡和 pinyin-data 生成，许可见 licenses/pinyin-data.txt。
  // BEGIN PRONUNCIATIONS
  const fieldTerms={"quiet":["静音轴"],"numpad":["独立数字区","数字区","数字键区","数字小键盘","数字键盘","数字键"]};
  const syllables={
    du:'厾嘟堵妒度杜椟毒渎渡牍犊独督睹碡笃肚芏蠹读赌镀阇髑黩𬭊',
    dui:'兑堆对怼碓祋镦队',
    jian:'件俭健僭兼减剑剪坚奸尖建戋戬拣捡搛暕枧柬检楗歼毽涧渐湔溅煎牮犍监睑碱笕笺简箭篯缄缣翦肩腱舰艰茧荐菅蒹裥见謇谏谫贱趼践踺蹇鉴锏键间鞬鞯饯鲣鳒鹣𬣡',
    jiang:'僵匠奖姜将弶桨江洚浆犟疆礓糨绛缰耩膙茳蒋讲豇酱降鳉',
    jin:'仅今劲卺噤堇墐妗尽巾廑斤晋槿殣津浕浸溍烬珒琎瑨瑾矜祲禁筋紧缙荩衿襟觐谨赆近进金锦靳馑𬬱',
    jing:'井京倞儆兢净刭境婧径惊憬敬旌景晶汫泾猄獍璟璥痉睛竞竟竫粳精经肼胫腈茎荆菁警迳镜阱靓靖静颈鲸麖鼱䴖',
    li:'丽例俐俚俪傈凓利力励历厉厘吏呖哩唳喱坜娌嫠峛戾朸李枥栎栗梨沥浬溧漓澧犁狸猁珕理璃疠疬痢砺砾礼离立笠篥篱粒粝缡罹苈荔莅莉蓠藜蛎蜊蠡詈跞轹逦郦醨醴里釐锂隶雳骊鲡鲤鳢鹂黎黧㰀𫵷𬍛',
    pan:'判叛攀槃泮潘爿畔盘盼磐磻蟠袢襻蹒',
    pang:'乓厖庞彷旁滂耪胖螃逄雱鳑',
    qu:'劬区去取坥娶屈岖岨曲朐氍渠灈璩癯瞿磲祛竘胠蕖蘧蛆蛐蠼衢袪觑诎趋趣躯阒驱鸲麹黢鼩龋㭕䓛𪨰',
    shi:'世事仕似使侍势匙十史嗜噬埘士失奭始媞实室尸屎市师式弑恃拭拾施时是柿栻氏浉湜湿炻狮矢石示祏筮舐莳蓍虱蚀螫襫视誓识试诗谥豉豕贳轼适逝邿释铈食饰驶鲥鲺鸤鼫䏡䴓𫚕𬤊',
    shu:'书倏叔塾墅姝婌孰属庶恕戍抒摅数暑曙术束枢树梳殊殳毹沭淑漱澍熟疏秫竖纾署腧舒菽蔬薯蜀赎输述鄃陎隃黍鼠𬬸',
    xiao:'哓哮啸嚣孝宵小崤效敩晓枭枵校洨消涍淆潇猇皛硝笑筱箫绡翛肖萧虓蟏逍销霄骁魈鸮𫍲',
    yin:'印吟吲喑嚚因垠堙夤姻寅尹崟引愔慭歅殷氤洇淫溵狺珢瘾禋胤茚茵荫蚓蟫訚鄞铟银阴隐霪音饮骃龂䲟𬘡𬤇𬮱',
    ying:'嘤婴媖媵嬴应影撄映楹樱溁滢潆瀛瑛璎瘿盈硬缨罂膺英茔荧莹莺萤营萦蓥蝇赢迎郢锳颍颖鹦鹰䓨',
    zhou:'周咒妯宙州帚昼洲皱籀粥纣绉肘胄舟荮诌赒轴辀酎骤鸼㑇㤘',
    zi:'兹咨嗞姊姿子字孜孳嵫恣梓淄渍滋滓眦秭笫籽粢紫缁耔自虸觜訾赀资趑辎鄑锱镃髭鲻鼒龇',
  };
  // END PRONUNCIATIONS
  const reading=new Map(Object.entries(syllables).flatMap(([p,chars])=>[...chars].map(ch=>[ch,p])));
  function similar(actual,term){
    // 必须有原字，允许同音和至多一次前后鼻音差异。无读音或有多个解释时放弃猜测。
    let near=0, matched=0;
    for(let i=0;i<term.length;i++){
      if(actual[i]===term[i]){matched++;continue;}
      const a=reading.get(actual[i]), b=reading.get(term[i]);
      if(!a||!b)return false;
      if(a===b)continue;
      if(a.replace(/ng$/,'n')!==b.replace(/ng$/,'n')||++near>1)return false;
    }
    return matched>0;
  }
  function candidateFor(text){
    // 长词优先，已识别的完整术语不能再拆出另一个候选。
    const matches=[];
    for(const [field,terms] of Object.entries(fieldTerms)){
      for(const term of terms){
        for(let start=0;start+term.length<=text.length;start++){
          const heard=text.slice(start,start+term.length);
          if(similar(heard,term))matches.push({start,heard,term,field});
        }
      }
    }
    const unique=matches.filter(m=>m.heard!==m.term&&!matches.some(other=>
      other.term.length>m.term.length&&other.start<=m.start&&other.start+other.term.length>=m.start+m.term.length));
    return unique.length===1?unique[0]:null;
  }
  // 近音候选只用于查询假设。保留原文，模型只能为此查询提出条件，不能执行动作。
  function probe(text){
    const candidate=candidateFor(text);
    const lead=text.indexOf('有没有');
    if(!candidate&&!(lead>=0&&text.slice(0,lead).includes('想知道')))return null;
    if(['别','不','没说','没让','取消','假如','如果','要是','什么意思','是什么','怎么','解释','了解'].some(t=>text.includes(t)))return null;
    const intro=text.slice(0,lead).replace(/[\s，,。]/g,'').replaceAll('然后','').replaceAll('我','').replace('想知道','');
    const opening=lead>=0&&!intro;
    let inquiry=opening?text.slice(lead+3):text;
    if(!inquiry.trim())return null;
    if(candidate)inquiry=inquiry.replace(candidate.heard,candidate.term);
    const explicit=opening&&!candidate&&['想要','帮我找','帮我筛','给我筛','我要'].some(t=>inquiry.includes(t));
    return {text:inquiry,candidate,explicit};
  }
  function verifyWired(text,out){
    if(!out.actions?.some(a=>a.wireless==='wiredOnly'))return out;
    const exclusive=text.includes('有线')&&!['支持有线','有线也','有线无线','都行','都可以','能接线','能插线'].some(t=>text.includes(t));
    if(!exclusive&&!['不要无线','不带无线','不用无线'].some(t=>text.includes(t))){
      return {question:'目录没有标全哪些键盘能插线用。只看纯有线的可以吗？'};
    }
    return out;
  }
  function probeResult(probe,out,current,revision){
    const {candidate}=probe;
    if(out.question)return out;
    if(out.command==='lookup'&&!out.actions?.length&&!candidate)return out;
    const rejected={question:candidate?'“'+candidate.heard+'”还没核实。你指的是'+candidate.term+'吗？':'你想了解参数，还是想按条件筛选？'};
    if(out.command||!out.actions?.length)return rejected;
    if(probe.explicit)return out;
    const patch=Object.assign({},...out.actions);
    if(candidate){
      // 不让假设变成筛选、偏好或色系。肯定回答只能确认被展示过的字段。
      if(patch.colors?.some(c=>candidate.heard.includes(c[0])&&!probe.text.includes(c[0])))return rejected;
      if(patch[candidate.field]===false)return rejected;
      delete patch[candidate.field];
      if(candidate.field==='quiet'){delete patch.preferences;delete patch.equalPriorityGroups;}
    }
    if(!Object.keys(patch).length&&!candidate)return rejected;
    const next={...current,...patch};
    if(next.minFen!==null&&next.maxFen!==null&&next.minFen>next.maxFen)return rejected;
    return {question:true,draft:{patch,candidate,revision}};
  }
  // 短答只对本轮刚问的一个字段有效。其他句子仍由知识库或模型处理。
  function confirmDraft(text,draft,revision,spoken=false){
    if(!draft)return null;
    const word=text.normalize('NFKC').replace(/[\s,。.!]/g,'');
    const {candidate}=draft;
    const term=candidate?.term;
    const positive=['对','对的','是','是的','没错','确认','按这个筛','就按这个筛','可以'].includes(word);
    const prefix=term&&word.endsWith(term)?word.slice(0,-term.length):null;
    const repeat=prefix!==null&&(['','对','是','对是','就是','我要','我说的是'].includes(prefix)
      ||spoken&&prefix.length===2&&prefix[0]==='对'&&reading.get(prefix[1])===reading.get('是'));
    const label=candidate?.field==='quiet'?'轴体':'数字区';
    const skip=!!term&&['','不','不是','我没说'+term,'不我没说'+term].some(p=>{
      if(!word.startsWith(p))return false;
      const rest=word.slice(p.length).replace(/^先/,'');
      return ['不限定'+label,label+'不限','不管'+label,'不限制'+label].includes(rest);
    });
    if(['不','不是','不对','不用','算了','先不用','取消','取消本轮','不是'+term,'我没说'+term].includes(word))
      return {question:'好，原来的筛选没变。',dismissed:true};
    if(!positive&&!repeat&&!skip)return null;
    if(revision!==draft.revision)return {question:'页面已经变了，刚才的预览已取消。',dismissed:true};
    const change={...draft.patch};
    if(candidate)change[candidate.field]=skip?null:true;
    return {actions:[change]};
  }
  const api={context,intent,stage,localCard,recall,productFact,positions,probe,probeResult,confirmDraft,verifyWired};
  if(typeof module==='object')module.exports=api;
  else root.KeyMindFlow=api;
})(globalThis);
