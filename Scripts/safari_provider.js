(async()=>{
  const $=s=>document.querySelector(s), sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  async function until(predicate,limit){
    const end=performance.now()+limit;
    while(!predicate()){if(performance.now()>end)throw Error('timeout');await sleep(100)}
  }
  function search(term){$('#search').value=term;$('#search').dispatchEvent(new Event('input'))}
  const result={platform:new URLSearchParams(location.search).get('check'),samples:[]}, video=$('video');
  result.library_requests=[];
  const fetchText=getText;
  getText=async function(url){
    const action=new URL(url,location.href).searchParams.get('action');
    if(!['get_vod_streams','get_series','get_series_info'].includes(action))return fetchText(url);
    const request={action},start=performance.now();
    result.library_requests.push(request);
    try{const response=await fetchText(url);request.bytes=response.text.length;return response}
    catch(error){request.status=error.status||0;request.error=error.name;throw error}
    finally{request.elapsed_ms=Math.round(performance.now()-start)}
  };
  async function checkSubtitles() {
    const start = Math.floor(video.currentTime) + 2;
    const time = seconds => new Date(seconds * 1000).toISOString().slice(11, 23).replace('.', ',');
    const file = new File(['1\n' + time(start) + ' --> ' + time(start + 2) + '\nWolves TV QA\n'], 'qa.srt', {type: 'application/x-subrip'});
    const data = new DataTransfer();
    data.items.add(file);
    $('#caption-button').click();
    try {
      const input = $('#caption-file');
      input.files = data.files;
      input.dispatchEvent(new Event('change'));
      const track = () => Array.from(video.textTracks).find(t => t.mode === 'showing' && t.cues?.[0]?.text === 'Wolves TV QA');
      await until(() => Boolean(track()), 4000);
      $('#caption-done').click();
      await until(() => track()?.activeCues?.length > 0, 8000);
      const drift = Math.round((video.currentTime - start) * 1000);
      $('#caption-button').click();
      $('#caption-later').click();
      const shifted = Math.abs(track().cues[0].startTime - start - .5) < .001;
      $('#caption-reset').click();
      const reset = Math.abs(track().cues[0].startTime - start) < .001;
      $('#caption-track').value = '';
      $('#caption-track').dispatchEvent(new Event('change'));
      return {cue_observed_ms: drift, shifted, reset, disabled: !track()};
    } finally { if ($('#captions').open) $('#caption-done').click(); }
  }
  async function measure(kind,button){
    const metrics={kind},start=performance.now();
    result.samples.push(metrics);
    const events=[];
    const engineErrors=[];
    let watchedEngine;
    const watchEngine=setInterval(()=>{
      if(!engine || watchedEngine===engine) return;
      watchedEngine=engine;
      watchedEngine.on(Hls.Events.ERROR,(_,error)=>{
        if(engineErrors.length<14)engineErrors.push({detail:error.details,fatal:error.fatal,
          status:error.response?.code,at_ms:Math.round(performance.now()-start)});
      });
    },200);
    const record=event=>{
      if(events.length<50)events.push({event:event.type,at_ms:Math.round(performance.now()-start),
        time_s:+video.currentTime.toFixed(2),ready:video.readyState,paused:video.paused});
    };
    const names=['loadstart','loadedmetadata','play','playing','pause','waiting','stalled','seeking','seeked','ended','error'];
    names.forEach(name=>video.addEventListener(name,record));
    let firstPicture=null;
    const observeFirst=()=>{
      if(metrics.first_frame_ms!==undefined)return;
      if(firstPicture!==null)video.cancelVideoFrameCallback(firstPicture);
      firstPicture=video.requestVideoFrameCallback(now=>{metrics.first_frame_ms=Math.round(now-start)});
    };
    video.addEventListener('loadedmetadata',observeFirst);
    try{
      video.muted=true;video.playsInline=true;button.click();
      observeFirst();
      await until(()=>{
        const playing=video.readyState>=2&&!video.paused&&video.currentTime>0;
        if(playing && metrics.ready_ms===undefined)metrics.ready_ms=Math.round(performance.now()-start);
        return playing && metrics.first_frame_ms!==undefined;
      },45000);
      // Keep the existing 25-second startup check and capture the actual timing
      // when a late first frame arrives during the player's fallback.
      if (Math.max(metrics.first_frame_ms, metrics.ready_ms) > 25000) {
        metrics.failed = true;
        metrics.slow_start = true;
      }
      metrics.compatible_hls=Boolean(localKey);
      metrics.player=typeof transportPlayer !== 'undefined' && transportPlayer ? 'mpegts.js' : engine ? 'hls.js' : 'Safari';
      const pos=video.currentTime;
      if (kind === 'movie') {
        const box = video.getBoundingClientRect();
        window.wolvesMovieArea = [window.screenX + box.x + box.width * .27,
          window.screenY + window.outerHeight - window.innerHeight + box.y + box.height * .30,
          box.width * .46, box.height * .38].map(Math.round);
      }
      let frames=0,prev=performance.now(),gap=0,waits=0,id,waitAt=null,waitMs=0;
      // Sampling a canvas forces a synchronous GPU readback on Safari. Count
      // presented frames without interrupting the decoder during the timed test.
      const qualityBefore = video.getVideoPlaybackQuality?.();
      let firstPresented, lastPresented;
      const frame=(now,metadata)=>{
        frames++;gap=Math.max(gap,now-prev);prev=now;
        firstPresented ??= metadata.presentedFrames;
        lastPresented=metadata.presentedFrames;
        id=video.requestVideoFrameCallback(frame);
      };
      const wait=()=>{if(waitAt===null){waits++;waitAt=performance.now()}};
      const resume=()=>{if(waitAt!==null){waitMs+=performance.now()-waitAt;waitAt=null}};
      video.addEventListener('waiting',wait);video.addEventListener('playing',resume);
      const observeFrames=()=>{
        if(id!==undefined)video.cancelVideoFrameCallback(id);
        id=video.requestVideoFrameCallback(frame);
      };
      video.addEventListener('loadedmetadata',observeFrames);
      observeFrames();
      await sleep(kind==='live'?30000:12000);
      video.removeEventListener('loadedmetadata',observeFrames);resume();video.removeEventListener('waiting',wait);video.removeEventListener('playing',resume);video.cancelVideoFrameCallback(id);
      gap=Math.max(gap,performance.now()-prev);
      Object.assign(metrics,{frames,waits,wait_ms:Math.round(waitMs),max_observed_frame_gap_ms:Math.round(gap),media_seconds:+(video.currentTime-pos).toFixed(2)});
      window.wolvesMovieArea = null;
      if (Number.isFinite(lastPresented)) metrics.compositor_frames = lastPresented - firstPresented + 1;
      const qualityAfter = video.getVideoPlaybackQuality?.();
      if (qualityBefore && qualityAfter) {
        metrics.decoded_frames = qualityAfter.totalVideoFrames - qualityBefore.totalVideoFrames;
        metrics.dropped_frames = qualityAfter.droppedVideoFrames - qualityBefore.droppedVideoFrames;
      }
      if(frames<10||waits>0||metrics.media_seconds<(kind==='live'?27:10))metrics.failed=true;
      if (kind === 'movie' && window.wolvesCaptions) {
        const caption = await checkSubtitles().catch(() => ({failed:true}));
        metrics.subtitle_sync = caption;
        if (!caption.shifted || !caption.reset || !caption.disabled) metrics.failed = true;
      }
    }catch{metrics.failed=true;metrics.media_error=video.error?.code||0}
    finally{
      window.wolvesMovieArea = null;
      names.forEach(name=>video.removeEventListener(name,record));
      video.removeEventListener('loadedmetadata',observeFirst);
      clearInterval(watchEngine);
      metrics.events=events;
      metrics.engine_errors=engineErrors;
      metrics.delivery=performance.getEntriesByType('resource').filter(entry=>
        entry.startTime>=start && new URL(entry.name).pathname.startsWith('/_local/media/')).slice(-24).map(entry=>{
        const filename=new URL(entry.name).pathname.split('/').pop();
        const resource=filename.startsWith('part-')?'provider segment':/^s[0-9]+\.ts$/.test(filename)?
          'converted segment':['provider.m3u8','stream.m3u8','original.mp4','stop'].includes(filename)?filename:'media';
        return {resource,at_ms:Math.round(entry.startTime-start),duration_ms:Math.round(entry.duration),
          bytes:entry.encodedBodySize,status:entry.responseStatus};
      });
      metrics.ready_state=video.readyState;metrics.width=video.videoWidth;metrics.height=video.videoHeight;
      const bounds=video.getBoundingClientRect();
      metrics.paused=video.paused;metrics.ended=video.ended;metrics.document_visible=!document.hidden;
      metrics.picture_in_view=bounds.bottom>0 && bounds.top<innerHeight;
      metrics.final_source=video.currentSrc.startsWith('blob:')?'managed':
        (video.currentSrc.includes('/_local/media/')?'local native':'direct');
      metrics.buffered_ahead_s=0;
      for(let n=0;n<video.buffered.length;n++){
        if(video.buffered.start(n)<=video.currentTime && video.buffered.end(n)>=video.currentTime)
          metrics.buffered_ahead_s=+(video.buffered.end(n)-video.currentTime).toFixed(2);
      }
      metrics.final_player=typeof transportPlayer !== 'undefined' && transportPlayer ? 'mpegts.js' : engine ? 'hls.js' : 'Safari';
      metrics.compatible_edition=Boolean(playingEntry?.compatibleEdition);
      metrics.original_route=video.currentSrc.endsWith('/original.mp4')?'MP4':video.currentSrc.endsWith('/provider.m3u8')?'provider HLS':null;
      if(firstPicture!==null)video.cancelVideoFrameCallback(firstPicture);
      video.pause();
    }
  }
  let stage='login';
  try{
    const access=await (await fetch('/qa/access',{method:'POST',body:location.hash.slice(1)})).json();
    history.replaceState(null,'',location.pathname);
    $('#setup').click();
    $('#form select').value='xtream';$('#form select').onchange();
    const inputs=document.querySelectorAll('#form fieldset input');
    [access.base,access.user,access.password].forEach((v,i)=>inputs[i].value=v);
    const start=performance.now();$('#load').click();
    await until(()=>!$('#source').open&&$('#rows .row'),35000);
    result.catalogue_ms=Math.round(performance.now()-start);
    stage='guide';
    const live=document.querySelector('#library [data-view="live"]');
    if(live)live.click();
    await until(()=>$('#rows .row')?.getBoundingClientRect().width>0,8000);
    const channel=channels.find(c=>c.stream===access.channel);
    if(!channel)throw Error();
    search(channel.name);
    const row=$('#rows .row[data-stream="'+access.channel+'"]');
    if(!row)throw Error();
    row.scrollIntoView({block:'center'});
    try{await until(()=>/Now ·|\d+:\d+/.test(row.textContent),8000);result.guide=true}catch{result.guide=false}
    row.parentElement.querySelector('.programme-button').click();
    await until(()=>$('#programme-list p'),10000);
    result.schedule_rows=$('#programme-list').children.length;
    $('#programme .close').click();
    stage='time grid';
    $('#open-grid').click();
    const programme=()=>Array.from(document.querySelectorAll('.grid-stations')).find(station=>
      station.getAttribute('aria-label')===channel.name)?.querySelector('.grid-programme.on-air');
    await until(()=>$('#time-guide').open && programme(),16000);
    result.grid_programmes=document.querySelectorAll('.grid-programme').length;
    stage='live';
    await measure('live',programme());
    result.guide_tuned_channel=!$('#time-guide').open && $('#channel').textContent===channel.name;
    if(!result.guide_tuned_channel)throw Error('different channel selected');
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
          const filmButton=rowFor(access.movie_id);
          video.preload='auto';
          await measure('movie',filmButton);
          result.samples[result.samples.length-1].preload_policy='auto';
          document.getElementById('stop').click();
          await localRelease;
          video.preload='none';
          await measure('movie',filmButton);
          result.samples[result.samples.length-1].preload_policy='none';
        }
      }catch{result.samples.push({kind:view,failed:true})}
    }
    if(result.samples.some(s=>s.failed)||!result.guide)result.failed_stage='sample or guide';
  }catch{result.failed_stage=stage}
  if (!$('#stop').hidden) $('#stop').click();
  video.pause();video.removeAttribute('src');video.load();
  await fetch('/qa/result',{method:'POST',body:JSON.stringify(result)});
})();
