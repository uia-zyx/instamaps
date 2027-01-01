import {onBeforeUnmount,ref} from 'vue'
import {errorText,listPosts,type Post,type PostQuery} from './api'
export function usePosts(pageSize=18,resetOnQuery=false){
 const posts=ref<Post[]>([]),loading=ref(false),error=ref(''),total=ref(0),hasMore=ref(false)
 let controller:AbortController|undefined,requestNumber=0,offset=0,lastQuery:PostQuery={}
 async function load(query:PostQuery={},append=false){
  if(append&&loading.value)return
  if(!append){controller?.abort();offset=0;lastQuery={...query};if(resetOnQuery){posts.value=[];total.value=0;hasMore.value=false}}
  const serial=++requestNumber
  controller=new AbortController();loading.value=true;error.value=''
  try{
   const result=await listPosts({...lastQuery,offset,limit:pageSize},controller.signal)
   if(serial!==requestNumber)return
   const incoming=result.posts||[]
   if(append){const ids=new Set(posts.value.map(p=>p.id));posts.value.push(...incoming.filter(p=>!ids.has(p.id)))}
   else posts.value=incoming
   total.value=result.total_count||0;offset+=incoming.length;hasMore.value=offset<total.value&&incoming.length>0
  }catch(e){if(serial===requestNumber&&!(e instanceof DOMException&&e.name==='AbortError')){error.value=errorText(e);if(!append){posts.value=[];total.value=0;hasMore.value=false}}}
  finally{if(serial===requestNumber)loading.value=false}
 }
 function clear(){controller?.abort();requestNumber++;offset=0;lastQuery={};posts.value=[];total.value=0;hasMore.value=false;loading.value=false;error.value=''}
 function update(post:Post){posts.value=posts.value.map(p=>p.id===post.id?post:p)}
 onBeforeUnmount(()=>controller?.abort())
 return {posts,loading,error,total,hasMore,load,clear,update,more:()=>load(lastQuery,true),retry:()=>load(lastQuery)}
}
