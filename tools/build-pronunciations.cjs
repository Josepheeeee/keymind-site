// 生成浏览器里的领域读音索引。不联网、不下载模型，不维护错误转写列表。
// 来源和许可见 docs/technical/22-长句预览与疑词确认.md、demo/licenses/pinyin-data.txt。
const fs=require('node:fs');
const path=require('node:path');
const {createHash}=require('node:crypto');
const assert=require('node:assert/strict');
const {cards}=require('../demo/knowledge');
const source=fs.readFileSync(process.argv[2]);
assert.equal(createHash('sha256').update(source).digest('hex'),
  '3538219db8ef4809e8de51c82655aedabacbc54f92acbe6a0e6925156f845f76','请核对拼音数据版本');
const readings=new Map();
for(const [,cp,syllable] of source.toString().matchAll(/^U\+([0-9A-F]+): (\S+)/gm)){
  readings.set(String.fromCodePoint(parseInt(cp,16)),syllable.normalize('NFD').replace(/\p{M}/gu,''));
}
// 只开放有精确硬筛字段的词义。保留至少三个字的词，不把具体轴型号改成静音大类。
const words={
  quiet:cards.find(c=>c.id==='silent').keywords.filter(w=>w.endsWith('轴')&&w.length===3),
  numpad:cards.find(c=>c.id==='numpad').keywords.filter(w=>w.includes('数字')&&w.length>=3)
};
const wanted=new Set();
for(const term of [...Object.values(words).flat(),'对是']){
  for(const ch of term){
    const p=readings.get(ch);
    assert.ok(p,'缺少常用读音 '+ch);
    wanted.add(p);
    if(p.endsWith('ng'))wanted.add(p.slice(0,-1));
    if(p.endsWith('n'))wanted.add(p+'g');
  }
}
const groups=[...wanted].sort().map(p=>[p,[...readings].filter(([,v])=>v===p).map(([ch])=>ch).join('')])
  .filter(([,letters])=>letters);
const program=path.resolve(__dirname,'../demo/guide-flow.js');
const prev=fs.readFileSync(program,'utf8');
const block=['// BEGIN PRONUNCIATIONS','  const fieldTerms='+JSON.stringify(words)+';',
  '  const syllables={',...groups.map(([p,chars])=>"    "+p+":'"+chars+"',"),'  };','  // END PRONUNCIATIONS'].join('\n');
const pattern=/\/\/ BEGIN PRONUNCIATIONS[\s\S]*?\/\/ END PRONUNCIATIONS/;
assert.match(prev,pattern);
const next=prev.replace(pattern,block);
if(process.argv.includes('--check'))assert.equal(prev,next,'请更新领域读音索引');
else fs.writeFileSync(program,next);
console.log(Object.values(words).flat().length+' 个可核验词条，'+groups.length+' 组音节');
