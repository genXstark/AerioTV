(async()=>{
  const $=s=>document.querySelector(s),sleep=ms=>new Promise(r=>setTimeout(r,ms));
  const result={platform:new URLSearchParams(location.search).get('check'),kind:'clock'};
  const video=$('video'),canvas=document.createElement('canvas');
  canvas.width=320;canvas.height=180;
  const ctx=canvas.getContext('2d',{willReadFrequently:true});
  let stage='synchronize clocks';
  try{
    let offsetLow=0,offsetHigh=0,rtt=Infinity;
    for(let i=0;i<6;i++){
      const a=Date.now(),server=Number(await (await fetch('/qa/time')).text()),b=Date.now();
      if(b-a<rtt){offsetLow=server-b;offsetHigh=server-a;rtt=b-a}
    }
    video.muted=true;video.playsInline=true;
    stage='load timestamped playlist';
    $('#setup').click();
    const mode=$('#form select');
    mode.value='playlist';mode.dispatchEvent(new Event('change'));
    $('#playlist').value=location.origin+'/clock.m3u';$('#load').click();
    const deadline=Date.now()+45000;
    while(!$('#rows .row')&&Date.now()<deadline)await sleep(80);
    const channel=$('#rows .row');
    if(!channel)throw Error('missing channel');
    stage='read timestamped pictures';
    channel.click();video.scrollIntoView({block:'center'});
    let resumed=null,duringGap=0,last=null,prevStamp=-1,total=0;
    const delays=[],until=Date.now()+65000;
    while(Date.now()<until){
      await sleep(100);
      if(!video.videoWidth || video.readyState<2)continue;
      try{ctx.drawImage(video,0,0,320,180)}catch(error){if(error.name==='InvalidStateError')continue;throw error}
      const row=ctx.getImageData(0,90,320,1).data;
      const bytes=new Uint8Array(8);
      for(let i=0;i<64;i++)bytes[i>>3]=(bytes[i>>3]<<1)|(row[4*(34+4*i)]>128?1:0);
      if(bytes[0]!==180||bytes.slice(1,7).reduce((v,a)=>v^a,0)!==bytes[7])continue;
      const stamp=bytes.slice(1,7).reduce((v,a)=>v*256+a,0),now=Date.now();
      if(stamp===prevStamp)continue;
      prevStamp=stamp;
      const age=now+(offsetLow+offsetHigh)/2-stamp;
      if(age<0||age>90000)continue;
      total++;
      if(resumed===null)delays.push(age);
      else if(last!==null){duringGap=Math.max(duringGap,now-last)}
      if(total===70){resumed=Number(await (await fetch('/qa/outage',{method:'POST'})).text());}
      if(resumed!==null&&stamp>=resumed&&result.first_post_outage_source_frame_ms===undefined){
        result.first_post_outage_source_frame_ms=Math.round(now+(offsetLow+offsetHigh)/2-resumed);
      }
      last=now;
    }
    delays.sort((a,b)=>a-b);
    const med=delays[Math.floor(delays.length/2)];
    Object.assign(result,{advancing_samples:total,baseline_samples:delays.length,clock_sync_rtt_ms:rtt,visible:!document.hidden,
      video_width:video.videoWidth,media_seconds:video.currentTime,media_error:video.error?.code||0,
      paused:video.paused,ready_state:video.readyState,playback_engine:typeof engine!=='undefined' && engine?'hls.js':'media element',player_status:$('#status').textContent,
      median_source_to_sample_ms:Math.round(med),max_observed_advance_gap_after_interruption_ms:duringGap,
      held_segment_requests:Number(await (await fetch('/qa/held')).text())});
    if(delays.length<20||!result.held_segment_requests||result.first_post_outage_source_frame_ms===undefined)result.failed_stage='insufficient clock or recovery evidence';
  }catch(error){
    result.failed_stage=stage;
    result.error=error.name;
    result.playlist_loaded=Boolean($('#rows .row'));
    result.visible=!document.hidden;
    result.video_width=video.videoWidth;
    result.media_error=video.error?.code||0;
  }
  video.pause();
  await fetch('/qa/result',{method:'POST',body:JSON.stringify(result)});
})();
