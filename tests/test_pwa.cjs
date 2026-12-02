// Service worker routing tests without the real companion or browser.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
(async () => {
  const handlers = {}, writes = [], deleted = [];
  const fallback = {offline:true};
  let online = true, claimed = false, skipped = false;
  const context = {
    URL, Response,
    self:{location:{origin:'http://127.0.0.1:8765'},addEventListener:(type,fn)=>handlers[type]=fn,
      skipWaiting:async()=>{skipped=true;},clients:{claim:async()=>{claimed=true;}}},
    caches:{open:async()=>({addAll:async paths=>writes.push(...paths)}),
      keys:async()=>['apex-offline-v0','apex-offline-v1','apex-offline-v2','apex-offline-v3','apex-offline-v4','another-app'],
      delete:async key=>{deleted.push(key);},match:async key=>key==='/offline.html'?fallback:{asset:true}},
    fetch:async request=>{if(!online)throw Error('helper stopped');return {network:true,request};},
  };
  vm.runInNewContext(fs.readFileSync('tuning_companion/ui/sw.js','utf8'),context);
  let pending;
  handlers.install({waitUntil:promise=>pending=promise}); await pending;
  assert.ok(skipped); assert.ok(writes.includes('/offline.html'));
  assert.ok(!writes.some(path=>path.startsWith('/api/')||path==='/'||path==='/advanced'));
  handlers.activate({waitUntil:promise=>pending=promise}); await pending;
  assert.deepEqual(deleted,['apex-offline-v0','apex-offline-v1','apex-offline-v2','apex-offline-v3','apex-offline-v4']); assert.ok(claimed);
  async function request(path, method='GET', mode='cors') {
    let intercepted = false, response;
    handlers.fetch({request:{url:new URL(path,context.self.location.origin).href,method,mode},
      respondWith:promise=>{intercepted=true;response=promise;}});
    return {intercepted,response:await response};
  }
  assert.equal((await request('/','GET','navigate')).response.network,true);
  online=false;
  assert.equal((await request('/','GET','navigate')).response,fallback);
  assert.equal((await request('/advanced','GET','navigate')).response,fallback);
  assert.equal((await request('/pwa.css')).response.asset,true);
  for (const path of ['/api/state','/api/macro','/api/config','/scans/test.png','/exports/test.txt','/drive.js']) {
    assert.equal((await request(path)).intercepted,false,path);
  }
  for (const path of ['/api/macro/apply','/api/macro/scan','/api/profiles','/']) {
    assert.equal((await request(path,'POST')).intercepted,false,path);
  }
  assert.equal((await request('https://example.com/','GET','navigate')).intercepted,false);
  assert.equal((await request('/exports/test.txt','GET','navigate')).intercepted,false);
  online=true;
  assert.equal((await request('/advanced','GET','navigate')).response.network,true);
  console.log('PASS: PWA offline recovery, cache ownership, and network-only game data/actions.');
})().catch(error=>{console.error(error);process.exit(1);});
