<script setup lang="ts">
import {computed,ref,watch,onBeforeUnmount} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {auth,ApiError,errorText,getPost,isOwner,savePost,type Media,type Post,type PostInput} from '../api'
import Icon from '../components/Icon.vue'
import MapCanvas from '../components/MapCanvas.vue'
import Photo from '../components/Photo.vue'
import StatePanel from '../components/StatePanel.vue'
import MediaBadge from '../components/MediaBadge.vue'
import {ACCEPT_MEDIA,MAX_FILES,validateMedia,mediaClientId,enqueueMedia,mediaJob,jobFailure,waitMediaPoll,isVideo,isPanorama,type MediaProjection,type MediaJob} from '../media-api'
import {listAlbums,getAlbum,saveAlbum,setAlbumPost,type Album} from '../albums-api'
const route=useRoute(),router=useRouter()
type Picture={key:string;file?:File;media?:Media;preview?:string;projection?:MediaProjection;clientId?:string;jobId?:string;terminal?:boolean;phase:'checking'|'queued'|'uploading'|'accepted'|'processing'|'ready'|'error'|'cancelled';percent:number|null;error?:string;abort?:AbortController}
let sequence=0,controller:AbortController|undefined,serial=0,dispatching=false
const editing=computed(()=>route.name==='edit')
const title=ref(''),description=ref(''),place=ref(''),category=ref(''),tags=ref(''),lat=ref(''),lon=ref(''),status=ref<Post['status']>('published')
const fileError=ref('')
const pictures=ref<Picture[]>([]),fileInput=ref<HTMLInputElement>(),panoramaInput=ref<HTMLInputElement>(),loading=ref(false),saving=ref(false),error=ref(''),loadError=ref(''),progress=ref(''),dragging=ref(false)
const coordinates=computed<[number,number]|null>(()=>{if(lat.value.trim()===''||lon.value.trim()==='')return null;const y=Number(lat.value),x=Number(lon.value);return Number.isFinite(x)&&Number.isFinite(y)&&Math.abs(x)<=180&&Math.abs(y)<=90?[x,y]:null})
const invalidCoords=computed(()=>!!(lat.value.trim()||lon.value.trim())&&!coordinates.value)
const geoRequired=computed(()=>status.value==='published')
const geoReady=computed(()=>!invalidCoords.value&&(!geoRequired.value||!!coordinates.value))
const allReady=computed(()=>pictures.value.every(p=>p.phase==='ready'&&p.media))
const publishReady=computed(()=>geoReady.value&&allReady.value&&title.value.trim()!==''&&(!geoRequired.value||pictures.value.length>0))
const albums=ref<Album[]>([]),albumId=ref<number|null>(null),albumError=ref(''),newAlbum=ref(''),albumBusy=ref(false),albumMore=ref<number|null>(null),savedPost=ref<Post|null>(null)
async function loadAlbums(more=false){if(!auth.user||albumBusy.value)return;albumBusy.value=true;albumError.value='';try{const result=await listAlbums(auth.user.id,more?albumMore.value??undefined:undefined);albums.value=more?[...albums.value,...result.albums]:result.albums;albumMore.value=result.has_more?result.next_cursor:null;if(!more&&route.query.album){const wanted=Number(route.query.album);if(Number.isSafeInteger(wanted)&&wanted>0){if(!albums.value.some(a=>a.id===wanted)){const target=await getAlbum(wanted);if(target.album.owner_id===auth.user?.id)albums.value.unshift(target.album)}if(albums.value.some(a=>a.id===wanted))albumId.value=wanted}}}catch(e){albumError.value=errorText(e)}finally{albumBusy.value=false}}
async function makeAlbum(){if(!newAlbum.value.trim()||albumBusy.value)return;albumBusy.value=true;albumError.value='';try{const album=await saveAlbum({title:newAlbum.value.trim(),visibility:'private'});albums.value.unshift(album);albumId.value=album.id;newAlbum.value=''}catch(e){albumError.value=errorText(e)}finally{albumBusy.value=false}}
async function finishPost(){if(!savedPost.value||albumBusy.value)return;const id=savedPost.value.id;albumBusy.value=true;albumError.value='';try{if(albumId.value!==null)await setAlbumPost(albumId.value,id,true);await router.replace({name:'post',params:{id}})}catch(e){albumError.value='Публикация сохранена. Не удалось добавить в альбом: '+errorText(e)}finally{albumBusy.value=false}}
function videoPic(p:Picture){return p.file?.type.startsWith('video/')||isVideo(p.media)}
function phaseText(p:Picture){
 if(p.phase==='ready')return 'Готово'
 if(p.phase==='checking')return 'Проверяем формат 2:1…'
 if(p.phase==='accepted')return 'На сервере · ожидает обработки'
 if(p.phase==='processing')return 'Сжатие и создание превью…'
 if(p.phase==='uploading')return p.percent===100?'Файл передан · ждём подтверждения':p.percent===null?'Передача файла…':'Загрузка '+p.percent+'%'
 if(p.phase==='queued')return 'В очереди на отправку'
 if(p.phase==='cancelled')return p.error||(p.jobId?'Ожидание остановлено · сервер может продолжать обработку':'Загрузка остановлена · сервер мог принять файл')
 return p.error||'Ошибка загрузки'
}
function current(p:Picture,n:number,signal?:AbortSignal){return n===serial&&pictures.value.includes(p)&&!signal?.aborted}
function acceptJob(p:Picture,job:MediaJob){
 p.jobId=job.id;p.percent=null
 if(job.status==='ready'){p.media=job.media!;p.phase='ready';p.error='';return false}
 if(job.status==='failed'){p.phase='error';p.terminal=true;p.error=jobFailure(job);return false}
 p.phase=job.status==='queued'?'accepted':'processing';return true
}
async function watchJob(p:Picture,n:number,signal:AbortSignal){
 let failures=0,delay=600;const deadline=Date.now()+10*60*1000
 try{while(current(p,n,signal)){
  if(Date.now()>deadline){p.phase='cancelled';p.error='Сервер всё ещё обрабатывает файл. Можно возобновить проверку.';return}
  await waitMediaPoll(delay,signal);if(!current(p,n,signal))return
  try{const job=await mediaJob(p.jobId!,signal);if(!current(p,n,signal))return;failures=0;if(!acceptJob(p,job))return;delay=Math.min(5000,Math.round(delay*1.5));}
  catch(e){if(signal.aborted)return;if(e instanceof ApiError&&(e.status===0||e.status===429||e.status>=500)){if(++failures>=5){p.phase='error';p.error='Не удалось проверить обработку. Повторите проверку, файл не будет отправлен заново.';return}delay=Math.min(6000,delay*2)}else throw e}
 }}catch(e){if(current(p,n,signal)){p.phase='error';p.error=errorText(e)}}finally{if(p.abort?.signal===signal)p.abort=undefined}
}
// Only one file transfer at a time; accepted jobs are polled independently, so
// server compression never blocks the next transfer. Retry keeps its original UUID.
async function processQueue(){
 if(dispatching)return;dispatching=true
 try{for(;;){const pic=pictures.value.find(p=>p.phase==='queued'&&p.file);if(!pic)break;const n=serial;const ctrl=new AbortController();pic.abort=ctrl;pic.phase='uploading';pic.percent=null
  try{const job=await enqueueMedia(pic.file!,pic.projection||'flat',pic.clientId!,ctrl.signal,percent=>{if(current(pic,n,ctrl.signal)&&pic.phase==='uploading')pic.percent=percent})
   if(!current(pic,n,ctrl.signal))continue
   if(acceptJob(pic,job)){void watchJob(pic,n,ctrl.signal);continue}
  }catch(e){if(current(pic,n,ctrl.signal)){pic.phase='error';pic.error=errorText(e)}}
  finally{if(pic.abort===ctrl&&!['accepted','processing'].includes(pic.phase))pic.abort=undefined}
 }}finally{dispatching=false;if(pictures.value.some(p=>p.phase==='queued'))void processQueue()}
}
function cancelUpload(p:Picture){
 if(['queued','checking'].includes(p.phase)){p.phase='cancelled';p.abort?.abort();return}
 p.abort?.abort();p.phase='cancelled';p.percent=null
}
function retry(p:Picture){
 if(!p.file)return
 p.error=''
 if(p.terminal){p.clientId=mediaClientId();p.jobId=undefined;p.terminal=false}
 if(p.jobId){const ctrl=new AbortController();p.abort=ctrl;p.phase='accepted';void watchJob(p,serial,ctrl.signal);return}
 // An indeterminate transfer must retry with the SAME UUID. For panorama
 // cancelled before validation, run the exact ratio check again.
 if(p.projection==='equirectangular'&&!p.clientId){void checkPanorama(p);return}
 p.phase='queued';void processQueue()
}
async function checkPanorama(pic:Picture){
 const n=serial;pic.phase='checking';pic.error=''
 const ctrl=new AbortController();pic.abort=ctrl
 try{const img=new Image()
  const dimensions=await new Promise<[number,number]>((resolve,reject)=>{
   function cleanup(){ctrl.signal.removeEventListener('abort',abort);img.onload=null;img.onerror=null}
   function abort(){cleanup();img.src='';reject(new DOMException('Проверка остановлена','AbortError'))}
   ctrl.signal.addEventListener('abort',abort,{once:true});img.onload=()=>{cleanup();resolve([img.naturalWidth,img.naturalHeight])};img.onerror=()=>{cleanup();reject(new Error('Не удалось прочитать изображение'))};img.src=pic.preview!
  })
  if(!current(pic,n,ctrl.signal))return
  if(dimensions[1]<=0||dimensions[0]!==dimensions[1]*2){pic.phase='error';pic.error='Панорама 360° должна быть эквидистантным фото с точным соотношением 2:1.';return}
  pic.clientId=mediaClientId();pic.phase='queued';void processQueue()
 }catch(e){if(current(pic,n,ctrl.signal)){pic.phase='error';pic.error=errorText(e)}}finally{if(pic.abort===ctrl)pic.abort=undefined}
}
function asFlat(p:Picture){if(!p.file||p.clientId||p.jobId)return;p.projection='flat';p.clientId=mediaClientId();p.error='';p.phase='queued';void processQueue()}
function move(index:number,delta:number){const to=index+delta;if(to<0||to>=pictures.value.length)return;const [pic]=pictures.value.splice(index,1);if(pic)pictures.value.splice(to,0,pic)}

function release(p:Picture){p.abort?.abort();if(p.preview)URL.revokeObjectURL(p.preview)}
function clear(){pictures.value.forEach(release);pictures.value=[];title.value='';description.value='';place.value='';category.value='';tags.value='';lat.value='';lon.value='';status.value='published';albumId.value=null;savedPost.value=null}
async function load(){
 controller?.abort();controller=new AbortController();const n=++serial;clear();loadError.value='';error.value='';fileError.value=''
 void loadAlbums();if(!editing.value){loading.value=false;return}
 loading.value=true
 try{
  const data=await getPost(String(route.params.id),controller.signal);if(n!==serial)return
  if(!isOwner(data)){loadError.value='Недостаточно прав для редактирования.';return}
  title.value=data.title;description.value=data.description||'';place.value=data.place_name||'';category.value=data.category||'';tags.value=(data.tags||[]).join(', ');status.value=data.status
  if(data.location){lon.value=String(data.location.coordinates[0]);lat.value=String(data.location.coordinates[1])}
  pictures.value=(data.images||[]).map(media=>({key:media.id,media,phase:'ready',percent:100}))
 }catch(e){if(n===serial&&!(e instanceof DOMException&&e.name==='AbortError'))loadError.value=errorText(e)}
 finally{if(n===serial)loading.value=false}
}
watch(()=>route.fullPath,load,{immediate:true})
function addFiles(files:FileList|null,projection:MediaProjection='flat'){
 if(saving.value||savedPost.value)return;fileError.value=''
 if(!files)return
 for(const file of Array.from(files)){
  if(pictures.value.length>=MAX_FILES){fileError.value='Можно добавить до 10 файлов';break}
  const problem=validateMedia(file);if(problem){fileError.value=(fileError.value?fileError.value+' · ':'')+file.name+': '+problem;continue}
  if(projection==='equirectangular'&&!file.type.startsWith('image/')){fileError.value=file.name+': панорама 360° должна быть изображением';continue}
  const pic:Picture={key:'new-'+(++sequence),file,preview:URL.createObjectURL(file),projection,phase:projection==='equirectangular'?'checking':'queued',percent:null,...(projection==='flat'?{clientId:mediaClientId()}: {})}
  pictures.value.push(pic)
  if(projection==='equirectangular')void checkPanorama(pictures.value[pictures.value.length-1]!)

 }
 if(fileInput.value)fileInput.value.value='';if(panoramaInput.value)panoramaInput.value.value='';void processQueue()
}
function drop(event:DragEvent){dragging.value=false;if(saving.value||savedPost.value)return;addFiles(event.dataTransfer?.files||null)}
function remove(index:number){const p=pictures.value[index];if(p)release(p);pictures.value.splice(index,1)}
function setPoint(point:[number,number]){if(saving.value)return;lon.value=String(point[0]);lat.value=String(point[1])}
async function submit(target:Post['status']){
 error.value=''
 if(savedPost.value){await finishPost();return}
 if(!allReady.value){error.value='Дождитесь загрузки всех файлов или удалите неготовые';return}
 if(!title.value.trim()){error.value='Введите название';return}
 if(invalidCoords.value){error.value='Введите корректные координаты: широта от −90 до 90, долгота от −180 до 180';return}
 if(target==='published'&&!coordinates.value){error.value='Чтобы опубликовать фотографии, выберите точку на карте или введите координаты места съёмки.';return}
 if(target==='published'&&!pictures.value.length){error.value='Для публикации нужен хотя бы один файл';return}
 saving.value=true
 try{
  progress.value='Сохранение публикации…'
  const body:PostInput={title:title.value.trim(),description:description.value.trim(),place_name:place.value.trim(),location:coordinates.value?{type:'Point',coordinates:coordinates.value}:null,category:category.value.trim(),tags:[...new Set(tags.value.split(',').map(t=>t.trim().replace(/^#/, '')).filter(Boolean))].slice(0,20),image_ids:pictures.value.map(p=>p.media!.id),status:target}
  const post=await savePost(body,editing.value?Number(route.params.id):undefined)
  savedPost.value=post;await finishPost()
 }catch(e){error.value=errorText(e)}
 finally{saving.value=false;progress.value=''}
}
onBeforeUnmount(()=>{serial++;controller?.abort();pictures.value.forEach(release);pictures.value=[]})
</script>
<template>
 <section class="page-section publish-page">
  <div class="page-heading"><p class="overline">Поделись историей</p><h1>{{editing?'Редактировать публикацию':'Новая публикация'}}<span class="accent">.</span></h1><p class="lead">Добавьте фото или видео, описание и точку на карте.</p></div>
  <StatePanel :loading="loading" :error="loadError" @retry="load"/>
  <form v-if="!loading&&!loadError" class="publish-form" @submit.prevent="submit(status)">
   <div class="publish-left">
    <section class="panel media-upload-panel"><div class="section-header"><h2><Icon name="image" :size="23"/>Фото и видео</h2><small class="muted">{{pictures.length}} / {{MAX_FILES}}</small></div>
     <input ref="fileInput" type="file" class="visually-hidden" :accept="ACCEPT_MEDIA" multiple aria-label="Загрузить фотографии и видео" @change="addFiles(($event.target as HTMLInputElement).files)">
     <input ref="panoramaInput" type="file" class="visually-hidden" accept="image/jpeg,image/png,image/webp" multiple aria-label="Загрузить панорамы 360°" @change="addFiles(($event.target as HTMLInputElement).files,'equirectangular')">
     <button v-if="pictures.length<MAX_FILES" type="button" class="drop-area" :class="{dragging}" :disabled="saving||!!savedPost" @click="fileInput?.click()" @dragover.prevent="dragging=true" @dragleave.prevent="dragging=false" @drop.prevent="drop"><span class="drop-icon"><Icon name="upload" :size="29"/></span><strong>Перетащите фото и видео сюда</strong><span>или нажмите, чтобы выбрать</span><small>Фото JPG, PNG, WebP · 16 МиБ<br>Видео MP4, WebM · 64 МиБ, до 2 мин.</small></button>
     <div v-if="pictures.length<MAX_FILES" class="panorama-upload-action"><button type="button" class="button secondary" :disabled="saving||!!savedPost" @click="panoramaInput?.click()"><Icon name="globe" :size="18"/>Добавить панораму 360°</button><small class="muted">Только эквидистантное фото 2:1. Обычные фотографии остаются плоскими.</small></div>
     <p v-if="pictures.length" class="muted small">После передачи сервер сжимает файлы и создаёт превью. Можно добавлять другие файлы, пока идёт обработка.</p>
     <div v-if="pictures.length" class="media-upload-grid"><article v-for="(pic,index) in pictures" :key="pic.key" class="media-upload-item"><div class="media-upload-preview">
       <video v-if="pic.preview&&videoPic(pic)" :src="pic.preview" muted playsinline preload="metadata" aria-label="Предпросмотр видео"/>
       <Photo v-else :src="pic.preview||pic.media?.preview_url" :alt="'Файл '+(index+1)"/>
       <MediaBadge :media="pic.media" :video="videoPic(pic)" :panorama="pic.projection==='equirectangular'||isPanorama(pic.media)"/><span v-if="index===0" class="cover-tag">Обложка</span>
      </div><div class="media-upload-details"><strong :title="pic.file?.name">{{pic.file?.name||((videoPic(pic)?'Видео ':'Фото ')+(index+1))}}</strong>
       <progress v-if="pic.phase==='uploading'&&pic.percent!==100" :value="pic.percent??undefined" max="100" :aria-label="'Загрузка файла '+(index+1)"/>
       <small :class="{'inline-error':pic.phase==='error'}" role="status">{{phaseText(pic)}}</small>
       <div class="media-upload-actions"><button type="button" class="icon-btn" :disabled="!index||saving||!!savedPost" :aria-label="'Переместить файл '+(index+1)+' раньше'" @click="move(index,-1)">←</button><button type="button" class="icon-btn" :disabled="index===pictures.length-1||saving||!!savedPost" :aria-label="'Переместить файл '+(index+1)+' позже'" @click="move(index,1)">→</button><button v-if="['checking','queued','uploading','accepted','processing'].includes(pic.phase)" type="button" class="text-btn" :aria-label="'Остановить ожидание файла '+(index+1)" @click="cancelUpload(pic)">Остановить</button><button v-if="['error','cancelled'].includes(pic.phase)" type="button" class="text-btn" @click="retry(pic)">{{pic.jobId&&!pic.terminal?'Проверить':'Повторить'}}</button><button v-if="pic.phase==='error'&&pic.projection==='equirectangular'&&!pic.clientId" type="button" class="text-btn" @click="asFlat(pic)">Обычное фото</button><button type="button" class="icon-btn media-remove" :aria-label="'Убрать файл '+(index+1)" :disabled="saving||!!savedPost" @click="remove(index)"><Icon name="trash" :size="17"/></button></div>
      </div></article></div>
     <p v-if="fileError" class="inline-error" role="alert">{{fileError}}</p><p v-if="pictures.some(p=>p.phase==='cancelled')" class="muted small">Остановка ожидания не отменяет задачу на сервере. Повторная проверка не загружает уже принятый файл заново.</p>
    </section>
    <section class="panel form-stack"><h2><Icon name="edit"/>Описание</h2><label>Название <span class="accent">*</span><input v-model="title" required maxlength="160" placeholder="Название вашего кадра"></label><label>История<textarea v-model="description" rows="5" maxlength="4000" placeholder="Расскажите, что сделало это место особенным…"></textarea></label><div class="form-two"><label>Категория<input v-model="category" maxlength="80" placeholder="Например, Природа"></label><label>Теги<input v-model="tags" maxlength="300" placeholder="горы, лес, путешествие"></label></div></section>
   </div>
   <div class="publish-right">
    <section class="panel form-stack"><h2><Icon name="grid"/>Альбом</h2><label>Добавить в альбом<select v-model="albumId" :disabled="saving"><option :value="null">Без альбома</option><option v-for="album in albums" :key="album.id" :value="album.id">{{album.title}} · {{album.visibility==='private'?'Личный':'Открытый'}}</option></select></label><button v-if="albumMore" class="text-btn" type="button" :disabled="albumBusy" @click="loadAlbums(true)">Загрузить ещё альбомы</button><div class="album-create-inline"><input v-model="newAlbum" maxlength="120" placeholder="Новый личный альбом" aria-label="Название нового альбома"><button type="button" class="button secondary" :disabled="albumBusy||!newAlbum.trim()" @click="makeAlbum">Создать</button></div><p v-if="albumError" class="inline-error" role="alert">{{albumError}}</p><div v-if="savedPost" class="form-actions"><button type="button" class="button primary" :disabled="albumBusy" @click="finishPost">Повторить добавление</button><RouterLink :to="{name:'post',params:{id:savedPost.id}}" class="button secondary">Открыть публикацию</RouterLink></div></section>
    <section class="panel form-stack"><div class="section-header geo-header"><h2><Icon name="location"/>Место съёмки</h2><span class="publish-geo-badge" :class="{ready:coordinates}">{{coordinates?'Точка выбрана':geoRequired?'Обязательно':'Необязательно'}}</span></div>
     <p id="geo-help" class="muted small">Для публикации нужна геометка. Выберите точку на карте или введите широту и долготу вручную. Координаты опубликованных фотографий видны всем.</p>
     <label>Название места<input v-model="place" maxlength="200" placeholder="Город или место"></label>
     <div class="publish-map"><MapCanvas :point="coordinates" picker @point="setPoint"/></div>
     <div class="form-two"><label>Широта<input v-model="lat" inputmode="decimal" placeholder="от −90 до 90" :aria-required="geoRequired" :aria-invalid="invalidCoords" aria-describedby="geo-help geo-status" :disabled="saving"></label><label>Долгота<input v-model="lon" inputmode="decimal" placeholder="от −180 до 180" :aria-required="geoRequired" :aria-invalid="invalidCoords" aria-describedby="geo-help geo-status" :disabled="saving"></label></div>
     <p id="geo-status" :class="invalidCoords||geoRequired&&!coordinates?'inline-error':'muted small'" role="status">{{invalidCoords?'Укажите широту от −90 до 90 и долготу от −180 до 180.':coordinates?'Геометка установлена.':geoRequired?'Выберите точку, чтобы опубликовать фотографии.':'Черновики и архив можно сохранить без геометки.'}}</p>
     <button v-if="coordinates&&!geoRequired" type="button" class="text-btn" :disabled="saving" @click="lat='';lon=''"><Icon name="close" :size="16"/>Убрать геопривязку</button>
    </section>
    <section class="panel form-stack"><h2>Видимость</h2><label for="post-state">Статус</label><select id="post-state" v-model="status"><option value="published">Опубликовано · видят все</option><option value="draft">Черновик · только я</option><option value="archived">Архив · только я</option></select><p v-if="error" class="inline-error" role="alert">{{error}}</p><p v-if="progress" class="muted small" role="status">{{progress}}</p><button class="button primary wide" :disabled="saving||albumBusy||!!savedPost||!publishReady">{{saving?'Сохранение…':editing?'Сохранить изменения':status==='published'?'Опубликовать':'Сохранить'}}</button><button v-if="!editing&&status!=='draft'" class="button secondary wide" type="button" :disabled="saving||albumBusy||!!savedPost||!allReady" @click="submit('draft')">Сохранить черновик</button></section>
   </div>
  </form>
 </section>
</template>

<style scoped>
.geo-header { flex-wrap:wrap; gap:.6rem; }
.geo-header h2 { margin:0; }
.publish-geo-badge { border:1px solid currentColor; border-radius:999px; padding:.22rem .6rem; font-size:.72rem; color:#f0b970; white-space:nowrap; }
.publish-geo-badge.ready { color:#82d8c0; }
:global([data-theme="light"]) .publish-geo-badge { color:#8d5508; }
:global([data-theme="light"]) .publish-geo-badge.ready { color:#176853; }
.media-upload-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));gap:12px;margin-top:12px}
.media-upload-item{border:1px solid var(--border,#ffffff24);border-radius:14px;overflow:hidden;min-width:0;background:var(--surface,#25252a)}
.media-upload-preview{position:relative;aspect-ratio:4/3;overflow:hidden;background:#151519}
.media-upload-preview :deep(img),.media-upload-preview video{width:100%;height:100%;object-fit:cover}
.media-upload-preview .cover-tag{left:8px;right:auto;top:8px;bottom:auto}
.media-upload-details{display:grid;gap:6px;padding:10px;min-width:0}.media-upload-details strong{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px}.media-upload-details small{color:var(--muted,#aaa);min-height:20px;overflow-wrap:anywhere}.media-upload-details progress{width:100%;accent-color:#c078e9}.media-upload-actions{display:flex;align-items:center;gap:4px;flex-wrap:wrap}.media-upload-actions .icon-btn{min-width:36px;min-height:36px}.media-remove{margin-left:auto}.album-create-inline{display:flex;gap:8px;flex-wrap:wrap}.album-create-inline input{flex:1;min-width:120px}.album-create-inline button{white-space:nowrap}
.panorama-upload-action{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:12px 0}.panorama-upload-action small{flex:1;min-width:160px;line-height:1.5}</style>
