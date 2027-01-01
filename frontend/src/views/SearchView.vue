<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {auth,errorText,formatDate,type Post,type User} from '../api'
import {smartSearch,smartSearchHandoff,takeSmartSearch,type SearchInput,type SearchMedia,type SearchSort,type SearchType,type SearchAlbum} from '../intelligence-search'
import PostCard from '../components/PostCard.vue'
import StatePanel from '../components/StatePanel.vue'
import Avatar from '../components/Avatar.vue'
import Icon from '../components/Icon.vue'
const route=useRoute(),router=useRouter()
const q=ref(''),type=ref<SearchType>('posts'),media=ref<SearchMedia|''>(''),sort=ref<SearchSort>('relevance')
const tags=ref(''),category=ref(''),fromDate=ref(''),toDate=ref(''),bounds=ref(''),advanced=ref(false)
const posts=ref<Post[]>([]),users=ref<User[]>([]),albums=ref<SearchAlbum[]>([])
const total=ref(0),hasMore=ref(false),loading=ref(false),error=ref(''),filterError=ref(''),searched=ref(false),lastFailedAppend=ref(false)
const types=[{id:'posts',label:'Публикации'},{id:'users',label:'Люди'},{id:'albums',label:'Альбомы'}] as const
const mediaOptions=[{id:'',label:'Все'},{id:'image',label:'Фото'},{id:'video',label:'Видео'}] as const
const resultCount=computed(()=>type.value==='posts'?posts.value.length:type.value==='users'?users.value.length:albums.value.length)
const hasFilters=computed(()=>type.value==='posts'&&!!(media.value||tags.value.trim()||category.value.trim()||fromDate.value||toDate.value||bounds.value.trim()))
let controller:AbortController|undefined,timer:ReturnType<typeof setTimeout>|undefined,serial=0,active=false,offset=0
let lastRequest:SearchInput|undefined
function cancel(){serial++;controller?.abort();controller=undefined;if(timer!==undefined){clearTimeout(timer);timer=undefined}loading.value=false}
function clearResults(){posts.value=[];users.value=[];albums.value=[];offset=0;total.value=0;hasMore.value=false;searched.value=false;error.value='';lastFailedAppend.value=false}
function createInput():SearchInput|null{
 filterError.value=''
 const input:SearchInput={q:q.value.trim().slice(0,120),type:type.value,sort:sort.value,limit:20,offset:0}
 if(type.value!=='posts')return input
 if(media.value)input.media=media.value
 const selectedTags=[...new Set(tags.value.split(',').map(x=>x.trim().replace(/^#/, '')).filter(Boolean))]
 if(selectedTags.length>10||selectedTags.some(x=>x.length>64)){filterError.value='Укажите не более 10 тегов до 64 символов.';return null}
 if(selectedTags.length)input.tags=selectedTags
 if(category.value.trim())input.category=category.value.trim()
 if(fromDate.value&&toDate.value&&fromDate.value>toDate.value){filterError.value='Дата начала должна быть не позже даты окончания.';return null}
 if(fromDate.value)input.from=fromDate.value
 if(toDate.value)input.to=toDate.value
 if(bounds.value.trim()){
  const raw=bounds.value.split(',').map(s=>s.trim()),numbers=raw.map(Number)
  if(raw.length!==4||raw.some(x=>!x)||numbers.some(n=>!Number.isFinite(n))){filterError.value='Границы: четыре числа через запятую (запад, юг, восток, север).';return null}
  const [west,south,east,north]=numbers as [number,number,number,number]
  if(west< -180||east>180||south< -90||north>90||west>=east||south>=north){filterError.value='Проверьте границы: долгота −180…180, широта −90…90, запад < восток, юг < север.';return null}
  input.bbox=[west,south,east,north]
 }
 return input
}
async function run(append=false){
 if(!active||append&&(!hasMore.value||loading.value||!lastRequest))return
 cancel()
 if(!append){clearResults();lastRequest=createInput()||undefined;if(!lastRequest)return}
 const request=lastRequest!,n=serial,ctrl=new AbortController();controller=ctrl;loading.value=true;error.value='';lastFailedAppend.value=false
 try{
  const result=await smartSearch({...request,offset:append?offset:0},ctrl.signal)
  if(n!==serial||!active||result.type!==type.value)return
  const merge=<T extends {id:number}>(previous:T[],next:T[])=>{const seen=new Set(previous.map(x=>x.id));return [...previous,...next.filter(x=>!seen.has(x.id))]}
  if(result.type==='posts')posts.value=append?merge(posts.value,result.results):result.results
  else if(result.type==='users')users.value=append?merge(users.value,result.results):result.results
  else albums.value=append?merge(albums.value,result.results):result.results
  offset+=result.results.length;total.value=result.total_count;hasMore.value=result.has_more&&result.results.length>0&&offset<=2000;searched.value=true
 }catch(e){if(n===serial&&active&&!(e instanceof DOMException&&e.name==='AbortError')){error.value=errorText(e);lastFailedAppend.value=append}}
 finally{if(n===serial){controller=undefined;loading.value=false}}
}
function debounce(){
 if(!active)return
 cancel();clearResults();filterError.value=''
 loading.value=true
 timer=setTimeout(()=>{timer=undefined;void run()},280)
}
function submit(){void run()}
function clearQuery(){q.value='';submit()}
function resetFilters(){media.value='';tags.value='';category.value='';fromDate.value='';toDate.value='';bounds.value='';submit()}
function selectType(value:SearchType){if(type.value===value)return;type.value=value;sort.value='relevance';submit()}
function selectMedia(value:SearchMedia|''){if(media.value===value)return;media.value=value;submit()}
function updatePost(post:Post){posts.value=posts.value.map(p=>p.id===post.id?post:p)}
function retry(){void run(lastFailedAppend.value)}
function consumeLegacy(value:unknown){
 if(typeof value==='string'){q.value=value.slice(0,120);const {q:_,...query}=route.query;void router.replace({name:'search',query});return true}
 return false
}
watch(q,debounce,{flush:'sync'})
watch(()=>auth.user?.id,()=>{if(active)submit()},{flush:'sync'})
watch(()=>route.query.q,value=>{if(active&&route.name==='search'&&consumeLegacy(value))submit()})
watch(smartSearchHandoff,value=>{if(active&&route.name==='search'&&value){const incoming=takeSmartSearch();if(incoming!==undefined){q.value=incoming;type.value='posts';submit()}}})
onMounted(()=>{const pending=takeSmartSearch();if(!consumeLegacy(route.query.q)&&pending!==undefined)q.value=pending;active=true;submit()})
onBeforeUnmount(()=>{active=false;cancel();clearResults();q.value=''})
</script>
<template>
 <section class="page-section photo-search-page smart-search-page">
  <div class="photo-search-heading"><p class="overline">Умный поиск</p><h1>Найти вдохновение<span class="accent">.</span></h1><p class="muted">По словам, формам слов и похожим написаниям. Ищите место, человека или тему.</p></div>
  <form class="search-panel photo-search glass-pill smart-search-input" role="search" @submit.prevent="submit"><Icon name="search" :size="22"/><input v-model="q" placeholder="Например, горы или Петербург" aria-label="Поисковый запрос" maxlength="120" type="search" autocomplete="off" spellcheck="false"><button v-if="q" type="button" class="icon-btn search-clear" aria-label="Очистить поиск" @click="clearQuery"><Icon name="close" :size="17"/></button><button class="button primary" type="submit">Найти</button></form>
  <div class="segmented search-types" role="group" aria-label="Что искать"><button v-for="tab in types" :key="tab.id" :class="{active:type===tab.id}" :aria-pressed="type===tab.id" @click="selectType(tab.id)">{{tab.label}}</button></div>
  <div class="smart-search-toolbar">
   <div v-if="type==='posts'" class="search-media" role="group" aria-label="Тип медиа"><button v-for="item in mediaOptions" :key="item.id" class="glass-pill" :class="{selected:media===item.id}" :aria-pressed="media===item.id" @click="selectMedia(item.id)">{{item.label}}</button></div>
   <label class="search-sort"><span class="visually-hidden">Сортировка</span><select v-model="sort" aria-label="Сортировка" @change="submit"><option value="relevance">По релевантности</option><option value="recent">Сначала новые</option></select></label>
   <button v-if="type==='posts'" class="button secondary filter-button" :aria-expanded="advanced" aria-controls="smart-filters" @click="advanced=!advanced"><Icon name="sliders" :size="18"/>Фильтры<span v-if="hasFilters" class="filter-dot" aria-label="Фильтры применены"></span></button>
  </div>
  <form v-if="advanced&&type==='posts'" id="smart-filters" class="panel form-stack smart-filters" @submit.prevent="submit">
   <div class="form-two"><label>Теги<input v-model="tags" maxlength="650" placeholder="горы, путешествия"></label><label>Категория<input v-model="category" maxlength="80" placeholder="Природа"></label></div>
   <div class="form-two"><label>Дата от<input v-model="fromDate" type="date"></label><label>Дата до<input v-model="toDate" type="date"></label></div>
   <label>Область на карте (необязательно)<input v-model="bounds" maxlength="100" placeholder="30, 59, 31, 60"><small class="muted">Запад, юг, восток, север в градусах WGS84.</small></label>
   <p v-if="filterError" class="inline-error" role="alert">{{filterError}}</p>
   <div class="form-actions"><button type="button" class="button secondary" @click="resetFilters">Сбросить</button><button class="button primary" type="submit">Применить фильтры</button></div>
  </form>
  <p v-if="filterError&&!(advanced&&type==='posts')" class="inline-error" role="alert">{{filterError}}</p>
  <div class="section-header compact-heading"><h2>{{q.trim()||hasFilters?'Результаты поиска':type==='posts'?'Все публикации':type==='users'?'Люди':'Публичные альбомы'}}</h2><span v-if="searched&&!loading&&!error" class="muted small" role="status">Найдено: {{total}}</span></div>
  <StatePanel kind="search" :loading="loading&&!resultCount" :empty="searched&&!error&&!loading&&!resultCount" :error="error&&!resultCount?error:undefined" title="Ничего не найдено" :description="q.trim()||hasFilters?'Попробуйте другое написание или уберите фильтры.':type==='albums'?'Открытые альбомы появятся здесь, когда авторы поделятся подборками.':type==='users'?'Здесь появятся публичные профили.':'Новые публикации появятся здесь.'" @retry="retry"><button v-if="hasFilters" class="button secondary" @click="resetFilters">Сбросить фильтры</button><button v-else-if="q" class="button secondary" @click="clearQuery">Очистить запрос</button><RouterLink v-else-if="type==='posts'" class="button secondary" :to="{name:'publish'}">Создать публикацию</RouterLink></StatePanel>
  <div v-if="type==='posts'" class="post-grid search-grid"><PostCard v-for="post in posts" :key="post.id" :post="post" @updated="updatePost"/></div>
  <div v-else-if="type==='users'" class="smart-result-list">
   <RouterLink v-for="person in users" :key="person.id" class="smart-person panel" :to="{name:'profile',params:{id:person.id}}"><Avatar :name="person.username" :url="person.avatar_url" :size="54"/><div><strong>{{person.username}}</strong><p v-if="person.bio" class="muted small">{{person.bio}}</p></div><Icon name="chevron"/></RouterLink>
  </div>
  <div v-else class="smart-result-list">
   <RouterLink v-for="album in albums" :key="album.id" class="smart-album panel" :to="{name:'album',params:{id:album.id}}"><span class="album-icon"><Icon name="image" :size="30"/></span><div><strong>{{album.title}}</strong><p v-if="album.description" class="muted small">{{album.description}}</p><small class="muted">{{album.posts_count}} публикаций · {{formatDate(album.updated_at||album.created_at)}}</small></div><Icon name="chevron"/></RouterLink>
  </div>
  <p v-if="error&&resultCount" class="inline-error" role="alert">{{error}} <button class="text-btn" @click="retry">Повторить</button></p>
  <div v-if="hasMore" class="load-more"><button class="button secondary glass-pill" :disabled="loading" @click="run(true)">{{loading?'Загрузка…':'Показать ещё'}}</button></div>
 </section>
</template>
<style scoped>
.smart-search-page{width:min(100%,720px);}
.smart-search-input{margin-bottom:14px;}
.smart-search-input:focus-within{outline:2px solid var(--accent);}
.smart-search-page .photo-search-heading .overline{text-align:center;}
.smart-search-input input::-webkit-search-cancel-button{display:none;}
.search-types{max-width:560px;margin:0 auto 13px;}
.search-types button{min-height:44px;}
.smart-search-toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:16px;}
.search-media{display:flex;flex-wrap:wrap;gap:5px;margin-right:auto;}
.search-media button{min-height:40px;padding:6px 14px;color:var(--text);font-size:13px;}
.search-media .selected{background:var(--accent-soft);border-color:var(--accent);color:var(--accent);}
.search-sort{margin-left:auto;max-width:100%;}
.search-sort select{font-size:13px;min-height:44px;padding:8px;max-width:100%;}
.filter-button{min-height:44px;padding:8px 13px;}
.filter-dot{width:7px;height:7px;background:var(--accent);border-radius:50%;}
.smart-filters{margin-bottom:16px;}
.smart-filters .form-two{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;min-width:0;}
.smart-filters .form-actions{justify-content:flex-end;flex-wrap:wrap;}
.smart-filters input{min-width:0;width:100%;}
.smart-result-list{display:flex;flex-direction:column;gap:8px;}
.smart-person,.smart-album{display:flex;align-items:center;gap:12px;padding:14px;text-decoration:none;color:var(--text);min-width:0;}
.smart-person>div,.smart-album>div{flex:1;min-width:0;overflow-wrap:anywhere;}
.smart-person p,.smart-album p{margin:4px 0;}
.smart-person>svg,.smart-album>svg{flex:none;color:var(--accent);}
.album-icon{flex:none;display:grid;place-items:center;width:54px;height:54px;background:var(--accent-soft);border-radius:12px;color:var(--accent);}
@media(max-width:680px){.smart-search-toolbar{gap:6px}.search-sort{margin-left:0}.search-media{width:100%;margin-right:0}.search-types button{font-size:12px;padding:6px}.smart-filters .form-two{grid-template-columns:1fr}.smart-person,.smart-album{padding:10px;gap:9px}}
</style>
