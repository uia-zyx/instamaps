import {auth,ApiError,mediaURL,type Media} from './api'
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
