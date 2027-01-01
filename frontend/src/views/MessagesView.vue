<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {auth,errorText,type User,type Media} from '../api'
import {messaging,refreshConversations,searchRecipients,startConversation,listMessages,sendMessage,retryMessage,dismissPending,reconcilePending,markConversationRead,editMessage,deleteMessage,subscribeMessages,searchMessages,messageContext,setReaction,reactionChoices,type ReactionEmoji,type Message,type MessageSignal} from '../messenger'
import Avatar from '../components/Avatar.vue'
import Icon from '../components/Icon.vue'
import StatePanel from '../components/StatePanel.vue'
import VideoNoteRecorder from '../components/VideoNoteRecorder.vue'
import VideoNoteBubble from '../components/VideoNoteBubble.vue'
import '../messenger.css'
const route=useRoute(),router=useRouter()
const safeId=(value:unknown)=>{const n=Number(value);return Number.isSafeInteger(n)&&n>0?n:null}
const activeId=computed(()=>safeId(typeof route.query.c==='string'?route.query.c:null))
const activeConversation=computed(()=>messaging.conversations.find(c=>c.id===activeId.value))
const myId=computed(()=>auth.user?.id)
const pending=computed(()=>activeId.value?messaging.pending[activeId.value]||[]:[])
const thread=ref<Message[]>([]),historyLoading=ref(false),historyError=ref(''),syncError=ref(''),loadingOlder=ref(false),hasOlder=ref(false),actionError=ref('')
const showNote=ref(false)
watch(activeId,()=>showNote.value=false)
const text=ref(''),reply=ref<Message|null>(null),editing=ref<Message|null>(null),editText=ref(''),confirmDelete=ref<number|null>(null),mutationBusy=ref(false),atBottom=ref(true)
const scroller=ref<HTMLDivElement>(),composer=ref<HTMLTextAreaElement>(),listSearch=ref(''),newChat=ref(false),recipientQuery=ref(''),recipients=ref<User[]>([]),recipientLoading=ref(false),recipientError=ref(''),opening=ref<number|null>(null),openError=ref('')
const inSearch=ref(false),searchInput=ref<HTMLInputElement>(),searchQuery=ref(''),searchRows=ref<Message[]>([]),searchBusy=ref(false),searchMore=ref(false),searchError=ref(''),contextMode=ref(false),jumpBusy=ref(false),highlightId=ref<number|null>(null),reactionOpen=ref<number|null>(null),reactionBusy=ref<number|null>(null),reactionError=ref('')
let searchAbort:AbortController|undefined,searchTimer:ReturnType<typeof setTimeout>|undefined,jumpAbort:AbortController|undefined,highlightTimer:ReturnType<typeof setTimeout>|undefined
function resetSearch(){searchAbort?.abort();clearTimeout(searchTimer);searchRows.value=[];searchQuery.value='';searchBusy.value=false;searchMore.value=false;searchError.value='';inSearch.value=false}
async function toggleSearch(){if(inSearch.value){resetSearch();return}inSearch.value=true;await nextTick();searchInput.value?.focus()}
async function runSearch(older=false){
 const id=activeId.value,q=searchQuery.value.trim(),before=older?lastOf(searchRows.value)?.id:undefined
 if(!id||q.length<2||older&&(!before||searchBusy.value))return
 searchAbort?.abort();const controller=new AbortController();searchAbort=controller;searchBusy.value=true;searchError.value=''
 try{const result=await searchMessages(id,q,before,controller.signal);if(controller.signal.aborted||activeId.value!==id||searchQuery.value.trim()!==q)return
 searchRows.value=dedup((result.messages||[]).filter(m=>m.conversation_id===id&&!m.deleted_at),older?searchRows.value:[]).reverse();searchMore.value=!!result.has_more
 }catch(e){if(!controller.signal.aborted&&activeId.value===id)searchError.value=errorText(e)}
 finally{if(!controller.signal.aborted)searchBusy.value=false}
}
watch(searchQuery,()=>{searchAbort?.abort();clearTimeout(searchTimer);searchRows.value=[];searchMore.value=false;searchBusy.value=false;searchError.value='';if(searchQuery.value.trim().length>=2){searchBusy.value=true;searchTimer=setTimeout(()=>void runSearch(),280)}})
function ownReaction(message:Message){return message.reactions?.find(r=>r.user_id===myId.value)?.emoji}
function reactionCounts(message:Message){return reactionChoices.map(choice=>({...choice,count:message.reactions?.filter(r=>r.emoji===choice.emoji).length||0})).filter(row=>row.count)}
async function chooseReaction(message:Message,emoji:ReactionEmoji){
 const id=activeId.value,epoch=historyEpoch
 if(!id||reactionBusy.value!==null||message.deleted_at)return
 reactionBusy.value=message.id;reactionError.value=''
 try{const updated=await setReaction(id,message.id,ownReaction(message)===emoji?null:emoji);if(activeId.value===id&&epoch===historyEpoch){merge([updated]);reactionOpen.value=null}}
 catch(e){if(activeId.value===id&&epoch===historyEpoch){reactionError.value=errorText(e);reactionOpen.value=message.id;await nextTick();scroller.value?.querySelector<HTMLElement>('[data-message-id="'+message.id+'"] .reaction-picker')?.scrollIntoView({block:'nearest',inline:'nearest'})}}
 finally{reactionBusy.value=null}
}
async function toggleReactions(mid:number){reactionError.value='';reactionOpen.value=reactionOpen.value===mid?null:mid;if(reactionOpen.value!==null){await nextTick();const picker=scroller.value?.querySelector<HTMLElement>('[data-message-id="'+mid+'"] .reaction-picker');picker?.scrollIntoView({block:'nearest',inline:'nearest'});picker?.querySelector<HTMLButtonElement>('button')?.focus({preventScroll:true})}}
function closeReactionPicker(event:KeyboardEvent){if(event.key==='Escape'){const mid=reactionOpen.value;reactionOpen.value=null;event.stopPropagation();scroller.value?.querySelector<HTMLButtonElement>('[data-message-id="'+mid+'"] .message-tools button')?.focus({preventScroll:true})}}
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
function messageText(message?:Message|null){return !message?'Начните диалог':message.deleted_at?'Сообщение удалено':message.video_note?'Видеосообщение':message.body}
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
function scrollChanged(){atBottom.value=bottomMetrics();if(atBottom.value&&!contextMode.value)scheduleRead()}
async function focusMessage(id:number){
 await nextTick();
 const element=scroller.value?.querySelector<HTMLElement>('[data-message-id="'+id+'"]')
 if(element){highlightId.value=id;clearTimeout(highlightTimer);highlightTimer=setTimeout(()=>highlightId.value=null,3500);element.scrollIntoView({block:'center',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});element.focus({preventScroll:true})}
}
async function jumpTo(mid:number){
 const id=activeId.value;if(!id||jumpBusy.value)return
 jumpAbort?.abort();const controller=new AbortController();jumpAbort=controller;const epoch=historyEpoch;const oldMode=contextMode.value;contextMode.value=true;jumpBusy.value=true;searchError.value=''
 if(readTimer!==undefined){clearTimeout(readTimer);readTimer=undefined}
 try{const result=await messageContext(id,mid,controller.signal);if(controller.signal.aborted||epoch!==historyEpoch)return
 const valid=(result.messages||[]).filter(m=>m.conversation_id===id)
 if(!valid.some(m=>m.id===mid))throw new Error('Сообщение недоступно')
 thread.value=dedup(valid,[]);hasOlder.value=!!result.has_older;resetSearch();await focusMessage(mid)
 }catch(e){if(!controller.signal.aborted&&epoch===historyEpoch){contextMode.value=oldMode;searchError.value=errorText(e);if(!inSearch.value)syncError.value=searchError.value}}
 finally{if(!controller.signal.aborted&&epoch===historyEpoch)jumpBusy.value=false}
}
async function backToLatest(){if(!activeId.value)return;await openHistory(activeId.value,activeId.value)}

function selectConversation(id:number){if(activeId.value===id)return;router.push({name:'messages',query:{c:String(id)}})}
function backToList(){router.replace({name:'messages'})}
function cancelEditing(){editing.value=null;editText.value='';actionError.value=''}
async function openHistory(id:number|null,previous?:number|null){
 if(previous){draftMemory.set(previous,text.value)}
 text.value=id?draftMemory.get(id)||'':''
 historyAbort?.abort();jumpAbort?.abort();resetSearch();contextMode.value=false;jumpBusy.value=false;reactionOpen.value=null;reactionError.value='';highlightId.value=null;historyAbort=new AbortController();const epoch=++historyEpoch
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
watch(()=>auth.user?.id,(id,previous)=>{if(id===previous)return;historyAbort?.abort();historyEpoch++;thread.value=[];draftMemory.clear();readCursor.clear();resetSearch();jumpAbort?.abort();contextMode.value=false;reply.value=null;cancelEditing();text.value='';if(!id)router.replace({name:'auth',query:{next:'/messages'}});else if(activeId.value)void openHistory(activeId.value)})
async function loadOlder(){
 const id=activeId.value,first=thread.value[0]?.id
 if(!id||!first||loadingOlder.value||!hasOlder.value)return
 const epoch=historyEpoch,oldHeight=scroller.value?.scrollHeight||0,oldTop=scroller.value?.scrollTop||0
 loadingOlder.value=true;syncError.value=''
 try{const result=await listMessages(id,{before:first,limit:50},historyAbort?.signal);if(epoch!==historyEpoch||jumpBusy.value)return;merge(result.messages||[]);hasOlder.value=!!result.has_more;await nextTick();if(scroller.value)scroller.value.scrollTop=Math.max(0,oldTop+scroller.value.scrollHeight-oldHeight);atBottom.value=bottomMetrics()}
 catch(e){if(epoch===historyEpoch)syncError.value=errorText(e)}
 finally{if(epoch===historyEpoch)loadingOlder.value=false}
}
function queueSync(signal:MessageSignal){
 if(!activeId.value)return
 if(signal.conversation_id&&signal.conversation_id!==activeId.value)return
 if(signal.type==='conversation.read')return
 if(signal.type==='local.message'&&signal.message){const exists=thread.value.some(m=>m.id===signal.message!.id);if(contextMode.value&&!exists)return;const stick=!exists&&(bottomMetrics()||isOwn(signal.message));merge([signal.message]);if(stick)void scrollBottom();return}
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
  if(contextMode.value){const anchor=highlightId.value||thread.value[Math.floor(thread.value.length/2)]?.id;if(anchor){const result=await messageContext(id,anchor,signal);if(epoch!==historyEpoch||!contextMode.value||jumpBusy.value)return;merge(result.messages.filter(m=>thread.value.some(old=>old.id===m.id)))}return}
  if(jumpBusy.value)return
  // Read new messages in ascending cursor pages so reconnect does not drop a gap.
  let after=lastOf(thread.value)?.id
  for(let page=0;after&&page<10;page++){
   const result=await listMessages(id,{after,limit:50},signal)
   if(epoch!==historyEpoch||contextMode.value)return
   if(!result.messages.length)break
   merge(result.messages)
   const next=lastOf(result.messages)?.id
   if(!result.has_more||!next||next<=after)break
   after=next
   if(page===9){syncQueued=true;return}
  }
  // Latest page also refreshes edits/tombstones and covers initially empty threads.
  const latest=await listMessages(id,{limit:50},signal)
  if(epoch!==historyEpoch||contextMode.value)return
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
    if(epoch!==historyEpoch||contextMode.value)return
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
    if(epoch!==historyEpoch||contextMode.value)return
    merge(result.messages||[])
   }
  }
  syncError.value=''
  if(stick&&!contextMode.value)await scrollBottom()
 }catch(e){if(epoch===historyEpoch&&!signal?.aborted)syncError.value=errorText(e)}
 finally{syncing=false;if(alive&&syncQueued&&activeId.value)queueSync({type:'resync'})}
}
const unsubscribe=subscribeMessages(queueSync)
function scheduleRead(){
 if(contextMode.value||readTimer!==undefined||reading||!activeId.value||!atBottom.value||document.visibilityState==='hidden')return
 readTimer=setTimeout(()=>{readTimer=undefined;void sendRead()},200)
}
async function sendRead(){
 const id=activeId.value,last=lastOf(thread.value)?.id
 if(contextMode.value||!id||!last||reading||!atBottom.value||document.visibilityState==='hidden'||last<=(readCursor.get(id)||0))return
 reading=true
 try{const cursor=await markConversationRead(id,last);readCursor.set(id,Math.max(cursor||last,readCursor.get(id)||0))}
 catch{/* unread state remains server-authoritative; next focus/refresh retries */}
 finally{reading=false;if(activeId.value===id&&(lastOf(thread.value)?.id||0)>last)scheduleRead()}
}
async function sendRoundNote(media:Media,id:number){
 if(activeId.value!==id||!auth.user)return
 sendMessage(id,'',reply.value?.id,media.id);reply.value=null;showNote.value=false;await scrollBottom()
}
async function beginReply(message:Message){if(contextMode.value)await backToLatest();reply.value=message;cancelEditing();nextTick(()=>composer.value?.focus())}
async function beginEdit(message:Message){if(!isOwn(message)||message.deleted_at||message.video_note)return;if(contextMode.value)await backToLatest();editing.value=message;editText.value=message.body;reply.value=null;confirmDelete.value=null;actionError.value='';nextTick(()=>composer.value?.focus())}
async function submit(){
 const id=activeId.value
 if(!id||mutationBusy.value||contextMode.value)return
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
onBeforeUnmount(()=>{alive=false;resetSearch();jumpAbort?.abort();clearTimeout(highlightTimer);unsubscribe();historyAbort?.abort();recipientAbort?.abort();if(recipientTimer!==undefined)clearTimeout(recipientTimer);if(readTimer!==undefined)clearTimeout(readTimer);if(syncTimer!==undefined)clearTimeout(syncTimer);document.removeEventListener('visibilitychange',onVisible)})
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
     <StatePanel kind="search" compact :loading="recipientLoading" :error="recipientError" :empty="!recipientLoading&&!recipientError&&recipientQuery.trim().length>=2&&!recipients.length" title="Никого не найдено" description="Попробуйте другое имя." @retry="lookupRecipients(recipientQuery)"/>
     <p v-if="recipientQuery.trim().length<2" class="conversation-hint">Введите не менее двух символов.</p>
     <div class="recipient-list"><button v-for="user in recipients" :key="user.id" class="conversation-row" :disabled="opening!==null" type="button" :aria-label="'Написать '+user.username" @click="chooseRecipient(user.id)"><Avatar :name="user.username" :url="user.avatar_url" :size="43"/><span class="conversation-label"><strong>{{user.username}}</strong><small>{{user.bio||'Профиль пользователя'}}</small></span><Icon name="chevron" :size="17"/></button></div>
    </template>
    <template v-else>
     <label class="chat-search"><Icon name="search" :size="18"/><input v-model="listSearch" placeholder="Поиск по диалогам" aria-label="Поиск по диалогам" maxlength="100"></label>
     <div v-if="messaging.error" class="conversation-error" role="alert">{{messaging.error}} <button class="text-btn" @click="refreshConversations">Повторить</button></div>
     <StatePanel kind="messages" compact :loading="messaging.loading&&!messaging.conversations.length" :empty="!messaging.loading&&!messaging.error&&!filteredConversations.length" :title="listSearch?'Ничего не найдено':'Пока нет диалогов'" :description="listSearch?'Попробуйте другое имя.':'Начните общение с новым пользователем.'"><button v-if="!listSearch" class="button secondary" type="button" @click="openNewChat">Новый диалог</button></StatePanel>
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
      <button class="icon-btn thread-search-toggle" :class="{active:inSearch}" type="button" aria-label="Поиск в диалоге" :aria-expanded="inSearch" title="Поиск в диалоге" @click="toggleSearch"><Icon name="search" :size="21"/></button>
      <button class="icon-btn thread-refresh" type="button" aria-label="Обновить сообщения" title="Обновить сообщения" @click="queueSync({type:'resync'})"><Icon name="globe" :size="19"/></button>
     </header>
     <section v-if="inSearch" class="message-search-panel" aria-label="Поиск сообщений">
      <div class="message-search-top"><label class="chat-search"><Icon name="search" :size="18"/><input ref="searchInput" v-model="searchQuery" aria-label="Найти сообщение" maxlength="120" placeholder="Найти в этом диалоге" autocomplete="off" @keydown.esc="resetSearch"></label><button class="icon-btn" type="button" aria-label="Закрыть поиск" @click="resetSearch"><Icon name="close" :size="20"/></button></div>
      <div v-if="searchBusy&&!searchRows.length" class="search-hint" role="status">Ищем сообщения…</div>
      <div v-else-if="searchError" class="search-hint inline-error" role="alert">{{searchError}} <button class="text-btn" type="button" @click="runSearch()">Повторить</button></div>
      <div v-else-if="searchQuery.trim().length<2" class="search-hint">Введите от двух символов.</div>
      <div v-else-if="!searchRows.length" class="search-hint">Ничего не найдено.</div>
      <div v-if="searchRows.length" class="message-search-results">
       <button v-for="result in searchRows" :key="result.id" class="message-search-result" type="button" :disabled="jumpBusy" @click="jumpTo(result.id)"><span><strong>{{authorName(result)}}</strong><time>{{day(result.created_at)}} · {{clock(result.created_at)}}</time></span><p>{{result.body}}</p></button>
       <button v-if="searchMore" class="button secondary" type="button" :disabled="searchBusy" @click="runSearch(true)">{{searchBusy?'Загрузка…':'Ещё результаты'}}</button>
      </div>
     </section>
     <div v-if="messaging.connection==='offline'" class="connection-banner" role="status">Нет сети. История остаётся на экране; отправку можно повторить после подключения.</div>
     <div v-if="contextMode" class="history-context-banner"><span>Просмотр истории</span><button class="text-btn" type="button" @click="backToLatest">К последним сообщениям</button></div>
     <div ref="scroller" class="message-scroller" aria-label="История сообщений" :aria-busy="historyLoading" @scroll.passive="scrollChanged">
      <StatePanel kind="messages" compact :loading="historyLoading" :error="historyError" @retry="openHistory(activeId)"/>
      <template v-if="!historyLoading&&!historyError">
       <div v-if="hasOlder" class="older-messages"><button class="button secondary" type="button" :disabled="loadingOlder" @click="loadOlder">{{loadingOlder?'Загрузка…':'Загрузить предыдущие'}}</button></div>
       <div v-if="!thread.length&&!pending.length" class="empty-thread"><Avatar :name="activeConversation?.peer.username" :url="activeConversation?.peer.avatar_url" :size="64"/><h3>Начните разговор</h3><p>Напишите первое сообщение.</p></div>
       <template v-for="(message,index) in thread" :key="message.id">
        <div v-if="index===0||day(message.created_at)!==day(thread[index-1]!.created_at)" class="message-day">{{day(message.created_at)}}</div>
        <div class="message-row" :class="{own:isOwn(message),deleted:!!message.deleted_at,highlighted:highlightId===message.id}" :data-message-id="message.id" tabindex="-1">
         <Avatar v-if="!isOwn(message)" :name="activeConversation?.peer.username" :url="activeConversation?.peer.avatar_url" :size="29"/>
         <div class="message-content">
          <div class="message-bubble">
           <button v-if="message.reply_to_id&&!message.deleted_at" class="reply-snippet" type="button" @click="repliedTo(message.reply_to_id)?focusMessage(message.reply_to_id):jumpTo(message.reply_to_id)"><strong>{{repliedTo(message.reply_to_id)?authorName(repliedTo(message.reply_to_id)!):'Ответ'}}</strong><span>{{repliedTo(message.reply_to_id)?messageText(repliedTo(message.reply_to_id)):'Предыдущее сообщение'}}</span></button>
           <VideoNoteBubble v-if="message.video_note&&!message.deleted_at" :media="message.video_note"/><p v-if="!message.video_note||message.body||message.deleted_at">{{message.video_note&&!message.deleted_at?message.body:messageText(message)}}</p>
           <div class="message-meta"><span v-if="message.edited_at&&!message.deleted_at">изменено</span><time :datetime="message.created_at">{{clock(message.created_at)}}</time><span v-if="isOwn(message)&&!message.deleted_at" class="message-check" :class="{read:isRead(message)}" :title="isRead(message)?'Прочитано':'Отправлено'" :aria-label="isRead(message)?'Прочитано':'Отправлено'"><Icon name="check" :size="14"/><Icon v-if="isRead(message)" name="check" :size="14"/></span></div>
          </div>
          <div v-if="!message.deleted_at&&reactionCounts(message).length" class="reaction-counts"><button v-for="r in reactionCounts(message)" :key="r.emoji" type="button" class="reaction-chip" :class="{mine:ownReaction(message)===r.emoji}" :aria-label="r.label+' · '+r.count" :aria-pressed="ownReaction(message)===r.emoji" :disabled="reactionBusy!==null" @click="chooseReaction(message,r.emoji)">{{r.emoji}} <span>{{r.count}}</span></button></div>
          <div v-if="!message.deleted_at" class="message-tools" aria-label="Действия с сообщением">
           <button type="button" class="icon-btn" :aria-label="'Реакция на сообщение '+message.id" title="Реакция" :aria-expanded="reactionOpen===message.id" @click="toggleReactions(message.id)"><Icon name="heart" :size="17"/></button>
           <button type="button" class="icon-btn" :aria-label="'Ответить на сообщение '+message.id" title="Ответить" :disabled="contextMode" @click="beginReply(message)"><Icon name="back" :size="16"/></button>
           <button v-if="isOwn(message)&&!message.video_note" type="button" class="icon-btn" :aria-label="'Изменить сообщение '+message.id" title="Изменить" :disabled="contextMode" @click="beginEdit(message)"><Icon name="edit" :size="16"/></button>
           <button v-if="isOwn(message)" type="button" class="icon-btn" :aria-label="'Удалить сообщение '+message.id" title="Удалить" @click="confirmDelete=message.id"><Icon name="trash" :size="16"/></button>
          </div>
          <div v-if="reactionOpen===message.id&&!message.deleted_at" class="reaction-picker" role="group" aria-label="Выберите реакцию" @keydown="closeReactionPicker"><button v-for="r in reactionChoices" :key="r.emoji" type="button" :aria-label="r.label" :title="r.label" :aria-pressed="ownReaction(message)===r.emoji" :disabled="reactionBusy!==null" @click="chooseReaction(message,r.emoji)">{{r.emoji}}</button><span v-if="reactionBusy===message.id" role="status">Сохраняем…</span><p v-if="reactionError" role="alert">{{reactionError}}</p></div>
          <div v-if="confirmDelete===message.id" class="delete-message-confirm"><p>Удалить это сообщение для участников диалога?</p><button class="button secondary" type="button" @click="confirmDelete=null">Отмена</button><button class="button danger-solid" type="button" :disabled="mutationBusy" @click="remove(message)">Удалить</button></div>
         </div>
        </div>
       </template>
       <div v-for="item in contextMode?[]:pending" :key="item.client_id" class="message-row own pending-message">
        <div class="message-content"><div class="message-bubble"><div v-if="item.reply_to_id" class="reply-snippet readonly"><strong>Ответ</strong><span>{{messageText(repliedTo(item.reply_to_id))}}</span></div><p>{{item.video_note_id?'Видеосообщение':item.body}}</p><div class="message-meta"><time>{{clock(item.created_at)}}</time><span v-if="item.status==='sending'" class="pending-label">Отправляется…</span><span v-else class="pending-label failed">Не подтверждено сервером</span></div></div><div v-if="item.status==='failed'" class="pending-actions"><span role="alert">{{item.error}}</span><button class="text-btn" type="button" @click="retryMessage(activeId,item.client_id)">Повторить</button><button class="text-btn" type="button" @click="dismissPending(activeId,item.client_id)">Скрыть повтор</button></div></div>
       </div>
      </template>
      <div v-if="syncError" class="sync-error" role="alert">{{syncError}} <button class="text-btn" @click="queueSync({type:'resync'})">Обновить</button></div>
     </div>
     <button v-if="!atBottom&&!historyLoading&&!contextMode" class="to-bottom" type="button" aria-label="Перейти к последним сообщениям" @click="scrollBottom"><Icon name="arrow" :size="18"/></button>
     <form v-if="!historyError&&!contextMode" class="message-composer" @submit.prevent="submit">
      <div v-if="editing||reply" class="composer-context"><Icon :name="editing?'edit':'back'" :size="19"/><div><strong>{{editing?'Редактирование':'Ответ · '+authorName(reply!)}}</strong><small>{{editing?editing.body:messageText(reply)}}</small></div><button class="icon-btn" type="button" aria-label="Отменить действие" @click="reply=null;cancelEditing()"><Icon name="close" :size="19"/></button></div>
      <p v-if="actionError" class="inline-error" role="alert">{{actionError}}</p>
      <VideoNoteRecorder v-if="showNote&&!editing&&activeId" :key="activeId" :conversation-id="activeId" @close="showNote=false" @send="sendRoundNote"/>
      <div class="composer-row">
       <button v-if="!editing" type="button" class="icon-btn note-record-button" :aria-expanded="showNote" aria-label="Записать видеосообщение" title="Записать видеосообщение" @click="showNote=!showNote"><Icon name="camera" :size="21"/></button>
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
