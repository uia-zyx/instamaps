<script setup lang="ts">
import {ref,watch,onBeforeUnmount} from 'vue'
import {errorText} from '../api'
import {listAlbums,saveAlbum,type Album} from '../albums-api'
import Icon from './Icon.vue'
import StatePanel from './StatePanel.vue'
const props=defineProps<{userId:number;owner:boolean}>()
const albums=ref<Album[]>([]),cursor=ref<number|null>(null),loading=ref(false),error=ref(''),creating=ref(false),title=ref(''),description=ref(''),visibility=ref<'public'|'private'>('private'),busy=ref(false)
let ctrl:AbortController|undefined,seq=0
async function load(more=false){ctrl?.abort();ctrl=new AbortController();const n=++seq;loading.value=true;error.value='';try{const result=await listAlbums(props.userId,more?cursor.value??undefined:undefined,ctrl.signal);if(n!==seq)return;albums.value=more?[...albums.value,...result.albums]:result.albums;cursor.value=result.has_more?result.next_cursor:null}catch(e){if(n===seq)error.value=errorText(e)}finally{if(n===seq)loading.value=false}}
watch(()=>props.userId,()=>{albums.value=[];cursor.value=null;creating.value=false;void load()},{immediate:true})
onBeforeUnmount(()=>{seq++;ctrl?.abort()})
async function create(){if(!title.value.trim()||busy.value)return;busy.value=true;error.value='';const user=props.userId;try{const a=await saveAlbum({title:title.value.trim(),description:description.value.trim(),visibility:visibility.value});if(props.userId!==user)return;albums.value.unshift(a);creating.value=false;title.value='';description.value='';visibility.value='private'}catch(e){if(props.userId===user)error.value=errorText(e)}finally{busy.value=false}}
</script>
<template><section v-if="owner||albums.length||loading||error" class="profile-albums panel">
 <div class="section-header"><h2><Icon name="grid"/>Альбомы</h2><button v-if="owner" class="button secondary" @click="creating=!creating"><Icon name="plus" :size="17"/>Создать альбом</button></div>
 <form v-if="creating&&owner" class="form-stack" @submit.prevent="create"><label>Название альбома<input v-model="title" maxlength="120" required></label><label>Описание<textarea v-model="description" rows="2" maxlength="2000"/></label><label>Видимость альбома<select v-model="visibility"><option value="private">Личный · только я</option><option value="public">Открытый · видят все</option></select></label><div class="form-actions"><button type="button" class="button secondary" @click="creating=false">Отмена</button><button class="button primary" :disabled="busy||!title.trim()">Создать</button></div></form>
 <p v-if="error" class="inline-error" role="alert">{{error}} <button class="text-btn" @click="load()">Повторить</button></p>
 <div v-if="albums.length" class="album-list"><RouterLink v-for="album in albums" :key="album.id" :to="{name:'album',params:{id:album.id}}" class="album-tile"><Icon name="grid" :size="24"/><span><strong>{{album.title}}</strong><small>{{album.posts_count}} публикаций · {{album.visibility==='private'?'Личный':'Открытый'}}</small></span><Icon name="chevron" :size="18"/></RouterLink></div>
 <StatePanel v-else-if="!creating" kind="album" compact :loading="loading" :empty="!loading&&!error" title="Пока нет альбомов" description="Объедините публикации по поездкам, местам и темам."/><button v-if="cursor" :disabled="loading" class="button secondary" @click="load(true)">Показать ещё альбомы</button>
 </section></template>
<style scoped>
.profile-albums{margin:18px 0}.section-header{flex-wrap:wrap;gap:8px}.album-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,220px),1fr));gap:10px}.album-tile{border:1px solid var(--border,#ffffff24);border-radius:14px;padding:14px;display:flex;align-items:center;gap:12px;min-width:0}.album-tile span{display:grid;gap:4px;flex:1;min-width:0}.album-tile strong{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.album-tile small{color:var(--muted,#aaa);font-size:12px}.album-tile:hover{border-color:currentColor}.form-stack{margin-bottom:14px}
</style>
