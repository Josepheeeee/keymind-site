// 仅处理固定实验事件。使用上游真实 SpeechTurns，宿主接管业务执行。
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {createInterface} from 'node:readline';
import {setImmediate as flush} from 'node:timers/promises';
const entry=resolve(process.argv[2],'desktop/duplex.mjs');
if(createHash('sha256').update(readFileSync(entry)).digest('hex')!==
  '7b334e48b4f4e502e567b6f62a88ec0bb5489aaff50c4bafd00b97edbaebb258')throw Error('调度模块版本不匹配');
const {SpeechTurns}=await import(pathToFileURL(entry));
const output=[];
const turns=new SpeechTurns({
  preview:{partial:t=>output.push(t),cancel(){}},
  transcript(){},takeover(){},stop(){},timing(){},submit:t=>output.push(t),
  classify:()=>async ()=>'start'
});
let turn;
console.log('ready');
for await(const line of createInterface({input:process.stdin})){
  const [final,text]=JSON.parse(line);
  output.length=0;
  turn??=turns.begin();
  if(final){
    await turns.finish(turn,text);
    turns.reset();
    turn=null;
  }else{
    turns.partial(text,turn);
    await flush();
  }
  console.log(JSON.stringify([output,final?'finish':'partial']));
}
