<script setup lang="ts">
import {computed,ref,watch,onBeforeUnmount} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {errorText,getPost,isOwner,savePost,uploadMedia,type Media,type Post,type PostInput} from '../api'
import Icon from '../components/Icon.vue'
import MapCanvas from '../components/MapCanvas.vue'
import Photo from '../components/Photo.vue'
import StatePanel from '../components/StatePanel.vue'
const route=useRoute(),router=useRouter()
type Picture={key:string;file?:File;media?:Media;preview?:string}
let sequence=0,controller:AbortController|undefined,serial=0
const editing=computed(()=>route.name==='edit')
const title=ref(''),description=ref(''),place=ref(''),category=ref(''),tags=ref(''),lat=ref(''),lon=ref(''),status=ref<Post['status']>('published')
const pictures=ref<Picture[]>([]),fileInput=ref<HTMLInputElement>(),loading=ref(false),saving=ref(false),error=ref(''),loadError=ref(''),progress=ref(''),dragging=ref(false)
const coordinates=computed<[number,number]|null>(()=>{if(lat.value.trim()===''||lon.value.trim()==='')return null;const y=Number(lat.value),x=Number(lon.value);return Number.isFinite(x)&&Number.isFinite(y)&&Math.abs(x)<=180&&Math.abs(y)<=90?[x,y]:null})
const invalidCoords=computed(()=>!!(lat.value.trim()||lon.value.trim())&&!coordinates.value)
const geoRequired=computed(()=>status.value==='published')
const geoReady=computed(()=>!invalidCoords.value&&(!geoRequired.value||!!coordinates.value))
const publishReady=computed(()=>geoReady.value&&title.value.trim()!==''&&(!geoRequired.value||pictures.value.length>0))
function release(p:Picture){if(p.preview)URL.revokeObjectURL(p.preview)}
function clear(){pictures.value.forEach(release);pictures.value=[];title.value='';description.value='';place.value='';category.value='';tags.value='';lat.value='';lon.value='';status.value='published'}
async function load(){
 controller?.abort();controller=new AbortController();const n=++serial;clear();loadError.value='';error.value=''
 if(!editing.value)return
 loading.value=true
 try{
  const data=await getPost(String(route.params.id),controller.signal);if(n!==serial)return
  if(!isOwner(data)){loadError.value='Недостаточно прав для редактирования.';return}
  title.value=data.title;description.value=data.description||'';place.value=data.place_name||'';category.value=data.category||'';tags.value=(data.tags||[]).join(', ');status.value=data.status
  if(data.location){lon.value=String(data.location.coordinates[0]);lat.value=String(data.location.coordinates[1])}
  pictures.value=(data.images||[]).map(media=>({key:media.id,media}))
 }catch(e){if(n===serial&&!(e instanceof DOMException&&e.name==='AbortError'))loadError.value=errorText(e)}
 finally{if(n===serial)loading.value=false}
}
watch(()=>route.fullPath,load,{immediate:true})
function addFiles(files:FileList|null){
 error.value=''
 if(!files)return
 for(const file of Array.from(files)){
  if(pictures.value.length>=8){error.value='Можно добавить до 8 фотографий';break}
  if(!/^image\/(jpeg|png|webp)$/.test(file.type)||file.size>10*1024*1024){error.value='Только JPG, PNG или WebP до 10 МБ';continue}
  pictures.value.push({key:'new-'+(++sequence),file,preview:URL.createObjectURL(file)})
 }
 if(fileInput.value)fileInput.value.value=''
}
function drop(event:DragEvent){dragging.value=false;addFiles(event.dataTransfer?.files||null)}
function remove(index:number){const p=pictures.value[index];if(p)release(p);pictures.value.splice(index,1)}
function setPoint(point:[number,number]){if(saving.value)return;lon.value=String(point[0]);lat.value=String(point[1])}
async function submit(target:Post['status']){
 error.value=''
 if(!title.value.trim()){error.value='Введите название';return}
 if(invalidCoords.value){error.value='Введите корректные координаты: широта от −90 до 90, долгота от −180 до 180';return}
 if(target==='published'&&!coordinates.value){error.value='Чтобы опубликовать фотографии, выберите точку на карте или введите координаты места съёмки.';return}
 if(target==='published'&&!pictures.value.length){error.value='Для публикации нужна хотя бы одна фотография';return}
 saving.value=true
 try{
  // Upload sequentially to bound simultaneous image decoding. Retain the completed ID on retry.
  for(let i=0;i<pictures.value.length;i++){
   const pic=pictures.value[i]!
   if(!pic.media&&pic.file){progress.value='Загрузка '+(i+1)+' из '+pictures.value.length;pic.media=await uploadMedia(pic.file)}
  }
  progress.value='Сохранение публикации…'
  const body:PostInput={title:title.value.trim(),description:description.value.trim(),place_name:place.value.trim(),location:coordinates.value?{type:'Point',coordinates:coordinates.value}:null,category:category.value.trim(),tags:[...new Set(tags.value.split(',').map(t=>t.trim().replace(/^#/, '')).filter(Boolean))].slice(0,20),image_ids:pictures.value.map(p=>p.media!.id),status:target}
  const post=await savePost(body,editing.value?Number(route.params.id):undefined)
  await router.replace({name:'post',params:{id:post.id}})
 }catch(e){error.value=errorText(e)}
 finally{saving.value=false;progress.value=''}
}
onBeforeUnmount(()=>{controller?.abort();pictures.value.forEach(release)})
</script>
<template>
 <section class="page-section publish-page">
  <div class="page-heading"><p class="overline">Поделись историей</p><h1>{{editing?'Редактировать публикацию':'Новая публикация'}}<span class="accent">.</span></h1><p class="lead">Добавьте фотографии, описание и точку на карте.</p></div>
  <StatePanel :loading="loading" :error="loadError" @retry="load"/>
  <form v-if="!loading&&!loadError" class="publish-form" @submit.prevent="submit(status)">
   <div class="publish-left">
    <section class="panel"><div class="section-header"><h2><Icon name="image" :size="23"/>Фотографии</h2><small class="muted">{{pictures.length}} / 8</small></div>
     <input ref="fileInput" type="file" class="visually-hidden" accept="image/jpeg,image/png,image/webp" multiple aria-label="Загрузить фотографии" @change="addFiles(($event.target as HTMLInputElement).files)">
     <button v-if="pictures.length<8" type="button" class="drop-area" :class="{dragging}" :disabled="saving" @click="fileInput?.click()" @dragover.prevent="dragging=true" @dragleave.prevent="dragging=false" @drop.prevent="drop"><span class="drop-icon"><Icon name="upload" :size="29"/></span><strong>Перетащите фотографии сюда</strong><span>или нажмите, чтобы выбрать</span><small>JPG, PNG, WebP · до 10 МБ</small></button>
     <div v-if="pictures.length" class="upload-grid"><div v-for="(pic,index) in pictures" :key="pic.key"><Photo :src="pic.preview||pic.media?.preview_url" :alt="'Фотография '+(index+1)"/><button type="button" class="remove-photo" :aria-label="'Убрать фотографию '+(index+1)" :disabled="saving" @click="remove(index)"><Icon name="close" :size="16"/></button><span v-if="index===0" class="cover-tag">Обложка</span></div></div>
    </section>
    <section class="panel form-stack"><h2><Icon name="edit"/>Описание</h2><label>Название <span class="accent">*</span><input v-model="title" required maxlength="160" placeholder="Название вашего кадра"></label><label>История<textarea v-model="description" rows="5" maxlength="4000" placeholder="Расскажите, что сделало это место особенным…"></textarea></label><div class="form-two"><label>Категория<input v-model="category" maxlength="80" placeholder="Например, Природа"></label><label>Теги<input v-model="tags" maxlength="300" placeholder="горы, лес, путешествие"></label></div></section>
   </div>
   <div class="publish-right">
    <section class="panel form-stack"><div class="section-header geo-header"><h2><Icon name="location"/>Место съёмки</h2><span class="publish-geo-badge" :class="{ready:coordinates}">{{coordinates?'Точка выбрана':geoRequired?'Обязательно':'Необязательно'}}</span></div>
     <p id="geo-help" class="muted small">Для публикации нужна геометка. Выберите точку на карте или введите широту и долготу вручную. Координаты опубликованных фотографий видны всем.</p>
     <label>Название места<input v-model="place" maxlength="200" placeholder="Город или место"></label>
     <div class="publish-map"><MapCanvas :point="coordinates" picker @point="setPoint"/></div>
     <div class="form-two"><label>Широта<input v-model="lat" inputmode="decimal" placeholder="от −90 до 90" :aria-required="geoRequired" :aria-invalid="invalidCoords" aria-describedby="geo-help geo-status" :disabled="saving"></label><label>Долгота<input v-model="lon" inputmode="decimal" placeholder="от −180 до 180" :aria-required="geoRequired" :aria-invalid="invalidCoords" aria-describedby="geo-help geo-status" :disabled="saving"></label></div>
     <p id="geo-status" :class="invalidCoords||geoRequired&&!coordinates?'inline-error':'muted small'" role="status">{{invalidCoords?'Укажите широту от −90 до 90 и долготу от −180 до 180.':coordinates?'Геометка установлена.':geoRequired?'Выберите точку, чтобы опубликовать фотографии.':'Черновики и архив можно сохранить без геометки.'}}</p>
     <button v-if="coordinates&&!geoRequired" type="button" class="text-btn" :disabled="saving" @click="lat='';lon=''"><Icon name="close" :size="16"/>Убрать геопривязку</button>
    </section>
    <section class="panel form-stack"><h2>Видимость</h2><label for="post-state">Статус</label><select id="post-state" v-model="status"><option value="published">Опубликовано · видят все</option><option value="draft">Черновик · только я</option><option value="archived">Архив · только я</option></select><p v-if="error" class="inline-error" role="alert">{{error}}</p><p v-if="progress" class="muted small" role="status">{{progress}}</p><button class="button primary wide" :disabled="saving||!publishReady">{{saving?'Сохранение…':editing?'Сохранить изменения':status==='published'?'Опубликовать':'Сохранить'}}</button><button v-if="!editing&&status!=='draft'" class="button secondary wide" type="button" :disabled="saving" @click="submit('draft')">Сохранить черновик</button></section>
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
</style>
