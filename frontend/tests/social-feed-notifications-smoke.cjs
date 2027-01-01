/* Browser fixture exercising real API wire contract; no production backend implied. */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright')
const assert=require('node:assert/strict')
const fs=require('node:fs/promises')
const base='http://127.0.0.1:'+(process.env.PORT||'19399')
const out=process.env.SCREENSHOTS||'/tmp/instamaps-social-feed-shots'
const now='2026-12-29T12:00:00Z'
const me={id:1,username:'marina.maps',email:'fixture@example.invalid',bio:'Тестовый профиль'}
const actors=[{id:2,username:'alex.north',avatar_url:null},{id:3,username:'anya.travels',avatar_url:null}]
const image={id:'fixture-image',thumb_url:'/fixture.svg',preview_url:'/fixture.svg',full_url:'/fixture.svg'}
const posts=[{id:1,title:'Кадр автора из подписок',author:actors[0],status:'published',images:[image],location:{type:'Point',coordinates:[41.2,43.5]},description:'Синтетическая иллюстрация для теста',likes_count:1,views:2,created_at:now,tags:['горы']},{id:2,title:'Кадр другого автора',author:actors[1],status:'published',images:[image],location:{type:'Point',coordinates:[30.3,59.9]},likes_count:1,views:2,created_at:now,tags:[]}]
const userEvents=()=>Array.from({length:22},(_,i)=>({id:22-i,kind:['follow','like','comment'][i%3],actor:actors[i%2],post_id:i%3===0?null:1,comment_id:i%3===2?10:null,created_at:now,read_at:i>4?now:null}))
async function fixture(page){
 const events=userEvents();let logged=false,notificationCalls=0,followingCalls=0,markCalls=[],fail=false,followingDelay=false
 await page.route('**/*',async route=>{
  const u=new URL(route.request().url()),path=u.pathname,method=route.request().method(),authorized=route.request().headers().authorization==='Bearer fixture-token'
  const response=(body,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(body)})
  if(u.origin!==base)return route.abort()
  if(path==='/fixture.svg')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 400"><rect width="640" height="400" fill="#8d8fbf"/><path d="M0 400L180 80 350 280 500 100 640 330V400Z" fill="#305b53"/><text x="20" y="376" fill="white" font-size="16">СИНТЕТИЧЕСКАЯ ИЛЛЮСТРАЦИЯ ДЛЯ ТЕСТА</text></svg>'})
  if(!path.startsWith('/api/'))return route.continue()
  if(path==='/api/v1/auth/users/me')return authorized&&logged?response(me):response({detail:'Войдите'},401)
  if(path==='/api/v1/auth/login'){logged=true;return response({access_token:'fixture-token',user:me})}
  if(path==='/api/v1/posts'){
   const following=u.searchParams.get('following')==='true'
   if(following){followingCalls++;if(!authorized)return response({detail:'Войдите'},401);if(followingDelay)await new Promise(r=>setTimeout(r,700))}
   const selected=following?[posts[0]]:posts
   try{return await response({posts:selected,total_count:selected.length,total_pages:1})}catch{return}
  }
  if(path==='/api/v1/notifications'){
   notificationCalls++;if(!authorized)return response({detail:'Войдите'},401)
   if(fail)return response({detail:'Тестовая ошибка'},503)
   const before=Number(u.searchParams.get('before')||Infinity),limit=Number(u.searchParams.get('limit')||20),matching=events.filter(e=>e.id<before)
   return response({notifications:matching.slice(0,limit),has_more:matching.length>limit,unread_count:events.filter(e=>!e.read_at).length})
  }
  if(path==='/api/v1/notifications/read'&&method==='POST'){
   if(!authorized)return response({detail:'Войдите'},401)
   const payload=route.request().postDataJSON();markCalls.push(payload)
   let marked=0;for(const e of events)if(!e.read_at&&(payload.through_id===undefined||e.id<=payload.through_id)){e.read_at=now;marked++}
   return response({marked_count:marked,unread_count:events.filter(e=>!e.read_at).length})
  }
  if(path.match(/^\/api\/v1\/users\/\d+\/social$/))return response({followers_count:1,following_count:1,following_by_me:true})
  if(path.match(/^\/api\/v1\/users\/\d+$/))return response(actors.find(a=>String(a.id)===path.split('/').pop())||me)
  if(path.match(/^\/api\/v1\/posts\/\d+$/))return response(posts.find(p=>String(p.id)===path.split('/').pop())||posts[0])
  if(path.match(/\/comments$/))return response([])
  if(path.includes('/messages')||path.includes('/conversations'))return response({conversations:[],unread_count:0,has_more:false})
  return response({detail:'Неизвестный тестовый маршрут'},404)
 })
 return {get calls(){return notificationCalls},get followingCalls(){return followingCalls},get markCalls(){return markCalls},set fail(v){fail=v},set followingDelay(v){followingDelay=v}}
}
;(async()=>{
 await fs.mkdir(out,{recursive:true})
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM||'/usr/bin/chromium',headless:true,args:['--no-sandbox','--disable-dev-shm-usage','--enable-unsafe-swiftshader','--use-gl=angle','--use-angle=swiftshader']})
 const errors=[]
 const page=await browser.newPage({viewport:{width:1440,height:1000},colorScheme:'dark'})
 page.on('pageerror',e=>errors.push(String(e)));const f=await fixture(page)
 await page.goto(base+'/feed?following=true');await page.getByText('Ваша лента подписок',{exact:true}).waitFor();assert.equal(f.followingCalls,0);assert.equal(f.calls,0);assert.equal(await page.locator('.post-card').count(),0)
 await page.locator('.state-panel').getByRole('link',{name:'Войти'}).click();await page.getByLabel('Эл. почта').fill(me.email);await page.getByLabel('Пароль',{exact:true}).fill('password');await page.getByRole('button',{name:'Войти',exact:true}).click()
 await page.getByRole('heading',{name:'Подписки',exact:true}).waitFor();await page.getByText(posts[0].title,{exact:true}).waitFor();assert.equal(await page.locator('.post-card').count(),1);assert(f.followingCalls>0)
 await page.getByRole('button',{name:'Все',exact:true}).click();await page.getByText(posts[1].title,{exact:true}).waitFor();assert.equal(await page.locator('.post-card').count(),2)
 f.followingDelay=true;await page.getByRole('button',{name:'Подписки',exact:true}).click();await page.getByRole('heading',{name:'Подписки',exact:true}).waitFor();assert.equal(await page.getByText(posts[1].title,{exact:true}).count(),0,'no stale old feed')
 await page.getByRole('button',{name:'Все',exact:true}).click();await page.getByText(posts[1].title,{exact:true}).waitFor();await page.waitForTimeout(800);assert.equal(await page.locator('.post-card').count(),2,'late response ignored')
 f.followingDelay=false;await page.getByRole('button',{name:'Подписки',exact:true}).click();await page.getByText(posts[0].title,{exact:true}).waitFor()
 await page.screenshot({path:out+'/01-following-feed.png',timeout:60000})
 await page.getByRole('link',{name:'Уведомления, непрочитанных 5'}).click();await page.getByRole('heading',{name:'Уведомления.'}).waitFor();await page.locator('.notification-row').first().waitFor();assert.equal(await page.locator('.notification-row').count(),20);assert.equal(await page.locator('.notification-row.unread').count(),5)
 assert.equal(await page.locator('.notification-content').nth(0).getAttribute('href'),'/profile/2');assert.equal(await page.locator('.notification-content').nth(1).getAttribute('href'),'/post/1');assert.equal(await page.locator('.notification-content').nth(2).getAttribute('href'),'/post/1#comments')
 await page.screenshot({path:out+'/02-notifications-desktop.png',timeout:60000})
 await page.getByRole('button',{name:'Показать ещё'}).click();await page.waitForFunction(()=>document.querySelectorAll('.notification-row').length===22)
 await page.locator('.notification-row.unread').nth(2).getByRole('button',{name:/Прочитать это и более ранние/}).click();await page.getByText('Непрочитанных: 2',{exact:true}).waitFor();assert.deepEqual(f.markCalls[0],{through_id:20})
 await page.getByRole('button',{name:'Прочитать все'}).click();await page.getByText('Все уведомления прочитаны',{exact:true}).waitFor();assert.equal(await page.locator('.notification-row.unread').count(),0);assert.deepEqual(f.markCalls[1],{})
 f.fail=true;await page.getByRole('button',{name:'Обновить'}).click();await page.getByRole('alert').filter({hasText:'Тестовая ошибка'}).waitFor();assert.equal(await page.locator('.notification-row').count(),22);f.fail=false;await page.getByRole('button',{name:'Повторить'}).click();await page.waitForFunction(()=>document.querySelectorAll('.notification-row').length===20)
 // Simulate visibility transitions and fast-forward timers, not external network.
 if(page.clock)await page.clock.install();
 await page.evaluate(()=>{Object.defineProperty(document,'visibilityState',{configurable:true,value:'hidden'});document.dispatchEvent(new Event('visibilitychange'))});const calls=f.calls
 if(page.clock){await page.clock.fastForward(31000)}else await page.waitForTimeout(100)
 assert.equal(f.calls,calls,'no hidden-page polling')
 await page.evaluate(()=>{Object.defineProperty(document,'visibilityState',{configurable:true,value:'visible'});document.dispatchEvent(new Event('visibilitychange'))});for(let i=0;i<100&&f.calls===calls;i++)await new Promise(r=>setTimeout(r,20));assert(f.calls>calls,'visible transition refreshes');await page.waitForFunction(()=>!Array.from(document.querySelectorAll('button')).find(b=>b.textContent.includes('Обновить'))?.disabled);if(page.clock){const refreshed=f.calls;await page.clock.fastForward(31000);for(let i=0;i<100&&f.calls===refreshed;i++)await new Promise(r=>setTimeout(r,20));assert(f.calls>refreshed,'visible authorized timer polls')}
 await page.locator('.sidebar').getByRole('button',{name:'Выйти'}).click();await page.getByRole('heading',{name:/Творчество/}).waitFor();assert.equal(await page.locator('.notification-row').count(),0);assert.equal(await page.locator('.notification-bell').count(),0)
 const loggedOutCalls=f.calls;await page.goto(base+'/notifications');await page.getByRole('heading',{name:'С возвращением!'}).waitFor();assert.equal(f.calls,loggedOutCalls)
 const mobile=await browser.newPage({viewport:{width:390,height:844},deviceScaleFactor:1,isMobile:true,hasTouch:true,colorScheme:'dark'});mobile.on('pageerror',e=>errors.push(String(e)));await fixture(mobile)
 await mobile.goto(base+'/notifications');await mobile.getByLabel('Эл. почта').fill(me.email);await mobile.getByLabel('Пароль',{exact:true}).fill('password');await mobile.getByRole('button',{name:'Войти',exact:true}).click();await mobile.locator('.notification-row').first().waitFor()
 assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false);await mobile.screenshot({path:out+'/03-notifications-mobile.png',timeout:60000})
 assert.deepEqual(errors,[]);await browser.close();console.log('PASS following feed and notifications browser fixture: authentication, stale request cancellation, private API paging/read cutoff/read all, retry, visibility/logout, desktop/mobile')
})().catch(e=>{console.error(e);process.exit(1)})
