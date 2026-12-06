(async()=>{
  const result={platform:new URL(location.href).searchParams.get('check')};
  let stage='load player';
  async function until(fn) {
    const end=Date.now()+25000;
    while(Date.now()<end){const value=fn();if(value)return value;await new Promise(r=>setTimeout(r,100));}
    throw Error(stage);
  }
  try {
    const get=id=>document.getElementById(id);
    await until(()=>get('setup') && window.wolvesHome);
    get('setup').click();
    const mode=get('form').querySelector('select');mode.value='xtream';mode.dispatchEvent(new Event('change'));
    const inputs=get('form').querySelectorAll('fieldset input');
    [location.origin+'/metadata/','sample','sample'].forEach((v,i)=>inputs[i].value=v);
    get('load').click();await until(()=>!get('source').open);
    for(const [kind,path] of [['movies','spring.webp'],['series','charge.webp']]){
      stage='decode '+kind+' poster';
      document.querySelector('[data-view="'+kind+'"]').click();
      const img=await until(()=>[...get('rows').querySelectorAll('img')].find(i=>i.currentSrc.endsWith(path) && i.naturalWidth>0));
      result[kind+'_poster_width']=img.naturalWidth;
    }
    stage='render channel summary';
    document.querySelector('[data-view="live"]').click();
    await until(()=>get('rows').innerText.includes('Current test bulletin'));
    stage='render channel schedule';
    get('rows').querySelector('.programme-button').click();
    await until(()=>get('programme-list').innerText.includes('Current test bulletin'));
    get('programme').querySelector('.close').click();
    stage='render grid from compressed guide';
    get('open-grid').click();
    const cell=await until(()=>get('grid-rows').querySelector('.grid-programme.on-air'));
    result.current=cell.textContent;
    if(result.current!=='Current test bulletin')throw Error(stage);
    result.viewport=innerWidth;result.passed=true;
  }catch(e){result.failed_stage=stage;}
  await fetch('/qa/result',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(result)});
})();
