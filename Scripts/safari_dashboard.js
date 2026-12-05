(async()=>{
  const platform=new URL(location.href).searchParams.get('check');
  let stage='load the film posters';
  const result={platform};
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
    const v=document.querySelector('video');v.muted=true;
    stage='resume the selected film';
    const resume=document.querySelector('button[aria-label="Resume Spring"]');
    resume.click();
    await until(()=>v.currentTime>=17.3&&v.videoWidth>0&&!v.paused,35);
    result.resume_position=v.currentTime;result.video_width=v.videoWidth;
    stage='seek and return to the dashboard';
    v.currentTime=40;
    await until(()=>!v.seeking&&v.currentTime>40.2,18);
    document.getElementById('home').click();
    await until(()=>document.getElementById('screen').hidden);
    result.seek_position=40;result.passed=true;
  } catch(e) {result.failed_stage=stage;}
  await fetch('/qa/result',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(result)});
})();
