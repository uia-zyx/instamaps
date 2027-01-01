import {ref,readonly,watch} from 'vue'
import {auth,errorText,request} from './api'
export type NotificationItem={id:number;kind:'follow'|'like'|'comment';actor:{id:number;username:string;avatar_url:string|null};post_id:number|null;comment_id:number|null;created_at:string;read_at:string|null}
type NotificationPage={notifications:NotificationItem[];has_more:boolean;unread_count:number}
type MarkResult={marked_count:number;unread_count:number}
const items=ref<NotificationItem[]>([]),unread=ref<number|null>(null),loading=ref(false),hasMore=ref(false),error=ref(''),marking=ref(false)
export const notifications=readonly(items)
export const unreadNotifications=readonly(unread)
export const notificationLoading=readonly(loading)
export const notificationHasMore=readonly(hasMore)
export const notificationError=readonly(error)
export const notificationMarking=readonly(marking)
let controller:AbortController|undefined,markController:AbortController|undefined,timer:ReturnType<typeof setTimeout>|undefined
let sessionGeneration=0,requestGeneration=0,active=false,center=false
function abortRead(){requestGeneration++;controller?.abort();controller=undefined;loading.value=false}
function reset(){sessionGeneration++;abortRead();markController?.abort();markController=undefined;items.value=[];unread.value=null;hasMore.value=false;marking.value=false;error.value=''}
function clearTimer(){if(timer!==undefined){clearTimeout(timer);timer=undefined}}
function allowed(){return active&&!!auth.user&&!!auth.token&&document.visibilityState==='visible'}
function isAbort(e:unknown){return e instanceof DOMException&&e.name==='AbortError'}
async function readPage(append=false,badgeOnly=false){
 if(!allowed()||marking.value||loading.value&&append)return
 abortRead()
 const serial=requestGeneration,session=sessionGeneration,ctrl=new AbortController();controller=ctrl
 if(!badgeOnly){loading.value=true;error.value=''}
 const before=append?items.value[items.value.length-1]?.id:undefined
 try{
  const path='/api/v1/notifications?limit='+(badgeOnly?1:20)+(before?'&before='+before:'')
  const result=await request<NotificationPage>(path,{signal:ctrl.signal})
  if(serial!==requestGeneration||session!==sessionGeneration||!allowed())return
  unread.value=result.unread_count
  if(!badgeOnly){
   const existing=new Set(items.value.map(x=>x.id))
   items.value=append?[...items.value,...result.notifications.filter(x=>!existing.has(x.id))]:result.notifications
   hasMore.value=result.has_more
  }
 }catch(e){if(serial===requestGeneration&&session===sessionGeneration&&!isAbort(e)&&!badgeOnly)error.value=errorText(e)}
 finally{if(serial===requestGeneration){controller=undefined;loading.value=false}}
}
function schedule(){clearTimer();if(allowed())timer=setTimeout(async()=>{if(!loading.value&&!marking.value)await readPage(false,!center||items.value.length>20);schedule()},30000)}
function wake(){clearTimer();if(!allowed()){abortRead();return}if(!marking.value)void readPage(false,!center||items.value.length>20);schedule()}
export function startNotifications(){
 active=true
 const stop=watch(()=>[auth.user?.id,auth.token],()=>{reset();wake()},{immediate:true,flush:'sync'})
 document.addEventListener('visibilitychange',wake)
 return ()=>{active=false;center=false;clearTimer();stop();document.removeEventListener('visibilitychange',wake);reset()}
}
export function enterNotifications(){center=true;void readPage();return()=>{center=false;abortRead()}}
export function refreshNotifications(){return readPage()}
export function moreNotifications(){return readPage(true)}
export async function markNotificationsRead(throughId?:number){
 if(!allowed()||marking.value)return
 abortRead();marking.value=true;error.value=''
 const session=sessionGeneration,ctrl=new AbortController();markController=ctrl
 try{
  const result=await request<MarkResult>('/api/v1/notifications/read',{method:'POST',body:JSON.stringify(throughId===undefined?{}:{through_id:throughId}),signal:ctrl.signal})
  if(session!==sessionGeneration||!auth.user)return
  unread.value=result.unread_count
  // Only after a successful server response; preserve loaded pages and known read timestamps.
  const now=new Date().toISOString()
  items.value=items.value.map(item=>!item.read_at&&(throughId===undefined||item.id<=throughId)?{...item,read_at:now}:item)
 }catch(e){if(session===sessionGeneration&&!isAbort(e))error.value=errorText(e)}
 finally{if(session===sessionGeneration){markController=undefined;marking.value=false;schedule()}}
}
