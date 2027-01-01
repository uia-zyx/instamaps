/*
 * Browser-only fixture smoke. Uses explicitly synthetic API/photo fixtures; does
 * not substitute for the real Docker integration suite at repository root.
 * PLAYWRIGHT_MODULE=path/to/playwright optionally uses a preinstalled tool.
 */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright')
const fs=require('node:fs/promises')
const assert=require('node:assert/strict')
const port=process.env.PORT||'19347'
const out=process.env.SCREENSHOTS||'/tmp/instamaps-photo-fixtures'
const base='http://127.0.0.1:'+port
const now='2026-12-29T12:00:00Z'
const fixtureUser={id:1,username:'marina.maps',email:'fixture@example.invalid',bio:'Снимаю тихие места, много гуляю и коллекционирую истории.',created_at:now}
const profiles=[fixtureUser,{id:2,username:'alex.north',bio:'Фотографии путешествий',created_at:now},{id:3,username:'anya.travels',created_at:now}]
const landscapes=[
 {title:'Там, где горы встречают небо',desc:'Утро над долиной. Тишина и первые лучи солнца.',place:'Домбай',category:'Природа',tags:['горы','путешествия','рассвет'],coords:[41.624,43.289],colors:['#b8c5bf','#738f8a','#456e64','#244d42']},
 {title:'Утро на набережной',desc:'Город просыпается вместе с водой.',place:'Санкт-Петербург',category:'Город',tags:['город','вода'],coords:[30.335,59.934],colors:['#d4c5b1','#98948c','#6d8d85','#3c5a58']},
 {title:'Тропинка в конец осени',desc:'Ещё один поворот и кажется, что лес не заканчивается.',place:'Карелия',category:'Природа',tags:['лес','осень'],coords:[32.53,61.78],colors:['#d5bb91','#a79c5b','#657c50','#324d43']},
 {title:'Озеро в тумане',desc:'Холодное тихое утро.',place:'Байкал',category:'Пейзаж',tags:['вода','путешествия'],coords:[108.2,53.42],colors:['#b8c6ce','#819baf','#678a90','#465968']},
]
let following=false,bookmarks=new Set();
let currentUser={...fixtureUser},logged=false,posts=landscapes.map((item,i)=>({id:i+1,title:item.title,description:item.desc,status:'published',images:[{id:'image-'+(i+1),thumb_url:'/fixture-photo/'+(i+1)+'.svg',preview_url:'/fixture-photo/'+(i+1)+'.svg',full_url:'/fixture-photo/'+(i+1)+'.svg'}],author:profiles[i===2?2:i===1?1:0],location:{type:'Point',coordinates:item.coords},place_name:item.place,views:100+i*23,likes_count:12+i*4,liked_by_me:false,category:item.category,tags:item.tags,comments:i===0?[{id:1,userId:2,user:'alex.north',text:'Какой спокойный кадр!',createdAt:now}]:[],created_at:now}))
posts[0].images.push({id:'extra-image',thumb_url:'/fixture-photo/2.svg',preview_url:'/fixture-photo/2.svg',full_url:'/fixture-photo/2.svg'})
function svg(i){const c=(landscapes[i-1]||landscapes[0]).colors;return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 480"><defs><linearGradient id="sky" x2="0" y2="1"><stop stop-color="${c[0]}"/><stop offset="1" stop-color="#f0ddba"/></linearGradient><linearGradient id="water" x2=".8" y2="1"><stop stop-color="${c[1]}"/><stop offset="1" stop-color="${c[3]}"/></linearGradient></defs><rect width="640" height="480" fill="url(#sky)"/><circle cx="${400+i*23}" cy="95" r="44" fill="#f3deb1" opacity=".8"/><path d="M0 235 95 120 140 166 225 48 350 188 465 90 640 240V480H0Z" fill="${c[1]}"/><path d="M105 122l32 48 91-120 36 42-38-11-33 42-17-2-29 48zM397 145l68-55 54 70-56-42-25 34z" fill="#dddcd0" opacity=".7"/><path d="M0 270 109 211 205 271 305 184 440 243 525 197 640 254V480H0Z" fill="${c[2]}"/><path d="M0 291 120 301 235 285 364 251 458 276 640 297V480H0Z" fill="url(#water)"/>${Array.from({length:25},(_,j)=>{const x=(j*97+i*31)%640;const y=315+((j*37)%120);const h=22+(j*13)%31;return `<path d="M${x} ${y-h}l-${h*.32} ${h}h${h*.64}z" fill="${c[3]}" opacity=".88"/>`}).join('')}<path d="M0 433q150-58 300-35t340 0v82H0z" fill="${c[3]}" opacity=".8"/><text x="12" y="468" font-family="sans-serif" font-size="12" fill="#fff" opacity=".9">СИНТЕТИЧЕСКАЯ ИЛЛЮСТРАЦИЯ ДЛЯ ТЕСТА</text></svg>`;}
async function fixture(page){
 await page.route('**/*',async route=>{
  const url=new URL(route.request().url()),path=url.pathname,method=route.request().method()
  const respond=(obj,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(obj)})
  if(url.origin!==base)return route.abort()
  if(path.startsWith('/fixture-photo/'))return route.fulfill({status:200,contentType:'image/svg+xml',body:svg(Number(path.split('/').pop().split('.')[0]))})
  if(!path.startsWith('/api/'))return route.continue()
  if(path==='/api/v1/auth/users/me')return logged?respond(currentUser):respond({detail:'Войдите'},401)
  if(path==='/api/v1/auth/login'||path==='/api/v1/auth/register'){logged=true;return respond({access_token:'test-token',token_type:'bearer',user:currentUser})}
  if(path==='/api/v1/users/me'&&method==='PATCH'){currentUser={...currentUser,...route.request().postDataJSON()};return respond(currentUser)}
  if(path==='/api/v1/media'&&method==='POST')return respond({id:'uploaded-'+Date.now(),thumb_url:'/fixture-photo/1.svg',preview_url:'/fixture-photo/1.svg',full_url:'/fixture-photo/1.svg'},201)
  if(path.match(/^\/api\/v1\/users\/\d+\/(social|follow|followers|following)$/)){
   if(path.endsWith('/followers')||path.endsWith('/following'))return respond({users:[profiles[1]],has_more:false,next_cursor:null});
   if(path.endsWith('/follow'))following=method==='POST';
   return respond({followers_count:following?9:8,following_count:3,following_by_me:following})
  }
  if(path==='/api/v1/users/me/bookmarks'){const saved=posts.filter(p=>bookmarks.has(p.id));return respond({posts:saved,total_count:saved.length,total_pages:saved.length?1:0})}
  const book=path.match(/^\/api\/v1\/posts\/(\d+)\/bookmark$/);
  if(book){const id=Number(book[1]);if(method==='POST')bookmarks.add(id);else if(method==='DELETE')bookmarks.delete(id);const p=posts.find(p=>p.id===id);if(p)p.bookmarked_by_me=bookmarks.has(id);return respond({bookmarked_by_me:bookmarks.has(id)})}
  const cm=path.match(/^\/api\/v1\/posts\/(\d+)\/comments\/(\d+)$/);
  if(cm){const p=posts.find(p=>p.id===Number(cm[1]));const c=p.comments.find(c=>String(c.id)===cm[2]);if(!c)return respond({detail:'Не найден'},404);if(method==='PATCH'){c.text=route.request().postDataJSON().text;c.editedAt=now;return respond(c)}if(method==='DELETE'){p.comments=p.comments.filter(x=>x!==c);return route.fulfill({status:204,body:''})}}
  if(path.match(/^\/api\/v1\/users\/\d+$/))return respond(profiles.find(p=>p.id===Number(path.split('/').pop()))||currentUser)
  if(path==='/api/v1/search'&&method==='POST'){const body=route.request().postDataJSON();const q=(body.q||'').toLowerCase();const found=posts.filter(p=>p.status==='published'&&(!q||[p.title,p.description,p.place_name,...p.tags].join(' ').toLowerCase().includes(q)));const offset=body.offset||0,limit=body.limit||20;return respond({type:body.type,results:body.type==='posts'?found.slice(offset,offset+limit):[],total_count:body.type==='posts'?found.length:0,has_more:body.type==='posts'&&offset+limit<found.length})}
  if(path==='/api/v1/posts'){
   if(method==='POST'){
    const p={...route.request().postDataJSON(),id:Math.max(...posts.map(p=>p.id))+1,author:currentUser,images:[{id:'uploaded',preview_url:'/fixture-photo/1.svg',thumb_url:'/fixture-photo/1.svg',full_url:'/fixture-photo/1.svg'}],comments:[],likes_count:0,views:0,created_at:now};posts.unshift(p);return respond(p,201)
   }
   const q=(url.searchParams.get('title')||'').toLowerCase(),author=url.searchParams.get('author_id'),status=url.searchParams.get('status')||'published'
   const matched=posts.filter(p=>p.status===status&&(!author||String(p.author.id)===author)&&(!q||[p.title,p.description,p.place_name,...p.tags].join(' ').toLowerCase().includes(q)))
   return respond({posts:matched,total_count:matched.length,total_pages:matched.length?1:0})
  }
  const m=path.match(/^\/api\/v1\/posts\/(\d+)(?:\/(comments|like))?$/)
  if(m){const post=posts.find(p=>p.id===Number(m[1]));if(!post)return respond({detail:'Не найден'},404)
   if(m[2]==='like'){post.liked_by_me=method==='POST';post.likes_count+=method==='POST'?1:-1;return respond({liked_by_me:post.liked_by_me,likes_count:post.likes_count})}
   if(m[2]==='comments'){if(method==='POST'){const c={id:Date.now(),userId:1,user:currentUser.username,text:route.request().postDataJSON().text,createdAt:now};post.comments.push(c);return respond(c,201)}return respond(post.comments)}
   if(method==='PATCH'){Object.assign(post,route.request().postDataJSON());return respond(post)}
   return respond(post)
  }
  return respond({detail:'Неподдерживаемый тестовый маршрут'},404)
 })
}
;(async()=>{
 await fs.mkdir(out,{recursive:true})
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM||'/usr/bin/chromium',headless:true,args:['--no-sandbox','--disable-dev-shm-usage','--enable-unsafe-swiftshader','--use-gl=angle','--use-angle=swiftshader']})
 const errors=[]
 const page=await browser.newPage({viewport:{width:1440,height:1000},colorScheme:'dark'})
 page.on('pageerror',e=>errors.push(String(e)))
 await fixture(page)
 const shot=async(name)=>{await page.screenshot({path:out+'/'+name+'.png',fullPage:true,timeout:60000});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false,'horizontal overflow '+name)}
 await page.goto(base+'/feed');await page.getByText('Последние кадры').waitFor();await page.getByText(landscapes[0].title,{exact:true}).waitFor();assert.equal(await page.evaluate(()=>document.documentElement.dataset.theme),'dark');assert.equal(await page.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue('--liquid-frost-edge').trim()),'#1c1d21');await shot('01-feed-desktop-fixture')
 await page.keyboard.press('Tab');assert.equal(await page.locator('.skip-link').evaluate(el=>document.activeElement===el),true,'skip link keyboard focus');await page.keyboard.press('Enter');assert.equal(await page.locator('main#content').evaluate(el=>document.activeElement===el),true,'skip link activates main')
 await page.locator('.photo-post-card').nth(2).locator('.post-image').scrollIntoViewIfNeeded();const previousScroll=await page.evaluate(()=>window.scrollY);assert(previousScroll>200);await page.locator('.photo-post-card').nth(2).locator('.post-image').click();await page.getByRole('heading',{name:landscapes[2].title}).waitFor();await page.goBack();await page.locator('.photo-post-card').nth(2).waitFor();await page.waitForTimeout(300);await page.waitForFunction(value=>Math.abs(window.scrollY-value)<250,previousScroll,{timeout:5000})
 await page.locator('.photo-post-card').first().getByRole('link',{name:'Комментарии'}).click();await page.locator('#comments').waitFor();await page.waitForFunction(()=>document.activeElement===document.getElementById('comments'));assert.equal(await page.evaluate(()=>location.hash),'#comments')
 await page.getByRole('button',{name:'Открыть фотографию на весь экран'}).click();await page.locator('dialog[open]').waitFor();assert.equal(await page.locator('dialog[open] [role=status]').textContent(),'1 / 2');await page.keyboard.press('ArrowRight');assert.equal(await page.locator('dialog[open] [role=status]').textContent(),'2 / 2');await page.getByRole('button',{name:'Увеличить 2×'}).click();assert.equal(await page.locator('.viewer-body.zoomed').count(),1);await page.screenshot({path:out+'/14-photo-viewer-desktop.png',timeout:60000});await page.keyboard.press('Escape');await page.locator('dialog[open]').waitFor({state:'detached'});assert.equal(await page.getByRole('button',{name:'Открыть фотографию на весь экран'}).evaluate(el=>document.activeElement===el),true,'dialog restores focus')

 await page.goto(base+'/search?q=горы');await page.getByRole('heading',{name:'Результаты поиска'}).waitFor();await page.getByText(landscapes[0].title,{exact:true}).waitFor();assert.equal(await page.locator('.post-card').count(),1);await shot('02-search-desktop-fixture')
 await page.goto(base+'/map');await page.getByRole('heading',{name:'Новые места.'}).waitFor();await page.locator('.map-result-button').first().waitFor();await page.locator('.offline-grid').waitFor({timeout:20000});assert.equal(await page.locator('.offline-pin').count(),4);await page.locator('.offline-pin').first().click();await page.locator('.map-selected').waitFor();await shot('03-map-desktop-offline-fixture')
 await page.goto(base+'/auth');await page.getByRole('heading',{name:'С возвращением!'}).waitFor();await shot('04-auth-desktop-fixture');await page.getByLabel('Эл. почта').fill(fixtureUser.email);await page.getByLabel('Пароль',{exact:true}).fill('test-password');await page.getByRole('button',{name:'Показать пароль'}).click();assert.equal(await page.getByLabel('Пароль',{exact:true}).getAttribute('type'),'text');await page.getByRole('button',{name:'Скрыть пароль'}).click();assert.equal(await page.getByLabel('Пароль',{exact:true}).getAttribute('type'),'password');await page.getByRole('button',{name:'Войти',exact:true}).click();await page.getByRole('heading',{name:fixtureUser.username,exact:true}).waitFor()
 await page.locator('.profile-map-section .offline-grid').waitFor({timeout:20000});await page.locator('.profile-gallery .gallery-tile').first().waitFor();await shot('05-profile-desktop-fixture');await page.getByRole('button',{name:'Редактировать'}).click();await page.getByLabel('О себе').fill('Новая биография');await page.getByRole('button',{name:'Сохранить',exact:true}).click();await page.getByText('Новая биография',{exact:true}).waitFor()
 await page.goto(base+'/post/1');await page.getByRole('heading',{name:landscapes[0].title}).waitFor();await page.getByRole('button',{name:'Поставить лайк'}).click();await page.getByRole('button',{name:'Убрать лайк'}).waitFor();await page.getByLabel('Ваш комментарий').fill('Проверка комментария');await page.getByRole('button',{name:'Отправить'}).click();await page.getByText('Проверка комментария',{exact:true}).waitFor();await page.locator('.comment-tools').getByRole('button',{name:'Изменить'}).click();await page.getByLabel('Редактировать комментарий').fill('Изменённый комментарий');await page.locator('.comment-edit-form').getByRole('button',{name:'Сохранить',exact:true}).click();await page.getByText('Изменённый комментарий',{exact:true}).waitFor();await page.locator('button[aria-label="Сохранить публикацию"]').click();await page.locator('button[aria-label="Удалить из сохранённых"]').waitFor();await shot('06-post-desktop-fixture');await page.locator('.comment-tools').getByRole('button',{name:'Удалить'}).click();await page.locator('.comment-delete-confirm').getByRole('button',{name:'Удалить',exact:true}).click();await page.getByText('Изменённый комментарий',{exact:true}).waitFor({state:'detached'});
 await page.goto(base+'/profile');await page.getByRole('button',{name:'Сохранённые',exact:true}).click();await page.locator('.profile-gallery .gallery-tile').first().waitFor();await shot('10-saved-gallery-fixture')
 await page.goto(base+'/profile/2');await page.getByRole('button',{name:'Подписаться'}).click();await page.getByRole('button',{name:'Вы подписаны'}).waitFor();await page.getByRole('button',{name:/подписчиков/}).click();await page.locator('.profile-person').first().waitFor();assert.equal(await page.locator('a').filter({hasText:'Сообщение'}).getAttribute('href'),'/messages?user=2');await shot('11-follow-profile-fixture')
 await page.goto(base+'/publish');await page.getByRole('heading',{name:'Новая публикация.'}).waitFor();await page.getByLabel('Название',{exact:false}).first().fill('Новая тестовая публикация');const img=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2eJQAAAAASUVORK5CYII=','base64');await page.getByLabel('Загрузить фотографии').setInputFiles({name:'fixture.png',mimeType:'image/png',buffer:img});const publish=page.getByRole('button',{name:'Опубликовать',exact:true})
 assert.equal(await publish.isDisabled(),true,'no geotag blocks publication');assert.equal(await page.locator('.publish-geo-badge').isVisible(),true);assert.equal(await page.getByText('Выберите точку, чтобы опубликовать фотографии.').isVisible(),true);await shot('12-publication-geotag-required')
 await page.locator('.publish-map .offline-grid').waitFor({timeout:20000});await page.locator('.publish-map .offline-map').click({position:{x:120,y:100}});assert.equal(await publish.isEnabled(),true,'explicit map pick enables publication');await page.getByLabel('Широта').fill('91');await page.getByLabel('Долгота').fill('41.2');assert.equal(await publish.isDisabled(),true,'invalid latitude blocks publication')
 await page.getByLabel('Широта').fill('43.5');await page.getByLabel('Долгота').fill('181');assert.equal(await publish.isDisabled(),true,'invalid longitude blocks publication')
 await page.getByLabel('Долгота').fill('41.2');assert.equal(await publish.isEnabled(),true,'valid geotag enables publication');await shot('07-publish-desktop-fixture')
 await publish.click();await page.getByRole('heading',{name:'Новая тестовая публикация',exact:true}).waitFor()
 const published=posts.find(p=>p.title==='Новая тестовая публикация');assert.deepEqual(published.location,{type:'Point',coordinates:[41.2,43.5]})
 await page.goto(base+'/post/'+published.id+'/edit');await page.getByRole('heading',{name:'Редактировать публикацию.'}).waitFor();await page.getByLabel('Широта').waitFor()
 assert.equal(await page.getByRole('button',{name:'Убрать геопривязку'}).count(),0)
 await page.getByLabel('Широта').fill('');await page.getByLabel('Долгота').fill('');assert.equal(await page.getByRole('button',{name:'Сохранить изменения'}).isDisabled(),true,'published edit cannot remove geo')
 await page.getByLabel('Широта').fill('0');await page.getByLabel('Долгота').fill('0');assert.equal(await page.getByRole('button',{name:'Сохранить изменения'}).isEnabled(),true,'explicit zero coordinates are valid')
 await page.goto(base+'/publish');await page.getByRole('heading',{name:'Новая публикация.'}).waitFor();await page.getByLabel('Название',{exact:false}).first().fill('Черновик без геометки');await page.getByRole('button',{name:'Сохранить черновик'}).click();await page.getByRole('heading',{name:'Черновик без геометки',exact:true}).waitFor()
 const draft=posts.find(p=>p.title==='Черновик без геометки');assert.equal(draft.status,'draft');assert.equal(draft.location,null)
 await page.goto(base+'/post/'+draft.id+'/edit');await page.getByLabel('Статус').selectOption('published');assert.equal(await page.getByRole('button',{name:'Сохранить изменения'}).isDisabled(),true,'draft promotion requires geotag')
 await page.getByLabel('Статус').selectOption('archived');assert.equal(await page.getByRole('button',{name:'Сохранить изменения'}).isEnabled(),true,'archive remains optional')
 await page.goto(base+'/x-not-found');await page.getByText('404',{exact:true}).waitFor()
 const mobile=await browser.newPage({viewport:{width:390,height:844},deviceScaleFactor:1,isMobile:true,hasTouch:true,colorScheme:'dark'})
 mobile.on('pageerror',e=>errors.push(String(e)));await fixture(mobile)
 await mobile.goto(base+'/feed');await mobile.getByText(landscapes[0].title,{exact:true}).waitFor()
 await mobile.screenshot({path:out+'/08-feed-mobile-fixture.png'});assert.equal(await mobile.locator('.photo-post-card .photo-actions').first().isVisible(),true)
 assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false,'horizontal overflow mobile')
 assert.equal(await mobile.locator('.mobile-nav').isVisible(),true)
 await mobile.locator('.mobile-nav').getByText('Поиск',{exact:true}).click();await mobile.getByRole('heading',{name:'Найти вдохновение.'}).waitFor()
 await mobile.screenshot({path:out+'/09-search-mobile-fixture.png'});assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false,'horizontal overflow search mobile')
 await mobile.goto(base+'/post/1');await mobile.getByRole('button',{name:'Открыть фотографию на весь экран'}).click();await mobile.locator('dialog[open]').waitFor();await mobile.getByRole('button',{name:'Следующий кадр'}).click();assert.equal(await mobile.locator('dialog[open] [role=status]').textContent(),'2 / 2');await mobile.screenshot({path:out+'/15-photo-viewer-mobile.png'});await mobile.getByRole('button',{name:'Закрыть просмотр'}).click();assert.equal(await mobile.locator('dialog[open]').count(),0);
 assert.deepEqual(errors,[]);await browser.close();console.log('PASS fixture browser: desktop/mobile feed, search, offline map, login, profile edit, like, comment, publish with mandatory geotag, valid map pick, draft, archive, 404, skip link, history scroll, comment hash, photo viewer, password visibility; no horizontal overflow or page errors')
})().catch(e=>{console.error(e);process.exit(1)})
