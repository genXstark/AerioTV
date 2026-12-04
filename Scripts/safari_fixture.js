(async()=>{
  const $=s=>document.querySelector(s);
  const sleep=ms=>new Promise(r=>setTimeout(r,ms));
  async function wait(test,ms=15000){
    const until=performance.now()+ms;
    while(!test()){if(performance.now()>until)throw Error('timeout'); await sleep(75)}
  }
  const report={platform:new URLSearchParams(location.search).get('check'),steps:[]};
  async function post(path,value){
    await fetch('/qa/'+path,{method:'POST',body:JSON.stringify(value)});
  }
  let stage='install';
  let failures=[];
  try{
    if(report.platform==='iphone')await fetch('/qa/recorder-ready');
    const manifest=await (await fetch($('link[rel="manifest"]').href)).json();
    $('#install').click();
    if(!$('#instructions').open||manifest.display!=='standalone')throw Error();
    $('#instructions .close').click();
    report.steps.push(stage);
    stage='guide';
    $('#setup').click();
    const select=$('#form select');select.value='xtream';select.onchange();
    const inputs=document.querySelectorAll('fieldset input');
    [location.origin,'sample','sample'].forEach((v,i)=>inputs[i].value=v);
    $('#load').click();
    await wait(()=>$('#rows')?.textContent.includes('Now · Test programme'));
    report.steps.push(stage);
    const video=$('video');video.muted=true;video.playsInline=true;
    for(const kind of ['live','next','movie','episode']){
      stage=kind;
      try {
      if(kind==='movie'||kind==='episode'){
        const view=kind==='movie'?'movies':'series';
        $('[data-view="'+view+'"]').click();
        await wait(()=>$('#rows .row')?.textContent.includes('Fixture'));
        if(kind==='episode'){
          $('#rows .row').click();await wait(()=>$('#rows .row')?.textContent.includes('E1'));
        }
      }
      const before=performance.now();
      (kind==='next'?$('#next'):$('#rows .row')).click();
      await wait(()=>!video.paused&&video.readyState>=2&&video.currentTime>0,20000);
      const ready=Math.round(performance.now()-before);
      let frames=0,waits=0,last=0,worst=0,handle;
      function frame(now){
        if(last)worst=Math.max(worst,now-last);
        last=now;frames++;handle=video.requestVideoFrameCallback(frame);
      }
      handle=video.requestVideoFrameCallback(frame);
      const waiting=()=>waits++;video.addEventListener('waiting',waiting);
      const a=video.currentTime;
      if(kind==='live')await post('picture',report.platform);
      await sleep(kind==='live'?12000:5500);
      video.removeEventListener('waiting',waiting);video.cancelVideoFrameCallback(handle);
      const seconds=+(video.currentTime-a).toFixed(2);
      report.steps.push({kind,ready_ms:ready,media_seconds:seconds,frames,waits,max_frame_gap_ms:Math.round(Math.max(worst,performance.now()-last))});
      if(frames<12||seconds<3)throw Error('no picture progress');
      } catch { failures.push(kind) }
    }
    if(failures.length)report.failed_stage=failures.join(', ');
  }catch{report.failed_stage=stage}
  $('video')?.pause();
  await post('result',report);
})();
