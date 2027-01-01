import { reactive, readonly } from 'vue'

export type Location = {type:'Point';coordinates:[number,number]}
export type Media = {id:string;thumb_url:string;preview_url:string;full_url:string;kind?:'image'|'video';mime_type?:string;width?:number;height?:number;duration_ms?:number|null;video_url?:string|null;projection?:'flat'|'equirectangular'}
export type User = {id:number;username:string;email?:string;bio?:string;avatar_url?:string;created_at?:string}
export type Comment = {id:string|number;userId:string|number;user:string;text:string;createdAt:string}
export type Post = {
  id:number; title:string;description?:string;status:'draft'|'published'|'archived';
  images:Media[];author:User;location?:Location|null;place_name?:string;views:number;
  likes_count:number;liked_by_me?:boolean;reactions?:{emoji:string;count:number}[];my_reaction?:string|null;category?:string;tags?:string[];
  comments?:Comment[];created_at:string;is_edited?:boolean
}
export type PostInput = {
  title:string;description:string;status:Post['status'];location:Location|null;place_name:string;
  category:string;tags:string[];image_ids:string[]
}
export type PostQuery = { title?:string; bbox?:string; author_id?:number; offset?:number; limit?:number; status?:Post['status']; following?:boolean }
export type PostPage = {posts:Post[];total_count:number;total_pages:number}
export const nativeApp=import.meta.env.VITE_NATIVE_APP==='1'
function configuredBase():string{
 const raw=(import.meta.env.VITE_API_URL||'').trim().replace(/\/$/,'')
 if(!nativeApp)return raw
 try{const parsed=new URL(raw);if(parsed.protocol==='https:'&&parsed.pathname==='/'&&!parsed.username&&!parsed.password&&!parsed.search&&!parsed.hash)return parsed.origin}catch{}
 throw new Error('В мобильной сборке нужен HTTPS-адрес API')
}
const base=configuredBase()
function readSession(){try{return sessionStorage.getItem('instamaps.session')||''}catch{return ''}}
const session = reactive<{token:string;user:User|null;ready:boolean}>({token:readSession(),user:null,ready:false})
// Requests must remain on the configured gateway; never attach a bearer
// token to a protocol-relative address or a URL supplied by a media record.
export function apiURL(path:string){if(!path.startsWith('/')||path.startsWith('//')||path.includes('\\'))throw new Error('Недопустимый путь API');return base+path}
export function publicPageURL(path:string){if(!path.startsWith('/')||path.startsWith('//'))throw new Error('Недопустимый путь страницы');return new URL(path,nativeApp?base:window.location.origin).href}

export const auth = readonly(session)
export class ApiError extends Error {
  constructor(public status:number,message:string) { super(message) }
}
function setToken(token:string) {
  session.token=token
  try{if(token)sessionStorage.setItem('instamaps.session',token);else sessionStorage.removeItem('instamaps.session')}catch{/* In-memory session remains available if the platform storage is blocked. */}
}
export function logout(){ setToken(''); session.user=null; session.ready=true }
export async function request<T>(path:string,init:RequestInit={}):Promise<T> {
  const headers=new Headers(init.headers)
  const requestToken=session.token
  if(requestToken) headers.set('Authorization','Bearer '+requestToken)
  if(init.body && !(init.body instanceof FormData)) headers.set('Content-Type','application/json')
  let res:Response
  try { res=await fetch(apiURL(path),{...init,headers,credentials:nativeApp?'omit':'same-origin',redirect:nativeApp?'error':init.redirect}) }
  catch(e) { if(e instanceof DOMException && e.name==='AbortError') throw e; throw new ApiError(0,'Не удалось связаться с сервером. Проверьте подключение.') }
  if(!res.ok){
    let detail=''
    try {const body=await res.json(); if(typeof body.detail==='string') detail=body.detail;else if(typeof body.message==='string') detail=body.message; else if(typeof body.error==='string')detail=body.error } catch {}
    if(res.status===401 && requestToken && session.token===requestToken && !path.includes('/auth/login')) logout()
    throw new ApiError(res.status,detail || ({400:'Проверьте введённые данные',401:'Войдите в аккаунт',403:'Недостаточно прав',404:'Объект не найден',409:'Такой объект уже существует',413:'Файл слишком большой',429:'Слишком много запросов'} as Record<number,string>)[res.status] || 'Ошибка сервера')
  }
  return (res.status===204?undefined:await res.json()) as T
}
const json=(method:string,body:unknown):RequestInit=>({method,body:JSON.stringify(body)})
export async function restoreSession(){
  try{if(session.token) session.user=await request<User>('/api/v1/auth/users/me')}
  catch(e){if(e instanceof ApiError && e.status===401)logout()}
  finally{session.ready=true}
}
export async function authenticate(mode:'login'|'register',body:{email:string;password:string;username?:string}){
  const data=await request<{access_token:string;user?:User}>('/api/v1/auth/'+mode,json('POST',body))
  if(!data.access_token)throw new ApiError(500,'Сервер не вернул токен')
  setToken(data.access_token)
  try{session.user=data.user||await request<User>('/api/v1/auth/users/me');session.ready=true}
  catch(e){logout();throw e}
}
export async function listPosts(query:PostQuery={},signal?:AbortSignal){
  const params=new URLSearchParams()
  for(const [k,v] of Object.entries(query))if(v!==undefined&&v!=='')params.set(k,String(v))
  return request<PostPage>('/api/v1/posts?'+params,{signal})
}
export const getPost=(id:string|number,signal?:AbortSignal)=>request<Post>('/api/v1/posts/'+encodeURIComponent(String(id)),{signal})
export const savePost=(body:PostInput,id?:number)=>request<Post>('/api/v1/posts'+(id?'/'+id:''),json(id?'PATCH':'POST',body))
export const deletePost=(id:number)=>request<void>('/api/v1/posts/'+id,{method:'DELETE'})
export const getUser=(id:string|number,signal?:AbortSignal)=>request<User>('/api/v1/users/'+encodeURIComponent(String(id)),{signal})
export async function saveUser(body:{username:string;bio:string;avatar_url?:string}){
  const data=await request<User>('/api/v1/users/me',json('PATCH',body));session.user=data;return data
}
export const getComments=(id:number)=>request<Comment[]>('/api/v1/posts/'+id+'/comments')
export const addComment=(id:number,text:string)=>request<Comment>('/api/v1/posts/'+id+'/comments',json('POST',{text}))
export const setLike=(id:number,liked:boolean)=>request<unknown>('/api/v1/posts/'+id+'/like',{method:liked?'POST':'DELETE'})
export function uploadMedia(file:File){const form=new FormData();form.append('file',file);return request<Media>('/api/v1/media',{method:'POST',body:form})}
export function mediaURL(path?:string){if(!path)return '';if(path.startsWith('/')&&!path.startsWith('//'))return apiURL(path);return path}
export async function privateMedia(path:string,signal:AbortSignal){
  if(!session.token||!path.startsWith('/media/'))return null
  const res=await fetch(apiURL(path),{headers:{Authorization:'Bearer '+session.token},signal,credentials:nativeApp?'omit':'same-origin',redirect:'error'})
  if(!res.ok || !res.headers.get('content-type')?.startsWith('image/'))return null
  return URL.createObjectURL(await res.blob())
}
export function apiWebSocketURL(path:string){
  const url=new URL(apiURL(path),window.location.href)
  if(url.protocol==='http:')url.protocol='ws:'
  else if(url.protocol==='https:')url.protocol='wss:'
  else if(url.protocol!=='ws:'&&url.protocol!=='wss:')throw new Error('Недопустимый адрес WebSocket')
  return url.toString()
}
export const isOwner=(post:Post)=>!!session.user&&String(post.author.id)===String(session.user.id)
export const errorText=(e:unknown)=>e instanceof Error?e.message:'Произошла ошибка'
export const formatDate=(raw?:string)=>{if(!raw)return '';const date=new Date(raw);if(!Number.isFinite(date.valueOf()))return '';return new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'short',year:'numeric'}).format(date)}
export const normalizeCount=(value?:number)=>new Intl.NumberFormat('ru-RU',{notation:'compact'}).format(value||0)
