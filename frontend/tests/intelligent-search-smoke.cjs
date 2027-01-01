/* Actual Chromium UI using explicit API-contract fixtures; not a relevance benchmark. */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright')
const assert=require('node:assert/strict')
const fs=require('node:fs/promises')
const base='http://127.0.0.1:'+(process.env.PORT||'19401')
const out=process.env.SCREENSHOTS||'/tmp/instamaps-search-ux-shots'
const now='2026-12-29T12:00:00Z'
const people=[{id:2,username:'alex.north',bio:'Снимаю горы'},{id:3,username:'anya.travels',bio:'Истории путешествий'}]
const image={id:'img',thumb_url:'/fixture.svg',preview_url:'/fixture.svg',full_url:'/fixture.svg',kind:'image'}
const video={...image,id:'video',kind:'video',duration_ms:23000,video_url:'/example.mp4'}
const posts=Array.from({length:25},(_,i)=>({id:i+1,title:i===0?'Горное озеро':i===1?'Видеопрогулка в горах':'Тестовый кадр '+i,description:'Синтетический тестовый кадр',status:'published',author:people[i%2],images:[i===1?video:image],location:{type:'Point',coordinates:[41.2,43.5]},place_name:'Домбай',category:'Природа',tags:['горы','путешествия'],likes_count:0,views:0,created_at:now}))
const album={id:5,owner_id:2,title:'Путешествие в горы',description:'Публичная подборка',visibility:'public',created_at:now,updated_at:now,posts_count:2}
async function fixture(page){
 const calls=[],urls=[]
 await page.route('**/*',async route=>{
  const u=new URL(route.request().url()),path=u.pathname,method=route.request().method()
  const respond=(body,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(body)})
  if(u.origin!==base)return route.abort()
  if(path==='/fixture.svg')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 400"><rect width="640" height="400" fill="#809caf"/><path d="M0 400L180 80 350 280 500 100 640 330V400Z" fill="#345a52"/><text x="20" y="376" fill="white" font-size="16">СИНТЕТИЧЕСКАЯ ИЛЛЮСТРАЦИЯ ДЛЯ ТЕСТА</text></svg>'})
  if(!path.startsWith('/api/'))return route.continue()
  if(path==='/api/v1/search'){
   urls.push(u.href);assert.equal(method,'POST');assert.equal(u.search,'');const body=route.request().postDataJSON();calls.push(body)
   if(body.q==='ошибка')return respond({detail:'Тестовая ошибка поиска'},503)
   if(body.q==='старый запрос')await new Promise(r=>setTimeout(r,850))
   let results=body.type==='posts'?posts:body.type==='users'?people:[album]
   if(body.q==='нет результатов')results=[]
   if(body.type==='posts'&&body.media)results=results.filter(p=>p.images.some(m=>m.kind===body.media))
   if(body.type==='posts'&&['горы','горры','новый запрос','поиск из шапки'].includes(body.q))results=results.slice(0,2)
   if(body.type==='posts'&&body.q==='старый запрос')results=results.slice(2,3)
   const offset=body.offset||0,limit=body.limit||20
   try{return await respond({type:body.type,results:results.slice(offset,offset+limit),total_count:results.length,has_more:offset+limit<results.length})}catch{return}
  }
  if(path==='/api/v1/posts')return respond({posts:posts.slice(0,4),total_count:4,total_pages:1})
  if(path==='/api/v1/albums/5')return respond({album,posts:posts.slice(0,2),has_more:false,next_cursor:null})
  if(path==='/api/v1/users/2')return respond(people[0])
  if(path==='/api/v1/users/2/social')return respond({followers_count:1,following_count:1,following_by_me:false})
  return respond({detail:'Неизвестный тестовый маршрут'},404)
 })
 return {calls,urls}
}
;(async()=>{
 await fs.mkdir(out,{recursive:true})
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM||'/usr/bin/chromium',headless:true,args:['--no-sandbox','--disable-dev-shm-usage','--enable-unsafe-swiftshader','--use-gl=angle','--use-angle=swiftshader']})
 const errors=[]
 const page=await browser.newPage({viewport:{width:1440,height:1000},colorScheme:'dark'});page.on('pageerror',e=>errors.push(String(e)));const f=await fixture(page)
 await page.goto(base+'/search?q=горы');await page.getByText('Горное озеро',{exact:true}).waitFor();assert.equal(new URL(page.url()).search,'');assert.equal(f.calls[0].q,'горы');assert.equal(await page.locator('.post-card').count(),2)
 const input=page.getByRole('searchbox',{name:'Поисковый запрос'})
 await input.fill('горры');await page.getByText('Горное озеро',{exact:true}).waitFor();assert.equal(f.calls.at(-1).q,'горры');assert.equal(new URL(page.url()).search,'')
 await page.screenshot({path:out+'/01-lexical-search.png',timeout:60000})
 await input.fill('старый запрос');await page.waitForTimeout(330);await input.fill('новый запрос');await page.getByText('Горное озеро',{exact:true}).waitFor();await page.waitForTimeout(900);assert.equal(await page.getByText('Тестовый кадр 2',{exact:true}).count(),0,'stale response prevented')
 await page.getByRole('button',{name:'Видео',exact:true}).click();await page.getByText('Видеопрогулка в горах',{exact:true}).waitFor();assert.equal(f.calls.at(-1).media,'video')
 await page.getByRole('combobox',{name:'Сортировка'}).selectOption('recent');await page.getByText('Видеопрогулка в горах',{exact:true}).waitFor();assert.equal(f.calls.at(-1).sort,'recent')
 await page.getByRole('button',{name:'Фильтры'}).click();await page.getByLabel('Теги',{exact:true}).fill('горы, путешествия');await page.getByLabel('Категория',{exact:true}).fill('Природа');await page.getByLabel('Дата от').fill('2026-01-01');await page.getByLabel('Дата до').fill('2026-12-31');await page.getByLabel(/Область на карте/).fill('41,43,42,44');await page.getByRole('button',{name:'Применить фильтры'}).click();await page.getByText('Видеопрогулка в горах',{exact:true}).waitFor();assert.deepEqual(f.calls.at(-1).bbox,[41,43,42,44]);assert.deepEqual(f.calls.at(-1).tags,['горы','путешествия']);assert.equal(f.calls.at(-1).from,'2026-01-01')
 await page.screenshot({path:out+'/02-search-filters.png',timeout:60000})
 const beforeInvalid=f.calls.length;await page.getByLabel(/Область на карте/).fill('180,0,10,5');await page.getByRole('button',{name:'Применить фильтры'}).click();await page.getByRole('alert').filter({hasText:'Проверьте границы'}).waitFor();assert.equal(f.calls.length,beforeInvalid)
 await page.getByRole('button',{name:'Люди',exact:true}).click();await page.getByRole('link',{name:/alex.north/}).waitFor();assert.equal(f.calls.at(-1).type,'users');assert.equal(f.calls.at(-1).media,undefined);assert.equal(f.calls.at(-1).bbox,undefined)
 await page.screenshot({path:out+'/03-search-people.png',timeout:60000})
 await page.getByRole('button',{name:'Альбомы',exact:true}).click();await page.getByRole('link',{name:/Путешествие в горы/}).waitFor();assert.equal(f.calls.at(-1).type,'albums');assert.equal(await page.getByRole('link',{name:/Путешествие в горы/}).getAttribute('href'),'/albums/5')
 await page.getByRole('link',{name:/Путешествие в горы/}).click();await page.getByRole('heading',{name:album.title,exact:true}).waitFor()
 await page.goto(base+'/feed');await page.getByRole('textbox',{name:'Поиск фотографий'}).fill('поиск из шапки');await page.getByRole('textbox',{name:'Поиск фотографий'}).press('Enter');await page.waitForURL(base+'/search');await page.getByText('Горное озеро',{exact:true}).waitFor();assert.equal(new URL(page.url()).search,'');assert.equal(f.calls.at(-1).q,'поиск из шапки')
 await input.fill('нет результатов');await page.getByText('Ничего не найдено',{exact:true}).waitFor();await page.getByRole('button',{name:'Очистить запрос'}).click();await page.waitForFunction(()=>document.querySelectorAll('.post-card').length===20)
 await page.getByRole('button',{name:'Показать ещё'}).click();await page.waitForFunction(()=>document.querySelectorAll('.post-card').length===25);assert.equal(f.calls.at(-1).offset,20)
 await input.fill('ошибка');await page.getByText('Тестовая ошибка поиска',{exact:true}).waitFor();await input.fill('горры');await page.getByText('Горное озеро',{exact:true}).waitFor()
 assert(f.urls.every(url=>new URL(url).search===''));assert.equal(await page.evaluate(()=>JSON.stringify({...localStorage,...sessionStorage}).includes('горры')),false)
 const mobile=await browser.newPage({viewport:{width:390,height:844},deviceScaleFactor:1,isMobile:true,hasTouch:true,colorScheme:'dark'});mobile.on('pageerror',e=>errors.push(String(e)));await fixture(mobile)
 await mobile.goto(base+'/search');await mobile.getByRole('searchbox',{name:'Поисковый запрос'}).fill('горры');await mobile.getByText('Горное озеро',{exact:true}).waitFor();await mobile.getByRole('button',{name:'Фильтры'}).click();assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false);await mobile.screenshot({path:out+'/04-smart-search-mobile.png',timeout:60000})
 assert.deepEqual(errors,[]);await browser.close();console.log('PASS smart search browser fixture: POST only, legacy/header handoff scrub, debounce/abort, ranked typed response, media/sort/filter validation, album route, paging/empty/error, mobile')
})().catch(e=>{console.error(e);process.exit(1)})
