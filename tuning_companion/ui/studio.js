'use strict';
(() => {
  const M=window.StudioModel,$=id=>document.getElementById(id),canvas=$('canvas'),ctx=canvas.getContext('2d');
  let project=M.blank(),history=new M.History(project),selected='',record=null,saved=JSON.stringify(project),saving=false,drag=null;
  const uid=()=>crypto.randomUUID();
  const images=new Map();let converting=false;
  let launchState={active:false,phase:'idle'},launchSubmitting=false,completedTemplateJob='',liveStudio=false;
  function renderLaunch(){
    const count=M.drawableCount(project),capacity=Number($('launch-count').value),prepared=$('launch-mode').value==='prepared',busy=launchSubmitting||launchState.active;
    const budget=M.importBudget(count,prepared?capacity:null);
    $('launch').disabled=busy||converting||!count||count>3000||(prepared?(!Number.isInteger(capacity)||capacity<Math.max(5,count)||capacity>3000):count>2048);
    $('prepare-only').disabled=busy||converting||!count||count>2048||prepared;
    $('launch-mode').disabled=$('launch-count').disabled=busy;
    $('launch-upload').disabled=$('upload-button').disabled=busy||converting;
    $('launch-existing').hidden=!prepared;
    $('launch-artwork').textContent=converting?'Converting image…':count?`${count} artwork shape${count===1?'':'s'} · ${project.name}`:'Add an image to get started.';
    $('prepare-budget').textContent=prepared?'In FH6, select the template, press Enter, then Ungroup.':!count?'Start on Create Vinyl Groups.':budget?`APEX creates ${budget.total} circles automatically.`:'Over 2,048 shapes. Choose prepared circles.';
    $('launch-layer-cost').hidden=!budget;
    $('launch-layer-cost').textContent=budget?`Saved vinyl: ${budget.total.toLocaleString()} layers${budget.unused?` (${budget.unused.toLocaleString()} unused)`:''}. Needs that many free layers on the car section.`:'';
    $('launch-switch').textContent=busy?'Keep FH6 open until import finishes.':prepared?'Keep the template open while importing.':'Click Import, then switch to FH6 within 8 seconds.';
    $('launch-cancel').hidden=!launchState.active;
    $('launch-cancel').disabled=!launchState.active||['writing','recovering'].includes(launchState.phase);
    $('launch-progress').hidden=!launchState.active;
    const shortStatus={idle:'',starting:'Starting…',scanning:'Finding your template. Keep FH6 open.',validating:'Checking layers and creating a backup.',writing:'Importing and verifying artwork…',recovering:'Restoring the template…',cancelled:'Import cancelled.',failed:'Import stopped. See troubleshooting below.',done:launchState.template_count?'Template ready. Choose Prepared circles to import.':'Imported. Save and reopen your vinyl in FH6.'};
    $('launch-status').textContent=launchState.phase==='failed'?(launchState.message||shortStatus.failed):(shortStatus[launchState.phase]??launchState.message??'');
    if(launchState.phase==='done'&&!launchState.template_count&&launchState.vinyl_layer_count){
      $('launch-status').textContent=`Last import verified: ${launchState.artwork_count} shapes in a ${launchState.vinyl_layer_count}-layer vinyl. Save and reopen it in FH6. Pasting needs ${launchState.vinyl_layer_count} free layers.`;
    }
    $('launch-progress').removeAttribute('value');
    if(launchState.phase==='scanning'){
      const elapsed=launchState.scan_started?Math.max(0,Math.floor(Date.now()/1000-launchState.scan_started)):null;
      const scanned=launchState.scan_total?Math.floor(100*launchState.scan_completed/launchState.scan_total):null;
      if(scanned!==null){$('launch-progress').max=100;$('launch-progress').value=scanned;}
      $('launch-status').textContent=`Finding template${scanned!==null?' · '+scanned+'% scanned':''}${elapsed!==null?' · '+Math.floor(elapsed/60)+':'+String(elapsed%60).padStart(2,'0'):''}. Allow a few minutes; keep FH6 open.`;
    }
    $('launch-status').dataset.error=String(launchState.phase==='failed');
    $('launch-diagnostics').textContent=[launchState.message,launchState.diagnostics?'Backup and diagnostics: '+launchState.diagnostics:''].filter(Boolean).join('\n');
  }
  async function pollLaunch(){try{launchState=await api('/api/studio/launch');if(launchState.phase==='done'&&launchState.template_count&&completedTemplateJob!==launchState.job_id){$('launch-count').value=launchState.template_count;completedTemplateJob=launchState.job_id;}renderLaunch();}catch(e){$('launch-status').textContent='Helper disconnected. Wait before retrying.';$('launch').disabled=$('prepare-only').disabled=true;}finally{setTimeout(pollLaunch,1500);}}
  function status(message,error=false){$('studio-status').textContent=message;$('studio-status').dataset.error=String(error);}
  const dirty=()=>JSON.stringify(project)!==saved;
  const current=()=>project.layers.find(s=>s.id===selected);
  async function api(path,body){
    const options={};
    if(body){const state=await fetch('/api/state').then(r=>r.json());options.method='POST';options.headers={'Content-Type':'application/json','X-Companion-Token':state.csrf_token};options.body=JSON.stringify(body);}
    const response=await fetch(path,options),data=await response.json();if(!response.ok)throw Error(data.error||'Studio request failed.');return data;
  }
  function drawTo(context,p,selection=false){
    context.clearRect(0,0,p.width,p.height);
    for(const s of p.layers){context.save();context.translate(s.x,s.y);context.rotate(s.rotation*Math.PI/180);context.globalAlpha=$('preview').checked?Math.round(s.opacity*255)/255:s.opacity;context.fillStyle=s.color;
      if(s.kind==='rectangle')context.fillRect(-s.width/2,-s.height/2,s.width,s.height);
      else{
        context.save();context.scale(s.flipX?-1:1,s.flipY?-1:1);
        let image=images.get(s.source);if(!image){image=new Image();images.set(s.source,image);image.onload=()=>draw();image.src=s.source;}
        if(!$('preview').checked&&s.kind==='artwork'&&image.complete&&image.naturalWidth)context.drawImage(image,-s.width/2,-s.height/2,s.width,s.height);
        else for(const t of s.tiles){context.fillStyle=['text','primitive'].includes(s.kind)?s.color:t[4];context.globalAlpha=Math.round(s.opacity*t[5]*255)/255;context.fillRect((t[0]-.5)*s.width,(t[1]-.5)*s.height,t[2]*s.width,t[3]*s.height);}
        context.restore();
      }
      if(selection&&s.id===selected&&!$('preview').checked){context.globalAlpha=1;context.strokeStyle=getComputedStyle(document.body).getPropertyValue('--accent').trim();context.lineWidth=2*p.width/Math.max(canvas.clientWidth,1);context.setLineDash([5,3]);context.strokeRect(-s.width/2,-s.height/2,s.width,s.height);}context.restore();}
  }
  function draw(){canvas.width=project.width;canvas.height=project.height;drawTo(ctx,project,true);$('canvas-empty').hidden=project.layers.length>0;}
  function render(){
    for(const k of ['name','car'])$('project-'+k).value=project[k];for(const k of ['width','height'])$('canvas-'+k).value=project[k];
    $('layers').replaceChildren();
    for(const s of [...project.layers].reverse()){
      const b=document.createElement('button');b.className='studio-layer';b.setAttribute('aria-pressed',String(s.id===selected));
      const sw=document.createElement('canvas');sw.width=20;sw.height=20;sw.className='studio-swatch';const c=sw.getContext('2d');c.fillStyle=s.color;c.fillRect(0,0,20,20);
      const label=document.createElement('span');label.textContent=s.name;b.append(sw,label);b.onclick=()=>{selected=s.id;render();};b.oncontextmenu=e=>{e.preventDefault();selected=s.id;render();openContext(e.clientX,e.clientY);};$('layers').append(b);
    }
    const s=current();$('properties').disabled=!s;$('selection-hint').hidden=!!s;
    $('properties').hidden=!s;
    $('shape-italic').checked=!!s?.italic;
    $('text-fields').hidden=s?.kind!=='text';$('conversion-fields').hidden=!s||s.kind==='rectangle';
    $('shape-text').value=s?.text||'';$('shape-font').value=s?.font||'Arial';$('shape-detail').value=s?.detail||96;
    $('shape-color').disabled=s?.kind==='artwork';$('conversion-cost').textContent=s&&s.kind!=='rectangle'?`${M.rectangles(s).filter(r=>Math.round(r.opacity*255)>0).length.toLocaleString()} Forza shapes from this object.`:'';
    for(const k of ['name','x','y','width','height','rotation','color','opacity'])$('shape-'+k).value=s?s[k]:(k==='color'?'#d7ff62':'');
    const visible=M.drawableCount(project);
    $('layer-count').textContent=project.layers.length;$('budget').textContent=`${visible} / 3,000 artwork shapes`;
    $('export').disabled=!visible||visible>3000||converting;$('budget').dataset.error=String(visible>3000);$('undo').disabled=!history.past.length;$('redo').disabled=!history.future.length;
    $('save').disabled=saving;$('save-copy').disabled=saving;$('add').disabled=project.layers.length>=3000;
    $('raise').disabled=!s||project.layers.indexOf(s)===project.layers.length-1;$('lower').disabled=!s||project.layers.indexOf(s)===0;
    document.title=`${dirty()?'* ':''}${project.name} · APEX Studio`;draw();renderLaunch();
  }
  function commit(change){const p=M.clone(project);try{change(p);project=M.validate(p);history.commit(project);render();status('Unsaved changes');}catch(e){status(e.message,true);render();}}
  function edit(fn){if(current())commit(p=>fn(p.layers.find(s=>s.id===selected),p));}
  function replace(p,entry=null){project=M.validate(p);record=entry;history=new M.History(project);selected=project.layers.at(-1)?.id||'';saved=JSON.stringify(project);render();renderVersions(entry?.versions||[]);}
  function canReplace(){if(converting){status('Wait for artwork conversion to finish.');return false;}if(saving){status('Wait for the save to finish before switching projects.');return false;}return !dirty()||confirm('Discard unsaved changes to open another project?');}
  function renderVersions(versions){$('versions').replaceChildren();for(const v of versions){const b=document.createElement('button');b.textContent=`Restore save ${v.revision}`;b.onclick=()=>{if(canReplace()){project=M.validate(v.project);history.commit(project);selected='';render();status(`Loaded save ${v.revision}. Save to create a new version.`);}};$('versions').append(b);}}
  async function refresh(){try{const data=await api('/api/studio/projects');$('projects').replaceChildren();if(!data.projects.length)$('projects').textContent='No saved projects yet.';for(const item of data.projects){const b=document.createElement('button');b.className='studio-project';const thumb=document.createElement('canvas');thumb.width=96;thumb.height=96;const tc=thumb.getContext('2d');tc.scale(96/item.project.width,96/item.project.height);drawTo(tc,item.project);const label=document.createElement('span');label.textContent=item.project.name+(item.project.car?` · ${item.project.car}`:'');b.append(thumb,label);b.onclick=async()=>{if(!canReplace())return;try{const entry=await api('/api/studio/projects/'+item.id);replace(entry.project,entry);status('Project loaded');}catch(e){status(e.message,true);}};$('projects').append(b);}}catch(e){status(e.message,true);throw e;}}
  async function save(copy=false){if(saving)return;if(converting){status('Wait for artwork conversion to finish.');return;}const active=document.activeElement;if(active?.tagName==="INPUT" && active.onchange){if(!active.checkValidity()){active.reportValidity();return;}active.dispatchEvent(new Event("change",{bubbles:true}));}if(converting){status('Conversion started. Save again when it finishes.');return;}saving=true;render();const snapshot=M.clone(project),base=record;try{const data=await api('/api/studio/save',{project:snapshot,id:copy?null:base?.id,revision:copy?0:base?.revision||0});record=data;saved=JSON.stringify(snapshot);status(dirty()?'Saved. Newer edits are still unsaved.':`Saved locally · version ${data.revision}`);await refresh();const entry=await api('/api/studio/projects/'+data.id);renderVersions(entry.versions);}catch(e){status(e.message,true);}finally{saving=false;render();}}
  function download(value,suffix){const blob=new Blob([JSON.stringify(value,null,suffix==='.apex.json'?0:2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=(project.name.replace(/[^a-z0-9_-]/gi,'-')||'APEX')+suffix;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
  $('new').onclick=()=>{if(canReplace()){replace(M.blank());status('New project');}};
  $('save').onclick=()=>save();$('save-copy').onclick=()=>save(true);$('refresh-projects').onclick=()=>refresh().catch(()=>{});
  for(const kind of ['circle','triangle','diamond'])$('add-'+kind).onclick=()=>{
    if(converting)return;const id=uid();selected=id;
    const shape=window.StudioRaster.primitive({...M.rectangle(id,project.width/2,project.height/2,160,160),kind:'primitive',primitive:kind,name:kind[0].toUpperCase()+kind.slice(1),detail:96});
    commit(p=>p.layers.push(shape));
  };
  $('add').onclick=()=>{const id=uid();selected=id;commit(p=>p.layers.push(M.rectangle(id,p.width/2,p.height/2)));};
  for(const [button,text,name] of [['add-text','APEX','Text'],['add-number','95','Racing number']])$(button).onclick=async()=>{
    if(converting)return;
    const baseline=JSON.stringify(project);converting=true;render();
    try{const id=uid();const s=await window.StudioRaster.text({...M.rectangle(id,project.width/2,project.height/2,text.length===2?120:240,80,'#ffffff'),kind:'text',name,text,font:'Arial',detail:96});if(JSON.stringify(project)!==baseline)throw Error('The project changed while loading the typeface. Try again.');selected=id;commit(p=>p.layers.push(s));}catch(err){status(err.message,true);}finally{converting=false;render();}
  };
  $('upload-artwork').onchange=async e=>{
    const file=e.target.files[0];if(!file)return;if(converting){e.target.value='';return;}
    const baseline=JSON.stringify(project);converting=true;render();status('Converting artwork locally…');
    try{const art=await window.StudioRaster.artwork(file);if(JSON.stringify(project)!==baseline)throw Error('The project changed during conversion. Please upload again.');if(!art.tiles.length)throw Error('No visible pixels found in this artwork.');const id=uid();selected=id;commit(p=>p.layers.push({...M.rectangle(id,p.width/2,p.height/2,256,Math.max(1,256*art.ratio),'#ffffff'),kind:'artwork',name:file.name.slice(0,100),source:art.source,tiles:art.tiles,detail:96}));if(M.drawableCount(project)>3000)status('Artwork added. Lower conversion detail to fit the 3,000-shape export budget.',true);}catch(err){status(err.message,true);}finally{converting=false;e.target.value='';render();}
  };
  for(const key of ['text','font','detail','italic'])$('shape-'+key).onchange=async e=>{
    const s=current();if(!s||s.kind==='rectangle'||converting)return;
    const value=key==='italic'?e.target.checked:key==='detail'?Number(e.target.value):e.target.value;if(s[key]===value)return;const candidate={...M.clone(s),[key]:value};
    if(candidate.kind==='text'&&!candidate.text.trim()){status('Enter text or a racing number.',true);render();return;}
    const baseline=JSON.stringify(project);converting=true;renderLaunch();
    try{const converted=await window.StudioRaster.detail(candidate);if(JSON.stringify(project)!==baseline)throw Error('The project changed during conversion. Retry the edit.');commit(p=>{p.layers[p.layers.findIndex(l=>l.id===s.id)]=converted;});}catch(err){status(err.message,true);}finally{converting=false;render();}
  };
  $('stripes').onclick=()=>{if(!canReplace())return;const p=M.blank();p.name='Three stripe test';p.layers=['#eb2d2d','#ffffff','#2364eb'].map((c,i)=>({...M.rectangle(uid(),256,176+i*80,360,80,c),name:['Red stripe','White stripe','Blue stripe'][i]}));replace(p);saved='';render();status('Stripe sample ready to edit');};
  for(const k of ['name','car'])$('project-'+k).onchange=e=>commit(p=>p[k]=e.target.value);
  for(const k of ['width','height'])$('canvas-'+k).onchange=e=>commit(p=>p[k]=Number(e.target.value));
  for(const k of ['name','x','y','width','height','rotation','color','opacity'])$('shape-'+k).onchange=e=>edit(s=>s[k]=['name','color'].includes(k)?e.target.value:Number(e.target.value));
  $('center-x').onclick=()=>edit((s,p)=>s.x=p.width/2);$('center-y').onclick=()=>edit((s,p)=>s.y=p.height/2);
  $('mirror-x').onclick=()=>edit((s,p)=>{s.x=p.width-s.x;s.rotation=-s.rotation;s.flipX=!s.flipX;});$('mirror-y').onclick=()=>edit((s,p)=>{s.y=p.height-s.y;s.rotation=-s.rotation;s.flipY=!s.flipY;});
  for(const [id,delta] of [['raise',1],['lower',-1]])$(id).onclick=()=>edit((s,p)=>{const i=p.layers.indexOf(s),j=i+delta;if(j>=0&&j<p.layers.length)[p.layers[i],p.layers[j]]=[p.layers[j],p.layers[i]];});
  $('duplicate').onclick=()=>{const source=current();if(source){const id=uid();commit(p=>p.layers.push({...M.clone(source),id,name:source.name.slice(0,94)+' copy',x:source.x+10,y:source.y+10}));selected=id;render();}};
  $('delete').onclick=()=>{commit(p=>p.layers=p.layers.filter(s=>s.id!==selected));selected='';render();};
  function undo(){project=history.undo();render();status('Undo');}function redo(){project=history.redo();render();status('Redo');}
  $('undo').onclick=undo;$('redo').onclick=redo;$('preview').onchange=()=>{draw();status($('preview').checked?'Geometry preview: converted rectangles, quantized color/opacity and canvas bounds.':'Editing canvas');};
  $('download-project').onclick=()=>download(project,'.apex.json');
  $('export').onclick=()=>{try{const geometry=M.geometry(project);download(geometry,'.forza.json');status(liveStudio?'Forza JSON exported. Use a prepared template with at least '+geometry.shapes.length+' layers.':'Geometry JSON exported.');}catch(e){status(e.message,true);}};
  $('open-project').onchange=async e=>{const f=e.target.files[0];if(!f)return;try{if(f.size>4194304)throw Error('Project file exceeds 4 MB.');const p=M.validate(JSON.parse(await f.text()));if(canReplace()){replace(p);saved='';render();status('Project file opened. Save to keep it locally.');}}catch(err){status(err.message,true);}finally{e.target.value='';}};
  function point(e){const r=canvas.getBoundingClientRect();return {x:(e.clientX-r.left)*project.width/r.width,y:(e.clientY-r.top)*project.height/r.height};}
  const contextMenu=$('studio-context-menu');
  function closeContext(){contextMenu.hidden=true;}
  function openContext(x,y){
    contextMenu.replaceChildren();
    const actions=[['Align left','left'],['Center horizontally','center-x'],['Align right','right'],['Align top','top'],['Center vertically','center-y'],['Align bottom','bottom'],['Bring to front','front'],['Bring forward','raise'],['Send backward','lower'],['Send to back','back'],['Duplicate','duplicate'],['Delete','delete']];
    for(const [label,action] of actions){const b=document.createElement('button');b.type='button';b.role='menuitem';b.textContent=label;b.disabled=!current();
      b.onclick=()=>{closeContext();if(['center-x','center-y','raise','lower','duplicate','delete'].includes(action))$(action).click();
        else if(action==='front'||action==='back')commit(p=>{const i=p.layers.findIndex(s=>s.id===selected);if(i<0)return;const [s]=p.layers.splice(i,1);action==='front'?p.layers.push(s):p.layers.unshift(s);});
        else edit((s,p)=>{const a=s.rotation*Math.PI/180,w=(Math.abs(s.width*Math.cos(a))+Math.abs(s.height*Math.sin(a)))/2,h=(Math.abs(s.width*Math.sin(a))+Math.abs(s.height*Math.cos(a)))/2;if(action==='left')s.x=w;if(action==='right')s.x=p.width-w;if(action==='top')s.y=h;if(action==='bottom')s.y=p.height-h;});canvas.focus();};contextMenu.append(b);}
    contextMenu.hidden=false;contextMenu.style.left=Math.max(8,Math.min(x,innerWidth-contextMenu.offsetWidth-8))+'px';contextMenu.style.top=Math.max(8,Math.min(y,innerHeight-contextMenu.offsetHeight-8))+'px';contextMenu.querySelector('button:not(:disabled)')?.focus();
  }
  canvas.oncontextmenu=e=>{e.preventDefault();const pt=point(e),s=[...project.layers].reverse().find(s=>M.hit(s,pt.x,pt.y));selected=s?.id||'';render();openContext(e.clientX,e.clientY);};
  contextMenu.onkeydown=e=>{const buttons=[...contextMenu.querySelectorAll('button:not(:disabled)')],i=buttons.indexOf(document.activeElement);if(e.key==='Escape'){e.preventDefault();closeContext();canvas.focus();}if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();buttons[(i+(e.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length]?.focus();}if(e.key==='Tab')closeContext();};
  document.addEventListener('pointerdown',e=>{if(!contextMenu.contains(e.target))closeContext();});window.addEventListener('resize',closeContext);window.addEventListener('scroll',closeContext,true);
  canvas.addEventListener('keydown',e=>{if(e.key==='ContextMenu'||(e.shiftKey&&e.key==='F10')){e.preventDefault();const r=canvas.getBoundingClientRect();openContext(r.left+24,r.top+24);}});
  canvas.onpointerdown=e=>{if($('preview').checked||e.button!==0)return;const pt=point(e),s=[...project.layers].reverse().find(s=>M.hit(s,pt.x,pt.y));selected=s?.id||'';if(s){drag={pt,x:s.x,y:s.y,original:M.clone(project)};canvas.setPointerCapture(e.pointerId);}render();canvas.focus();};
  canvas.onpointermove=e=>{if(!drag||!current())return;const pt=point(e),s=current();s.x=Math.max(-10000,Math.min(10000,Math.round(drag.x+pt.x-drag.pt.x)));s.y=Math.max(-10000,Math.min(10000,Math.round(drag.y+pt.y-drag.pt.y)));draw();};
  canvas.onpointerup=()=>{if(drag){history.commit(project);drag=null;render();status('Unsaved changes');}};
  canvas.onpointercancel=()=>{if(drag){project=drag.original;drag=null;render();}};
  canvas.onkeydown=e=>{const delta={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];if(delta&&current()){e.preventDefault();edit(s=>{s.x+=delta[0]*(e.shiftKey?10:1);s.y+=delta[1]*(e.shiftKey?10:1);});}if(e.key==='Delete'&&current()){$('delete').click();}};
  document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){e.preventDefault();save();}if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'&&!['INPUT','TEXTAREA'].includes(document.activeElement.tagName)){e.preventDefault();e.shiftKey?redo():undo();}});
  window.addEventListener('beforeunload',e=>{if(dirty()){e.preventDefault();e.returnValue='';}});
  $('launch-mode').onchange=renderLaunch;$('launch-count').oninput=renderLaunch;
  $('launch-upload').onclick=()=>$('upload-artwork').click();
  $('upload-button').onclick=()=>$('upload-artwork').click();
  async function prepareTemplate(only){
    if(!liveStudio||launchSubmitting||launchState.active)return;
    launchSubmitting=true;renderLaunch();
    try{launchState=await api('/api/studio/launch',{geometry:M.geometry(project),prepare_template:true,prepare_only:only});}
    catch(e){status(e.message,true);}
    finally{launchSubmitting=false;renderLaunch();}
  }
  $('prepare-only').onclick=()=>prepareTemplate(true);
  $('launch').onclick=async()=>{
    if(!liveStudio||launchSubmitting||launchState.active||converting)return;
    if($('launch-mode').value==='empty')return prepareTemplate(false);
    launchSubmitting=true;renderLaunch();
    try{launchState=await api('/api/studio/launch',{geometry:M.geometry(project),template_count:Number($('launch-count').value),template_ready:true});}
    catch(e){launchState={phase:'failed',active:false,message:e.message};}
    finally{launchSubmitting=false;renderLaunch();}
  };
  $('launch-cancel').onclick=async()=>{if(!liveStudio)return;try{const result=await api('/api/studio/launch/cancel',{});$('launch-status').textContent=result.message;}catch(e){status(e.message,true);}};
  api('/api/config').then(config=>{
    if(config.invite_beta!==false)return;
    liveStudio=true;
    $('launch-panel').hidden=false;
    pollLaunch();
  }).catch(()=>{});
  render();refresh().then(()=>status('Ready. Start a design or open a saved project.')).catch(()=>{});
})();
