<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {auth,errorText,type User} from '../api'
import {messaging,refreshConversations,searchRecipients,startConversation,listMessages,sendMessage,retryMessage,dismissPending,reconcilePending,markConversationRead,editMessage,deleteMessage,subscribeMessages,type Message,type MessageSignal} from '../messenger'
import Avatar from '../components/Avatar.vue'
import Icon from '../components/Icon.vue'
import StatePanel from '../components/StatePanel.vue'
import '../messenger.css'
const route=useRoute(),router=useRouter()
const safeId=(value:unknown)=>{const n=Number(value);return Number.isSafeInteger(n)&&n>0?n:null}
const activeId=computed(()=>safeId(typeof route.query.c==='string'?route.query.c:null))
const activeConversation=computed(()=>messaging.conversations.find(c=>c.id===activeId.value))
const myId=computed(()=>auth.user?.id)
const pending=computed(()=>activeId.value?messaging.pending[activeId.value]||[]:[])
const thread=ref<Message[]>([]),historyLoading=ref(false),historyError=ref(''),syncError=ref(''),loadingOlder=ref(false),hasOlder=ref(false),actionError=ref('')
const text=ref(''),reply=ref<Message|null>(null),editing=ref<Message|null>(null),editText=ref(''),confirmDelete=ref<number|null>(null),mutationBusy=ref(false),atBottom=ref(true)
const scroller=ref<HTMLDivElement>(),composer=ref<HTMLTextAreaElement>(),listSearch=ref(''),newChat=ref(false),recipientQuery=ref(''),recipients=ref<User[]>([]),recipientLoading=ref(false),recipientError=ref(''),opening=ref<number|null>(null),openError=ref('')
const connectionText=computed(()=>({connecting:'Подключение…',live:'Соединение установлено',polling:'Обновление по запросу',offline:'Нет сети',closed:'Отключено'})[messaging.connection])
const filteredConversations=computed(()=>{const query=listSearch.value.toLowerCase().trim();return messaging.conversations.filter(c=>!query||c.peer.username.toLowerCase().includes(query)||(c.last_message?.body||'').toLowerCase().includes(query))})
const draftMemory=new Map<number,string>()
let historyAbort:AbortController|undefined,historyEpoch=0,recipientAbort:AbortController|undefined,recipientTimer:ReturnType<typeof setTimeout>|undefined,readTimer:ReturnType<typeof setTimeout>|undefined,syncTimer:ReturnType<typeof setTimeout>|undefined
let alive=true,syncing=false,syncQueued=false
let syncSignals:MessageSignal[]=[]
const readCursor=new Map<number,number>()
let reading=false
const timeFmt=new Intl.DateTimeFormat('ru-RU',{hour:'2-digit',minute:'2-digit'})
const dayFmt=new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'long',year:'numeric'})
function lastOf<T>(rows:T[]):T|undefined{return rows[rows.length-1]}
function dateOf(raw:string){const d=new Date(raw);return Number.isNaN(d.valueOf())?null:d}
function clock(raw:string){const d=dateOf(raw);return d?timeFmt.format(d):''}
function day(raw:string){const d=dateOf(raw);if(!d)return '';return d.toDateString()===new Date().toDateString()?'Сегодня':dayFmt.format(d)}
function lastTime(raw?:string){if(!raw)return '';const d=dateOf(raw);return !d?'':d.toDateString()===new Date().toDateString()?clock(raw):new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'short'}).format(d)}
function messageText(message?:Message|null){return !message?'Начните диалог':message.deleted_at?'Сообщение удалено':message.body}
function repliedTo(id?:number|null){return id?thread.value.find(m=>m.id===id):undefined}
function authorName(message:Message){return message.sender_id===myId.value?'Вы':activeConversation.value?.peer.username||'Собеседник'}
function isOwn(message:Message){return message.sender_id===myId.value}
function isRead(message:Message){return isOwn(message)&&!!activeConversation.value?.peer_read_message_id&&activeConversation.value.peer_read_message_id>=message.id}
function dedup(messages:Message[],existing:Message[]=thread.value){
 const map=new Map<number,Message>()
 for(const m of existing)map.set(m.id,m)
 for(const m of messages)map.set(m.id,m)
 return [...map.values()].sort((a,b)=>a.id-b.id)
}
function merge(messages:Message[]){const id=activeId.value;if(!id)return;thread.value=dedup(messages.filter(m=>m.conversation_id===id));reconcilePending(id,thread.value)}
function bottomMetrics(){if(!scroller.value)return true;return scroller.value.scrollHeight-scroller.value.scrollTop-scroller.value.clientHeight<100}
async function scrollBottom(){
 await nextTick();if(scroller.value){scroller.value.scrollTop=scroller.value.scrollHeight;atBottom.value=true};scheduleRead()
}
function scrollChanged(){atBottom.value=bottomMetrics();if(atBottom.value)scheduleRead()}
function focusMessage(id:number){
 const element=scroller.value?.querySelector<HTMLElement>('[data-message-id="'+id+'"]')
 if(element){element.scrollIntoView({block:'center',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});element.focus({preventScroll:true})}
}
function selectConversation(id:number){if(activeId.value===id)return;router.push({name:'messages',query:{c:String(id)}})}
function backToList(){router.replace({name:'messages'})}
function cancelEditing(){editing.value=null;editText.value='';actionError.value=''}
async function openHistory(id:number|null,previous?:number|null){
 if(previous){draftMemory.set(previous,text.value)}
 text.value=id?draftMemory.get(id)||'':''
 historyAbort?.abort();historyAbort=new AbortController();const epoch=++historyEpoch
 thread.value=[];historyError.value='';syncError.value='';actionError.value='';reply.value=null;cancelEditing();confirmDelete.value=null;hasOlder.value=false;historyLoading.value=false;loadingOlder.value=false;atBottom.value=true;syncSignals=[];syncQueued=false
 if(!id)return
 historyLoading.value=true
 try{
  const result=await listMessages(id,{limit:50},historyAbort.signal)
  if(!alive||epoch!==historyEpoch)return
  thread.value=dedup(result.messages||[],thread.value);hasOlder.value=!!result.has_more;reconcilePending(id,thread.value)
 }catch(e){if(!historyAbort.signal.aborted&&epoch===historyEpoch)historyError.value=errorText(e)}
 finally{if(alive&&epoch===historyEpoch){historyLoading.value=false;await scrollBottom();if(syncQueued)queueSync({type:'resync'})}}
}
watch(activeId,(id,previous)=>{void openHistory(id,previous)},{immediate:true})
watch(()=>auth.user?.id,(id,previous)=>{if(id===previous)return;historyAbort?.abort();historyEpoch++;thread.value=[];draftMemory.clear();readCursor.clear();reply.value=null;cancelEditing();text.value='';if(!id)router.replace({name:'auth',query:{next:'/messages'}});else if(activeId.value)void openHistory(activeId.value)})
async function loadOlder(){
 const id=activeId.value,first=thread.value[0]?.id
 if(!id||!first||loadingOlder.value||!hasOlder.value)return
 const epoch=historyEpoch,oldHeight=scroller.value?.scrollHeight||0,oldTop=scroller.value?.scrollTop||0
 loadingOlder.value=true;syncError.value=''
 try{const result=await listMessages(id,{before:first,limit:50},historyAbort?.signal);if(epoch!==historyEpoch)return;merge(result.messages||[]);hasOlder.value=!!result.has_more;await nextTick();if(scroller.value)scroller.value.scrollTop=Math.max(0,oldTop+scroller.value.scrollHeight-oldHeight);atBottom.value=bottomMetrics()}
 catch(e){if(epoch===historyEpoch)syncError.value=errorText(e)}
 finally{if(epoch===historyEpoch)loadingOlder.value=false}
}
function queueSync(signal:MessageSignal){
 if(!activeId.value)return
 if(signal.conversation_id&&signal.conversation_id!==activeId.value)return
 if(signal.type==='conversation.read')return
 if(signal.type==='local.message'&&signal.message){const stick=bottomMetrics()||isOwn(signal.message);merge([signal.message]);if(stick)void scrollBottom();return}
 syncSignals.push(signal)
 if(syncSignals.length>100)syncSignals=[{type:'resync'}]
 syncQueued=true
 if(syncTimer!==undefined)return
 syncTimer=setTimeout(()=>{syncTimer=undefined;void syncHistory()},180)
}
async function syncHistory(){
 if(syncing||historyLoading.value||!activeId.value)return
 syncing=true;syncQueued=false
 const signals=syncSignals;syncSignals=[]
 const id=activeId.value,epoch=historyEpoch,stick=bottomMetrics(),oldest=thread.value[0]?.id
 const signal=historyAbort?.signal
 try{
  // Read new messages in ascending cursor pages so reconnect does not drop a gap.
  let after=lastOf(thread.value)?.id
  for(let page=0;after&&page<10;page++){
   const result=await listMessages(id,{after,limit:50},signal)
   if(epoch!==historyEpoch)return
   if(!result.messages.length)break
   merge(result.messages)
   const next=lastOf(result.messages)?.id
   if(!result.has_more||!next||next<=after)break
   after=next
   if(page===9){syncQueued=true;return}
  }
  // Latest page also refreshes edits/tombstones and covers initially empty threads.
  const latest=await listMessages(id,{limit:50},signal)
  if(epoch!==historyEpoch)return
  if(!thread.value.length)hasOlder.value=!!latest.has_more
  merge(latest.messages||[])
  const latestFirst=latest.messages[0]?.id
  // On reconnect/poll, reconcile all history already loaded, not just the latest page,
  // to pick up edits/deletes to older visible messages. Each request remains bounded.
  const broad=signals.some(s=>s.type==='poll'||s.type==='resync')
  if(broad&&oldest&&latestFirst&&oldest<latestFirst){
   let before=latestFirst
   const maxPages=Math.ceil(thread.value.length/50)+1
   for(let page=0;page<maxPages&&before>oldest;page++){
    const result=await listMessages(id,{before,limit:50},signal)
    if(epoch!==historyEpoch)return
    merge(result.messages||[])
    const next=result.messages[0]?.id
    if(!next||next>=before||!result.has_more)break
    before=next
   }
  }else if(latestFirst){
   // A precise invalidation for an older message can use the next loaded ID as anchor.
   for(const event of signals.filter(s=>s.type==='message.updated'||s.type==='message.deleted')){
    if(!event.message_id||event.message_id>=latestFirst)continue
    const index=thread.value.findIndex(m=>m.id===event.message_id)
    if(index<0)continue
    const before=thread.value[index+1]?.id||latestFirst
    const result=await listMessages(id,{before,limit:50},signal)
    if(epoch!==historyEpoch)return
    merge(result.messages||[])
   }
  }
  syncError.value=''
  if(stick)await scrollBottom()
 }catch(e){if(epoch===historyEpoch&&!signal?.aborted)syncError.value=errorText(e)}
 finally{syncing=false;if(alive&&syncQueued&&activeId.value)queueSync({type:'resync'})}
}
const unsubscribe=subscribeMessages(queueSync)
function scheduleRead(){
 if(readTimer!==undefined||reading||!activeId.value||!atBottom.value||document.visibilityState==='hidden')return
 readTimer=setTimeout(()=>{readTimer=undefined;void sendRead()},200)
}
async function sendRead(){
 const id=activeId.value,last=lastOf(thread.value)?.id
 if(!id||!last||reading||!atBottom.value||document.visibilityState==='hidden'||last<=(readCursor.get(id)||0))return
 reading=true
 try{const cursor=await markConversationRead(id,last);readCursor.set(id,Math.max(cursor||last,readCursor.get(id)||0))}
 catch{/* unread state remains server-authoritative; next focus/refresh retries */}
 finally{reading=false;if(activeId.value===id&&(lastOf(thread.value)?.id||0)>last)scheduleRead()}
}
function beginReply(message:Message){reply.value=message;cancelEditing();nextTick(()=>composer.value?.focus())}
function beginEdit(message:Message){if(!isOwn(message)||message.deleted_at)return;editing.value=message;editText.value=message.body;reply.value=null;confirmDelete.value=null;actionError.value='';nextTick(()=>composer.value?.focus())}
async function submit(){
 const id=activeId.value
 if(!id||mutationBusy.value)return
 if(editing.value){
  const body=editText.value.trim()
  if(!body)return
  mutationBusy.value=true;actionError.value=''
  const messageId=editing.value.id
  try{const saved=await editMessage(id,messageId,body);if(activeId.value===id){merge([saved]);cancelEditing()}}
  catch(e){if(activeId.value===id)actionError.value=errorText(e)}
  finally{mutationBusy.value=false}
  return
 }
 const body=text.value.trim();if(!body)return
 if(body.length>4000){actionError.value='Максимум 4000 символов';return}
 try{sendMessage(id,body,reply.value?.id);text.value='';reply.value=null;actionError.value='';draftMemory.delete(id);await scrollBottom();composer.value?.focus()}
 catch(e){actionError.value=errorText(e)}
}
function enter(event:KeyboardEvent){if(event.isComposing||event.shiftKey)return;event.preventDefault();void submit()}
async function remove(message:Message){
 const id=activeId.value
 if(!id||!isOwn(message)||mutationBusy.value)return
 mutationBusy.value=true;actionError.value=''
 try{const result=await deleteMessage(id,message.id);if(activeId.value===id){merge([result]);if(editing.value?.id===message.id)cancelEditing();if(reply.value?.id===message.id)reply.value=null}}
 catch(e){if(activeId.value===id)actionError.value=errorText(e)}
 finally{mutationBusy.value=false;confirmDelete.value=null}
}
function openNewChat(){newChat.value=true;recipientQuery.value='';recipients.value=[];recipientError.value='';openError.value=''}
function closeNewChat(){newChat.value=false;recipientAbort?.abort();if(recipientTimer!==undefined)clearTimeout(recipientTimer);recipientTimer=undefined;recipientQuery.value='';recipients.value=[];recipientError.value=''}
function lookupRecipients(query:string){
 recipientAbort?.abort();if(recipientTimer!==undefined)clearTimeout(recipientTimer);recipientTimer=undefined
 recipients.value=[];recipientError.value='';recipientLoading.value=false
 const q=query.trim();if(q.length<2)return
 recipientLoading.value=true
 recipientTimer=setTimeout(async()=>{
  recipientTimer=undefined
  const controller=new AbortController();recipientAbort=controller
  try{const result=await searchRecipients(q,AbortSignal.any([controller.signal,AbortSignal.timeout(12000)]));if(!controller.signal.aborted){recipients.value=(result.users||[]).filter(u=>u.id!==myId.value)}}
  catch(e){if(!controller.signal.aborted)recipientError.value=errorText(e)}
  finally{if(!controller.signal.aborted)recipientLoading.value=false}
 },250)
}
watch(recipientQuery,lookupRecipients)
async function chooseRecipient(id:number){
 if(opening.value!==null||id===myId.value)return
 opening.value=id;openError.value=''
 const origin=route.fullPath
 try{const result=await startConversation(id);if(alive&&route.fullPath===origin){closeNewChat();await router.replace({name:'messages',query:{c:String(result.id)}})}}
 catch(e){if(alive&&route.fullPath===origin)openError.value=errorText(e)}
 finally{if(alive)opening.value=null}
}
watch(()=>route.query.user,value=>{const id=safeId(typeof value==='string'?value:null);if(id)void chooseRecipient(id)},{immediate:true})
function onVisible(){if(document.visibilityState==='visible'){queueSync({type:'resync'});if(atBottom.value)scheduleRead()}}
onMounted(()=>{void refreshConversations();document.addEventListener('visibilitychange',onVisible)})
onBeforeUnmount(()=>{alive=false;unsubscribe();historyAbort?.abort();recipientAbort?.abort();if(recipientTimer!==undefined)clearTimeout(recipientTimer);if(readTimer!==undefined)clearTimeout(readTimer);if(syncTimer!==undefined)clearTimeout(syncTimer);document.removeEventListener('visibilitychange',onVisible)})
</script>
<template>
 <section class="page-section messenger-page">
  <div class="messenger-heading"><div><p class="overline">Ваши связи</p><h1>Сообщения<span class="accent">.</span></h1></div><div class="connection-status" :class="messaging.connection" role="status"><span></span>{{connectionText}}</div></div>
  <div class="messenger-shell" :class="{'thread-open':activeId!==null}">
   <aside class="conversation-pane" aria-label="Список диалогов">
    <div class="conversations-top"><h2>Диалоги <span v-if="messaging.conversations.length">{{messaging.conversations.length}}</span></h2><button class="icon-btn new-chat" type="button" aria-label="Новый диалог" title="Новый диалог" @click="openNewChat"><Icon name="plus" :size="21"/></button></div>
    <template v-if="newChat">
     <div class="recipient-toolbar"><button class="icon-btn" type="button" aria-label="Назад к диалогам" @click="closeNewChat"><Icon name="back" :size="19"/></button><strong>Новый диалог</strong></div>
     <label class="chat-search"><Icon name="search" :size="18"/><input v-model="recipientQuery" placeholder="Имя пользователя" aria-label="Поиск пользователей" maxlength="64" autocomplete="off"></label>
     <StatePanel :loading="recipientLoading" :error="recipientError" :empty="!recipientLoading&&!recipientError&&recipientQuery.trim().length>=2&&!recipients.length" title="Никого не найдено" description="Попробуйте другое имя." @retry="lookupRecipients(recipientQuery)"/>
     <p v-if="recipientQuery.trim().length<2" class="conversation-hint">Введите не менее двух символов.</p>
     <div class="recipient-list"><button v-for="user in recipients" :key="user.id" class="conversation-row" :disabled="opening!==null" type="button" :aria-label="'Написать '+user.username" @click="chooseRecipient(user.id)"><Avatar :name="user.username" :url="user.avatar_url" :size="43"/><span class="conversation-label"><strong>{{user.username}}</strong><small>{{user.bio||'Профиль пользователя'}}</small></span><Icon name="chevron" :size="17"/></button></div>
    </template>
    <template v-else>
     <label class="chat-search"><Icon name="search" :size="18"/><input v-model="listSearch" placeholder="Поиск по диалогам" aria-label="Поиск по диалогам" maxlength="100"></label>
     <div v-if="messaging.error" class="conversation-error" role="alert">{{messaging.error}} <button class="text-btn" @click="refreshConversations">Повторить</button></div>
     <StatePanel :loading="messaging.loading&&!messaging.conversations.length" :empty="!messaging.loading&&!messaging.error&&!filteredConversations.length" :title="listSearch?'Ничего не найдено':'Пока нет диалогов'" :description="listSearch?'Попробуйте другое имя.':'Начните общение с новым пользователем.'"><button v-if="!listSearch" class="button secondary" type="button" @click="openNewChat">Новый диалог</button></StatePanel>
     <div class="conversation-list">
      <button v-for="conversation in filteredConversations" :key="conversation.id" type="button" class="conversation-row" :class="{active:conversation.id===activeId}" :aria-pressed="conversation.id===activeId" :aria-label="'Диалог с '+conversation.peer.username" @click="selectConversation(conversation.id)">
       <Avatar :name="conversation.peer.username" :url="conversation.peer.avatar_url" :size="45"/>
       <span class="conversation-label"><strong>{{conversation.peer.username}}</strong><small><span v-if="conversation.last_message?.sender_id===myId">Вы: </span>{{messageText(conversation.last_message)}}</small></span>
       <span class="conversation-meta"><time>{{lastTime(conversation.last_message?.created_at||conversation.updated_at)}}</time><span v-if="conversation.unread_count>0" class="unread-badge" :aria-label="'Непрочитанных '+conversation.unread_count">{{conversation.unread_count>99?'99+':conversation.unread_count}}</span></span>
      </button>
     </div>
    </template>
    <p v-if="openError" class="inline-error" role="alert">{{openError}}</p>
    <p v-if="opening!==null" class="conversation-hint" role="status">Открываем диалог…</p>
   </aside>
   <div class="thread-pane">
    <template v-if="activeId">
     <header class="thread-header">
      <button type="button" class="icon-btn thread-back" aria-label="Назад к диалогам" @click="backToList"><Icon name="back" :size="22"/></button>
      <RouterLink v-if="activeConversation" class="author thread-peer" :to="{name:'profile',params:{id:activeConversation.peer.id}}"><Avatar :name="activeConversation.peer.username" :url="activeConversation.peer.avatar_url" :size="42"/><span><strong>{{activeConversation.peer.username}}</strong><small>Профиль собеседника</small></span></RouterLink>
      <div v-else class="author thread-peer"><Avatar name="Диалог" :size="42"/><span><strong>Диалог</strong><small>Загрузка участника…</small></span></div>
      <button class="icon-btn thread-refresh" type="button" aria-label="Обновить сообщения" title="Обновить сообщения" @click="queueSync({type:'resync'})"><Icon name="globe" :size="19"/></button>
     </header>
     <div ref="scroller" class="message-scroller" aria-label="История сообщений" :aria-busy="historyLoading" @scroll.passive="scrollChanged">
      <StatePanel :loading="historyLoading" :error="historyError" @retry="openHistory(activeId)"/>
      <template v-if="!historyLoading&&!historyError">
       <div v-if="hasOlder" class="older-messages"><button class="button secondary" type="button" :disabled="loadingOlder" @click="loadOlder">{{loadingOlder?'Загрузка…':'Загрузить предыдущие'}}</button></div>
       <div v-if="!thread.length&&!pending.length" class="empty-thread"><Avatar :name="activeConversation?.peer.username" :url="activeConversation?.peer.avatar_url" :size="64"/><h3>Начните разговор</h3><p>Напишите первое сообщение.</p></div>
       <template v-for="(message,index) in thread" :key="message.id">
        <div v-if="index===0||day(message.created_at)!==day(thread[index-1]!.created_at)" class="message-day">{{day(message.created_at)}}</div>
        <div class="message-row" :class="{own:isOwn(message),deleted:!!message.deleted_at}" :data-message-id="message.id" tabindex="-1">
         <Avatar v-if="!isOwn(message)" :name="activeConversation?.peer.username" :url="activeConversation?.peer.avatar_url" :size="29"/>
         <div class="message-content">
          <div class="message-bubble">
           <button v-if="message.reply_to_id&&!message.deleted_at" class="reply-snippet" type="button" :disabled="!repliedTo(message.reply_to_id)" @click="focusMessage(message.reply_to_id)"><strong>{{repliedTo(message.reply_to_id)?authorName(repliedTo(message.reply_to_id)!):'Ответ'}}</strong><span>{{repliedTo(message.reply_to_id)?messageText(repliedTo(message.reply_to_id)):'Предыдущее сообщение'}}</span></button>
           <p>{{messageText(message)}}</p>
           <div class="message-meta"><span v-if="message.edited_at&&!message.deleted_at">изменено</span><time :datetime="message.created_at">{{clock(message.created_at)}}</time><span v-if="isOwn(message)&&!message.deleted_at" class="message-check" :class="{read:isRead(message)}" :title="isRead(message)?'Прочитано':'Отправлено'" :aria-label="isRead(message)?'Прочитано':'Отправлено'"><Icon name="check" :size="14"/><Icon v-if="isRead(message)" name="check" :size="14"/></span></div>
          </div>
          <div v-if="!message.deleted_at" class="message-tools" aria-label="Действия с сообщением">
           <button type="button" class="icon-btn" :aria-label="'Ответить на сообщение '+message.id" title="Ответить" @click="beginReply(message)"><Icon name="back" :size="16"/></button>
           <button v-if="isOwn(message)" type="button" class="icon-btn" :aria-label="'Изменить сообщение '+message.id" title="Изменить" @click="beginEdit(message)"><Icon name="edit" :size="16"/></button>
           <button v-if="isOwn(message)" type="button" class="icon-btn" :aria-label="'Удалить сообщение '+message.id" title="Удалить" @click="confirmDelete=message.id"><Icon name="trash" :size="16"/></button>
          </div>
          <div v-if="confirmDelete===message.id" class="delete-message-confirm"><p>Удалить это сообщение для участников диалога?</p><button class="button secondary" type="button" @click="confirmDelete=null">Отмена</button><button class="button danger-solid" type="button" :disabled="mutationBusy" @click="remove(message)">Удалить</button></div>
         </div>
        </div>
       </template>
       <div v-for="item in pending" :key="item.client_id" class="message-row own pending-message">
        <div class="message-content"><div class="message-bubble"><div v-if="item.reply_to_id" class="reply-snippet readonly"><strong>Ответ</strong><span>{{messageText(repliedTo(item.reply_to_id))}}</span></div><p>{{item.body}}</p><div class="message-meta"><time>{{clock(item.created_at)}}</time><span v-if="item.status==='sending'" class="pending-label">Отправляется…</span><span v-else class="pending-label failed">Не подтверждено сервером</span></div></div><div v-if="item.status==='failed'" class="pending-actions"><span role="alert">{{item.error}}</span><button class="text-btn" type="button" @click="retryMessage(activeId,item.client_id)">Повторить</button><button class="text-btn" type="button" @click="dismissPending(activeId,item.client_id)">Скрыть повтор</button></div></div>
       </div>
      </template>
      <div v-if="syncError" class="sync-error" role="alert">{{syncError}} <button class="text-btn" @click="queueSync({type:'resync'})">Обновить</button></div>
     </div>
     <button v-if="!atBottom&&!historyLoading" class="to-bottom" type="button" aria-label="Перейти к последним сообщениям" @click="scrollBottom"><Icon name="arrow" :size="18"/></button>
     <form v-if="!historyError" class="message-composer" @submit.prevent="submit">
      <div v-if="editing||reply" class="composer-context"><Icon :name="editing?'edit':'back'" :size="19"/><div><strong>{{editing?'Редактирование':'Ответ · '+authorName(reply!)}}</strong><small>{{editing?editing.body:reply?.body}}</small></div><button class="icon-btn" type="button" aria-label="Отменить действие" @click="reply=null;cancelEditing()"><Icon name="close" :size="19"/></button></div>
      <p v-if="actionError" class="inline-error" role="alert">{{actionError}}</p>
      <div class="composer-row">
       <textarea v-if="editing" ref="composer" v-model="editText" aria-label="Изменить текст сообщения" placeholder="Текст сообщения…" maxlength="4000" rows="2" @keydown.enter="enter"></textarea>
       <textarea v-else ref="composer" v-model="text" aria-label="Текст сообщения" placeholder="Напишите сообщение…" maxlength="4000" rows="2" @keydown.enter="enter"></textarea>
       <button class="send-message-button button primary" type="submit" :disabled="mutationBusy||historyLoading||!(editing?editText.trim():text.trim())" :aria-label="editing?'Сохранить сообщение':'Отправить сообщение'"><Icon :name="editing?'check':'arrow'" :size="21"/><span>{{editing?'Сохранить':'Отправить'}}</span></button>
      </div>
      <div class="composer-help"><span>Enter — отправить · Shift+Enter — новая строка</span><span>{{(editing?editText:text).length}} / 4000</span></div>
     </form>
    </template>
    <div v-else class="thread-welcome"><div class="chat-welcome-icon"><Icon name="comment" :size="40"/></div><h2>Здесь начинаются истории.</h2><p>Выберите существующий диалог или напишите другому автору.</p><button class="button primary" type="button" @click="openNewChat"><Icon name="plus" :size="19"/>Новый диалог</button></div>
   </div>
  </div>
 </section>
</template>
