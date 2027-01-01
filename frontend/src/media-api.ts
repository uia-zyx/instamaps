import {auth,ApiError,apiURL,request,mediaURL,type Media} from './api'
export const MAX_FILES=10
export const IMAGE_LIMIT=16*1024*1024
export const VIDEO_LIMIT=64*1024*1024
export const ACCEPT_MEDIA='image/jpeg,image/png,image/webp,video/mp4,video/webm'
export const isVideo=(media?:Media|null)=>media?.kind==='video'
export function validateMedia(file:File):string{
 if(!file.size)return 'Пустой файл'
 if(/^image\/(jpeg|png|webp)$/.test(file.type))return file.size>IMAGE_LIMIT?'Фото больше 16 МиБ':''
 if(/^video\/(mp4|webm)$/.test(file.type))return file.size>VIDEO_LIMIT?'Видео больше 64 МиБ':''
 return 'Неподдерживаемый формат'
}
export type MediaProjection='flat'|'equirectangular'
export function mediaClientId(){
 if(typeof crypto.randomUUID==='function')return crypto.randomUUID()
 const bytes=crypto.getRandomValues(new Uint8Array(16));bytes[6]=(bytes[6]!&0x0f)|0x40;bytes[8]=(bytes[8]!&0x3f)|0x80
 const hex=Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('')
 return hex.slice(0,8)+'-'+hex.slice(8,12)+'-'+hex.slice(12,16)+'-'+hex.slice(16,20)+'-'+hex.slice(20)
}
export type MediaJob={id:string;status:'queued'|'processing'|'ready'|'failed';media:Media|null;error:null|'invalid_media'|'processing_failed'|string}
export const isPanorama=(media?:Media|null)=>media?.projection==='equirectangular'&&media.kind!=='video'&&typeof media.width==='number'&&typeof media.height==='number'&&media.height>0&&media.width===2*media.height
function validateJob(value:unknown):MediaJob{
 if(!value||typeof value!=='object'||!('id' in value)||typeof value.id!=='string'||!('status' in value)||!['queued','processing','ready','failed'].includes(String(value.status)))throw new Error('Сервер вернул неизвестный статус обработки')
 const job=value as MediaJob
 if(job.status==='ready'&&(!job.media||typeof job.media.id!=='string'))throw new Error('Сервер не вернул готовый файл')
 return job
}
export function enqueueMedia(file:File,projection:MediaProjection,clientId:string,signal:AbortSignal,onProgress:(percent:number|null)=>void):Promise<MediaJob>{
 return new Promise((resolve,reject)=>{
  const xhr=new XMLHttpRequest(),token=auth.token
  if(signal.aborted){reject(new DOMException('Загрузка остановлена','AbortError'));return}
  const abort=()=>xhr.abort(),finish=()=>signal.removeEventListener('abort',abort)
  xhr.open('POST',apiURL('/api/v1/media/jobs'));xhr.timeout=240000
  if(token)xhr.setRequestHeader('Authorization','Bearer '+token)
  xhr.upload.onprogress=e=>onProgress(e.lengthComputable?Math.min(100,Math.round(e.loaded/e.total*100)):null)
  xhr.upload.onload=()=>onProgress(100)
  xhr.onload=()=>{finish();let data:unknown;try{data=JSON.parse(xhr.responseText)}catch{};if(xhr.status>=200&&xhr.status<300){try{resolve(validateJob(data))}catch(e){reject(e)}return};const detail=data&&typeof data==='object'&&'detail' in data?String(data.detail):'Не удалось передать файл';reject(new ApiError(xhr.status,detail))}
  xhr.onerror=()=>{finish();reject(new ApiError(0,'Нет соединения с сервером'))}
  xhr.ontimeout=()=>{finish();reject(new ApiError(0,'Сервер не подтвердил загрузку'))}
  xhr.onabort=()=>{finish();reject(new DOMException('Загрузка остановлена','AbortError'))}
  signal.addEventListener('abort',abort,{once:true})
  const form=new FormData();form.append('file',file);form.append('projection',projection);form.append('client_id',clientId);xhr.send(form)
 })
}
export async function mediaJob(id:string,signal:AbortSignal){
 // Use an ordinary AbortController rather than AbortSignal.any/timeout,
 // which older mobile WebViews do not implement.
 if(signal.aborted)throw new DOMException('Ожидание остановлено','AbortError')
 const controller=new AbortController(),abort=()=>controller.abort()
 signal.addEventListener('abort',abort,{once:true})
 let timedOut=false;const timeout=setTimeout(()=>{timedOut=true;controller.abort()},15000)
 try{const job=validateJob(await request<unknown>('/api/v1/media/jobs/'+encodeURIComponent(id),{signal:controller.signal,cache:'no-store'}));if(job.id!==id)throw new Error('Сервер вернул другой файл');return job}
 catch(e){if(timedOut&&!signal.aborted)throw new ApiError(0,'Сервер долго отвечает');throw e}
 finally{clearTimeout(timeout);signal.removeEventListener('abort',abort)}
}
export function jobFailure(job:MediaJob){return job.error==='invalid_media'?'Файл или формат панорамы не прошёл проверку сервера':'Сервер не смог обработать файл'}
export function waitMediaPoll(ms:number,signal:AbortSignal){return new Promise<void>((resolve,reject)=>{
 if(signal.aborted){reject(new DOMException('Ожидание остановлено','AbortError'));return}
 const abort=()=>{clearTimeout(timer);signal.removeEventListener('abort',abort);reject(new DOMException('Ожидание остановлено','AbortError'))}
 const timer=setTimeout(()=>{signal.removeEventListener('abort',abort);resolve()},ms);signal.addEventListener('abort',abort,{once:true})
})}
export function uploadWithProgress(file:File,signal:AbortSignal,onProgress:(percent:number|null)=>void):Promise<Media>{
 return new Promise((resolve,reject)=>{
  const xhr=new XMLHttpRequest(),token=auth.token
  if(signal.aborted){reject(new DOMException('Загрузка отменена','AbortError'));return}
  const abort=()=>xhr.abort()
  const finish=()=>signal.removeEventListener('abort',abort)
  xhr.open('POST',mediaURL('/api/v1/media'))
  xhr.timeout=240000
  if(token)xhr.setRequestHeader('Authorization','Bearer '+token)
  xhr.upload.onprogress=e=>onProgress(e.lengthComputable?Math.min(100,Math.round(e.loaded/e.total*100)):null)
  xhr.upload.onload=()=>onProgress(100)
  xhr.onload=()=>{finish();let data:unknown;try{data=JSON.parse(xhr.responseText)}catch{};if(xhr.status>=200&&xhr.status<300&&data&&typeof data==='object'&&'id' in data){resolve(data as Media);return}const detail=data&&typeof data==='object'&&'detail' in data?String(data.detail):'Не удалось загрузить файл';reject(new ApiError(xhr.status,detail))}
  xhr.onerror=()=>{finish();reject(new ApiError(0,'Нет соединения с сервером'))}
  xhr.ontimeout=()=>{finish();reject(new ApiError(0,'Сервер слишком долго обрабатывает файл'))}
  xhr.onabort=()=>{finish();reject(new DOMException('Загрузка отменена','AbortError'))}
  signal.addEventListener('abort',abort,{once:true})
  const form=new FormData();form.append('file',file);xhr.send(form)
 })
}
// Published videos stream via the native player and HTTP ranges; private ones must use
// authenticated same-origin fetch. Bound the total bytes even if a bad server omits Content-Length.
export async function privateVideo(path:string,signal:AbortSignal){
 if(!auth.token||!path.startsWith('/media/'))throw new Error('Войдите для просмотра видео')
 const response=await fetch(mediaURL(path),{headers:{Authorization:'Bearer '+auth.token},signal,credentials:'same-origin',redirect:'error'})
 if(!response.ok||!response.headers.get('content-type')?.startsWith('video/'))throw new Error('Видео недоступно')
 if(Number(response.headers.get('content-length'))>VIDEO_LIMIT)throw new Error('Видео превышает размер для закрытого просмотра')
 const reader=response.body?.getReader()
 if(!reader)throw new Error('Видео недоступно')
 const chunks:Uint8Array<ArrayBuffer>[]=[];let total=0
 try{for(;;){const {done,value}=await reader.read();if(done)break;total+=value.byteLength;if(total>VIDEO_LIMIT){await reader.cancel();throw new Error('Видео превышает размер для закрытого просмотра')}chunks.push(new Uint8Array(value))}}finally{reader.releaseLock()}
 return URL.createObjectURL(new Blob(chunks,{type:'video/mp4'}))
}
