<script setup lang="ts">
import {nextTick,onBeforeUnmount,onMounted,ref,useId,watch} from 'vue'
import {mediaURL,privateMedia} from '../api'

const props=withDefaults(defineProps<{src:string;alt?:string;private?:boolean}>(),{alt:'Панорама 360°',private:false})
const emit=defineEmits<{error:[message:string]}>()
const host=ref<HTMLElement>(),canvas=ref<HTMLCanvasElement>()
const ready=ref(false),loading=ref(true),failure=ref(''),imageUrl=ref('')
const yaw=ref(0),pitch=ref(0),fov=ref(60),expanded=ref(false),dragging=ref(false)
const hintId=useId()
type Position={x:number;y:number}
const pointers=new Map<number,Position>()
let gl:WebGLRenderingContext|null=null,program:WebGLProgram|null=null,buffer:WebGLBuffer|null=null,texture:WebGLTexture|null=null
let uniform:{resolution:WebGLUniformLocation;yaw:WebGLUniformLocation;pitch:WebGLUniformLocation;fov:WebGLUniformLocation}|null=null
let image:HTMLImageElement|null=null,observer:ResizeObserver|undefined,frame=0,sequence=0,controller:AbortController|undefined,ownedBlob='',disposed=false
const DEG=Math.PI/180
const vertexSource=`attribute vec2 a_position;
void main(){gl_Position=vec4(a_position,0.0,1.0);}`
function fragmentSource(precision:string){return `precision ${precision} float;
uniform sampler2D u_texture;
uniform vec2 u_resolution;
uniform float u_yaw;
uniform float u_pitch;
uniform float u_fov;
const float PI=3.141592653589793;
void main(){
  vec2 p=gl_FragCoord.xy/u_resolution*2.0-1.0;
  float t=tan(u_fov*0.5);
  vec3 ray=normalize(vec3(p.x*t*u_resolution.x/u_resolution.y,p.y*t,1.0));
  float cp=cos(u_pitch),sp=sin(u_pitch);
  vec3 pitched=vec3(ray.x,cp*ray.y+sp*ray.z,-sp*ray.y+cp*ray.z);
  float cy=cos(u_yaw),sy=sin(u_yaw);
  vec3 d=vec3(cy*pitched.x+sy*pitched.z,pitched.y,-sy*pitched.x+cy*pitched.z);
  float u=fract(0.5+atan(d.x,d.z)/(2.0*PI));
  float v=0.5+asin(clamp(d.y,-1.0,1.0))/PI;
  gl_FragColor=texture2D(u_texture,vec2(u,clamp(v,0.0,1.0)));
}`}
const clamp=(v:number,lo:number,hi:number)=>Math.max(lo,Math.min(hi,v))
function orientation(y:number,p:number){yaw.value=((y+180)%360+360)%360-180;pitch.value=clamp(p,-89,89);schedule()}
function zoom(value:number){fov.value=clamp(value,30,105);schedule()}
function reset(){yaw.value=0;pitch.value=0;fov.value=60;schedule()}
function stopFrame(){if(frame){cancelAnimationFrame(frame);frame=0}}
function fail(message:string){ready.value=false;loading.value=false;failure.value=message;stopFrame();emit('error',message)}
function destroyGpu(){
  stopFrame()
  if(gl&&!gl.isContextLost()){if(texture)gl.deleteTexture(texture);if(buffer)gl.deleteBuffer(buffer);if(program)gl.deleteProgram(program)}
  texture=null;buffer=null;program=null;uniform=null;gl=null
}
function shader(ctx:WebGLRenderingContext,type:number,code:string){
  const result=ctx.createShader(type);if(!result)throw new Error('shader')
  ctx.shaderSource(result,code);ctx.compileShader(result)
  if(!ctx.getShaderParameter(result,ctx.COMPILE_STATUS)){ctx.deleteShader(result);throw new Error('shader compile')}
  return result
}
function initGpu(source:HTMLImageElement){
  destroyGpu()
  const target=canvas.value
  if(!target)throw new Error('canvas')
  const ctx=target.getContext('webgl',{alpha:false,antialias:false,premultipliedAlpha:false,preserveDrawingBuffer:false})
  if(!ctx||ctx.isContextLost())throw new Error('WebGL unavailable')
  gl=ctx
  const p=ctx.createProgram();if(!p)throw new Error('program');program=p
  let vs:WebGLShader|null=null,fs:WebGLShader|null=null
  try{
    vs=shader(ctx,ctx.VERTEX_SHADER,vertexSource)
    const high=ctx.getShaderPrecisionFormat(ctx.FRAGMENT_SHADER,ctx.HIGH_FLOAT)
    fs=shader(ctx,ctx.FRAGMENT_SHADER,fragmentSource(high&&high.precision>0?'highp':'mediump'))
    ctx.attachShader(p,vs);ctx.attachShader(p,fs);ctx.linkProgram(p)
    if(!ctx.getProgramParameter(p,ctx.LINK_STATUS))throw new Error('program link')
  }finally{if(vs)ctx.deleteShader(vs);if(fs)ctx.deleteShader(fs)}
  ctx.useProgram(p)
  const b=ctx.createBuffer();if(!b)throw new Error('buffer');buffer=b
  ctx.bindBuffer(ctx.ARRAY_BUFFER,b)
  // Two triangles cover the viewport; the fragment shader projects every pixel
  // onto the input sphere. No flat image transform, external tiles or models.
  ctx.bufferData(ctx.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,-1,1,1,-1,1,1]),ctx.STATIC_DRAW)
  const a=ctx.getAttribLocation(p,'a_position');if(a<0)throw new Error('attribute')
  ctx.enableVertexAttribArray(a);ctx.vertexAttribPointer(a,2,ctx.FLOAT,false,0,0)
  const resolution=ctx.getUniformLocation(p,'u_resolution'),uy=ctx.getUniformLocation(p,'u_yaw'),up=ctx.getUniformLocation(p,'u_pitch'),uf=ctx.getUniformLocation(p,'u_fov')
  if(!resolution||!uy||!up||!uf)throw new Error('uniform')
  uniform={resolution,yaw:uy,pitch:up,fov:uf}
  const tex=ctx.createTexture();if(!tex)throw new Error('texture');texture=tex
  ctx.activeTexture(ctx.TEXTURE0);ctx.bindTexture(ctx.TEXTURE_2D,tex)
  // NPOT panoramas work on WebGL1; clamp and wrap longitude explicitly in GLSL.
  ctx.texParameteri(ctx.TEXTURE_2D,ctx.TEXTURE_MIN_FILTER,ctx.LINEAR)
  ctx.texParameteri(ctx.TEXTURE_2D,ctx.TEXTURE_MAG_FILTER,ctx.LINEAR)
  ctx.texParameteri(ctx.TEXTURE_2D,ctx.TEXTURE_WRAP_S,ctx.CLAMP_TO_EDGE)
  ctx.texParameteri(ctx.TEXTURE_2D,ctx.TEXTURE_WRAP_T,ctx.CLAMP_TO_EDGE)
  ctx.pixelStorei(ctx.UNPACK_FLIP_Y_WEBGL,true)
  const max=Math.min(4096,Number(ctx.getParameter(ctx.MAX_TEXTURE_SIZE)))
  if(max<2)throw new Error('texture limit')
  let input:TexImageSource=source
  if(source.naturalWidth>max||source.naturalHeight>max){
    const scale=Math.min(max/source.naturalWidth,max/source.naturalHeight)
    const down=document.createElement('canvas');down.width=Math.max(1,Math.floor(source.naturalWidth*scale));down.height=Math.max(1,Math.floor(source.naturalHeight*scale))
    const c=down.getContext('2d');if(!c)throw new Error('texture resize')
    c.drawImage(source,0,0,down.width,down.height);input=down
  }
  ctx.texImage2D(ctx.TEXTURE_2D,0,ctx.RGBA,ctx.RGBA,ctx.UNSIGNED_BYTE,input)
  if(ctx.getError()!==ctx.NO_ERROR)throw new Error('texture upload')
  ctx.uniform1i(ctx.getUniformLocation(p,'u_texture'),0)
  ready.value=true;loading.value=false;failure.value=''
  schedule()
}
function draw(){
  frame=0
  const target=canvas.value,ctx=gl,u=uniform
  if(!target||!ctx||!u||!ready.value||ctx.isContextLost())return
  const width=target.clientWidth,height=target.clientHeight
  if(!width||!height)return
  const scale=Math.min(window.devicePixelRatio||1,2,4096/width,4096/height,Math.sqrt(4_194_304/(width*height)))
  const w=Math.max(1,Math.round(width*scale)),h=Math.max(1,Math.round(height*scale))
  if(target.width!==w||target.height!==h){target.width=w;target.height=h}
  ctx.viewport(0,0,w,h);ctx.useProgram(program)
  ctx.uniform2f(u.resolution,w,h);ctx.uniform1f(u.yaw,yaw.value*DEG);ctx.uniform1f(u.pitch,pitch.value*DEG);ctx.uniform1f(u.fov,fov.value*DEG)
  ctx.drawArrays(ctx.TRIANGLES,0,6)
}
function schedule(){if(!frame&&ready.value&&!disposed)frame=requestAnimationFrame(draw)}
function localMedia(path:string){return /^\/media\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?:-preview|-thumb)?\.jpg$/.test(path)}
function safeSource(path:string){
  if(localMedia(path))return mediaURL(path) // configured API origin only, canonical path
  if(!path)throw new Error('missing image')
  const url=new URL(path,location.href)
  if(url.origin===location.origin&&(url.protocol==='blob:'||(!url.search&&!url.hash&&localMedia(url.pathname)&&(url.protocol==='http:'||url.protocol==='https:'))))return url.href
  throw new Error('external imagery forbidden')
}
function cleanSource(){
  sequence++;controller?.abort();controller=undefined;destroyGpu()
  if(image){image.onload=null;image.onerror=null;image.src='';image=null}
  if(ownedBlob){URL.revokeObjectURL(ownedBlob);ownedBlob=''}
  ready.value=false;imageUrl.value='';loading.value=true;failure.value='';pointers.clear();dragging.value=false
}
async function load(){
  cleanSource();reset()
  const n=sequence,path=props.src
  try{
    let url=safeSource(path)
    if(props.private&&localMedia(path)){
      controller=new AbortController()
      const blob=await privateMedia(path,controller.signal)
      if(n!==sequence||disposed){if(blob)URL.revokeObjectURL(blob);return}
      if(!blob)throw new Error('private image inaccessible')
      ownedBlob=blob;url=blob
    }
    if(n!==sequence||disposed)return
    imageUrl.value=url
    const img=new Image();image=img;img.decoding='async'
    if(new URL(url,location.href).origin!==location.origin)img.crossOrigin='anonymous'
    img.onload=()=>{
      if(n!==sequence||disposed)return
      if(img.naturalWidth<2||img.naturalHeight<1||img.naturalWidth!==2*img.naturalHeight||img.naturalWidth>8192||img.naturalHeight>4096){fail('Этот снимок не имеет формата панорамы 2:1.');return}
      try{initGpu(img)}catch{destroyGpu();fail('WebGL недоступен. Можно просмотреть обычное изображение.')}
    }
    img.onerror=()=>{if(n===sequence&&!disposed){imageUrl.value='';fail('Не удалось загрузить панораму.')}}
    img.src=url
  }catch{if(n===sequence&&!disposed)fail('Не удалось загрузить панораму.')}
}
function contextLost(event:Event){event.preventDefault();destroyGpu();fail('Графический контекст потерян. Показано обычное изображение.')}
function contextRestored(){if(image?.complete&&image.naturalWidth){try{initGpu(image)}catch{destroyGpu();fail('WebGL недоступен. Показано обычное изображение.')}}}
function pointerDown(event:PointerEvent){
  if(!ready.value||(event.pointerType==='mouse'&&event.button!==0)||pointers.size>=2)return
  event.preventDefault();canvas.value?.focus({preventScroll:true});canvas.value?.setPointerCapture(event.pointerId)
  pointers.set(event.pointerId,{x:event.clientX,y:event.clientY});dragging.value=true
}
function distance(values:Position[]){return values.length===2?Math.hypot(values[0]!.x-values[1]!.x,values[0]!.y-values[1]!.y):0}
function pointerMove(event:PointerEvent){
  const old=pointers.get(event.pointerId);if(!old)return
  const before=distance([...pointers.values()]),next={x:event.clientX,y:event.clientY}
  pointers.set(event.pointerId,next)
  if(pointers.size===2){const after=distance([...pointers.values()]);if(before>4&&after>4)zoom(fov.value*before/after)}
  else{const s=fov.value/Math.max(1,canvas.value?.clientHeight||240);orientation(yaw.value-(next.x-old.x)*s,pitch.value+(next.y-old.y)*s)}
}
function pointerUp(event:PointerEvent){
  pointers.delete(event.pointerId);dragging.value=pointers.size>0
  if(canvas.value?.hasPointerCapture(event.pointerId))canvas.value.releasePointerCapture(event.pointerId)
}
function wheel(event:WheelEvent){if(ready.value){const delta=event.deltaY*(event.deltaMode===1?16:event.deltaMode===2?160:1);zoom(fov.value*Math.exp(clamp(delta,-500,500)*0.0015))}}
function keyDown(event:KeyboardEvent){
  if(event.key==='Escape'&&expanded.value&&!document.fullscreenElement){expanded.value=false;event.stopPropagation();event.preventDefault();schedule();return}
  if(!ready.value||event.target!==canvas.value)return
  const step=Math.max(4,fov.value/8)
  switch(event.key){
    case 'ArrowLeft':orientation(yaw.value-step,pitch.value);break
    case 'ArrowRight':orientation(yaw.value+step,pitch.value);break
    case 'ArrowUp':orientation(yaw.value,pitch.value+step);break
    case 'ArrowDown':orientation(yaw.value,pitch.value-step);break
    case '+':case '=':zoom(fov.value-8);break
    case '-':zoom(fov.value+8);break
    case 'Home':reset();break
    default:return
  }
  event.preventDefault();event.stopPropagation()
}
async function fullscreen(){
  const target=host.value;if(!target)return
  if(document.fullscreenElement===target){await document.exitFullscreen().catch(()=>{});return}
  if(expanded.value){expanded.value=false;schedule();return}
  if(target.requestFullscreen&&document.fullscreenEnabled){try{await target.requestFullscreen();return}catch{/* confined CSS fullscreen fallback */}}
  expanded.value=true;await nextTick();canvas.value?.focus({preventScroll:true});schedule()
}
function fullscreenChanged(){expanded.value=document.fullscreenElement===host.value;schedule()}
watch(()=>[props.src,props.private],load,{flush:'post'})
onMounted(()=>{
  if(typeof ResizeObserver!=='undefined'&&canvas.value){observer=new ResizeObserver(schedule);observer.observe(canvas.value)}
  window.addEventListener('resize',schedule);document.addEventListener('fullscreenchange',fullscreenChanged)
  void load()
})
onBeforeUnmount(()=>{
  disposed=true;observer?.disconnect();window.removeEventListener('resize',schedule);document.removeEventListener('fullscreenchange',fullscreenChanged)
  if(document.fullscreenElement===host.value)void document.exitFullscreen().catch(()=>{})
  cleanSource()
})
</script>
<template>
 <section ref="host" class="panorama-viewer" :class="{expanded}" role="region" :aria-label="alt" :data-yaw="yaw.toFixed(2)" :data-pitch="pitch.toFixed(2)" :data-fov="fov.toFixed(2)" @keydown="keyDown">
  <div class="panorama-stage">
   <canvas ref="canvas" class="panorama-canvas" :class="{dragging}" :style="{visibility:ready?'visible':'hidden'}" :tabindex="ready?0:-1" role="img" :aria-label="alt" :aria-describedby="hintId" :aria-hidden="!ready" @pointerdown="pointerDown" @pointermove="pointerMove" @pointerup="pointerUp" @pointercancel="pointerUp" @lostpointercapture="pointerUp" @wheel.prevent="wheel" @webglcontextlost="contextLost" @webglcontextrestored="contextRestored"/>
   <div v-if="!ready" class="panorama-fallback">
    <img v-if="failure&&imageUrl" :src="imageUrl" :alt="alt" draggable="false">
    <p v-if="loading" role="status">Загружаем панораму…</p>
    <div v-else-if="failure" class="panorama-message" role="status"><span>{{failure}}</span><button type="button" class="panorama-control" @click="load">Повторить</button></div>
   </div>
   <div v-if="ready" class="panorama-controls" aria-label="Управление панорамой">
    <button type="button" class="panorama-control" aria-label="Повернуть влево" title="Влево" @click="orientation(yaw-15,pitch)">←</button>
    <button type="button" class="panorama-control" aria-label="Повернуть вправо" title="Вправо" @click="orientation(yaw+15,pitch)">→</button>
    <button type="button" class="panorama-control" aria-label="Посмотреть вверх" title="Вверх" @click="orientation(yaw,pitch+15)">↑</button>
    <button type="button" class="panorama-control" aria-label="Посмотреть вниз" title="Вниз" @click="orientation(yaw,pitch-15)">↓</button>
    <span class="panorama-divider" aria-hidden="true"/>
    <button type="button" class="panorama-control" aria-label="Отдалить" title="Отдалить" :disabled="fov>=105" @click="zoom(fov+10)">−</button>
    <button type="button" class="panorama-control" aria-label="Приблизить" title="Приблизить" :disabled="fov<=30" @click="zoom(fov-10)">+</button>
    <button type="button" class="panorama-control" aria-label="Сбросить вид" title="Сбросить вид" @click="reset">↺</button>
    <button type="button" class="panorama-control" :aria-label="expanded?'Выйти из полноэкранного режима':'Открыть на весь экран'" :aria-pressed="expanded" title="Полноэкранный режим" @click="fullscreen">⛶</button>
   </div>
  </div>
  <div :id="hintId" class="panorama-hint"><strong>360°</strong><span>Перетаскивайте · колесо или два пальца для масштаба · стрелки, +/−, Home</span></div>
 </section>
</template>
<style scoped>
.panorama-viewer{position:relative;display:flex;flex-direction:column;width:100%;height:100%;min-height:240px;min-width:0;overflow:hidden;background:#101014;color:#fff;border-radius:12px}
.panorama-viewer.expanded{position:fixed;inset:0;z-index:10000;width:100vw;height:100dvh;border-radius:0}
.panorama-viewer:fullscreen{width:100%;height:100%;border-radius:0}
.panorama-stage{position:relative;flex:1;min-height:180px;min-width:0;overflow:hidden;display:flex;isolation:isolate}
.panorama-canvas{display:block;width:100%;height:100%;min-height:180px;flex:1;touch-action:none;cursor:grab;outline:none}
.panorama-canvas.dragging{cursor:grabbing}
.panorama-canvas:focus-visible{outline:2px solid #93d1ff;outline-offset:-3px}
.panorama-fallback{position:absolute;inset:0;display:grid;place-items:center;overflow:hidden;background:#11151a}
.panorama-fallback img{width:100%;height:100%;object-fit:contain}
.panorama-fallback p,.panorama-message{margin:0;padding:14px;max-width:90%;text-align:center;background:#101014dd;border-radius:12px;color:#fff}
.panorama-message{position:absolute;bottom:12px;left:50%;transform:translateX(-50%);display:flex;align-items:center;flex-wrap:wrap;justify-content:center;gap:8px;font-size:13px}
.panorama-controls{position:absolute;left:50%;bottom:10px;transform:translateX(-50%);display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:4px;padding:5px;border:1px solid #ffffff26;border-radius:16px;background:#11151dec;max-width:calc(100% - 16px)}
.panorama-control{min-width:40px;min-height:40px;padding:0 10px;border:1px solid #ffffff21;border-radius:11px;background:#30343e;color:#fff;font:inherit;line-height:1;cursor:pointer;touch-action:manipulation}
.panorama-control:disabled{opacity:.42;cursor:default}
.panorama-control:hover:not(:disabled){background:#454c5a}
.panorama-control:focus-visible{outline:2px solid #93d1ff;outline-offset:2px}
.panorama-divider{width:1px;height:24px;background:#ffffff30;margin:0 2px}
.panorama-hint{min-height:30px;display:flex;align-items:center;justify-content:center;gap:8px;padding:6px 10px;color:#d9dce4;background:#15171e;font-size:12px;text-align:center;line-height:1.35}
.panorama-hint strong{font-weight:700;color:#fff;white-space:nowrap}
@media(max-width:600px){.panorama-control{min-width:44px;min-height:44px;padding:0 8px}.panorama-controls{gap:3px;bottom:8px}.panorama-divider{display:none}.panorama-hint{font-size:11px;padding-bottom:max(6px,env(safe-area-inset-bottom))}}
</style>
