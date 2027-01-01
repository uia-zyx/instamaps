import { computed, reactive, readonly, watch } from 'vue'
import { apiWebSocketURL, auth, errorText, request, type User, type Media } from './api'

export type ReactionEmoji="👍"|"❤️"|"😂"|"😮"|"😢"|"🔥"
export const reactionChoices:ReadonlyArray<{emoji:ReactionEmoji;label:string}>=[{emoji:"👍",label:"Нравится"},{emoji:"❤️",label:"Любовь"},{emoji:"😂",label:"Смешно"},{emoji:"😮",label:"Удивление"},{emoji:"😢",label:"Грусть"},{emoji:"🔥",label:"Огонь"}]
export type Message = {
 id:number;conversation_id:number;sender_id:number;body:string;client_id:string;created_at:string;
 edited_at?:string|null;deleted_at?:string|null;reply_to_id?:number|null;reactions?:ReadonlyArray<{emoji:ReactionEmoji;user_id:number}>;video_note?:Media|null
}
export type Conversation = {
 id:number;peer:User;last_message?:Message|null;unread_count:number;updated_at:string;peer_read_message_id?:number|null
}
export type MessagePage={messages:Message[];has_more:boolean}
export type MessageSignal={type:'message.created'|'message.updated'|'message.deleted'|'conversation.read'|'resync'|'poll'|'local.message';conversation_id?:number;message_id?:number;message?:Message}
export type PendingMessage={client_id:string;body:string;reply_to_id?:number;video_note_id?:string;created_at:string;status:'sending'|'failed';error?:string}
type Connection='connecting'|'live'|'polling'|'offline'|'closed'
const store=reactive({
 conversations:[] as Conversation[],
 loading:false,
 error:'',
 connection:'closed' as Connection,
 pending:{} as Record<number,PendingMessage[]>,
})
export const messaging=readonly(store)
export const unreadMessages=computed(()=>store.conversations.reduce((sum,c)=>sum+Math.max(0,c.unread_count||0),0))
const listeners=new Set<(signal:MessageSignal)=>void>()
const emit=(signal:MessageSignal)=>{for(const listener of listeners)listener(signal)}
export function subscribeMessages(listener:(signal:MessageSignal)=>void){listeners.add(listener);return()=>listeners.delete(listener)}
const json=(method:string,body:unknown,signal?:AbortSignal):RequestInit=>({method,body:JSON.stringify(body),signal:signal||AbortSignal.timeout(20000)})
const safeId=(value:unknown):value is number=>typeof value==='number'&&Number.isSafeInteger(value)&&value>0
let generation=0,token='',socket:WebSocket|undefined,reconnectTimer:ReturnType<typeof setTimeout>|undefined,ackTimer:ReturnType<typeof setTimeout>|undefined,pollTimer:ReturnType<typeof setInterval>|undefined,refreshTimer:ReturnType<typeof setTimeout>|undefined
let reconnectDelay=1000,lastPoll=0
let listTask:Promise<void>|undefined,listDirty=false,listAbort:AbortController|undefined
function sortList(){store.conversations.sort((a,b)=>{const aTime=Date.parse(a.updated_at)||0,bTime=Date.parse(b.updated_at)||0;return bTime-aTime||b.id-a.id})}
function upsertConversation(conversation:Conversation){
 const i=store.conversations.findIndex(c=>c.id===conversation.id)
 if(i<0)store.conversations.push(conversation)
 else store.conversations[i]=conversation
 sortList()
}
export async function refreshConversations():Promise<void>{
 if(!auth.user||!token)return
 if(listTask){listDirty=true;return listTask}
 const epoch=generation
 listAbort=new AbortController()
 const controller=listAbort
 store.loading=!store.conversations.length
 listTask=(async()=>{
  try{
   do{
    listDirty=false
    const signal=AbortSignal.any([controller.signal,AbortSignal.timeout(12000)])
    const result=await request<{conversations:Conversation[]}>('/api/v1/conversations',{signal})
    if(epoch!==generation)return
    store.conversations=(result.conversations||[]).filter(c=>safeId(c.id)&&safeId(c.peer?.id))
    sortList();store.error=''
   }while(listDirty&&epoch===generation)
  }catch(e){if(epoch===generation&&!controller.signal.aborted)store.error=errorText(e)}
  finally{if(epoch===generation){store.loading=false;listTask=undefined}}
 })()
 return listTask
}
function scheduleListRefresh(){
 if(refreshTimer!==undefined)return
 refreshTimer=setTimeout(()=>{refreshTimer=undefined;void refreshConversations()},140)
}
function clearTimers(){
 if(reconnectTimer!==undefined)clearTimeout(reconnectTimer)
 if(ackTimer!==undefined)clearTimeout(ackTimer)
 if(pollTimer!==undefined)clearInterval(pollTimer)
 if(refreshTimer!==undefined)clearTimeout(refreshTimer)
 reconnectTimer=undefined;ackTimer=undefined;pollTimer=undefined;refreshTimer=undefined
}
function closeSocket(){const current=socket;socket=undefined;if(current)try{current.close()}catch{}}
function stop(){
 generation++;token='';clearTimers();closeSocket();listAbort?.abort();listTask=undefined;listAbort=undefined;listDirty=false
 store.conversations=[];store.pending={};store.loading=false;store.error='';store.connection='closed';reconnectDelay=1000;lastPoll=0
}
function scheduleReconnect(epoch:number){
 if(epoch!==generation||!token||reconnectTimer!==undefined||!navigator.onLine)return
 const delay=reconnectDelay+Math.floor(Math.random()*250)
 reconnectDelay=Math.min(30000,reconnectDelay*2)
 reconnectTimer=setTimeout(()=>{reconnectTimer=undefined;connect(epoch)},delay)
}
function connect(epoch:number){
 if(epoch!==generation||!token)return
 if(!navigator.onLine){store.connection='offline';return}
 if(socket&&socket.readyState!==WebSocket.CLOSED)return
 store.connection='connecting'
 let current:WebSocket
 try{current=new WebSocket(apiWebSocketURL('/api/v1/messages/ws'))}
 catch{store.connection='polling';scheduleReconnect(epoch);return}
 socket=current
 const sessionToken=token
 function valid(){return epoch===generation&&socket===current}
 ackTimer=setTimeout(()=>{if(valid()&&store.connection!=='live'){try{current.close()}catch{}}},8000)
 current.addEventListener('open',()=>{if(valid())try{current.send(JSON.stringify({type:'auth',token:sessionToken}))}catch{current.close()}})
 current.addEventListener('message',event=>{
  if(!valid()||typeof event.data!=='string')return
  let data:{type?:string;conversation_id?:number;message_id?:number}
  try{data=JSON.parse(event.data)}catch{return}
  if(data.type==='authenticated'){
   if(ackTimer!==undefined)clearTimeout(ackTimer)
   ackTimer=undefined;reconnectDelay=1000;store.connection='live'
   scheduleListRefresh();emit({type:'resync'});return
  }
  if(store.connection!=='live')return
  if(data.type==='resync'){scheduleListRefresh();emit({type:'resync'});return}
  if(!safeId(data.conversation_id)||!['message.created','message.updated','message.deleted','conversation.read'].includes(data.type||''))return
  scheduleListRefresh()
  const type=data.type as 'message.created'|'message.updated'|'message.deleted'|'conversation.read'
  emit({type,conversation_id:data.conversation_id,message_id:safeId(data.message_id)?data.message_id:undefined})
 })
 current.addEventListener('error',()=>{if(valid())try{current.close()}catch{}})
 current.addEventListener('close',()=>{
  if(!valid())return
  socket=undefined
  if(ackTimer!==undefined)clearTimeout(ackTimer)
  ackTimer=undefined
  store.connection=navigator.onLine?'polling':'offline'
  scheduleListRefresh();emit({type:'poll'});scheduleReconnect(epoch)
 })
}
function poll(){
 if(!token||!navigator.onLine)return
 if(document.visibilityState==='hidden')return
 const now=Date.now(),interval=store.connection==='live'?35000:9000
 if(now-lastPoll<interval)return
 lastPoll=now;void refreshConversations();emit({type:'poll'})
}
export function startMessaging(){
 const unwatch=watch([()=>auth.ready,()=>auth.user?.id,()=>auth.token],([ready,id,nextToken])=>{
  if(!ready||!id||!nextToken){if(token)stop();return}
  if(nextToken===token)return
  stop();token=nextToken
  const epoch=generation
  void refreshConversations();connect(epoch)
  pollTimer=setInterval(poll,3000)
 },{immediate:true})
 const onOnline=()=>{if(token){if(reconnectTimer!==undefined){clearTimeout(reconnectTimer);reconnectTimer=undefined};connect(generation);void refreshConversations();emit({type:'resync'})}}
 const onOffline=()=>{if(token){closeSocket();store.connection='offline';if(reconnectTimer!==undefined){clearTimeout(reconnectTimer);reconnectTimer=undefined}}}
 const onVisible=()=>{if(token&&document.visibilityState==='visible'){lastPoll=0;poll();if(!socket)connect(generation)}}
 window.addEventListener('online',onOnline);window.addEventListener('offline',onOffline);document.addEventListener('visibilitychange',onVisible)
 return()=>{unwatch();window.removeEventListener('online',onOnline);window.removeEventListener('offline',onOffline);document.removeEventListener('visibilitychange',onVisible);stop()}
}
export const searchRecipients=(q:string,signal:AbortSignal)=>request<{users:User[]}>('/api/v1/users/search?'+new URLSearchParams({q}),{signal})
export async function startConversation(user_id:number){
 const epoch=generation
 const result=await request<Conversation>('/api/v1/conversations',json('POST',{user_id}))
 if(epoch===generation){upsertConversation(result);scheduleListRefresh()}
 return result
}
function conversationPath(id:number){return '/api/v1/conversations/'+encodeURIComponent(String(id))}
export function listMessages(id:number,query:{before?:number;after?:number;limit?:number}={},signal?:AbortSignal){
 const params=new URLSearchParams()
 for(const [key,value] of Object.entries(query))if(value!==undefined)params.set(key,String(value))
 return request<MessagePage>(conversationPath(id)+'/messages?'+params,{signal:signal?AbortSignal.any([signal,AbortSignal.timeout(15000)]):AbortSignal.timeout(15000)})
}
function uuid():string{
 if(typeof crypto.randomUUID==='function')return crypto.randomUUID()
 const bytes=crypto.getRandomValues(new Uint8Array(16));bytes[6]=(bytes[6]!&0x0f)|0x40;bytes[8]=(bytes[8]!&0x3f)|0x80
 const hex=Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('')
 return hex.slice(0,8)+'-'+hex.slice(8,12)+'-'+hex.slice(12,16)+'-'+hex.slice(16,20)+'-'+hex.slice(20)
}
function removePending(id:number,client_id:string){
 const rows=store.pending[id]
 if(rows)store.pending[id]=rows.filter(row=>row.client_id!==client_id)
}
export function reconcilePending(id:number,messages:Message[]){
 const userId=auth.user?.id
 if(!userId)return
 const acknowledged=new Set(messages.filter(message=>message.sender_id===userId).map(message=>message.client_id))
 if(store.pending[id]?.length)store.pending[id]=store.pending[id]!.filter(p=>!acknowledged.has(p.client_id))
}
async function deliver(id:number,client_id:string){
 const pending=store.pending[id]?.find(p=>p.client_id===client_id)
 if(!pending||!auth.user||!token)return
 const epoch=generation
 pending.status='sending';pending.error=undefined
 try{
  const result=await request<Message>(conversationPath(id)+'/messages',json('POST',{body:pending.body,client_id:pending.client_id,reply_to_id:pending.reply_to_id,video_note_id:pending.video_note_id}))
  if(epoch!==generation)return
  emit({type:'local.message',conversation_id:id,message_id:result.id,message:result})
  removePending(id,client_id);scheduleListRefresh()
 }catch(e){
  if(epoch!==generation)return
  const current=store.pending[id]?.find(p=>p.client_id===client_id)
  if(current){current.status='failed';current.error=errorText(e)}
 }
}
export function sendMessage(id:number,body:string,reply_to_id?:number,video_note_id?:string){
 const idempotency=uuid()
 const pending:PendingMessage={client_id:idempotency,body,reply_to_id,video_note_id,created_at:new Date().toISOString(),status:'sending'}
 ;(store.pending[id]??=[]).push(pending)
 void deliver(id,idempotency)
 return idempotency
}
export function retryMessage(id:number,client_id:string){
 if(store.pending[id]?.some(p=>p.client_id===client_id&&p.status==='failed'))void deliver(id,client_id)
}
export function dismissPending(id:number,client_id:string){
 if(store.pending[id]?.some(p=>p.client_id===client_id&&p.status==='failed'))removePending(id,client_id)
}
export async function editMessage(id:number,message_id:number,body:string){
 const epoch=generation
 const result=await request<Message>(conversationPath(id)+'/messages/'+message_id,json('PATCH',{body}))
 if(epoch===generation){emit({type:'local.message',conversation_id:id,message_id:result.id,message:result});scheduleListRefresh()};return result
}
export async function deleteMessage(id:number,message_id:number){
 const epoch=generation
 const result=await request<Message>(conversationPath(id)+'/messages/'+message_id,{method:'DELETE',signal:AbortSignal.timeout(20000)})
 if(epoch===generation){emit({type:'local.message',conversation_id:id,message_id:result.id,message:result});scheduleListRefresh()};return result
}
export async function markConversationRead(id:number,message_id:number){
 const result=await request<{message_id:number}>(conversationPath(id)+'/read',json('POST',{message_id}))
 scheduleListRefresh();return result.message_id
}

export function searchMessages(id:number,q:string,before?:number,signal?:AbortSignal){
 return request<MessagePage>(conversationPath(id)+'/messages/search',json('POST',{q,before,limit:30},signal?AbortSignal.any([signal,AbortSignal.timeout(12000)]):AbortSignal.timeout(12000)))
}
export function messageContext(id:number,mid:number,signal?:AbortSignal){
 return request<{messages:Message[];has_older:boolean;has_newer:boolean}>(conversationPath(id)+'/messages/context?message_id='+mid+'&limit=50',{signal:signal?AbortSignal.any([signal,AbortSignal.timeout(15000)]):AbortSignal.timeout(15000)})
}
export async function setReaction(id:number,mid:number,emoji:ReactionEmoji|null){
 const epoch=generation
 const path=conversationPath(id)+'/messages/'+mid+'/reaction'
 const result=await request<Message>(path,emoji?json('PUT',{emoji}):{method:'DELETE',signal:AbortSignal.timeout(20000)})
 if(epoch===generation){emit({type:'local.message',conversation_id:id,message_id:result.id,message:result});scheduleListRefresh()}
 return result
}
