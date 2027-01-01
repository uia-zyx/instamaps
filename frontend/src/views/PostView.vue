<script setup lang="ts">
import {computed,ref,watch,onBeforeUnmount,nextTick,defineAsyncComponent} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {publicPageURL,auth,addComment,deletePost,errorText,formatDate,getComments,getPost,isOwner,normalizeCount,setLike,type Comment,type Post} from '../api'
import Icon from '../components/Icon.vue'
import Photo from '../components/Photo.vue'
import MediaBadge from '../components/MediaBadge.vue'
import MediaVideo from '../components/MediaVideo.vue'
import PostReactions from '../components/PostReactions.vue'
import {isVideo,isPanorama} from '../media-api'
import Avatar from '../components/Avatar.vue'
import StatePanel from '../components/StatePanel.vue'
import PhotoViewer from '../components/PhotoViewer.vue'
import {editComment,deleteComment,setBookmark} from '../social-api'
const MapCanvas=defineAsyncComponent(()=>import('../components/MapCanvas.vue'))
const route=useRoute(),router=useRouter()
const post=ref<Post|null>(null),comments=ref<Comment[]>([]),loading=ref(false),error=ref(''),actionError=ref(''),commentError=ref(''),commentText=ref(''),commentBusy=ref(false),likeBusy=ref(false),imageIndex=ref(0),confirmDelete=ref(false),deleting=ref(false),shareStatus=ref('')
const viewerOpen=ref(false),commentsLoading=ref(false),commentsFailed=ref(false)
const editingComment=ref<string|number|null>(null),editingText=ref(''),confirmComment=ref<string|number|null>(null),commentActionBusy=ref(false),bookmarkBusy=ref(false)
const bookmarked=computed(()=>!!(post.value as (Post&{bookmarked_by_me?:boolean})|null)?.bookmarked_by_me)
const editedComment=(c:Comment)=>!!(c as Comment&{editedAt?:string}).editedAt
const ownsComment=(c:Comment)=>!!auth.user&&String(c.userId)===String(auth.user.id)
const owner=computed(()=>post.value?isOwner(post.value):false)
const mapPosts=computed(()=>post.value?[post.value]:[])
let controller:AbortController|undefined,serial=0
async function load(){
 controller?.abort();controller=new AbortController();const n=++serial
 loading.value=true;error.value='';editingComment.value=null;confirmComment.value=null;commentText.value='';editingText.value='';confirmDelete.value=false;viewerOpen.value=false;shareStatus.value='';commentsLoading.value=false;commentsFailed.value=false;post.value=null;comments.value=[];imageIndex.value=0;actionError.value='';commentError.value=''
 try{
  const data=await getPost(String(route.params.id),controller.signal);if(n!==serial)return;post.value=data
  comments.value=data.comments||[]
  void loadComments(data.id,n)
 }catch(e){if(n===serial&&!(e instanceof DOMException&&e.name==='AbortError'))error.value=errorText(e)}
 finally{if(n===serial){loading.value=false;if(route.hash==='#comments'){await nextTick();focusComments()}}}
}
watch([()=>route.params.id,()=>auth.user?.id],load,{immediate:true})
onBeforeUnmount(()=>{serial++;controller?.abort()})
async function loadComments(id=post.value?.id,n=serial){if(!id)return;commentsLoading.value=true;commentsFailed.value=false;commentError.value='';try{const c=await getComments(id);if(n===serial)comments.value=c}catch(e){if(n===serial){commentsFailed.value=true;commentError.value=errorText(e)}}finally{if(n===serial)commentsLoading.value=false}}
function focusComments(){if(route.hash==='#comments')nextTick(()=>{const el=document.getElementById('comments');el?.scrollIntoView({block:'start'});el?.focus({preventScroll:true})})}
watch(()=>route.hash,focusComments)
async function like(){
 if(!post.value||likeBusy.value)return
 if(!auth.user){router.push({name:'auth',query:{next:route.fullPath}});return}
 likeBusy.value=true;actionError.value=''
 const id=post.value.id,liked=!post.value.liked_by_me
 try{
  const result=await setLike(id,liked) as {likes_count?:number;liked_by_me?:boolean}|undefined
  if(post.value?.id===id){if(result&&typeof result.likes_count==='number'){post.value.likes_count=result.likes_count;post.value.liked_by_me=result.liked_by_me??liked}else post.value=await getPost(id)}
 }catch(e){actionError.value=errorText(e)}
 finally{likeBusy.value=false}
}
async function submitComment(){
 if(!post.value||commentsLoading.value||commentBusy.value||!commentText.value.trim())return
 if(!auth.user){router.push({name:'auth',query:{next:route.fullPath}});return}
 commentBusy.value=true;commentError.value='';const id=post.value.id
 try{const result=await addComment(id,commentText.value.trim());if(post.value?.id===id) {comments.value.push(result);commentText.value=''}}
 catch(e){commentError.value=errorText(e)}
 finally{commentBusy.value=false}
}
async function saveComment(id:string|number){
 if(!post.value||!editingText.value.trim()||commentActionBusy.value)return
 const postId=post.value.id;commentActionBusy.value=true;commentError.value=''
 try{const c=await editComment(postId,id,editingText.value.trim());if(post.value?.id===postId){comments.value=comments.value.map(old=>String(old.id)===String(id)?c:old);editingComment.value=null;editingText.value=''}}
 catch(e){commentError.value=errorText(e)}finally{commentActionBusy.value=false}
}
async function removeComment(id:string|number){
 if(!post.value||commentActionBusy.value)return
 const postId=post.value.id;commentActionBusy.value=true;commentError.value=''
 try{await deleteComment(postId,id);if(post.value?.id===postId){comments.value=comments.value.filter(c=>String(c.id)!==String(id));if(editingComment.value===id)editingComment.value=null}}
 catch(e){commentError.value=errorText(e)}finally{commentActionBusy.value=false;confirmComment.value=null}
}
async function bookmark(){
 if(!post.value||bookmarkBusy.value||post.value.status!=='published')return
 if(!auth.user){await router.push({name:'auth',query:{next:route.fullPath}});return}
 const id=post.value.id;bookmarkBusy.value=true;actionError.value=''
 try{const result=await setBookmark(id,!bookmarked.value);if(post.value?.id===id)Object.assign(post.value,result)}
 catch(e){actionError.value=errorText(e)}finally{bookmarkBusy.value=false}
}
async function share(){
 if(!post.value)return;const url=publicPageURL('/post/'+post.value.id)
 try{if(navigator.share){await navigator.share({title:post.value?.title,text:post.value?.description,url})}else if(navigator.clipboard){await navigator.clipboard.writeText(url);shareStatus.value='Ссылка скопирована'}else{shareStatus.value=url}}
 catch(e){if(!(e instanceof DOMException&&e.name==='AbortError'))shareStatus.value='Скопируйте ссылку из адресной строки'}
}
async function remove(){if(!post.value||!owner.value)return;deleting.value=true;actionError.value='';try{await deletePost(post.value.id);await router.replace({name:'profile'})}catch(e){actionError.value=errorText(e)}finally{deleting.value=false;confirmDelete.value=false}}
</script>
<template>
 <section class="page-section post-page">
  <RouterLink class="inline-link back-link" to="/feed"><Icon name="back" :size="19"/>К ленте</RouterLink>
  <StatePanel :loading="loading" :error="error" @retry="load"/>
  <template v-if="post&&!loading">
   <div class="post-detail">
    <div class="detail-media">
     <div class="detail-photo"><MediaVideo v-if="post.images[imageIndex]&&isVideo(post.images[imageIndex])" :key="post.images[imageIndex]!.id" :media="post.images[imageIndex]!" :private="post.status!=='published'" :active="!viewerOpen"/><button v-else-if="post.images?.length" type="button" class="photo-enlarge" :aria-label="isPanorama(post.images?.[imageIndex])?'Открыть панораму 360°':'Открыть фотографию на весь экран'" @click="viewerOpen=true"><Photo :src="isPanorama(post.images?.[imageIndex])?post.images?.[imageIndex]?.preview_url:post.images?.[imageIndex]?.full_url||post.images?.[imageIndex]?.preview_url" :alt="post.title" loading="eager"/><span class="enlarge-hint" aria-hidden="true">{{isPanorama(post.images?.[imageIndex])?'360°':'⤢'}}</span></button><Photo v-else :alt="post.title"/><span v-if="post.images?.length>1" class="photo-number">{{imageIndex+1}} / {{post.images.length}}</span></div>
     <div v-if="post.images?.length>1" class="thumbnail-row"><button v-for="(image,i) in post.images" :key="image.id" :aria-label="'Кадр '+(i+1)" :aria-pressed="i===imageIndex" :class="{active:i===imageIndex}" @click="imageIndex=i"><Photo :src="image.thumb_url" :alt="'Кадр '+(i+1)"/><MediaBadge :media="image"/></button></div>
    </div>
    <div class="detail-content">
     <RouterLink class="author" :to="{name:'profile',params:{id:post.author.id}}"><Avatar :name="post.author.username" :url="post.author.avatar_url" :size="46"/><span><strong>{{post.author.username}}</strong><small>{{formatDate(post.created_at)}}</small></span></RouterLink>
     <div class="detail-title">
      <span v-if="post.category" class="category">{{post.category}}</span><span v-if="post.status!=='published'" class="badge">{{post.status==='draft'?'Черновик':'Архив'}}</span>
      <h1>{{post.title}}</h1><p v-if="post.description" class="detail-description">{{post.description}}</p>
      <div v-if="post.tags?.length" class="tags"><RouterLink v-for="tag in post.tags" :key="tag" :to="{name:'search',query:{q:tag}}">#{{tag}}</RouterLink></div>
     </div>
     <div class="post-actions detail-actions"><button class="text-btn like" :class="{liked:post.liked_by_me}" :aria-pressed="!!post.liked_by_me" :aria-label="post.liked_by_me?'Убрать лайк':'Поставить лайк'" :disabled="likeBusy" @click="like"><Icon name="heart"/>{{normalizeCount(post.likes_count)}}</button><PostReactions :post="post" @updated="post=$event"/><span class="text-btn"><Icon name="comment"/>{{comments.length}}</span><span class="text-btn"><Icon name="eye"/>{{normalizeCount(post.views)}}</span><button v-if="post.status==='published'" class="icon-btn detail-bookmark" :class="{saved:bookmarked}" :aria-label="bookmarked?'Удалить из сохранённых':'Сохранить публикацию'" :aria-pressed="bookmarked" :disabled="bookmarkBusy" @click="bookmark"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 4h12v17l-6-4-6 4z"/></svg></button><button v-if="post.status==='published'" class="icon-btn" aria-label="Поделиться" @click="share"><Icon name="link"/></button></div>
     <p class="muted small" v-if="shareStatus" role="status">{{shareStatus}}</p>
     <div v-if="owner" class="form-actions owner-actions"><RouterLink class="button secondary" :to="{name:'edit',params:{id:post.id}}"><Icon name="edit" :size="18"/>Изменить</RouterLink><button class="button danger secondary" @click="confirmDelete=true"><Icon name="trash" :size="17"/>Удалить</button></div>
     <div v-if="confirmDelete" class="delete-confirm" role="alert"><p>Удалить эту публикацию? Действие необратимо.</p><div class="form-actions"><button class="button secondary" :disabled="deleting" @click="confirmDelete=false">Отмена</button><button class="button danger-solid" :disabled="deleting" @click="remove">Удалить</button></div></div>
     <p v-if="actionError" class="inline-error" role="alert">{{actionError}}</p>
     <div v-if="post.location" class="detail-location"><div class="section-header"><h3><Icon name="location" :size="20"/>{{post.place_name||'Местоположение'}}</h3><RouterLink :to="{name:'map',query:{post:post.id}}" class="inline-link">На карте <Icon name="arrow" :size="16"/></RouterLink></div><MapCanvas :posts="mapPosts"/><small class="muted">{{post.location.coordinates[1].toFixed(5)}}, {{post.location.coordinates[0].toFixed(5)}}</small></div>
    </div>
   </div>
   <div id="comments" class="comments-panel panel" tabindex="-1" aria-label="Комментарии"><div class="section-header"><h2>Комментарии</h2><span class="muted">{{comments.length}}</span></div>
    <p v-if="commentsLoading" role="status" class="muted">Загружаем комментарии…</p><p v-else-if="!commentsFailed&&!comments.length" class="muted">Пока нет комментариев. Начните обсуждение.</p>
    <div v-for="comment in comments" :key="comment.id" class="comment-row"><Avatar :name="comment.user" :size="36"/><div class="comment-body"><div class="comment-meta"><strong>{{comment.user}}</strong><small>{{formatDate(comment.createdAt)}}<span v-if="editedComment(comment)"> · изменено</span></small></div><form v-if="editingComment===comment.id" class="comment-edit-form" @submit.prevent="saveComment(comment.id)"><textarea v-model="editingText" aria-label="Редактировать комментарий" maxlength="2000" rows="2" required></textarea><div class="form-actions"><button type="button" class="button secondary" @click="editingComment=null">Отмена</button><button class="button primary" :disabled="commentActionBusy||!editingText.trim()">Сохранить</button></div></form><p v-else>{{comment.text}}</p><div v-if="ownsComment(comment)&&editingComment!==comment.id&&confirmComment!==comment.id" class="comment-tools"><button class="text-btn" @click="editingComment=comment.id;editingText=comment.text"><Icon name="edit" :size="15"/>Изменить</button><button class="text-btn comment-delete" @click="confirmComment=comment.id"><Icon name="trash" :size="15"/>Удалить</button></div><div v-if="confirmComment===comment.id" class="comment-delete-confirm"><span>Удалить комментарий?</span><button class="button secondary" @click="confirmComment=null">Отмена</button><button class="button danger-solid" :disabled="commentActionBusy" @click="removeComment(comment.id)">Удалить</button></div></div></div>
    <form v-if="auth.user" class="comment-form" @submit.prevent="submitComment"><Avatar :name="auth.user.username" :url="auth.user.avatar_url"/><label class="sr-label">Ваш комментарий<textarea v-model="commentText" placeholder="Что вы думаете об этом кадре?" required maxlength="2000" rows="2"></textarea></label><button class="button primary" :disabled="commentsLoading||commentBusy||!commentText.trim()">{{commentBusy?'Отправка…':'Отправить'}}</button></form>
    <RouterLink v-else class="button secondary" :to="{name:'auth',query:{next:route.fullPath}}">Войти, чтобы комментировать</RouterLink>
    <p v-if="commentError" class="inline-error" role="alert">{{commentError}} <button v-if="commentsFailed" class="text-btn" @click="loadComments()">Повторить</button></p>
   </div>
   <PhotoViewer :open="viewerOpen" :images="post.images||[]" :title="post.title" :index="imageIndex" :private="post.status!=='published'" @close="viewerOpen=false" @change="imageIndex=$event"/>
  </template>
 </section>
</template>

<style scoped>
.photo-enlarge{display:block;width:100%;height:100%;padding:0;border:0;background:transparent;cursor:zoom-in;position:relative;}
.photo-enlarge :deep(img){width:100%;height:100%;object-fit:contain;}
.enlarge-hint{position:absolute;top:10px;right:10px;display:grid;place-items:center;width:44px;height:44px;border-radius:12px;background:#141418c9;color:#fff;font-size:25px;border:1px solid #ffffff45;}
#comments{scroll-margin-top:85px;}
</style>

<style scoped>.thumbnail-row button{position:relative}.thumbnail-row :deep(.media-badge){right:2px;top:2px;padding:2px;font-size:0}.detail-photo :deep(.media-video){aspect-ratio:4/3}</style>
