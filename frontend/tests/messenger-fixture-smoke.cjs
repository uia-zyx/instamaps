/*
 * Synthetic browser-only messenger acceptance. Uses real production Vue assets,
 * intercepts REST/WS locally; no real messages, accounts or remote API access.
 * The Docker integration suite is separately responsible for real Rust/Postgres/WS.
 */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright')
const fs=require('node:fs/promises')
const assert=require('node:assert/strict')
const port=process.env.PORT||'19267'
const out=process.env.SCREENSHOTS||'/tmp/instamaps-messenger-fixtures'
const base='http://127.0.0.1:'+port
const now=()=>new Date().toISOString()
const user={id:1,username:'marina.fixture',email:'fixture@example.invalid',bio:'Тестовый аккаунт'}
const alex={id:2,username:'alex.north',bio:'Снимаю северные пейзажи'}
const anya={id:3,username:'anya.travels',bio:'Путешествия'}
const lena={id:4,username:'lena.photo',bio:'Городские фотографии'}
const texts=['Привет! Видела твой кадр с Байкала. Очень красиво.','Спасибо! Сняла на рассвете, свет был необыкновенный.','В какой сезон лучше приехать?','В начале осени, когда меньше людей.','Тогда добавлю это место в список.','Обязательно поделись фотографиями!']
const initial=Array.from({length:55},(_,i)=>({id:101+i,conversation_id:10,sender_id:i%2?1:2,body:i<49?'Тестовая история, сообщение '+(i+1):texts[i-49],client_id:'old-'+i,created_at:new Date(Date.now()-(55-i)*360000).toISOString(),edited_at:null,deleted_at:null,reply_to_id:null}))
let rows={10:initial,11:[{id:201,conversation_id:11,sender_id:3,body:'Когда будет следующая прогулка?',client_id:'old-anya',created_at:now(),edited_at:null,deleted_at:null,reply_to_id:null}]}
let list=[{id:10,peer:alex,unread_count:2,updated_at:now(),peer_read_message_id:153},{id:11,peer:anya,unread_count:1,updated_at:new Date(Date.now()-60000).toISOString(),peer_read_message_id:null}]
let nextMessage=300,readCalls=[],sendIds=[],failedOnce=false,sockets=[],socketAuths=[],messagesGets=[],searchCalls=[],contextCalls=[],reactionFail=true
function conversationResponse(c){return {...c,last_message:[...(rows[c.id]||[])].sort((a,b)=>a.id-b.id).slice(-1)[0]||null}}
function notify(event){for(const s of sockets)try{s.send(JSON.stringify(event))}catch{}}
function pushPeer(body,id=10){
 const m={id:nextMessage++,conversation_id:id,sender_id:2,body,client_id:'peer-'+nextMessage,created_at:now(),edited_at:null,deleted_at:null,reply_to_id:null}
 ;(rows[id]||=[]).push(m);const c=list.find(c=>c.id===id);c.unread_count++;c.updated_at=now();return m
}
async function fixture(page){
 await page.routeWebSocket('**/api/v1/messages/ws',ws=>{
  assert.equal(new URL(ws.url()).search,'','WS URL must not carry bearer')
  sockets.push(ws)
  let authenticated=false
  ws.onMessage(raw=>{
   assert.equal(typeof raw,'string')
   const m=JSON.parse(raw)
   assert.equal(authenticated,false,'only initial authentication frame is expected')
   assert.deepEqual(m,{type:'auth',token:'fixture-token'})
   authenticated=true;socketAuths.push(m);ws.send(JSON.stringify({type:'authenticated'}))
  })
 })
 await page.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),path=url.pathname,method=req.method()
  const respond=(obj,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(obj)})
  if(url.origin!==base)return route.abort()
  if(!path.startsWith('/api/'))return route.continue()
  if(path==='/api/v1/auth/login')return respond({access_token:'fixture-token',token_type:'bearer',user})
  if(path==='/api/v1/auth/users/me')return req.headers().authorization==='Bearer fixture-token'?respond(user):respond({detail:'Unauthorized'},401)
  if(path==='/api/v1/posts')return respond({posts:[],total_count:0,total_pages:0})
  assert.equal(req.headers().authorization,'Bearer fixture-token','private REST must carry bearer')
  if(path==='/api/v1/users/search')return respond({users:[alex,lena,anya].filter(p=>p.username.includes(url.searchParams.get('q')||''))})
  if(path==='/api/v1/conversations'&&method==='GET')return respond({conversations:list.map(conversationResponse)})
  if(path==='/api/v1/conversations'&&method==='POST'){
   const data=req.postDataJSON();let c=list.find(c=>c.peer.id===data.user_id)
   if(!c){c={id:20,peer:[alex,anya,lena].find(p=>p.id===data.user_id),unread_count:0,updated_at:now(),peer_read_message_id:null};list.unshift(c);rows[c.id]=[]}
   return respond(conversationResponse(c),201)
  }
  const special=path.match(/^\/api\/v1\/conversations\/(\d+)\/messages\/(search|context|(\d+)\/reaction)$/)
  if(special){
   const cid=Number(special[1]),kind=special[2],id=Number(special[3]);if(!rows[cid])return respond({detail:'Not found'},404)
   if(kind==='search'){
    assert.equal(method,'POST');assert.equal(url.search,'');const data=req.postDataJSON();searchCalls.push(data)
    const matches=rows[cid].filter(r=>!r.deleted_at&&(!data.before||r.id<data.before)&&r.body.toLowerCase().includes(data.q.toLowerCase())).sort((a,b)=>b.id-a.id)
    return respond({messages:matches.slice(0,data.limit),has_more:matches.length>data.limit})
   }
   if(kind==='context'){
    const mid=Number(url.searchParams.get('message_id')),limit=Number(url.searchParams.get('limit'));contextCalls.push(mid)
    const sorted=rows[cid].slice().sort((a,b)=>a.id-b.id),i=sorted.findIndex(r=>r.id===mid&&!r.deleted_at);if(i<0)return respond({detail:'Not found'},404)
    const start=Math.max(0,Math.min(i-Math.floor(limit/2),sorted.length-limit))
    return respond({messages:sorted.slice(start,start+limit),has_older:start>0,has_newer:start+limit<sorted.length})
   }
   const message=rows[cid].find(m=>m.id===id&&!m.deleted_at);if(!message)return respond({detail:'Not found'},404)
   if(reactionFail){reactionFail=false;return respond({detail:'Тестовая ошибка реакции'},503)}
   message.reactions=(message.reactions||[]).filter(r=>r.user_id!==1)
   if(method==='PUT'){const {emoji}=req.postDataJSON();assert.ok(['👍','❤️','😂','😮','😢','🔥'].includes(emoji));message.reactions.push({emoji,user_id:1})}else assert.equal(method,'DELETE')
   return respond(message)
  }
  const m=path.match(/^\/api\/v1\/conversations\/(\d+)\/(messages|read)(?:\/(\d+))?$/)
  if(m){
   const id=Number(m[1]),sub=m[2],mid=Number(m[3])
   if(!rows[id])return respond({detail:'Not found'},404)
   const c=list.find(c=>c.id===id)
   if(sub==='read'){const cursor=req.postDataJSON().message_id;readCalls.push(cursor);c.unread_count=0;return respond({message_id:cursor})}
   if(method==='GET'){
    const before=Number(url.searchParams.get('before')||0),after=Number(url.searchParams.get('after')||0),limit=Number(url.searchParams.get('limit')||50)
    const matched=rows[id].filter(r=>(!before||r.id<before)&&(!after||r.id>after)).sort((a,b)=>a.id-b.id)
    messagesGets.push({id,before,after,limit})
    return respond({messages:after?matched.slice(0,limit):matched.slice(-limit),has_more:matched.length>limit})
   }
   if(method==='POST'){
    const body=req.postDataJSON();sendIds.push(body.client_id);assert.match(body.client_id,/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i)
    if(!failedOnce){failedOnce=true;return respond({detail:'Временная ошибка тестового сервера'},503)}
    let existing=rows[id].find(r=>r.client_id===body.client_id)
    if(!existing){existing={id:nextMessage++,conversation_id:id,sender_id:1,body:body.body,client_id:body.client_id,created_at:now(),edited_at:null,deleted_at:null,reply_to_id:body.reply_to_id||null};rows[id].push(existing)}
    c.updated_at=now();return respond(existing,201)
   }
   const message=rows[id].find(m=>m.id===mid)
   assert.ok(message&&message.sender_id===1,'only own messages can mutate')
   if(method==='PATCH'){message.body=req.postDataJSON().body;message.edited_at=now();return respond(message)}
   if(method==='DELETE'){message.body='';message.deleted_at=now();return respond(message)}
  }
  return respond({detail:'Unsupported fixture route'},404)
 })
}
;(async()=>{
 await fs.mkdir(out,{recursive:true})
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM||'/usr/bin/chromium',headless:true,args:['--no-sandbox','--disable-dev-shm-usage','--enable-unsafe-swiftshader','--use-gl=angle','--use-angle=swiftshader']})
 const errors=[]
 const page=await browser.newPage({viewport:{width:1440,height:1000},colorScheme:'dark'})
 page.on('pageerror',e=>errors.push(String(e)));await fixture(page)
 await page.goto(base+'/messages?c=10')
 await page.getByRole('heading',{name:'С возвращением!'}).waitFor()
 await page.getByLabel('Эл. почта').fill(user.email)
 await page.getByLabel('Пароль',{exact:true}).fill('fixture-password')
 await page.getByRole('button',{name:'Войти',exact:true}).click()
 await page.getByRole('heading',{name:'Сообщения.'}).waitFor()
 await page.getByText('Соединение установлено',{exact:true}).waitFor()
 await page.locator('[data-message-id="155"]').waitFor()
 assert.equal(await page.locator('[data-message-id]').count(),50)
 assert.ok(socketAuths.length>=1)
 await page.screenshot({path:out+'/01-desktop-thread-fixture.png'})
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false)
 // Search uses private POST, debounce, pagination and historical context without receipt.
 await page.waitForTimeout(500)
 await page.getByRole('button',{name:'Поиск в диалоге'}).click()
 const search=page.getByRole('textbox',{name:'Найти сообщение'})
 await search.fill('старый запрос');await search.fill('Тестовая история')
 await page.locator('.message-search-result').first().waitFor()
 assert.equal(searchCalls.filter(c=>c.q==='старый запрос').length,0)
 assert.equal(await page.locator('.message-search-result').count(),30)
 await page.getByRole('button',{name:'Ещё результаты'}).click()
 await page.waitForFunction(()=>document.querySelectorAll('.message-search-result').length===49)
 await page.screenshot({path:out+'/06-desktop-search-fixture.png'})
 const readBefore=readCalls.length
 await page.locator('.message-search-result').last().click()
 await page.locator('.history-context-banner').waitFor()
 assert.ok(contextCalls.includes(101))
 await page.locator('[data-message-id="101"].highlighted').waitFor()
 await page.waitForTimeout(500)
 assert.equal(readCalls.length,readBefore,'historical jump must not mark read')
 await page.getByRole('button',{name:'К последним сообщениям'}).click()
 await page.locator('[data-message-id="155"]').waitFor()
 const msg=page.locator('[data-message-id="155"]')
 await msg.getByRole('button',{name:'Реакция на сообщение 155'}).click()
 await msg.getByRole('button',{name:'Нравится',exact:true}).click()
 await msg.getByText('Тестовая ошибка реакции',{exact:true}).waitFor()
 assert.equal(await msg.locator('.reaction-chip').count(),0,'failed mutation is not optimistic')
 await msg.getByRole('button',{name:'Нравится',exact:true}).click()
 await msg.getByRole('button',{name:'Нравится · 1'}).waitFor()
 assert.equal(await msg.getByRole('button',{name:'Нравится · 1'}).getAttribute('aria-pressed'),'true')
 await msg.getByRole('button',{name:'Нравится · 1'}).click()
 await msg.locator('.reaction-chip').waitFor({state:'detached'})
 rows[10].find(r=>r.id===155).reactions=[{emoji:'🔥',user_id:2}]
 notify({type:'message.updated',conversation_id:10,message_id:155})
 await msg.getByRole('button',{name:'Огонь · 1'}).waitFor()
 await msg.getByRole('button',{name:'Реакция на сообщение 155'}).click()
 assert.equal(await msg.locator('.reaction-picker').evaluate(e=>{const a=e.getBoundingClientRect(),b=e.closest('.message-scroller').getBoundingClientRect();return a.bottom<=b.bottom+1&&a.top>=b.top-1}),true,'reaction picker fully visible')
 await page.screenshot({path:out+'/07-desktop-reactions-fixture.png'})
 await page.keyboard.press('Escape')
 assert.equal(await msg.locator('.reaction-picker').count(),0)
 await page.getByRole('button',{name:'Загрузить предыдущие'}).click()
 await page.locator('[data-message-id="101"]').waitFor()
 assert.equal(await page.locator('[data-message-id]').count(),55)
 assert.ok(messagesGets.some(g=>g.before===106))
 await page.getByRole('button',{name:'Ответить на сообщение 155'}).click()
 await page.getByLabel('Текст сообщения',{exact:true}).fill('Тестовый ответ с повтором')
 await page.getByRole('button',{name:'Отправить сообщение'}).click()
 await page.getByText('Не подтверждено сервером',{exact:true}).waitFor()
 assert.equal(await page.locator('.pending-message').count(),1)
 await page.locator('.pending-message').getByRole('button',{name:'Повторить'}).click()
 await page.locator('[data-message-id="300"]').waitFor()
 assert.equal(await page.locator('.pending-message').count(),0)
 assert.equal(sendIds[0],sendIds[1],'retry uses same UUID')
 assert.equal(rows[10].filter(r=>r.client_id===sendIds[0]).length,1)
 assert.equal(rows[10].find(r=>r.id===300).reply_to_id,155)
 await page.getByRole('button',{name:'Изменить сообщение 300'}).click()
 await page.getByLabel('Изменить текст сообщения').fill('Изменённый тестовый ответ')
 await page.getByRole('button',{name:'Сохранить сообщение'}).click()
 await page.getByText('Изменённый тестовый ответ',{exact:true}).waitFor()
 await page.getByRole('button',{name:'Удалить сообщение 300'}).click()
 await page.locator('.delete-message-confirm').getByRole('button',{name:'Удалить',exact:true}).click()
 await page.locator('[data-message-id="300"]').getByText('Сообщение удалено',{exact:true}).waitFor()
 const inbound=pushPeer('Новое сообщение через WS')
 notify({type:'message.created',conversation_id:10,message_id:inbound.id})
 await page.locator('[data-message-id="'+inbound.id+'"]').getByText(inbound.body,{exact:true}).waitFor()
 // Every event is IDs-only; content comes from REST. On reconnect, durable history catches up.
 for(const ws of sockets)try{ws.close({code:1001,reason:'fixture reconnect'})}catch{}
 const missed=pushPeer('Сообщение во время разрыва')
 await page.locator('[data-message-id="'+missed.id+'"]').getByText(missed.body,{exact:true}).waitFor({timeout:20000})
 await page.getByText('Соединение установлено',{exact:true}).waitFor({timeout:20000})
 assert.ok(socketAuths.length>=2)
 await page.screenshot({path:out+'/02-desktop-reconnect-fixture.png'})
 await page.locator('.new-chat').click()
 const recipientInput=page.getByRole('textbox',{name:'Поиск пользователей'})
 await recipientInput.fill('lena')
 await page.getByRole('button',{name:'Написать lena.photo'}).waitFor()
 await page.screenshot({path:out+'/03-desktop-recipient-fixture.png'})
 await page.getByRole('button',{name:'Написать lena.photo'}).click()
 await page.getByText('Начните разговор',{exact:true}).waitFor()
 assert.ok(page.url().includes('c=20'))
 const stored=await page.evaluate(()=>[...Object.keys(sessionStorage).map(k=>sessionStorage.getItem(k)),...Object.keys(localStorage).map(k=>localStorage.getItem(k))].join('|'))
 assert.equal(stored.includes('Новое сообщение через WS'),false)
 assert.ok(readCalls.some(n=>n>=155))
 // Mobile independently opens a conversation from its list.
 const mobile=await browser.newPage({viewport:{width:390,height:844},deviceScaleFactor:1,isMobile:true,hasTouch:true,colorScheme:'dark'})
 mobile.on('pageerror',e=>errors.push(String(e)));await fixture(mobile)
 await mobile.goto(base+'/messages')
 await mobile.getByLabel('Эл. почта').fill(user.email)
 await mobile.getByLabel('Пароль',{exact:true}).fill('fixture-password')
 await mobile.getByRole('button',{name:'Войти',exact:true}).click()
 await mobile.getByRole('button',{name:'Диалог с alex.north'}).waitFor()
 await mobile.screenshot({path:out+'/04-mobile-conversations-fixture.png'})
 assert.equal(await mobile.locator('.thread-pane').isVisible(),false)
 await mobile.getByRole('button',{name:'Диалог с alex.north'}).click()
 await mobile.locator('[data-message-id="'+missed.id+'"]').waitFor()
 assert.equal(await mobile.locator('.conversation-pane').isVisible(),false)
 await mobile.screenshot({path:out+'/05-mobile-thread-fixture.png'})
 assert.ok(await mobile.locator('.message-composer').evaluate(e=>e.getBoundingClientRect().bottom<=(document.querySelector('.mobile-nav')?.getBoundingClientRect().top??innerHeight)+1),'composer stays above mobile navigation')
 assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false)
 await mobile.getByRole('button',{name:'Поиск в диалоге'}).click()
 await mobile.getByRole('textbox',{name:'Найти сообщение'}).fill('Байкала')
 await mobile.locator('.message-search-result').waitFor()
 await mobile.screenshot({path:out+'/08-mobile-search-fixture.png'})
 await mobile.getByRole('button',{name:'Закрыть поиск'}).click()
 await mobile.getByRole('button',{name:'Реакция на сообщение '+missed.id}).click()
 await mobile.screenshot({path:out+'/09-mobile-reaction-fixture.png'})
 assert.equal(await mobile.locator('.reaction-picker').evaluate(e=>{const a=e.getBoundingClientRect(),b=e.closest('.message-scroller').getBoundingClientRect();return a.bottom<=b.bottom+1&&a.top>=b.top-1}),true,'mobile reaction picker fully visible')
 assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false)
 await mobile.getByRole('button',{name:'Назад к диалогам'}).click()
 await mobile.getByRole('button',{name:'Диалог с alex.north'}).waitFor()
 assert.deepEqual(errors,[])
 await browser.close()
 console.log('PASS synthetic messenger fixture: private POST search + debounce + cursor + context no read; reaction failures + set/remove + WS + visible picker; authenticated WS without token URL, 50+5 cursor history, pending retry same UUID, reply/edit/delete, incoming/reconnect, read cursor, recipients, mobile navigation, no persistent chat data/overflow/page errors')
})().catch(e=>{console.error(e);process.exit(1)})
