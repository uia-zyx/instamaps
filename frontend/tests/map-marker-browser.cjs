/*
 * Optional real Chromium/MapLibre acceptance. No public tile traffic.
 * Build with VITE_MAP_STYLE_URL=/map-performance-style.json before running.
 * REST response and tiles are strictly synthetic local fixtures.
 *
 * PORT=19269 PLAYWRIGHT_MODULE=/path/to/playwright CHROMIUM=/path/to/chromium
 * node tests/map-marker-browser.cjs
 */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright')
const assert=require('node:assert/strict')
const zlib=require('node:zlib')
const base='http://127.0.0.1:'+(process.env.PORT||'19269')
const now='2026-12-29T12:00:00Z'
const rows=Array.from({length:200},(_,i)=>({id:i+1,title:'Fixture photo '+(i+1),description:'Synthetic',status:'published',images:[{id:'p'+i,thumb_url:'/fixture-photo/'+(i+1)+'.svg',preview_url:'/fixture-photo/'+(i+1)+'.svg',full_url:'/fixture-photo/'+(i+1)+'.svg'}],author:{id:1,username:'fixture'},location:{type:'Point',coordinates:[35+(i%20)*.012,48+Math.floor(i/20)*.012]},place_name:'Local fixture',views:0,likes_count:0,comments:[],created_at:now}))
function crc32(buf){let c=0xffffffff;for(const byte of buf){c^=byte;for(let i=0;i<8;i++)c=(c>>>1)^((c&1)?0xedb88320:0)}return(c^0xffffffff)>>>0}
function chunk(type,data){const header=Buffer.alloc(8);header.writeUInt32BE(data.length);header.write(type,4);const crc=Buffer.alloc(4);crc.writeUInt32BE(crc32(Buffer.concat([Buffer.from(type),data])));return Buffer.concat([header,data,crc])}
// Deterministic local PNG grid tile; it contains no geographic claims/data.
const ihdr=Buffer.alloc(13);ihdr.writeUInt32BE(256,0);ihdr.writeUInt32BE(256,4);ihdr[8]=8;ihdr[9]=2
const rgba=Buffer.alloc(256*(1+256*3));for(let y=0;y<256;y++)for(let x=0;x<256;x++){const off=y*(1+256*3)+1+x*3;const grid=x%32===0||y%32===0;rgba[off]=grid?170:220;rgba[off+1]=grid?190:231;rgba[off+2]=grid?178:223}
const tilePng=Buffer.concat([Buffer.from([137,80,78,71,13,10,26,10]),chunk('IHDR',ihdr),chunk('IDAT',zlib.deflateSync(rgba)),chunk('IEND',Buffer.alloc(0))])
const style={version:8,sources:{fixture:{type:'raster',tiles:[base+'/tile-fixture/{z}/{x}/{y}.png'],tileSize:256,maxzoom:19,attribution:'Synthetic local test grid'}},layers:[{id:'background',type:'background',paint:{'background-color':'#dce7dc'}},{id:'raster',type:'raster',source:'fixture'}]}
async function fixture(page,mode='ok'){
 let failed=0,passed=0,styleReads=0,failNext=false,external=0
 await page.route('**/*',async route=>{
  const u=new URL(route.request().url()),path=u.pathname
  if(u.origin!==base){external++;return route.abort()}
  if(path==='/map-performance-style.json'){styleReads++;return route.fulfill({contentType:'application/json',body:JSON.stringify(style)})}
  if(path.startsWith('/tile-fixture/')){
   if(mode==='all-fail'||(mode==='initial-partial'&&failed===0)||failNext){failed++;failNext=false;return route.fulfill({status:503,body:'Intentional local fixture failure'})}
   passed++;return route.fulfill({contentType:'image/png',body:tilePng})
  }
  if(path.startsWith('/fixture-photo/'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" fill="#627e93"/><circle cx="32" cy="32" r="13" fill="#efb482"/></svg>'})
  if(path==='/api/v1/posts'){const start=Number(u.searchParams.get('offset'))||0,limit=Number(u.searchParams.get('limit'))||100;return route.fulfill({contentType:'application/json',body:JSON.stringify({posts:rows.slice(start,start+limit),total_count:rows.length,total_pages:Math.ceil(rows.length/limit)})})}
  if(path.startsWith('/api/'))return route.fulfill({status:404,contentType:'application/json',body:'{"detail":"fixture"}'})
  return route.continue()
 })
 return {failNext:()=>{failNext=true},counts:()=>({failed,passed,styleReads,external})}
}
const pinSelector='.map-canvas .map-pin.maplibregl-marker'
async function expectPins(page,n){
 await page.waitForFunction(({selector,n})=>document.querySelectorAll(selector).length===n,{selector:pinSelector,n},{timeout:20000})
 await page.waitForFunction(()=>!Array.from(document.querySelectorAll('.map-info')).some(el=>el.textContent.includes('Загружаем карту')),{},{timeout:20000})
 assert.equal(await page.locator('.offline-grid').count(),0)
}
async function captureIdentity(page){
 await page.evaluate(selector=>{
  window.__pinOriginal=new Map([...document.querySelectorAll(selector)].map(el=>[el.getAttribute('aria-label'),{el,image:el.querySelector('img')}]))
  window.__pinMutations={created:0,removed:0}
  window.__pinObserver?.disconnect()
  const count=node=>node.nodeType===1?(node.matches(selector)?1:0)+node.querySelectorAll(selector).length:0
  window.__pinObserver=new MutationObserver(records=>{for(const r of records){for(const node of r.addedNodes)window.__pinMutations.created+=count(node);for(const node of r.removedNodes){if(node.nodeType===1){const matches=node.matches('.map-pin.maplibregl-marker')?1:0;window.__pinMutations.removed+=matches+node.querySelectorAll('.map-pin.maplibregl-marker').length}}}})
  window.__pinObserver.observe(document.querySelector('.map-canvas'),{subtree:true,childList:true})
 },pinSelector)
}
async function measure(page,expected){
 const result=await page.evaluate(selector=>{
  let retained=0,sameImages=0
  for(const el of document.querySelectorAll(selector)){const prior=window.__pinOriginal.get(el.getAttribute('aria-label'));if(prior?.el===el){retained++;if(prior.image===el.querySelector('img'))sameImages++}}
  return {retained,sameImages,...window.__pinMutations}
 },pinSelector)
 assert.deepEqual(result,{retained:expected,sameImages:expected,created:0,removed:0})
 return result
}
;(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM||'/usr/bin/chromium',headless:true,args:['--no-sandbox','--disable-dev-shm-usage','--enable-unsafe-swiftshader','--use-gl=angle','--use-angle=swiftshader']})
 try{
  const page=await browser.newPage({viewport:{width:1440,height:1000}})
  const state=await fixture(page)
  await page.goto(base+'/map')
  const webgl=await page.evaluate(()=>{const canvas=document.createElement('canvas');const gl=canvas.getContext('webgl2');if(!gl)return false;gl.getExtension('WEBGL_lose_context')?.loseContext();return true})
  if(!webgl){console.log('SKIP real MapLibre marker browser test: software Chromium WebGL2 unavailable');return}
  await expectPins(page,100)
  assert.ok(state.counts().styleReads===1&&state.counts().passed>0,'must use actual local style/tile fixture')
  await captureIdentity(page)
  state.failNext()
  for(let i=0;i<20;i++){await page.locator('.map-result-button').nth(i).click();await page.locator(pinSelector+'.selected[aria-label="Fixture photo '+(i+1)+'"]').waitFor()}
  await page.getByText('Часть подложки недоступна. Остальная карта сохранена.',{exact:true}).waitFor({timeout:20000})
  const first=await measure(page,100);assert.ok(state.counts().failed>=1)
  await page.getByRole('button',{name:'Показать ещё',exact:true}).click()
  await expectPins(page,200)
  await captureIdentity(page)
  for(let i=100;i<120;i++){await page.locator('.map-result-button').nth(i).click();await page.locator(pinSelector+'.selected[aria-label="Fixture photo '+(i+1)+'"]').waitFor()}
  const second=await measure(page,200)
  assert.equal(state.counts().external,0,'no public tile traffic')
  console.log(JSON.stringify({actualBrowserMarkers:{100:first,200:second},tileRequests:state.counts()}))
  await page.close()
  const partial=await browser.newPage({viewport:{width:1440,height:1000}})
  const partialState=await fixture(partial,'initial-partial');await partial.goto(base+'/map');await expectPins(partial,100)
  assert.equal(partialState.counts().failed,1);assert.ok(partialState.counts().passed>0);assert.equal(partialState.counts().external,0)
  await partial.close()
  const unavailable=await browser.newPage({viewport:{width:1440,height:1000}})
  const unavailableState=await fixture(unavailable,'all-fail');await unavailable.goto(base+'/map')
  await unavailable.locator('.offline-grid').waitFor({timeout:20000});assert.ok(unavailableState.counts().failed>0);assert.equal(unavailableState.counts().passed,0)
  assert.equal(unavailableState.counts().external,0)
  console.log('PASS real Chromium/MapLibre local tiles: 100/200 stable DOM+image handles, partial startup and runtime tile failures preserve coverage, all-failed initial tiles use grid')
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exit(1)})
