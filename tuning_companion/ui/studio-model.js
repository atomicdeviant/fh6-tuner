'use strict';
(() => {
  const clone = value => JSON.parse(JSON.stringify(value));
  const rectangle = (id, x=256, y=256, width=180, height=60, color='#d7ff62') =>
    ({id, kind:'rectangle', name:'Rectangle', x,y,width,height,color,rotation:0,opacity:1});
  const blank = () => ({schema:1,name:'Untitled vinyl',car:'',width:512,height:512,layers:[]});
  function validate(p) {
    if (!p || p.schema!==1 || typeof p.name!=='string' || !p.name.trim() || p.name.length>100 || typeof p.car!=='string' || p.car.length>160) throw Error('Invalid Studio project.');
    if (![p.width,p.height].every(n=>Number.isInteger(n)&&n>=16&&n<=2048)) throw Error('Canvas dimensions must be 16 to 2048 pixels.');
    if (!Array.isArray(p.layers) || p.layers.length>3000) throw Error('Projects support up to 3,000 drawable layers.');
    const ids=new Set();
    for(const s of p.layers) {
      if(!['rectangle','text','artwork','primitive'].includes(s.kind) || typeof s.id!=='string' || !/^[a-zA-Z0-9-]{1,64}$/.test(s.id) || ids.has(s.id)) throw Error('Invalid layer.');
      ids.add(s.id);
      if(typeof s.name!=='string'||s.name.length>100||!/^#[0-9a-f]{6}$/i.test(s.color)) throw Error('Invalid layer name or color.');
      if(!['x','y','width','height','rotation','opacity'].every(k=>typeof s[k]==='number'&&Number.isFinite(s[k])&&Math.abs(s[k])<=10000) || s.width<1||s.height<1||s.opacity<0||s.opacity>1) throw Error('Invalid layer dimensions.');
      for(const key of ['flipX','flipY'])if(s[key]!==undefined&&typeof s[key]!=='boolean')throw Error('Invalid mirror state.');
      if(s.italic!==undefined&&(s.kind!=='text'||typeof s.italic!=='boolean'))throw Error('Invalid italic style.');
      if(s.kind==='primitive'&&!['circle','triangle','diamond'].includes(s.primitive))throw Error('Invalid primitive.');
      if(s.kind!=='rectangle'){
        if(!Array.isArray(s.tiles)||s.tiles.length>20000||![48,96,192].includes(s.detail))throw Error('Invalid converted artwork.');
        if(typeof s.source!=='string'||s.source.length>1500000||!/^data:image\/png;base64,[A-Za-z0-9+/=]+$/.test(s.source))throw Error('Invalid artwork preview.');
        if(s.kind==='text'&&(typeof s.text!=='string'||!s.text.trim()||s.text.length>80||!['Arial', 'monospace', 'PP Mondwest', 'Impact', 'Georgia', 'Courier New', 'VT323'].includes(s.font)))throw Error('Text must contain 1 to 80 characters.');
        for(const t of s.tiles)if(!Array.isArray(t)||t.length!==6||!t.slice(0,4).every(n=>typeof n==='number'&&Number.isFinite(n)&&n>=0&&n<=1)||t[2]<=0||t[3]<=0||t[0]+t[2]>1.000001||t[1]+t[3]>1.000001||!/^#[0-9a-f]{6}$/i.test(t[4])||typeof t[5]!=='number'||!Number.isFinite(t[5])||t[5]<=0||t[5]>1)throw Error('Invalid artwork tile.');
      }
    }
    if(p.layers.reduce((n,s)=>n+(s.tiles?.length||0),0)>20000)throw Error('Project conversion exceeds 20,000 rectangles. Lower artwork detail.');
    return clone(p);
  }
  function hit(s,x,y) {
    const r=-s.rotation*Math.PI/180, dx=x-s.x,dy=y-s.y;
    const nx=(dx*Math.cos(r)-dy*Math.sin(r))/(s.width/2)*(s.flipX?-1:1),ny=(dx*Math.sin(r)+dy*Math.cos(r))/(s.height/2)*(s.flipY?-1:1);
    if(s.kind==='primitive'){
      if(s.primitive==='circle')return nx*nx+ny*ny<=1;
      if(s.primitive==='diamond')return Math.abs(nx)+Math.abs(ny)<=1;
      if(s.primitive==='triangle')return ny>=-1&&ny<=1&&Math.abs(nx)<=(ny+1)/2;
    }
    return Math.abs(nx)<=1&&Math.abs(ny)<=1;
  }
  function rectangles(s){
    if(s.kind==='rectangle')return [s];
    const angle=s.rotation*Math.PI/180,c=Math.cos(angle),sn=Math.sin(angle);
    return s.tiles.map(t=>{const dx=((t[0]+t[2]/2)-.5)*s.width*(s.flipX?-1:1),dy=((t[1]+t[3]/2)-.5)*s.height*(s.flipY?-1:1);
      return {...s,x:s.x+dx*c-dy*sn,y:s.y+dx*sn+dy*c,width:t[2]*s.width,height:t[3]*s.height,color:['text','primitive'].includes(s.kind)?s.color:t[4],opacity:s.opacity*t[5],kind:'rectangle'};});
  }
  function drawableCount(p){return p.layers.reduce((n,s)=>n+rectangles(s).filter(r=>Math.round(r.opacity*255)>0).length,0);}
  function importBudget(artwork,prepared=null){
    if(!Number.isInteger(artwork)||artwork<1||artwork>3000)return null;
    const total=prepared===null?(artwork<=2048?2**Math.ceil(Math.log2(Math.max(8,artwork))):null):prepared;
    if(!Number.isInteger(total)||total<Math.max(5,artwork)||total>3000)return null;
    return {artwork,total,unused:total-artwork};
  }
  function tilesFromPixels(pixels,w,h){
    const all=[],active=new Map();
    const keyAt=(x,y)=>{const i=(y*w+x)*4,a=Math.round(pixels[i+3]/51)*51;if(!a)return null;const rgb=[0,1,2].map(k=>Math.min(255,Math.round(pixels[i+k]/17)*17));return '#'+rgb.map(n=>n.toString(16).padStart(2,'0')).join('')+':'+a;};
    for(let y=0;y<h;y++){const next=new Map();for(let x=0;x<w;){const key=keyAt(x,y);if(!key){x++;continue;}let end=x+1;while(end<w&&keyAt(end,y)===key)end++;const signature=`${x}:${end}:${key}`,prior=active.get(signature);if(prior){prior[3]++;next.set(signature,prior);}else{const [color,a]=key.split(':');const tile=[x,y,end-x,1,color,Number(a)/255];all.push(tile);next.set(signature,tile);}x=end;}active.clear();for(const [k,v] of next)active.set(k,v);}
    return all.map(([x,y,tw,th,color,a])=>[x/w,y/h,tw/w,th/h,color,a]);
  }
  function geometry(p) {
    validate(p);
    const shape = (x,y,w,h,color,rotation=0) => ({type:1048677,data:[x*1.28,y*1.28,w*.01,h*.01,rotation,0,0],color,score:0});
    const shapes=p.layers.flatMap(rectangles).filter(s=>Math.round(s.opacity*255)>0).map(s=>shape(s.x,s.y,s.width,s.height,[...s.color.slice(1).match(/../g).map(v=>parseInt(v,16)),Math.round(s.opacity*255)],s.rotation));
    if(shapes.length>3000)throw Error(`${shapes.length.toLocaleString()} drawable shapes exceed the 3,000 limit. Lower artwork detail or remove objects.`);
    if(!shapes.length) throw Error('Add a visible shape before exporting.');
    return {format:'fh6_text_typecode_v1',coordinate_model:'forza_painter_text_trace_v1',width:p.width,height:p.height,shapes};
  }
  class History {
    constructor(p){this.current=clone(p);this.past=[];this.future=[];}
    commit(p){if(JSON.stringify(p)===JSON.stringify(this.current)) return;this.past.push(this.current);if(this.past.length>60)this.past.shift();this.current=clone(p);this.future=[];}
    undo(){if(this.past.length){this.future.push(this.current);this.current=this.past.pop();}return clone(this.current);}
    redo(){if(this.future.length){this.past.push(this.current);this.current=this.future.pop();}return clone(this.current);}
  }
  const api={clone,rectangle,blank,validate,hit,geometry,History,rectangles,drawableCount,importBudget,tilesFromPixels};
  if(typeof module!=='undefined')module.exports=api;else window.StudioModel=api;
})();
