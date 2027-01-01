<script setup lang="ts">
import {ref} from 'vue'
import {useRouter} from 'vue-router'
import {auth,errorText,formatDate,getPost,normalizeCount,setLike,type Post} from '../api'
import Icon from './Icon.vue'
import Avatar from './Avatar.vue'
import Photo from './Photo.vue'
const props=defineProps<{post:Post}>()
const emit=defineEmits<{updated:[post:Post]}>()
const router=useRouter()
const busy=ref(false),error=ref('')
async function like(){
 if(!auth.user){await router.push({name:'auth',query:{next:router.currentRoute.value.fullPath}});return}
 busy.value=true;error.value=''
 try{const liked=!props.post.liked_by_me;const result=await setLike(props.post.id,liked) as {likes_count?:number;liked_by_me?:boolean}|undefined;if(result&&typeof result.likes_count==='number')emit('updated',{...props.post,likes_count:result.likes_count,liked_by_me:result.liked_by_me??liked});else emit('updated',await getPost(props.post.id))}
 catch(e){error.value=errorText(e)}
 finally{busy.value=false}
}
</script>
<template>
 <article class="post-card">
  <div class="post-card-head">
   <RouterLink class="author" :to="{name:'profile',params:{id:post.author.id}}"><Avatar :name="post.author.username" :url="post.author.avatar_url" :size="36"/><span><strong>{{post.author.username}}</strong><small>{{formatDate(post.created_at)}}</small></span></RouterLink>
   <span v-if="post.status!=='published'" class="badge">{{post.status==='draft'?'Черновик':'Архив'}}</span>
   <span v-else-if="post.category" class="category">{{post.category}}</span>
  </div>
  <RouterLink class="post-image" :to="{name:'post',params:{id:post.id}}" :aria-label="post.title">
   <Photo :src="post.images?.[0]?.preview_url || post.images?.[0]?.thumb_url" :alt="post.title"/>
   <span v-if="post.images?.length>1" class="photo-number"><Icon name="image" :size="14"/>{{post.images.length}}</span>
   <span v-if="post.location" class="geo-badge"><Icon name="location" :size="15"/>{{post.place_name||'На карте'}}</span>
  </RouterLink>
  <div class="post-card-body">
   <RouterLink class="post-title" :to="{name:'post',params:{id:post.id}}">{{post.title}}</RouterLink>
   <p v-if="post.description" class="post-description">{{post.description}}</p>
   <div v-if="post.tags?.length" class="tags"><RouterLink v-for="tag in post.tags.slice(0,3)" :key="tag" :to="{name:'search',query:{q:tag}}">#{{tag}}</RouterLink></div>
   <footer class="post-actions">
    <button class="text-btn like" :class="{liked:post.liked_by_me}" type="button" :disabled="busy" :aria-pressed="!!post.liked_by_me" :aria-label="post.liked_by_me?'Убрать лайк':'Поставить лайк'" @click="like"><Icon name="heart" :size="21"/>{{normalizeCount(post.likes_count)}}</button>
    <RouterLink class="text-btn" :to="{name:'post',params:{id:post.id},hash:'#comments'}" aria-label="Комментарии"><Icon name="comment" :size="20"/>{{post.comments?.length||0}}</RouterLink>
    <span class="text-btn views"><Icon name="eye" :size="19"/>{{normalizeCount(post.views)}}</span>
   </footer>
   <p v-if="error" class="inline-error" role="alert">{{error}}</p>
  </div>
 </article>
</template>
