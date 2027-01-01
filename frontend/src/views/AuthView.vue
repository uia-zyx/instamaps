<script setup lang="ts">
import {ref} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {authenticate,errorText} from '../api'
import Icon from '../components/Icon.vue'
const route=useRoute(),router=useRouter()
const showPassword=ref(false)
const mode=ref<'login'|'register'>('login'),email=ref(''),username=ref(''),password=ref(''),confirm=ref(''),busy=ref(false),error=ref('')
function change(value:'login'|'register'){mode.value=value;error.value='';showPassword.value=false;confirm.value=''}
async function submit(){
 error.value=''
 if(mode.value==='register'&&password.value!==confirm.value){error.value='Пароли не совпадают';return}
 busy.value=true
 try{
  await authenticate(mode.value,{email:email.value.trim(),password:password.value,username:mode.value==='register'?username.value.trim():undefined})
  const next=route.query.next
  await router.replace(typeof next==='string'&&next.startsWith('/')&&!next.startsWith('//')&&next!=='/auth'?next:'/profile')
 }catch(e){error.value=errorText(e)}
 finally{busy.value=false}
}
</script>
<template>
 <section class="auth-page">
  <div class="auth-art"><span class="auth-mark"><img src="/icon.svg" width="65" height="65" alt=""></span><div><p class="overline">InstaMaps</p><h1>У каждого места<br>есть история.</h1><p>Сохраняйте впечатления, находите новые маршруты и делитесь кадрами с миром.</p></div><div class="auth-contours" aria-hidden="true"></div></div>
  <div class="auth-form-panel"><div class="auth-tabs" role="group" aria-label="Вариант входа"><button :aria-pressed="mode==='login'" :class="{active:mode==='login'}" @click="change('login')">Вход</button><button :aria-pressed="mode==='register'" :class="{active:mode==='register'}" @click="change('register')">Регистрация</button></div>
   <h2>{{mode==='login'?'С возвращением!':'Создайте аккаунт'}}</h2><p class="muted">{{mode==='login'?'Войдите, чтобы сохранять и публиковать фотографии.':'Расскажите собственную историю.'}}</p>
   <form class="form-stack" @submit.prevent="submit">
    <label v-if="mode==='register'">Имя пользователя<input v-model="username" required minlength="2" maxlength="64" autocomplete="username" placeholder="Ваше имя"></label>
    <label>Эл. почта<input v-model="email" type="email" required maxlength="254" autocomplete="email" placeholder="name@example.com"></label>
    <label for="auth-password">Пароль</label><div class="auth-password-field"><input id="auth-password" v-model="password" :type="showPassword?'text':'password'" required :minlength="mode==='register'?8:1" maxlength="128" :autocomplete="mode==='register'?'new-password':'current-password'" placeholder="Введите пароль"><button type="button" class="icon-btn" :aria-label="showPassword?'Скрыть пароль':'Показать пароль'" :aria-pressed="showPassword" @click="showPassword=!showPassword"><Icon name="eye" :size="20"/></button></div>
    <label v-if="mode==='register'">Повторите пароль<input v-model="confirm" type="password" required minlength="8" maxlength="128" autocomplete="new-password" placeholder="Повторите пароль"></label>
    <p v-if="error" class="inline-error" role="alert">{{error}}</p>
    <button class="button primary wide" :disabled="busy">{{busy?'Подождите…':mode==='login'?'Войти':'Зарегистрироваться'}} <Icon name="arrow" :size="18"/></button>
   </form>
   <RouterLink class="inline-link auth-back" to="/feed"><Icon name="back" :size="17"/>Продолжить без аккаунта</RouterLink>
  </div>
 </section>
</template>

<style scoped>
.auth-password-field{display:flex;align-items:center;gap:4px;position:relative;margin-top:-9px;}
.auth-password-field input{padding-right:52px;width:100%;}
.auth-password-field .icon-btn{position:absolute;right:4px;min-width:44px;min-height:44px;}
</style>
