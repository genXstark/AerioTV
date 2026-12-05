(async()=>{
  const platform=new URL(location.href).searchParams.get('check');
  let stage='load the film posters';
  const result={platform};
  const v=document.querySelector('video');
  const events=[];
  for(const event of ['loadedmetadata','seeking','seeked','playing','waiting','pause','error']) {
    v.addEventListener(event,()=>events.push([event,Math.round(v.currentTime*100)/100]));
  }
  async function until(check,seconds=20) {
    const end=performance.now()+seconds*1000;
    while(performance.now()<end){if(check())return;await new Promise(r=>setTimeout(r,100))}
    throw Error(stage);
  }
  try {
    await until(()=>document.querySelectorAll('#featured img').length===6 &&
      [...document.querySelectorAll('#featured img')].every(img=>img.complete&&img.naturalWidth));
    const header=document.querySelector('header').getBoundingClientRect();
    const poster=document.querySelector('#featured .cover').getBoundingClientRect();
    result.width=innerWidth;result.body_width=document.documentElement.scrollWidth;
    result.poster_y=Math.round(poster.top);result.header_bottom=Math.round(header.bottom);
    result.posters=document.querySelectorAll('#featured button').length;
    if(result.body_width>innerWidth||poster.top-header.bottom>100||!document.getElementById('screen').hidden)throw Error(stage);
    v.muted=true;
    stage='resume the selected film';
    const resume=document.querySelector('button[aria-label="Resume Spring"]');
    resume.click();
    await until(()=>v.currentTime>=17.3&&v.videoWidth>0&&!v.paused,35);
    result.resume_position=v.currentTime;result.video_width=v.videoWidth;
    stage='seek to 40 seconds';
    v.currentTime=40;
    await until(()=>!v.seeking&&v.currentTime>40.2&&v.currentTime<45,18);
    result.seek_position=v.currentTime;
    stage='return to the dashboard';
    document.getElementById('home').click();
    await until(()=>document.getElementById('screen').hidden);
    result.passed=true;
  } catch(e) {
    Object.assign(result,{failed_stage:stage,events,time:v.currentTime,duration:v.duration,
      paused:v.paused,seeking:v.seeking,ready_state:v.readyState,
      media_error:v.error?.code||0,screen_hidden:document.getElementById('screen').hidden,
      page:document.body.dataset.page,status:document.getElementById('status').textContent});
  }
  await fetch('/qa/result',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(result)});
})();
