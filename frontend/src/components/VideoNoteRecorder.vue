<script setup lang="ts">
import {nextTick,onBeforeUnmount,ref} from 'vue'
import {errorText,request,type Media} from '../api'
import Icon from './Icon.vue'
const props=defineProps<{conversationId:number}>()
const emit=defineEmits<{close:[];send:[media:Media,conversationId:number]}>()
const LIMIT=32*1024*1024,STOP_MS=59_000
type Phase='idle'|'requesting'|'recording'|'ready'|'uploading'
const phase=ref<Phase>('idle'),error=ref(''),seconds=ref(0),preview=ref<HTMLVideoElement>(),file=ref<File|null>(null),previewURL=ref('')
let stream:MediaStream|null=null,recorder:MediaRecorder|null=null,timer:ReturnType<typeof setInterval>|undefined,stopTimer:ReturnType<typeof setTimeout>|undefined,upload:AbortController|undefined
let alive=true,session=0
function stopTracks(){stream?.getTracks().forEach(track=>track.stop());stream=null;if(preview.value)preview.value.srcObject=null}
function clearTimers(){clearInterval(timer);clearTimeout(stopTimer)}
function releasePreview(){if(previewURL.value)URL.revokeObjectURL(previewURL.value);previewURL.value='';file.value=null}
function reset(){session++;clearTimers();if(recorder&&recorder.state!=='inactive'){recorder.onstop=null;recorder.stop()}recorder=null;stopTracks();releasePreview();seconds.value=0;phase.value='idle'}
function close(){upload?.abort();reset();emit('close')}
function choose(fileValue:File){
 if(!fileValue.size||fileValue.size>LIMIT||!/^video\/(mp4|webm)(;|$)/i.test(fileValue.type)){error.value='Выберите видео MP4 или WebM размером до 32 МиБ.';return}
 releasePreview();file.value=fileValue;previewURL.value=URL.createObjectURL(fileValue);phase.value='ready';error.value=''
}
function pickFile(event:Event){const input=event.target as HTMLInputElement,f=input.files?.[0];if(f)choose(f);input.value=''}
function finish(){if(recorder?.state==='recording')recorder.stop()}
async function start(){
 if(phase.value!=='idle')return
 error.value='';phase.value='requesting';const epoch=++session
 try{
  if(!navigator.mediaDevices?.getUserMedia||typeof MediaRecorder==='undefined')throw new Error('В этом браузере запись недоступна. Выберите готовое видео.')
  const camera=await navigator.mediaDevices.getUserMedia({video:{facingMode:'user',width:{ideal:720},height:{ideal:720},frameRate:{ideal:24,max:30}},audio:true})
  if(!alive||epoch!==session){camera.getTracks().forEach(t=>t.stop());return}
  stream=camera;phase.value='recording';await nextTick()
  if(!alive||epoch!==session){stopTracks();return}
  if(preview.value){preview.value.srcObject=camera;void preview.value.play().catch(()=>{})}
  const mime=['video/webm;codecs=vp8,opus','video/webm','video/mp4'].find(v=>MediaRecorder.isTypeSupported(v))
  recorder=new MediaRecorder(camera,{...(mime?{mimeType:mime}:{}),videoBitsPerSecond:1_500_000,audioBitsPerSecond:96_000})
  const recording=recorder;const chunks:Blob[]=[];let total=0,overflow=false
  recording.ondataavailable=event=>{
   if(epoch!==session||!alive||!event.data.size||overflow)return
   total+=event.data.size;if(total>LIMIT){overflow=true;finish();return}chunks.push(event.data)
  }
  recording.onerror=()=>{if(epoch===session){reset();error.value='Не удалось записать видео. Попробуйте ещё раз или выберите файл.'}}
  recording.onstop=()=>{
   if(!alive||epoch!==session)return
   clearTimers();stopTracks();recorder=null
   if(overflow){reset();error.value='Запись превышает 32 МиБ. Попробуйте ещё раз.';return}
   const mime=(recording.mimeType||chunks[0]?.type||'').split(';')[0]||''
   if(!/^video\/(mp4|webm)$/.test(mime)||!total){reset();error.value='Не удалось получить видео. Выберите другой формат.';return}
   choose(new File(chunks,'circle.'+(mime==='video/mp4'?'mp4':'webm'),{type:mime}))
  }
  recording.start(250);const began=performance.now()
  timer=setInterval(()=>seconds.value=Math.min(59,Math.floor((performance.now()-began)/1000)),250)
  stopTimer=setTimeout(finish,STOP_MS)
 }catch(e){if(epoch===session&&alive){reset();error.value=e instanceof Error&&e.name==='NotAllowedError'?'Разрешите камеру и микрофон или выберите готовое видео.':errorText(e)}}
}
function checkDuration(event:Event){
 const duration=(event.target as HTMLVideoElement).duration
 if(Number.isFinite(duration)&&duration>60){reset();error.value='Видеосообщение должно быть не длиннее 60 секунд.'}
}
async function send(){
 if(!file.value||phase.value!=='ready')return
 const controller=new AbortController();upload=controller;phase.value='uploading';error.value=''
 const timeout=setTimeout(()=>controller.abort(),240_000)
 const form=new FormData();form.append('file',file.value)
 try{
  const result=await request<Media>('/api/v1/conversations/'+props.conversationId+'/video-notes',{method:'POST',body:form,signal:controller.signal})
  if(!alive||controller.signal.aborted)return
  emit('send',result,props.conversationId);reset()
 }catch(e){if(alive&&!controller.signal.aborted){phase.value='ready';error.value=errorText(e)}else if(alive){phase.value='ready';error.value='Загрузка отменена или истекло время ожидания.'}}
 finally{clearTimeout(timeout);if(upload===controller)upload=undefined}
}
onBeforeUnmount(()=>{alive=false;upload?.abort();reset()})
</script>
<template>
 <section class="video-note-recorder" aria-label="Запись видеосообщения">
  <header><strong>Видеосообщение</strong><button class="icon-btn" type="button" aria-label="Закрыть запись" @click="close"><Icon name="close"/></button></header>
  <div class="video-note-camera">
   <video v-if="phase==='recording'" ref="preview" autoplay muted playsinline aria-label="Предпросмотр камеры"/>
   <video v-else-if="previewURL" :src="previewURL" controls playsinline preload="metadata" @loadedmetadata="checkDuration" aria-label="Предпросмотр записи"/>
   <div v-else class="video-note-placeholder"><Icon name="camera" :size="42"/><span>{{phase==='requesting'?'Разрешите доступ':'Круглое видео · до 60 секунд'}}</span></div>
   <div v-if="phase==='recording'" class="video-note-timer">● 0:{{String(seconds).padStart(2,'0')}}</div>
  </div>
  <p v-if="error" class="inline-error" role="alert">{{error}}</p>
  <p v-if="phase==='uploading'" role="status">Загружаем и обрабатываем видео…</p>
  <div class="video-note-actions">
   <button v-if="phase==='idle'" type="button" class="button primary" @click="start"><Icon name="camera" :size="18"/> Начать запись</button>
   <button v-if="phase==='recording'" type="button" class="button primary" @click="finish">Остановить</button>
   <label v-if="phase==='idle'" class="button secondary video-note-file">Выбрать видео<input type="file" accept="video/mp4,video/webm" @change="pickFile"></label>
   <button v-if="phase==='ready'" type="button" class="button secondary" @click="reset">Перезаписать</button>
   <button v-if="phase==='ready'" type="button" class="button primary" @click="send">Отправить</button>
   <button v-if="phase==='uploading'" type="button" class="button secondary" @click="upload?.abort()">Отменить загрузку</button>
  </div>
 </section>
</template>
