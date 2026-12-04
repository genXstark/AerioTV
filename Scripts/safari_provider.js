(async()=>{
  const $=s=>document.querySelector(s), sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  async function until(predicate,limit){
    const end=performance.now()+limit;
    while(!predicate()){if(performance.now()>end)throw Error('timeout');await sleep(100)}
  }
  function search(term){$('#search').value=term;$('#search').dispatchEvent(new Event('input'))}
  const result={platform:new URLSearchParams(location.search).get('check'),samples:[]}, video=$('video');
  async function measure(kind,button){
    const metrics={kind},start=performance.now();
    result.samples.push(metrics);
    try{
      video.muted=true;video.playsInline=true;button.click();
      await until(()=>video.readyState>=2&&!video.paused&&video.currentTime>0,25000);
      metrics.ready_ms=Math.round(performance.now()-start);
      metrics.compatible_hls=video.currentSrc.includes('/_local/media/');
      const pos=video.currentTime;
      let frames=0,prev=performance.now(),gap=0,waits=0,id;
      const frame=now=>{frames++;gap=Math.max(gap,now-prev);prev=now;id=video.requestVideoFrameCallback(frame)};
      const wait=()=>waits++;
      video.addEventListener('waiting',wait);id=video.requestVideoFrameCallback(frame);
      await sleep(kind==='live'?30000:12000);
      video.removeEventListener('waiting',wait);video.cancelVideoFrameCallback(id);
      gap=Math.max(gap,performance.now()-prev);
      Object.assign(metrics,{frames,waits,max_observed_frame_gap_ms:Math.round(gap),media_seconds:+(video.currentTime-pos).toFixed(2)});
      if(frames<10||metrics.media_seconds<(kind==='live'?27:10))metrics.failed=true;
    }catch{metrics.failed=true;metrics.media_error=video.error?.code||0}
    finally{video.pause()}
  }
  let stage='login';
  try{
    const access=await (await fetch('/qa/access',{method:'POST',body:location.hash.slice(1)})).json();
    history.replaceState(null,'',location.pathname);
    $('#setup').click();
    $('#form select').value='xtream';$('#form select').onchange();
    const inputs=document.querySelectorAll('fieldset input');
    [access.base,access.user,access.password].forEach((v,i)=>inputs[i].value=v);
    const start=performance.now();$('#load').click();
    await until(()=>!$('#source').open&&$('#rows .row'),35000);
    result.catalogue_ms=Math.round(performance.now()-start);
    stage='guide';
    const channel=channels.find(c=>c.stream===access.channel);
    if(!channel)throw Error();
    search(channel.name);
    const row=$('#rows .row[data-stream="'+access.channel+'"]');
    if(!row)throw Error();
    try{await until(()=>/Now ·|\d+:\d+/.test(row.textContent),8000);result.guide=true}catch{result.guide=false}
    row.parentElement.querySelector('.programme-button').click();
    await until(()=>$('#programme-list p'),10000);
    result.schedule_rows=$('#programme-list').children.length;
    $('#programme .close').click();
    await measure('live',row);
    for(const [view,term] of [['movies',access.movie],['series',access.series]]){
      stage=view;
      try{
        $('[data-view="'+view+'"]').click();search(term);
        const rowFor=(id,isSeries=false)=>Array.from(document.querySelectorAll('#rows .row')).find(row=>{
          if(isSeries)return String(row.playable?.id)===id;
          const path=row.playable?.url;
          return path && new URL(path).pathname.split('/').pop().split('.')[0]===id;
        });
        if(view==='series'){
          await until(()=>rowFor(access.series_id,true),35000);
          rowFor(access.series_id,true).click();
          await until(()=>rowFor(access.episode_id),25000);
          await measure('episode',rowFor(access.episode_id));
        }else{
          await until(()=>rowFor(access.movie_id),35000);
          await measure('movie',rowFor(access.movie_id));
        }
      }catch{result.samples.push({kind:view,failed:true})}
    }
    if(result.samples.some(s=>s.failed)||!result.guide)result.failed_stage='sample or guide';
  }catch{result.failed_stage=stage}
  if (!$('#stop').hidden) $('#stop').click();
  video.pause();video.removeAttribute('src');video.load();
  await fetch('/qa/result',{method:'POST',body:JSON.stringify(result)});
})();
