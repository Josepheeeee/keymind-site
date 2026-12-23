// 只在已审核的 Open Skydive 固定提交上运行。无模型、网络、录音和桌面权限。
// 事件与判定器为替身。SpeechTurns 的排队、作废、上限和提交逻辑来自上游模块。
import {strict as assert} from 'node:assert';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {setImmediate as flush} from 'node:timers/promises';
if(!process.argv[2])throw Error('请提供已核对的 Open Skydive 根目录');
const entry=resolve(process.argv[2],'desktop/duplex.mjs');
assert.equal(createHash('sha256').update(readFileSync(entry)).digest('hex'),
  '7b334e48b4f4e502e567b6f62a88ec0bb5489aaff50c4bafd00b97edbaebb258');
const {SpeechTurns}=await import(pathToFileURL(entry));

async function replay(label,partials,final,{delay=false,cancel=false}={}){
  const trace={label,partials:[],lookups:[],verdicts:[],submissions:[],aborted:0};
  const waiting=[];
  const turns=new SpeechTurns({
    preview:{partial:t=>trace.lookups.push(t),cancel(){}},
    transcript(t,isFinal){if(!isFinal)trace.partials.push(t);},
    takeover(){},stop(){},timing(){},submit:t=>trace.submissions.push(t),
    classify:()=>async (text,end,signal)=>{
      trace.verdicts.push(end?'定稿':'临时');
      if(delay&&!end){
        await new Promise(done=>waiting.push(done));
        if(signal.aborted)trace.aborted++;
      }
      return 'start';
    }
  });
  const turn=turns.begin();
  for(const text of partials){turns.partial(text,turn);await flush();}
  assert.equal(trace.submissions.length,0);
  if(cancel)turns.cancel(turn);
  await turns.finish(turn,final);
  for(const done of waiting)done();
  await flush();
  turns.finish(turn,final);
  turns.reset();
  assert.deepEqual(trace.submissions,cancel?[]:[final]);
  if(delay)assert.equal(trace.lookups.length,0);
  console.log(JSON.stringify(trace));
  return trace;
}
const first='找一把纯有线键盘', second=first+'，配列七五，颜色白色';
await replay('连续补充',[first,second],second+'，轴体要静音轴');
await replay('延迟改口',['帮我挑左边那款'],'改成右边那款',{delay:true});
await replay('取消',['帮我把它加进对比'],'帮我把它加进对比',{delay:true,cancel:true});
const many=await replay('限次',['找白色键盘','找纯有线键盘','找静音轴键盘','找七五配列键盘','找黑色键盘','找蓝色键盘'],'只看蓝色键盘');
assert.equal(many.verdicts.filter(v=>v==='临时').length,4);
// 由 KeyMind 的文件麦克风与 DeepSeek 生成，和 mini_skydive_replay.py 使用同一对文本事件。
const draft='帮我找一把办公室写报告用的。';
await replay('合成转写一',[draft,'帮我找一把办公室写报告用的键盘连接方式，只要有线的。配列选七五。'],
  '帮我找一把办公室写报告用的键盘连接方式，只要有线的。配列选七五配列，外壳要白色的轴体，我想用静音轴。');
await replay('合成转写二',[draft,'帮我找一把办公室写报告用的键盘连接方式，只要有线的。排列选七五配。'],
  '帮我找一把办公室写报告用的键盘，连接方式只要有线的。配列选七五配列，外壳要白色的轴体，我想用金银轴。');
