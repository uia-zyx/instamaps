/*
 * Browser-only fixture smoke. Uses explicitly synthetic API/photo fixtures; does
 * not substitute for the real Docker integration suite at repository root.
 * PLAYWRIGHT_MODULE=path/to/playwright optionally uses a preinstalled tool.
 */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright')
const fs=require('node:fs/promises')
const assert=require('node:assert/strict')
const port=process.env.PORT||'19263'
const out=process.env.SCREENSHOTS||'/tmp/instamaps-ui-fixtures'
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
let currentUser={...fixtureUser},logged=false,posts=landscapes.map((item,i)=>({id:i+1,title:item.title,description:item.desc,status:'published',images:[{id:'image-'+(i+1),thumb_url:'/fixture-photo/'+(i+1)+'.svg',preview_url:'/fixture-photo/'+(i+1)+'.svg',full_url:'/fixture-photo/'+(i+1)+'.svg'}],author:profiles[i===2?2:i===1?1:0],location:{type:'Point',coordinates:item.coords},place_name:item.place,views:100+i*23,likes_count:12+i*4,liked_by_me:false,category:item.category,tags:item.tags,comments:i===0?[{id:1,userId:2,user:'alex.north',text:'Какой спокойный кадр!',createdAt:now}]:[],created_at:now}))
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
  if(path.match(/^\/api\/v1\/users\/\d+$/))return respond(profiles.find(p=>p.id===Number(path.split('/').pop()))||currentUser)
  if(path==='/api/v1/search'&&method==='POST'){const body=route.request().postDataJSON();const q=(body.q||'').toLowerCase();const found=posts.filter(p=>p.status==='published'&&(!q||[p.title,p.description,p.place_name,...p.tags].join(' ').toLowerCase().includes(q)));const offset=body.offset||0,limit=body.limit||20;return respond({type:body.type,results:body.type==='posts'?found.slice(offset,offset+limit):[],total_count:body.type==='posts'?found.length:0,has_more:body.type==='posts'&&offset+limit<found.length})}
  if(path==='/api/v1/posts'){
   if(method==='POST'){
    const p={...route.request().postDataJSON(),id:99,author:currentUser,images:[{id:'uploaded',preview_url:'/fixture-photo/1.svg',thumb_url:'/fixture-photo/1.svg',full_url:'/fixture-photo/1.svg'}],comments:[],likes_count:0,views:0,created_at:now};posts.unshift(p);return respond(p,201)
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
 const page=await browser.newPage({viewport:{width:1440,height:1000},colorScheme:'light'})
 page.on('pageerror',e=>errors.push(String(e)))
 await fixture(page)
 const shot=async(name)=>{await page.screenshot({path:out+'/'+name+'.png',fullPage:true});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false,'horizontal overflow '+name)}
 await page.goto(base+'/feed');await page.getByText('Последние кадры').waitFor();await page.getByText(landscapes[0].title,{exact:true}).waitFor();await shot('01-feed-desktop-fixture')
 await page.goto(base+'/search?q=горы');await page.getByRole('heading',{name:'Результаты поиска'}).waitFor();await page.getByText(landscapes[0].title,{exact:true}).waitFor();assert.equal(await page.locator('.post-card').count(),1);await shot('02-search-desktop-fixture')
 await page.goto(base+'/map');await page.getByRole('heading',{name:'Новые места.'}).waitFor();await page.locator('.map-result-button').first().waitFor();await page.locator('.offline-grid').waitFor({timeout:20000});assert.equal(await page.locator('.offline-pin').count(),4);await page.locator('.offline-pin').first().click();await page.locator('.map-selected').waitFor();await shot('03-map-desktop-offline-fixture')
 await page.goto(base+'/auth');await page.getByRole('heading',{name:'С возвращением!'}).waitFor();await shot('04-auth-desktop-fixture');await page.getByLabel('Эл. почта').fill(fixtureUser.email);await page.getByLabel('Пароль',{exact:true}).fill('test-password');await page.getByRole('button',{name:'Войти',exact:true}).click();await page.getByRole('heading',{name:fixtureUser.username,exact:true}).waitFor()
 await shot('05-profile-desktop-fixture');await page.getByRole('button',{name:'Редактировать'}).click();await page.getByLabel('О себе').fill('Новая биография');await page.getByRole('button',{name:'Сохранить',exact:true}).click();await page.getByText('Новая биография',{exact:true}).waitFor()
 await page.goto(base+'/post/1');await page.getByRole('heading',{name:landscapes[0].title}).waitFor();await page.getByRole('button',{name:'Поставить лайк'}).click();await page.getByRole('button',{name:'Убрать лайк'}).waitFor();await page.getByLabel('Ваш комментарий').fill('Проверка комментария');await page.getByRole('button',{name:'Отправить'}).click();await page.getByText('Проверка комментария',{exact:true}).waitFor();await shot('06-post-desktop-fixture')
 await page.goto(base+'/publish');await page.getByRole('heading',{name:'Новая публикация.'}).waitFor();await page.getByLabel('Название',{exact:false}).first().fill('Новая тестовая публикация');const img=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2eJQAAAAASUVORK5CYII=','base64');await page.getByLabel('Загрузить фотографии').setInputFiles({name:'fixture.png',mimeType:'image/png',buffer:img});await page.getByLabel('Широта').fill('43.5');await page.getByLabel('Долгота').fill('41.2');await shot('07-publish-desktop-fixture');await page.getByRole('button',{name:'Опубликовать',exact:true}).click();await page.getByRole('heading',{name:'Новая тестовая публикация',exact:true}).waitFor()
 await page.goto(base+'/x-not-found');await page.getByText('404',{exact:true}).waitFor()
 const mobile=await browser.newPage({viewport:{width:390,height:844},deviceScaleFactor:1,isMobile:true,hasTouch:true,colorScheme:'light'})
 mobile.on('pageerror',e=>errors.push(String(e)));await fixture(mobile)
 await mobile.goto(base+'/feed');await mobile.getByText(landscapes[0].title,{exact:true}).waitFor()
 await mobile.screenshot({path:out+'/08-feed-mobile-fixture.png'})
 assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false,'horizontal overflow mobile')
 assert.equal(await mobile.locator('.mobile-nav').isVisible(),true)
 await mobile.locator('.mobile-nav').getByText('Поиск',{exact:true}).click();await mobile.getByRole('heading',{name:'Найти вдохновение.'}).waitFor()
 await mobile.screenshot({path:out+'/09-search-mobile-fixture.png'});assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false,'horizontal overflow search mobile')
 assert.deepEqual(errors,[]);await browser.close();console.log('PASS fixture browser: desktop/mobile feed, search, offline map, login, profile edit, like, comment, publish, 404; no horizontal overflow or page errors')
})().catch(e=>{console.error(e);process.exit(1)})
