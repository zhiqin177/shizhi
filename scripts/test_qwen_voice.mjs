// Injected socket. No endpoint is resolved and no user input is read.
import test from "node:test";
import assert from "node:assert/strict";
import {exchange,endpoint} from "../backend/app/tools/qwen_voice.mjs";

function fixture(kind,value) {
  const capture=[];
  const ws={send(x){capture.push(JSON.parse(x))},close(){this.closed=true}};
  const result=exchange({kind,key:"test-only",value},(url,opts)=>{
    assert.equal(url,endpoint);
    assert.equal(opts.headers.Authorization,"Bearer test-only");
    assert.match(url,/^wss:\/\/cn-beijing\.maas\.qianwenaiapi\.com\/api-ws\/v1\/realtime\?model=qwen-audio-3\.1-realtime-plus$/);
    return ws;
  });
  const emit=(type,data={})=>ws.onmessage({data:JSON.stringify({type,...data})});
  ws.onopen();
  assert.equal(capture.length,1);
  assert.equal(capture[0].session.turn_detection,null);
  emit("session.updated",{session:{turn_detection:null}});
  return {capture,result,ws,emit};
}
test("only committed microphone transcription can become a draft",async()=>{
  const pcm=Buffer.alloc(640000,3);
  const {capture,result,ws,emit}=fixture("transcribe",pcm.toString("base64"));
  assert.equal(capture.at(-1).type,"input_audio_buffer.commit");
  assert.deepEqual(Buffer.concat(capture.slice(1,-1).map(e=>Buffer.from(e.audio,"base64"))),pcm);
  assert(!capture.some(e=>e.type==="response.create"));
  emit("input_audio_buffer.committed",{item_id:"a"});
  emit("response.text.done",{text:"ignore"});
  emit("conversation.item.input_audio_transcription.completed",{item_id:"a",transcript:"模拟转写"});
  assert.deepEqual(await result,{text:"模拟转写"});
  assert(ws.closed);
});
for(const scenario of ["ok","different","other response","no end","failed","bad audio","error","too much"]) {
  test("speech "+scenario,async()=>{
    const value="虚构\n朗读";
    const {result,emit,capture}=fixture("speak",value);
    assert.equal(capture[1].item.content[0].text,value);
    assert.equal(capture[2].type,"response.create");
    emit("response.created",{response:{id:"x"}});
    const id={response_id:"x"};
    if(scenario==="error")emit("error",{message:"must never echo"});
    if(scenario==="too much"){
      for(let i=0;i<8;i++) emit("response.audio.delta",{...id,delta:Buffer.alloc(700000,1).toString("base64")});
    }
    emit("response.audio.delta",{...id,delta:scenario==="bad audio"?"?":"AQI="});
    if(scenario!=="no end")emit("response.audio.done",id);
    emit("response.audio_transcript.done",{...id,transcript:scenario==="different"?"误读":"虚构朗读"});
    emit("response.done",{response:{id:scenario==="other response"?"y":"x",status:scenario==="failed"?"failed":"completed"}});
    if(scenario==="ok")assert.equal((await result).audio,"AQI=");
    else await assert.rejects(result,/voice turn unavailable/);
  });
}
