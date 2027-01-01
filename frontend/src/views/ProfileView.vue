<script setup lang="ts">
import {computed,ref,watch,onBeforeUnmount} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {auth,errorText,formatDate,getUser,logout,saveUser,uploadMedia,type User,type Post} from '../api'
import {usePosts} from '../usePosts'
import Avatar from '../components/Avatar.vue'
import Icon from '../components/Icon.vue'
import StatePanel from '../components/StatePanel.vue'
import PostCard from '../components/PostCard.vue'
const route=useRoute(),router=useRouter()
const profile=ref<User|null>(null),loadingProfile=ref(false),profileError=ref(''),editing=ref(false),saving=ref(false),saveError=ref('')
const username=ref(''),bio=ref(''),avatarFile=ref<File|null>(null),avatarPreview=ref(''),avatarInput=ref<HTMLInputElement>()
const filter=ref<Post['status']>('published')
const {posts,loading,error,total,hasMore,load,more,retry,update}=usePosts()
const owner=computed(()=>!!auth.user&&profile.value?.id===auth.user.id)
const guest=computed(()=>!route.params.id&&!auth.user)
let controller:AbortController|undefined,requestNumber=0
async function fetchProfile(){
 controller?.abort();controller=new AbortController();const n=++requestNumber
 editing.value=false;profileError.value='';loadingProfile.value=true;profile.value=null
 try{
  const id=typeof route.params.id==='string'&&route.params.id?route.params.id:auth.user?.id
  if(!id)return
  const p=String(id)===String(auth.user?.id)?auth.user:await getUser(id,controller.signal)
  if(n!==requestNumber||!p)return
  profile.value=p;username.value=p.username;bio.value=p.bio||'';filter.value='published'
  await load({author_id:p.id,status:'published'})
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
 }catch(e){saveError.value=errorText(e)}
 finally{saving.value=false}
}
function selectFilter(value:Post['status']){filter.value=value;if(profile.value)load({author_id:profile.value.id,status:value})}
function signOut(){logout();router.push({name:'feed'})}
onBeforeUnmount(()=>{controller?.abort();if(avatarPreview.value)URL.revokeObjectURL(avatarPreview.value)})
</script>
<template>
 <section class="page-section profile-page">
  <StatePanel v-if="guest" :empty="true" title="Ваш профиль" description="Войдите, чтобы создать свою коллекцию фотографий."><RouterLink to="/auth" class="button primary">Войти</RouterLink></StatePanel>
  <StatePanel v-else :loading="loadingProfile" :error="profileError" @retry="fetchProfile"/>
  <template v-if="profile&&!guest&&!loadingProfile">
   <div class="profile-card">
    <div class="profile-cover"><span class="cover-label"><Icon name="location" :size="18"/>Профиль автора</span><div class="cover-lines"></div></div>
    <div class="profile-card-body">
     <div class="profile-identity"><Avatar :name="profile.username" :url="profile.avatar_url" :size="100"/><div><h1>{{profile.username}}</h1><p class="muted">@{{profile.username}} <span v-if="profile.created_at">· {{formatDate(profile.created_at)}}</span></p></div></div>
     <p class="bio">{{profile.bio||'Расскажите о себе и любимых местах.'}}</p>
     <div class="profile-actions" v-if="owner"><button class="button secondary" @click="editing=!editing"><Icon name="edit" :size="17"/>Редактировать</button><RouterLink :to="{name:'publish'}" class="button primary"><Icon name="plus" :size="18"/>Новая публикация</RouterLink><button class="icon-btn" title="Выйти" aria-label="Выйти" @click="signOut"><Icon name="logout"/></button></div>
    </div>
   </div>
   <form v-if="editing&&owner" class="panel form-stack profile-edit" @submit.prevent="save"><h2>Редактирование профиля</h2><div class="avatar-editor"><Avatar :name="username" :url="avatarPreview||profile.avatar_url" :size="62"/><input ref="avatarInput" type="file" accept="image/jpeg,image/png,image/webp" class="visually-hidden" aria-label="Новый аватар" @change="selectFile"><button class="button secondary" type="button" @click="avatarInput?.click()">Изменить аватар</button></div><label>Имя пользователя<input v-model="username" required minlength="2" maxlength="64"></label><label>О себе<textarea v-model="bio" rows="3" maxlength="500" placeholder="Коротко о себе"></textarea></label><p v-if="saveError" class="inline-error" role="alert">{{saveError}}</p><div class="form-actions"><button type="button" class="button secondary" @click="cancelEdit">Отмена</button><button class="button primary" :disabled="saving">{{saving?'Сохранение…':'Сохранить'}}</button></div></form>
   <div class="section-header"><div><p class="overline">Коллекция</p><h2>Публикации <span v-if="!loading" class="muted small">{{total}}</span></h2></div><div v-if="owner" class="segmented" role="group" aria-label="Статус публикаций"><button v-for="item in ([['published','Фото'],['draft','Черновики'],['archived','Архив']] as const)" :key="item[0]" :class="{active:filter===item[0]}" :aria-pressed="filter===item[0]" @click="selectFilter(item[0])">{{item[1]}}</button></div></div>
   <StatePanel :loading="loading&&!posts.length" :error="error&&!posts.length?error:undefined" :empty="!loading&&!error&&!posts.length" title="Пока нет публикаций" description="Здесь появятся фотографии автора." @retry="retry"/>
   <div class="post-grid search-grid"><PostCard v-for="post in posts" :key="post.id" :post="post" @updated="update"/></div>
   <p v-if="error&&posts.length" class="inline-error">{{error}}</p><div v-if="hasMore" class="load-more"><button class="button secondary" :disabled="loading" @click="more">Показать ещё</button></div>
  </template>
 </section>
</template>
