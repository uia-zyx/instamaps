<script setup lang="ts">
import {computed,ref} from 'vue'
import {useRouter} from 'vue-router'
import {auth,errorText,formatDate,getPost,normalizeCount,setLike,publicPageURL,type Post} from '../api'
import {setBookmark} from '../social-api'
import Icon from './Icon.vue'
import Avatar from './Avatar.vue'
import Photo from './Photo.vue'
import MediaBadge from './MediaBadge.vue'
import PostReactions from './PostReactions.vue'
import PanoramaLaunch from './PanoramaLaunch.vue'
type SocialPost=Post&{bookmarked_by_me?:boolean;comments_count?:number}
const props=defineProps<{post:SocialPost}>()
const emit=defineEmits<{updated:[post:SocialPost]}>()
const router=useRouter()
const busy=ref(false),bookmarkBusy=ref(false),error=ref(''),shareStatus=ref('')
const commentCount=computed(()=>props.post.comments_count??props.post.comments?.length??0)
function requireUser(){if(auth.user)return true;void router.push({name:'auth',query:{next:router.currentRoute.value.fullPath}});return false}
async function like(){
 if(busy.value||!requireUser())return
 busy.value=true;error.value=''
 try{const liked=!props.post.liked_by_me;const result=await setLike(props.post.id,liked) as {likes_count?:number;liked_by_me?:boolean}|undefined;if(result&&typeof result.likes_count==='number')emit('updated',{...props.post,likes_count:result.likes_count,liked_by_me:result.liked_by_me??liked});else emit('updated',await getPost(props.post.id))}
 catch(e){error.value=errorText(e)}finally{busy.value=false}
}
async function bookmark(){
 if(bookmarkBusy.value||!requireUser())return
 bookmarkBusy.value=true;error.value=''
 try{const result=await setBookmark(props.post.id,!props.post.bookmarked_by_me);emit('updated',{...props.post,...result})}
 catch(e){error.value=errorText(e)}finally{bookmarkBusy.value=false}
}
async function share(){
 const url=publicPageURL('/post/'+props.post.id)
 try{if(navigator.share){await navigator.share({title:props.post.title,url})}else if(navigator.clipboard){await navigator.clipboard.writeText(url);shareStatus.value='Ссылка скопирована'}else{shareStatus.value=url}}
 catch(e){if(!(e instanceof DOMException&&e.name==='AbortError'))shareStatus.value='Откройте публикацию, чтобы скопировать ссылку'}
}
</script>
<template>
 <article class="post-card photo-post-card">
  <div class="photo-stage">
   <RouterLink class="post-image" :to="{name:'post',params:{id:post.id}}" :aria-label="'Открыть публикацию: '+post.title">
    <Photo :src="post.images?.[0]?.preview_url || post.images?.[0]?.thumb_url" :alt="post.title"/>
   <MediaBadge :media="post.images?.[0]"/>
   </RouterLink>
   <div class="photo-overlay-top">
    <RouterLink class="photo-author glass-overlay" :to="{name:'profile',params:{id:post.author.id}}"><Avatar :name="post.author.username" :url="post.author.avatar_url" :size="34"/><span><strong>{{post.author.username}}</strong><small>{{formatDate(post.created_at)}}</small></span></RouterLink>
    <span v-if="post.status!=='published'" class="photo-counter glass-overlay">{{post.status==='draft'?'Черновик':'Архив'}}</span>
    <span v-else-if="post.images?.length>1" class="photo-counter glass-overlay"><Icon name="image" :size="14"/>{{post.images.length}}</span>
   </div>
   <div class="photo-overlay-bottom">
    <RouterLink v-if="post.location" class="photo-geo glass-overlay" :to="{name:'map',query:{post:post.id}}"><Icon name="location" :size="16"/>{{post.place_name||'На карте'}}</RouterLink>
    <footer class="photo-actions glass-overlay">
     <button class="text-btn like" :class="{liked:post.liked_by_me}" type="button" :disabled="busy" :aria-pressed="!!post.liked_by_me" :aria-label="post.liked_by_me?'Убрать лайк':'Поставить лайк'" @click="like"><Icon name="heart" :size="21"/>{{normalizeCount(post.likes_count)}}</button>
     <RouterLink class="text-btn" :to="{name:'post',params:{id:post.id},hash:'#comments'}" aria-label="Комментарии"><Icon name="comment" :size="20"/>{{normalizeCount(commentCount)}}</RouterLink>
     <span class="text-btn photo-view-count" :aria-label="'Просмотров: '+post.views"><Icon name="eye" :size="18"/>{{normalizeCount(post.views)}}</span>
     <button v-if="post.status==='published'" class="text-btn photo-bookmark" :class="{saved:post.bookmarked_by_me}" :aria-label="post.bookmarked_by_me?'Удалить из сохранённых':'Сохранить публикацию'" :aria-pressed="!!post.bookmarked_by_me" :disabled="bookmarkBusy" @click="bookmark"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 4h12v17l-6-4-6 4z"/></svg></button>
     <button v-if="post.status==='published'" class="text-btn" aria-label="Поделиться" @click="share"><Icon name="link" :size="20"/></button>
    </footer>
   </div>
  </div>
  <div class="post-card-body">
   <div class="photo-caption-head"><RouterLink class="post-title" :to="{name:'post',params:{id:post.id}}">{{post.title}}</RouterLink><span v-if="post.category" class="category">{{post.category}}</span><PanoramaLaunch :media="post.images?.[0]" :title="post.title" :private="post.status!=='published'" compact/><PostReactions :post="post" compact @updated="emit('updated',$event)"/></div>
   <p v-if="post.description" class="post-description">{{post.description}}</p>
   <div v-if="post.tags?.length" class="tags"><RouterLink v-for="tag in post.tags.slice(0,3)" :key="tag" :to="{name:'search',query:{q:tag}}">#{{tag}}</RouterLink></div>
   <p v-if="shareStatus" class="muted small" role="status">{{shareStatus}}</p>
   <p v-if="error" class="inline-error" role="alert">{{error}}</p>
  </div>
 </article>
</template>

<style scoped>
.post-image :deep(.media-badge){top:auto;bottom:72px;right:12px}.photo-actions :is(button,a){min-height:40px;min-width:40px;justify-content:center;}
.photo-actions{gap:4px;}
.photo-author,.photo-actions,.photo-geo{background-color:#17171de0;}
@media (max-width:680px){.photo-actions :is(button,a){min-width:44px;min-height:44px;} .photo-actions{gap:2px;}}
@media(max-width:350px){.photo-actions :is(button,a){min-width:40px;}}
.photo-caption-head :deep(.post-reactions){margin-left:auto}</style>
