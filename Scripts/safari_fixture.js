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
    await wait(()=>!$('#source').open && $('#rows .row'));
    $('#rows .row').scrollIntoView({block:'center'});
    await wait(()=>$('#rows')?.textContent.includes('Now · Test programme'));
    report.steps.push(stage);
    stage='time grid';
    $('#open-grid').click();
    await wait(()=>$('#time-guide').open && document.querySelectorAll('.grid-programme.on-air').length===2);
    const station=$('.grid-channel');station.focus();
    station.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));
    if(!document.activeElement.classList.contains('grid-programme'))throw Error('horizontal guide focus');
    document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true}));
    if(document.activeElement.closest('.grid-stations')?.getAttribute('aria-label')!=='South test signal')throw Error('vertical guide focus');
    $('#grid-close').click();await wait(()=>!$('#time-guide').open && document.activeElement===$('#open-grid'));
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
      let firstPicture,observer,ready;
      const observeFirst=()=>{
        if(firstPicture!==undefined)return;
        if(observer!==undefined)video.cancelVideoFrameCallback(observer);
        observer=video.requestVideoFrameCallback(now=>{
          if(video.readyState>=2 && video.videoWidth)firstPicture=now;
          else observeFirst();
        });
      };
      video.addEventListener('loadedmetadata',observeFirst);
      try {
        (kind==='next'?$('#next'):$('#rows .row')).click();
        observeFirst();
        await wait(()=>{
          const moving=!video.paused && video.readyState>=2 && video.currentTime>0;
          if(moving && ready===undefined)ready=Math.round(performance.now()-before);
          return moving && firstPicture!==undefined;
        },20000);
      } finally {
        video.removeEventListener('loadedmetadata',observeFirst);
        if(observer!==undefined)video.cancelVideoFrameCallback(observer);
      }
      let frames=0,waits=0,last=firstPicture,worst=0,handle,waitingAt=null,waitMs=0;
      function frame(now){
        if(last)worst=Math.max(worst,now-last);
        last=now;frames++;handle=video.requestVideoFrameCallback(frame);
      }
      handle=video.requestVideoFrameCallback(frame);
      const waiting=()=>{if(waitingAt===null){waits++;waitingAt=performance.now()}};
      const resumed=()=>{if(waitingAt!==null){waitMs+=performance.now()-waitingAt;waitingAt=null}};
      video.addEventListener('waiting',waiting);video.addEventListener('playing',resumed);
      const canvas=document.createElement('canvas');canvas.width=24;canvas.height=14;
      const ctx=canvas.getContext('2d',{willReadFrequently:true});
      let prev=null,changes=0;
      const pixelTimer=setInterval(()=>{
        if(!video.videoWidth||document.hidden)return;
        try{
          ctx.drawImage(video,0,0,24,14);const data=ctx.getImageData(0,0,24,14).data;
          if(prev){let n=0;for(let i=0;i<data.length;i+=4)if(Math.abs(prev[i]-data[i])>8)n++;
            if(n>=4)changes++;}
          prev=data;
        }catch{}
      },130);
      const a=video.currentTime;
      if(kind==='live')await post('picture',report.platform);
      await sleep(kind==='live'?12000:5500);
      clearInterval(pixelTimer);resumed();video.removeEventListener('waiting',waiting);video.removeEventListener('playing',resumed);video.cancelVideoFrameCallback(handle);
      const seconds=+(video.currentTime-a).toFixed(2);
      report.steps.push({kind,ready_ms:ready,first_frame_ms:Math.round(firstPicture-before),media_seconds:seconds,frames,changed_picture_samples:changes,visible:!document.hidden,waits,wait_ms:Math.round(waitMs),max_frame_gap_ms:Math.round(Math.max(worst,performance.now()-last))});
      if((frames<12&&changes<12)||seconds<(kind==='live'?10.8:4.95)||waits>0)throw Error('playback continuity');
      } catch (error) {
        failures.push(kind);
        (report.failure_details ||= []).push({kind,reason:error.message,ready_state:video.readyState,
          width:video.videoWidth,position_s:video.currentTime,paused:video.paused,visible:!document.hidden,
          player:typeof engine!=='undefined' && engine?'managed':'native'});
      }
    }
    if(failures.length)report.failed_stage=failures.join(', ');
  }catch{
    report.failed_stage=stage;
    if(stage==='guide')report.guide_state={
      rows:document.querySelectorAll('#rows .row').length,
      visible:!document.hidden, setup_open:$('#source').open,
      first_row:$('#rows .row')?.textContent?.slice(0,100) || ''
    };
  }
  $('video')?.pause();
  await post('result',report);
})();
