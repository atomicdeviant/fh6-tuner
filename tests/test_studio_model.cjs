const assert=require('node:assert/strict');
const M=require('../tuning_companion/ui/studio-model.js');
const p=M.blank();p.layers.push(M.rectangle('one',90,60,180,40,'#ff0000'));p.width=180;p.height=120;
const geometry=M.geometry(p);
assert.equal(geometry.shapes.length,1);
assert.equal(geometry.shapes[0].type,1048677);
assert.deepEqual(geometry.shapes[0].data,[115.2,76.8,1.8,.4,0,0,0]);
assert.equal(geometry.shapes.filter(s=>s.mask).length,0);
assert(geometry.shapes.every(s=>s.data[6]===0));
const h=new M.History(p);p.layers[0].rotation=90;h.commit(p);p.layers[0].rotation=180;
assert.equal(h.undo().layers[0].rotation,0);assert.equal(h.redo().layers[0].rotation,90);
assert(M.hit({...p.layers[0],rotation:90},90,130));assert(!M.hit({...p.layers[0],rotation:90},160,60));
p.layers[0].opacity=0;assert.throws(()=>M.geometry(p),/visible/);
p.layers[0].width=NaN;assert.throws(()=>M.validate(p),/dimensions/);
console.log('Studio geometry, mask-free export, hit testing, history and validation passed.');
const pixels=new Uint8ClampedArray([255,0,0,255,255,0,0,255,0,0,0,0,255,0,0,255,255,0,0,255,0,0,0,0]);
const tiles=M.tilesFromPixels(pixels,3,2);
assert.deepEqual(tiles,[[0,0,2/3,1,'#ff0000',1]]);
const art={...M.rectangle('art',100,100,100,80),kind:'artwork',source:'data:image/png;base64,AAAA',detail:96,tiles:[[0,0,.5,1,'#ff0000',.5]],rotation:90};
const a=M.blank();a.layers=[art];M.validate(a);
let rect=M.rectangles(art)[0];assert(Math.abs(rect.x-100)<1e-8);assert(Math.abs(rect.y-75)<1e-8);assert.equal(rect.opacity,.5);
rect=M.rectangles({...art,flipX:true})[0];assert(Math.abs(rect.y-125)<1e-8);
assert.equal(M.geometry(a).shapes.length,1);
art.tiles=Array.from({length:3001},()=>[0,0,.5,1,'#ff0000',1]);
assert.equal(M.drawableCount(a),3001);assert.throws(()=>M.geometry(a),/exceed/);
const text={...art,kind:'text',text:'95',font:'Arial',color:'#00ff00',tiles:[[0,0,.5,1,'#ffffff',1]]};
assert.equal(M.rectangles(text)[0].color,'#00ff00');
assert.throws(()=>M.validate({...a,layers:[{...text,text:''}]}),/characters/);
console.log('Artwork tiling, transparency, transformed groups, text recoloring and export budget passed.');

for(const primitive of ['circle','triangle','diamond']){
  const s={...M.rectangle('primitive',100,100,100,100,'#00ff00'),kind:'primitive',primitive,detail:96,source:'data:image/png;base64,AAAA',tiles:[[0,0,.5,1,'#ffffff',1]]};
  const p=M.blank();p.layers=[s];M.validate(p);assert(M.hit(s,100,100));assert(!M.hit(s,149,51));
  assert.deepEqual(M.geometry(p).shapes[0].color,[0,255,0,255]);
}

const italicProject=M.blank();italicProject.layers=[{...text,italic:true}];
assert.equal(M.validate(italicProject).layers[0].italic,true);
assert.throws(()=>M.validate({...italicProject,layers:[{...text,italic:'true'}]}),/italic/);
assert.throws(()=>M.validate({...italicProject,layers:[{...M.rectangle('bad-italic'),italic:true}]}),/italic/);

assert.deepEqual(M.importBudget(398),{artwork:398,total:512,unused:114});
assert.deepEqual(M.importBudget(1),{artwork:1,total:8,unused:7});
assert.deepEqual(M.importBudget(512),{artwork:512,total:512,unused:0});
assert.deepEqual(M.importBudget(513),{artwork:513,total:1024,unused:511});
assert.deepEqual(M.importBudget(398,398),{artwork:398,total:398,unused:0});
assert.deepEqual(M.importBudget(2049,3000),{artwork:2049,total:3000,unused:951});
for(const [artwork,total] of [[0,null],[2049,null],[3001,3000],[398,397],[398,512.5],[398,3001],[1,4]])assert.equal(M.importBudget(artwork,total),null);
