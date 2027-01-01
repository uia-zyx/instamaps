<script setup lang="ts">
import {computed,ref,watch,onBeforeUnmount,defineAsyncComponent} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {auth,errorText,formatDate,getUser,logout,saveUser,uploadMedia,normalizeCount,request,type User,type Post} from '../api'
import {socialStats,setFollowing,listBookmarks,type SocialStats} from '../social-api'
import {usePosts} from '../usePosts'
import Avatar from '../components/Avatar.vue'
import Icon from '../components/Icon.vue'
import StatePanel from '../components/StatePanel.vue'
import Photo from '../components/Photo.vue'
import MediaBadge from '../components/MediaBadge.vue'
import ProfileAlbums from '../components/ProfileAlbums.vue'
const MapCanvas=defineAsyncComponent(()=>import('../components/MapCanvas.vue'))
const route=useRoute(),router=useRouter()
const profile=ref<User|null>(null),loadingProfile=ref(false),profileError=ref(''),editing=ref(false),saving=ref(false),saveError=ref('')
const username=ref(''),bio=ref(''),avatarFile=ref<File|null>(null),avatarPreview=ref(''),avatarInput=ref<HTMLInputElement>()
const filter=ref<Post['status']|'saved'>('published')
const {posts,loading,error,total,hasMore,load,more,retry}=usePosts(18,true)
const owner=computed(()=>!!auth.user&&profile.value?.id===auth.user.id)
const guest=computed(()=>!route.params.id&&!auth.user)
const cover=ref(''),publishedTotal=ref<number|null>(null),mapPosts=ref<Post[]>([]),mapSelected=ref<number|null>(null),mapPost=computed(()=>mapPosts.value.find(p=>p.id===mapSelected.value))
const social=ref<SocialStats|null>(null),socialBusy=ref(false),socialError=ref('')
const savedPosts=ref<Post[]>([]),savedTotal=ref(0),savedLoading=ref(false),savedError=ref('')
const listType=ref<'followers'|'following'|null>(null),people=ref<User[]>([]),peopleCursor=ref<number|null>(null),peopleHasMore=ref(false),peopleLoading=ref(false),peopleError=ref('')
const shownPosts=computed(()=>filter.value==='saved'?savedPosts.value:posts.value)
const shownTotal=computed(()=>filter.value==='saved'?savedTotal.value:total.value)
const shownLoading=computed(()=>filter.value==='saved'?savedLoading.value:loading.value)
const shownError=computed(()=>filter.value==='saved'?savedError.value:error.value)
const shownHasMore=computed(()=>filter.value==='saved'?savedPosts.value.length<savedTotal.value:hasMore.value)
const commentsCount=(p:Post)=>(p as Post&{comments_count?:number}).comments_count??p.comments?.length??0
const tabs=[['published','Галерея'],['draft','Черновики'],['archived','Архив'],['saved','Сохранённые']] as const
let controller:AbortController|undefined,savedController:AbortController|undefined,peopleController:AbortController|undefined,requestNumber=0
function syncPublished(){
 if(!profile.value||filter.value!=='published'||loading.value)return
 const items=posts.value.filter(p=>p.status==='published'&&p.author.id===profile.value?.id)
 if(items.length||!loading.value){
  cover.value=items.find(p=>p.images?.length)?.images[0]?.preview_url||items.find(p=>p.images?.length)?.images[0]?.thumb_url||''
  mapPosts.value=items.filter(p=>p.location?.coordinates?.length===2)
  publishedTotal.value=total.value
 }
}
watch([posts,loading,total],syncPublished,{deep:true})
async function fetchProfile(){
 controller?.abort();savedController?.abort();peopleController?.abort();controller=new AbortController();const n=++requestNumber
 cancelEdit();profileError.value='';loadingProfile.value=true;profile.value=null;cover.value='';mapPosts.value=[];mapSelected.value=null;publishedTotal.value=null;social.value=null;socialError.value='';socialBusy.value=false;listType.value=null;people.value=[];peopleLoading.value=false;peopleHasMore.value=false;savedPosts.value=[];savedLoading.value=false;savedTotal.value=0;savedError.value=''
 try{
  const id=typeof route.params.id==='string'&&route.params.id?route.params.id:auth.user?.id
  if(!id)return
  const p=String(id)===String(auth.user?.id)?auth.user:await getUser(id,controller.signal)
  if(n!==requestNumber||!p)return
  profile.value=p;username.value=p.username;bio.value=p.bio||'';filter.value='published'
  // Social stats are independent of photos; a temporarily unavailable service cannot hide the profile.
  socialStats(p.id,controller.signal).then(result=>{if(n===requestNumber)social.value=result}).catch(e=>{if(n===requestNumber&&!(e instanceof DOMException&&e.name==='AbortError'))socialError.value='Не удалось загрузить подписки'})
  await load({author_id:p.id,status:'published'});if(n===requestNumber)syncPublished()
 }catch(e){if(n===requestNumber&&!(e instanceof DOMException&&e.name==='AbortError'))profileError.value=errorText(e)}
 finally{if(n===requestNumber)loadingProfile.value=false}
}
watch([()=>route.params.id,()=>auth.user?.id],fetchProfile,{immediate:true})
function selectFile(e:Event){const file=(e.target as HTMLInputElement).files?.[0];if(!file)return;if(!/^image\/(jpeg|png|webp)$/.test(file.type)||file.size>10*1024*1024){saveError.value='Выберите JPG, PNG или WebP до 10 МБ';return};if(avatarPreview.value)URL.revokeObjectURL(avatarPreview.value);avatarFile.value=file;avatarPreview.value=URL.createObjectURL(file)}
function cancelEdit(){editing.value=false;username.value=profile.value?.username||'';bio.value=profile.value?.bio||'';saveError.value='';avatarFile.value=null;if(avatarPreview.value)URL.revokeObjectURL(avatarPreview.value);avatarPreview.value=''}
async function save(){
 if(!owner.value)return
 saving.value=true;saveError.value=''
 try{
  const image=avatarFile.value?await uploadMedia(avatarFile.value):null
  profile.value=await saveUser({username:username.value.trim(),bio:bio.value.trim(),...(image?{avatar_url:image.full_url}:{})})
  cancelEdit()
 }catch(e){saveError.value=errorText(e)}finally{saving.value=false}
}
async function follow(){
 if(!profile.value||owner.value||socialBusy.value||!social.value)return
 if(!auth.user){await router.push({name:'auth',query:{next:route.fullPath}});return}
 const id=profile.value.id;socialBusy.value=true;socialError.value=''
 try{const value=await setFollowing(id,!social.value.following_by_me);if(profile.value?.id===id)social.value=value}
 catch(e){if(profile.value?.id===id)socialError.value=errorText(e)}finally{if(profile.value?.id===id)socialBusy.value=false}
}
async function fetchSaved(append=false){
 if(!owner.value||savedLoading.value)return
 savedController?.abort();savedController=new AbortController();const n=requestNumber
 savedLoading.value=true;savedError.value=''
 try{const data=await listBookmarks(append?savedPosts.value.length:0,20,savedController.signal);if(n!==requestNumber||filter.value!=='saved')return;savedPosts.value=append?[...savedPosts.value,...data.posts]:data.posts;savedTotal.value=data.total_count}
 catch(e){if(n===requestNumber&&!(e instanceof DOMException&&e.name==='AbortError'))savedError.value=errorText(e)}finally{if(n===requestNumber)savedLoading.value=false}
}
function selectFilter(value:typeof filter.value){
 filter.value=value
 if(!profile.value)return
 if(value==='saved'){savedPosts.value=[];savedTotal.value=0;void fetchSaved();return}
 savedController?.abort();void load({author_id:profile.value.id,status:value})
}
function showMore(){if(filter.value==='saved')void fetchSaved(true);else void more()}
function retryShown(){if(filter.value==='saved')void fetchSaved();else void retry()}
async function getPeople(kind:'followers'|'following',append=false){
 if(!profile.value)return
 if(!append){peopleController?.abort();listType.value=kind;people.value=[];peopleCursor.value=null;peopleHasMore.value=false}
 if(append&&peopleLoading.value)return
 peopleController=new AbortController();const n=requestNumber,id=profile.value.id
 peopleLoading.value=true;peopleError.value=''
 try{const r=await request<{users:User[];has_more:boolean;next_cursor:number|null}>('/api/v1/users/'+id+'/'+kind+'?limit=20'+(append&&peopleCursor.value?'&after='+peopleCursor.value:''),{signal:peopleController.signal});if(n!==requestNumber||listType.value!==kind)return;people.value=append?[...people.value,...r.users]:r.users;peopleCursor.value=r.next_cursor;peopleHasMore.value=r.has_more}
 catch(e){if(n===requestNumber&&!(e instanceof DOMException&&e.name==='AbortError'))peopleError.value=errorText(e)}finally{if(n===requestNumber&&listType.value===kind)peopleLoading.value=false}
}
function closePeople(){peopleController?.abort();listType.value=null;peopleLoading.value=false}
function signOut(){logout();router.push({name:'feed'})}
onBeforeUnmount(()=>{controller?.abort();savedController?.abort();peopleController?.abort();if(avatarPreview.value)URL.revokeObjectURL(avatarPreview.value)})
</script>
<template>
 <section class="page-section profile-page photo-profile-page">
  <StatePanel kind="profile" v-if="guest" :empty="true" title="Ваш профиль" description="Войдите, чтобы создать свою коллекцию фотографий."><RouterLink to="/auth" class="button primary">Войти</RouterLink></StatePanel>
  <StatePanel kind="profile" v-else :loading="loadingProfile" :error="profileError" @retry="fetchProfile"/>
  <template v-if="profile&&!guest&&!loadingProfile">
   <div class="profile-card photo-profile-card">
    <div class="profile-cover photo-profile-cover" :class="{'has-cover':!!cover}"><Photo v-if="cover" :src="cover" :alt="'Фотография автора '+profile.username" loading="eager"/><span class="cover-label glass-overlay"><Icon name="camera" :size="17"/>Профиль автора</span><div v-if="!cover" class="cover-lines"></div></div>
    <div class="profile-card-body">
     <div class="profile-topline">
      <div class="profile-identity"><Avatar :name="profile.username" :url="profile.avatar_url" :size="96"/><div><h1>{{profile.username}}</h1><p class="muted">@{{profile.username}} <span v-if="profile.created_at">· {{formatDate(profile.created_at)}}</span></p></div></div>
      <div class="profile-actions" v-if="owner"><button class="button secondary" @click="editing=!editing"><Icon name="edit" :size="17"/>Редактировать</button><RouterLink :to="{name:'publish'}" class="button primary"><Icon name="plus" :size="18"/>Новая публикация</RouterLink><button class="icon-btn" title="Выйти" aria-label="Выйти" @click="signOut"><Icon name="logout"/></button></div>
      <div class="profile-actions" v-else><button v-if="social" class="button" :class="social.following_by_me?'secondary':'primary'" :disabled="socialBusy" @click="follow">{{social.following_by_me?'Вы подписаны':'Подписаться'}}</button><RouterLink class="button secondary" :to="'/messages?user='+profile.id"><Icon name="comment" :size="18"/>Сообщение</RouterLink></div>
     </div>
     <div class="profile-stats">
      <div v-if="publishedTotal!==null"><strong>{{normalizeCount(publishedTotal)}}</strong><span>публикаций</span></div>
      <button v-if="social" @click="getPeople('followers')"><strong>{{normalizeCount(social.followers_count)}}</strong><span>подписчиков</span></button>
      <button v-if="social" @click="getPeople('following')"><strong>{{normalizeCount(social.following_count)}}</strong><span>подписок</span></button>
     </div>
     <p class="bio" v-if="profile.bio">{{profile.bio}}</p><p v-else-if="owner" class="muted small">Расскажите о себе и любимых местах.</p>
     <p v-if="socialError" class="inline-error" role="alert">{{socialError}}</p>
    </div>
   </div>
   <form v-if="editing&&owner" class="panel form-stack profile-edit" @submit.prevent="save"><h2>Редактирование профиля</h2><div class="avatar-editor"><Avatar :name="username" :url="avatarPreview||profile.avatar_url" :size="62"/><input ref="avatarInput" type="file" accept="image/jpeg,image/png,image/webp" class="visually-hidden" aria-label="Новый аватар" @change="selectFile"><button class="button secondary" type="button" @click="avatarInput?.click()">Изменить аватар</button></div><label>Имя пользователя<input v-model="username" required minlength="2" maxlength="64"></label><label>О себе<textarea v-model="bio" rows="3" maxlength="500" placeholder="Коротко о себе"></textarea></label><p v-if="saveError" class="inline-error" role="alert">{{saveError}}</p><div class="form-actions"><button type="button" class="button secondary" @click="cancelEdit">Отмена</button><button class="button primary" :disabled="saving">{{saving?'Сохранение…':'Сохранить'}}</button></div></form>
   <section v-if="listType" class="panel profile-people-panel" aria-label="Список подписок"><div class="section-header"><h2>{{listType==='followers'?'Подписчики':'Подписки'}}</h2><button class="icon-btn" aria-label="Закрыть список" @click="closePeople"><Icon name="close"/></button></div><StatePanel kind="profile" compact :loading="peopleLoading&&!people.length" :error="peopleError" :empty="!peopleLoading&&!peopleError&&!people.length" title="Пока никого" description="" @retry="getPeople(listType)"/><RouterLink v-for="person in people" :key="person.id" class="author profile-person" :to="{name:'profile',params:{id:person.id}}"><Avatar :name="person.username" :url="person.avatar_url" :size="42"/><span><strong>{{person.username}}</strong><small v-if="person.bio">{{person.bio}}</small></span><Icon name="chevron"/></RouterLink><button v-if="peopleHasMore" class="button secondary" :disabled="peopleLoading" @click="getPeople(listType,true)">Показать ещё</button></section>
   <section v-if="mapPosts.length" class="profile-map-section"><div class="section-header compact-heading"><h2>Карта фотографий</h2><span class="muted small">{{mapPosts.length}} на карте</span></div><div class="profile-map-holder"><MapCanvas :posts="mapPosts" :selected="mapSelected" @select="mapSelected=$event"/><RouterLink v-if="mapPost" class="profile-map-preview glass-overlay" :to="{name:'post',params:{id:mapPost.id}}"><Photo :src="mapPost.images?.[0]?.thumb_url" :alt="mapPost.title"/><strong>{{mapPost.title}}</strong><Icon name="arrow" :size="17"/></RouterLink></div></section>
   <ProfileAlbums :user-id="profile.id" :owner="owner"/>
   <div class="section-header profile-gallery-heading"><h2>Галерея <span v-if="!shownLoading" class="muted small">{{shownTotal}}</span></h2><div v-if="owner" class="segmented profile-tabs" role="group" aria-label="Статус публикаций"><button v-for="item in tabs" :key="item[0]" :class="{active:filter===item[0]}" :aria-pressed="filter===item[0]" @click="selectFilter(item[0])">{{item[1]}}</button></div></div>
   <StatePanel :kind="filter==='saved'?'saved':'feed'" :loading="shownLoading&&!shownPosts.length" :error="shownError&&!shownPosts.length?shownError:undefined" :empty="!shownLoading&&!shownError&&!shownPosts.length" :title="filter==='saved'?'Нет сохранённых фотографий':'Пока нет публикаций'" :description="filter==='saved'?'Сохраняйте любимые кадры из ленты.':'Здесь появятся фотографии автора.'" @retry="retryShown"><RouterLink v-if="owner&&filter==='saved'" class="button secondary" :to="{name:'feed'}">Перейти в ленту</RouterLink><RouterLink v-else-if="owner&&filter==='published'" class="button primary" :to="{name:'publish'}">Создать публикацию</RouterLink></StatePanel>
   <div class="profile-gallery"><RouterLink v-for="post in shownPosts" :key="post.id" class="gallery-tile" :to="{name:'post',params:{id:post.id}}" :aria-label="post.title"><Photo :src="post.images?.[0]?.preview_url||post.images?.[0]?.thumb_url" :alt="post.title"/><MediaBadge :media="post.images?.[0]"/><span v-if="post.images?.length>1&&post.images?.[0]?.kind!=='video'" class="gallery-multi"><Icon name="image" :size="16"/></span><span class="gallery-caption"><strong>{{post.title}}</strong><span><Icon name="heart" :size="14"/>{{normalizeCount(post.likes_count)}} <Icon name="comment" :size="14"/>{{normalizeCount(commentsCount(post))}}</span></span></RouterLink></div>
   <p v-if="shownError&&shownPosts.length" class="inline-error" role="alert">{{shownError}} <button class="text-btn" @click="showMore">Повторить</button></p><div v-if="shownHasMore" class="load-more"><button class="button secondary" :disabled="shownLoading" @click="showMore">Показать ещё</button></div>
  </template>
 </section>
</template>
