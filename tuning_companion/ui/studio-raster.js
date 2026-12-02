'use strict';
window.StudioRaster=(() => {
  const canvas=(w,h)=>{const c=document.createElement('canvas');c.width=w;c.height=h;return c;};
  function convert(source,detail){
    const ratio=source.height/source.width,w=Math.max(1,Math.round(detail*Math.min(1,1/ratio))),h=Math.max(1,Math.round(detail*Math.min(1,ratio)));
    const c=canvas(w,h),ctx=c.getContext('2d',{willReadFrequently:true});ctx.drawImage(source,0,0,w,h);
    return window.StudioModel.tilesFromPixels(ctx.getImageData(0,0,w,h).data,w,h);
  }
  async function text(layer){
    const font=layer.font==='PP Mondwest'?'VT323':layer.font;
    const weight=font==='VT323'?400:700;
    const family=layer.font==='monospace'?'monospace':JSON.stringify(layer.font);
    const style=layer.italic?'italic':'normal';
    await document.fonts.load(`${style} ${weight} 96px ${family}`,layer.text);
    const c=canvas(512,128),ctx=c.getContext('2d');
    ctx.font=`${style} ${weight} 96px ${family}`;const measured=ctx.measureText(layer.text).width;
    const size=Math.min(96,480/Math.max(1,measured)*96);ctx.font=`${style} ${weight} ${size}px ${family}`;
    ctx.fillStyle='#ffffff';ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillText(layer.text,256,64);
    const pixels=ctx.getImageData(0,0,512,128).data;let left=512,right=0,top=128,bottom=0;
    for(let y=0;y<128;y++)for(let x=0;x<512;x++)if(pixels[(y*512+x)*4+3]){left=Math.min(left,x);right=Math.max(right,x+1);top=Math.min(top,y);bottom=Math.max(bottom,y+1);}
    if(right<=left||bottom<=top)throw Error('This text has no visible glyphs. Try another typeface.');
    const cropped=canvas(right-left,bottom-top);cropped.getContext('2d').drawImage(c,left,top,right-left,bottom-top,0,0,right-left,bottom-top);
    return {...layer,source:cropped.toDataURL('image/png'),tiles:convert(cropped,layer.detail)};
  }
  function primitive(layer){
    const c=canvas(256,256),ctx=c.getContext('2d');ctx.fillStyle='#ffffff';ctx.beginPath();
    if(layer.primitive==='circle')ctx.ellipse(128,128,128,128,0,0,Math.PI*2);
    else if(layer.primitive==='triangle'){ctx.moveTo(128,0);ctx.lineTo(256,256);ctx.lineTo(0,256);}
    else if(layer.primitive==='diamond'){ctx.moveTo(128,0);ctx.lineTo(256,128);ctx.lineTo(128,256);ctx.lineTo(0,128);}
    else throw Error('Unknown primitive.');
    ctx.closePath();ctx.fill();return {...layer,source:c.toDataURL('image/png'),tiles:convert(c,layer.detail)};
  }
  async function load(source){const image=new Image();image.src=source;await image.decode();return image;}
  async function artwork(file){
    if(!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size>10*1024*1024)throw Error('Choose a PNG, JPEG or WebP image up to 10 MB.');
    const bitmap=await createImageBitmap(file);
    try{
      if(bitmap.width*bitmap.height>32000000)throw Error('Image exceeds 32 megapixels. Resize it first.');
      const scale=Math.min(1,512/Math.max(bitmap.width,bitmap.height)),c=canvas(Math.max(1,Math.round(bitmap.width*scale)),Math.max(1,Math.round(bitmap.height*scale)));
      c.getContext('2d').drawImage(bitmap,0,0,c.width,c.height);
      return {source:c.toDataURL('image/png'),tiles:convert(c,96),ratio:c.height/c.width};
    }finally{bitmap.close();}
  }
  async function detail(layer){return layer.kind==='primitive'?primitive(layer):layer.kind==='text'?text(layer):{...layer,tiles:convert(await load(layer.source),layer.detail)};}
  return {text,artwork,detail,primitive};
})();
