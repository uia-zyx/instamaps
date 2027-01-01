import {createApp} from 'vue'
import {createRouter,createWebHistory} from 'vue-router'
import App from './App.vue'
import FeedView from './views/FeedView.vue'
import {auth,restoreSession} from './api'
import './styles.css'
import './photo-theme.css'
import {installPhotoGlass} from './photo-theme'
const router=createRouter({
  history:createWebHistory(),
  scrollBehavior:()=>({top:0}),
  routes:[
    {path:'/',redirect:'/feed'},
    {path:'/feed',name:'feed',component:FeedView,meta:{title:'Лента'}},
    {path:'/search',name:'search',component:()=>import('./views/SearchView.vue'),meta:{title:'Поиск'}},
    {path:'/map',name:'map',component:()=>import('./views/MapView.vue'),meta:{title:'Карта'}},
    {path:'/messages',name:'messages',component:()=>import('./views/MessagesView.vue'),meta:{title:'Сообщения',private:true}},
    {path:'/auth',name:'auth',component:()=>import('./views/AuthView.vue'),meta:{title:'Вход'}},
    {path:'/profile/:id?',name:'profile',component:()=>import('./views/ProfileView.vue'),meta:{title:'Профиль'}},
    {path:'/post/:id',name:'post',component:()=>import('./views/PostView.vue'),meta:{title:'Публикация'}},
    {path:'/publish',name:'publish',component:()=>import('./views/PublishView.vue'),meta:{title:'Новая публикация',private:true}},
    {path:'/post/:id/edit',name:'edit',component:()=>import('./views/PublishView.vue'),meta:{title:'Редактирование',private:true}},
    {path:'/:pathMatch(.*)*',component:()=>import('./views/NotFoundView.vue'),meta:{title:'Страница не найдена'}},
  ],
})
const sessionReady=restoreSession()
router.beforeEach(async to=>{await sessionReady;if(to.meta.private&&!auth.user)return {name:'auth',query:{next:to.fullPath}};if(to.name==='auth'&&auth.user)return {name:'profile'}})
router.afterEach(to=>{document.title=String(to.meta.title||'InstaMaps')+' · InstaMaps'})
installPhotoGlass()
createApp(App).use(router).mount('#app')
