<script setup lang="ts">
import {computed,onMounted,ref,nextTick,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {auth,errorText,getPost,setLike,normalizeCount,type Post} from '../api'
import PostReactions from '../components/PostReactions.vue'
import PanoramaLaunch from '../components/PanoramaLaunch.vue'
import MediaBadge from '../components/MediaBadge.vue'
import {usePosts} from '../usePosts'
import {initialMapViewState,type MapViewMode,type MapViewState} from '../map/viewMode'
import MapCanvas from '../components/MapCanvas.vue'
import StatePanel from '../components/StatePanel.vue'
import Icon from '../components/Icon.vue'
import Photo from '../components/Photo.vue'
const route=useRoute(),router=useRouter()
const {posts,loading,error,total,load,retry,hasMore,more,update}=usePosts(100)
const bounds=ref(''),bboxUsed=ref(''),selected=ref<number|null>(null),canvas=ref<InstanceType<typeof MapCanvas>>()
const located=computed(()=>posts.value.filter(p=>p.location?.coordinates?.length===2))
const active=computed(()=>located.value.find(p=>p.id===selected.value))
const q=ref('')
const likeBusy=ref(new Set<number>()),engageError=ref('')
async function like(post:Post){
 if(!auth.user){void router.push({name:'auth',query:{next:route.fullPath}});return}
 if(likeBusy.value.has(post.id))return
 likeBusy.value=new Set([...likeBusy.value,post.id]);engageError.value=''
 try{const result=await setLike(post.id,!post.liked_by_me) as {likes_count?:number;liked_by_me?:boolean}|undefined
  const current=posts.value.find(p=>p.id===post.id)
  if(current&&result&&typeof result.likes_count==='number')update({...current,likes_count:result.likes_count,liked_by_me:result.liked_by_me??!post.liked_by_me})
  else if(current)update(await getPost(post.id))
 }catch(e){engageError.value=errorText(e)}finally{const next=new Set(likeBusy.value);next.delete(post.id);likeBusy.value=next}
}
function updateReaction(post:Post){const current=posts.value.find(p=>p.id===post.id);if(current)update({...current,reactions:post.reactions,my_reaction:post.my_reaction})}

const view=ref<MapViewState>(initialMapViewState)
const terrainLabel=computed(()=>({off:'',loading:'Загружаем DEM…',ready:'Рельеф загружен',partial:'Часть DEM недоступна',unavailable:'Рельеф недоступен'})[view.value.terrainStatus])
function switchMode(mode:MapViewMode){canvas.value?.setViewMode(mode)}
function tilt(event:Event){canvas.value?.setViewPitch(Number((event.target as HTMLInputElement).value))}
function rotate(event:Event){canvas.value?.setViewBearing(Number((event.target as HTMLInputElement).value))}
onMounted(async()=>{await load();await nextTick();canvas.value?.fit();const id=Number(route.query.post);if(id>0&&located.value.find(p=>p.id===id))selected.value=id})
watch(()=>selected.value,id=>{if(id&&!located.value.find(p=>p.id===id))selected.value=null})
async function searchArea(){if(!bounds.value)return;bboxUsed.value=bounds.value;selected.value=null;await load({title:q.value.trim(),bbox:bboxUsed.value})}
async function reset(){bboxUsed.value='';selected.value=null;q.value='';await load();await nextTick();canvas.value?.fit()}
</script>
<template>
 <section class="page-section map-page">
  <div class="page-heading map-heading"><div><p class="overline">Карта мира</p><h1>Новые места<span class="accent">.</span></h1><p class="lead">Выберите точку или найдите фотографии в видимой области.</p></div><div class="map-view-actions">
   <div class="segmented map-mode-switch" role="group" aria-label="Режим карты">
    <button type="button" :class="{active:view.mode==='2d'}" :aria-pressed="view.mode==='2d'" :disabled="!view.available" aria-label="Плоская карта 2D" @click="switchMode('2d')">2D</button>
    <button type="button" :class="{active:view.mode==='globe'}" :aria-pressed="view.mode==='globe'" :disabled="!view.available" aria-label="Глобус 3D" title="Объёмный глобус" @click="switchMode('globe')">3D</button>
    <button v-if="view.terrainConfigured" type="button" :class="{active:view.mode==='terrain'}" :aria-pressed="view.mode==='terrain'" :disabled="!view.available||!view.terrainAvailable" aria-label="Рельеф 3D" title="Объёмный рельеф из настроенного DEM" @click="switchMode('terrain')">Рельеф</button>
   </div>
   <button class="button secondary" @click="reset"><Icon name="globe" :size="18"/>Все места</button>
  </div></div>
  <div v-if="view.available&&view.mode!=='2d'" class="map-camera-panel">
   <div class="map-camera-heading"><strong>{{view.mode==='globe'?'Глобус':'3D-рельеф'}}</strong><span v-if="view.mode==='terrain'&&terrainLabel" class="muted small" role="status">{{terrainLabel}}</span><span v-else-if="!view.terrainConfigured" class="muted small">Без DEM</span></div>
   <label>Наклон <span>{{Math.round(view.camera.pitch)}}°</span><input type="range" min="0" max="60" step="1" :value="view.camera.pitch" aria-label="Наклон 3D карты" @change="tilt"></label>
   <label>Поворот <span>{{Math.round(view.camera.bearing)}}°</span><input type="range" min="-180" max="180" step="1" :value="view.camera.bearing" aria-label="Поворот 3D карты" @change="rotate"></label>
   <button v-if="view.mode==='globe'" class="button secondary map-overview" type="button" @click="canvas?.resetGlobe()"><Icon name="globe" :size="16"/>Обзор</button>
  </div>
  <p v-if="view.fallback" class="map-mode-hint muted small" role="status">3D недоступно в резервном режиме.</p>
  <p v-if="view.message" class="map-mode-hint muted small" role="status">{{view.message}}</p>
  <div class="map-layout">
   <div class="map-main">
    <MapCanvas ref="canvas" :posts="located" :selected="selected" three-d @view-state="view=$event" @bounds="bounds=$event" @select="selected=$event"/>
    <form class="map-toolbar" @submit.prevent="searchArea"><Icon name="search" :size="20"/><input v-model="q" aria-label="Фильтр фотографий на карте" placeholder="Фильтр по названию"><button class="button primary" :disabled="loading||!bounds">Искать здесь</button></form>
    <div v-if="active" class="map-selected">
     <Photo :src="active.images?.[0]?.thumb_url" :alt="active.title"/>
     <div class="map-selected-body"><strong>{{active.title}}</strong><small>{{active.place_name||active.location?.coordinates.map(n=>n.toFixed(3)).join(', ')}}</small><div class="map-engage"><button type="button" class="text-btn map-like" :class="{liked:active.liked_by_me}" :aria-label="active.liked_by_me?'Убрать лайк':'Поставить лайк'" :aria-pressed="!!active.liked_by_me" :disabled="likeBusy.has(active.id)" @click="like(active)"><Icon name="heart" :size="18"/>{{normalizeCount(active.likes_count)}}</button><PostReactions :post="active" compact @updated="updateReaction"/><PanoramaLaunch :media="active.images?.[0]" :title="active.title" compact/><RouterLink :to="{name:'post',params:{id:active.id}}" class="inline-link" aria-label="Открыть публикацию"><Icon name="arrow" :size="18"/></RouterLink></div></div>
     <button class="icon-btn" aria-label="Закрыть" @click="selected=null"><Icon name="close"/></button>
    </div>
   </div>
   <aside class="map-results"><div class="section-header"><div><p class="overline">Геопривязка</p><h2>Фотографии</h2></div><span class="muted small">{{located.length}}<span v-if="total>posts.length">+</span></span></div>
    <StatePanel kind="map" compact :loading="loading&&!located.length" :empty="!loading&&!error&&!located.length" :error="error&&!located.length?error:undefined" title="Нет отметок" :description="bboxUsed?'В выбранной области ничего не найдено. Измените область или фильтр.':'На карте пока нет опубликованных фото и видео с местоположением.'" @retry="retry"><button v-if="bboxUsed" class="button secondary" type="button" @click="reset">Все места</button><RouterLink v-else class="button primary" :to="{name:'publish'}">Добавить публикацию</RouterLink></StatePanel><p v-if="engageError" class="inline-error" role="alert">{{engageError}}</p><p v-if="error&&located.length" class="inline-error" role="alert">{{error}} <button class="text-btn" @click="more">Повторить</button></p>
    <div v-for="post in located" :key="post.id" class="map-list-item" :class="{selected:post.id===selected}">
     <button class="map-result-button" :aria-pressed="post.id===selected" @click="selected=post.id"><span class="map-list-thumbnail"><Photo :src="post.images?.[0]?.thumb_url || post.images?.[0]?.preview_url" :alt="post.title"/><MediaBadge :media="post.images?.[0]"/></span><span><strong>{{post.title}}</strong><small><Icon name="location" :size="14"/>{{post.place_name||'Место на карте'}}</small></span></button><div class="map-list-engage"><button type="button" class="text-btn map-like" :class="{liked:post.liked_by_me}" :aria-label="(post.liked_by_me?'Убрать лайк: ':'Поставить лайк: ')+post.title" :aria-pressed="!!post.liked_by_me" :disabled="likeBusy.has(post.id)" @click="like(post)"><Icon name="heart" :size="16"/>{{normalizeCount(post.likes_count)}}</button><PostReactions :post="post" compact @updated="updateReaction"/><RouterLink :to="{name:'post',params:{id:post.id}}" class="icon-btn" :aria-label="'Открыть '+post.title"><Icon name="chevron" :size="18"/></RouterLink></div>
    </div><button v-if="hasMore" class="button secondary wide" :disabled="loading" @click="more">Показать ещё</button>
   </aside>
  </div>
 </section>
</template>

<style scoped>
.map-view-actions{display:flex;align-items:center;justify-content:flex-end;gap:8px;flex-wrap:wrap;flex:none}
.map-mode-switch{gap:4px;padding:4px;flex:none;width:auto}
.map-mode-switch button{min-width:42px;flex:none;padding:9px 13px}
.map-camera-panel{display:flex;align-items:center;gap:15px;margin:-8px 0 15px;padding:9px 13px;border:1px solid var(--line);border-radius:13px;background:var(--surface);flex-wrap:wrap}
.map-camera-heading{display:flex;flex-direction:column;gap:1px;line-height:1.3;min-width:85px}
.map-camera-heading strong{font-size:13px}
.map-camera-panel label{display:grid;grid-template-columns:1fr auto;gap:2px 6px;max-width:180px;flex:1;min-width:100px;font-size:11px;color:var(--muted)}
.map-camera-panel label span{font-variant-numeric:tabular-nums;color:var(--ink)}
.map-camera-panel input[type="range"]{grid-column:1/-1;width:100%;height:17px;border:none;padding:0;accent-color:var(--accent);background:transparent}
.map-camera-panel .map-overview{min-height:33px;padding:8px 11px;font-size:12px;margin-left:auto}
.map-mode-hint{margin:-6px 0 12px}
@media(max-width:680px){
 .map-view-actions{justify-content:flex-start;gap:8px;margin-top:8px}
 .map-view-actions>.button{margin-top:0;font-size:12px;min-height:38px;padding:9px 11px}
 .map-camera-panel{margin:0 0 12px;gap:8px;padding:8px 10px}
 .map-camera-heading{min-width:65px}
 .map-camera-panel label{min-width:85px;font-size:10px}
 .map-camera-panel .map-overview{margin-left:0}
}

.map-selected{z-index:6;align-items:flex-start}
.map-selected-body{min-width:0;flex:1}
.map-selected-body>strong{white-space:nowrap;max-width:215px}
.map-engage,.map-list-engage{display:flex;align-items:center;gap:4px;flex-wrap:wrap}
.map-engage .inline-link{min-height:36px;padding:4px 5px}
.map-list-item{align-items:flex-start;flex-wrap:wrap;gap:4px}
.map-result-button{flex:1 1 100%;max-width:100%}
.map-list-engage{margin-left:64px;flex:1;justify-content:flex-end;min-width:0}
.map-list-engage .icon-btn{width:34px;height:34px;min-height:34px}
.map-like{display:inline-flex!important;white-space:nowrap;gap:4px;min-height:36px;font-size:12px;padding:3px 4px;flex:none}
.map-like.liked{color:#f7839d}.map-like.liked :deep(svg){fill:currentColor}
@media(max-width:680px){.map-selected{bottom:42px;left:8px;max-width:calc(100% - 16px);padding:8px;gap:6px;align-items:center}.map-selected>img,.map-selected>:deep(.photo-placeholder){width:60px;height:60px;flex:none}.map-selected-body>strong{max-width:160px}.map-list-engage{margin-left:64px}.map-like{min-height:40px}}
.map-list-thumbnail{position:relative;display:block;flex:none}.map-list-thumbnail :deep(.media-badge){right:2px;top:2px;font-size:9px;padding:2px 3px}.map-list-thumbnail :deep(.media-badge svg){width:11px;height:11px}</style>
