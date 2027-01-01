<script setup lang="ts">
import {onMounted,onBeforeUnmount,ref,watch,computed,nextTick} from 'vue'
import maplibregl,{type Map,type Marker,type StyleSpecification} from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import {mediaURL,type Post} from '../api'
const props=defineProps<{posts?:Post[];point?:[number,number]|null;picker?:boolean;selected?:number|null}>()
const emit=defineEmits<{select:[id:number];point:[coords:[number,number]];bounds:[bbox:string]}>()
const el=ref<HTMLDivElement>(),offlineEl=ref<HTMLDivElement>(),error=ref(''),ready=ref(false),fallback=ref(false)
let map:Map|undefined;let markers:Marker[]=[];let pointMarker:Marker|undefined;let resize:ResizeObserver|undefined
let alive=true
let startupTimer:ReturnType<typeof setTimeout>|undefined
function clearStartupTimer(){if(startupTimer!==undefined){clearTimeout(startupTimer);startupTimer=undefined}}
const style:StyleSpecification={
 version:8,
 sources:{osm:{type:'raster',tiles:['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],tileSize:256,maxzoom:19,attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors'}},
 layers:[{id:'background',type:'background',paint:{'background-color':'#e0e9df'}},{id:'osm',type:'raster',source:'osm',paint:{'raster-opacity':0.92}}],
}
const validPoint=(value:unknown):value is [number,number]=>Array.isArray(value)&&value.length===2&&Number.isFinite(value[0])&&Number.isFinite(value[1])&&Math.abs(value[0])<=180&&Math.abs(value[1])<=90
function markerPhoto(post:Post){return mediaURL(post.images?.[0]?.thumb_url||post.images?.[0]?.preview_url)}
const points=computed(()=>props.posts?.filter(p=>validPoint(p.location?.coordinates))||[])
type Bounds=[number,number,number,number]
const offlineBounds=ref<Bounds>([-180,-85,180,85])
function clampBounds(cx:number,cy:number,width:number,height:number):Bounds{
 const w=Math.min(360,Math.max(.0005,width)),h=Math.min(180,Math.max(.0005,height))
 const west=Math.max(-180,Math.min(180-w,cx-w/2)),south=Math.max(-90,Math.min(90-h,cy-h/2))
 return [west,south,west+w,south+h]
}
function offlineFit(){
 const coords=points.value.map(p=>p.location!.coordinates)
 if(validPoint(props.point))coords.push(props.point)
 if(!coords.length){offlineBounds.value=[-180,-85,180,85];return}
 const west=Math.min(...coords.map(p=>p[0])),east=Math.max(...coords.map(p=>p[0])),south=Math.min(...coords.map(p=>p[1])),north=Math.max(...coords.map(p=>p[1]))
 offlineBounds.value=clampBounds((west+east)/2,(south+north)/2,Math.max(.15,(east-west)*1.3),Math.max(.15,(north-south)*1.3))
}
function offlineZoom(factor:number){
 const [w,s,e,n]=offlineBounds.value
 offlineBounds.value=clampBounds((w+e)/2,(s+n)/2,(e-w)*factor,(n-s)*factor)
}
function coordLabel(value:number,latitude:boolean){return Math.abs(value).toFixed(2)+'° '+(latitude?(value<0?'S':'N'):(value<0?'W':'E'))}
function pos(coord:[number,number]){
 const [w,s,e,n]=offlineBounds.value
 const x=(coord[0]-w)/(e-w)*100,y=(n-coord[1])/(n-s)*100
 return {left:x+'%',top:y+'%',display:x<0||x>100||y<0||y>100?'none':undefined}
}
function selectOfflinePoint(event:MouseEvent){
 if(!props.picker||!offlineEl.value)return
 const rect=offlineEl.value.getBoundingClientRect(),[w,s,e,n]=offlineBounds.value
 const x=(event.clientX-rect.left)/rect.width,y=(event.clientY-rect.top)/rect.height
 emit('point',[Number((w+x*(e-w)).toFixed(6)),Number((n-y*(n-s)).toFixed(6))])
}
function switchToOffline(){
 if(fallback.value||!alive)return
 clearStartupTimer()
 fallback.value=true;ready.value=true;error.value='Подложка недоступна. Координатная сетка без картографических данных.'
 offlineFit()
 // MapLibre error callbacks run inside the rendering loop; dispose after it unwinds.
 nextTick(()=>{if(!alive)return;map?.remove();map=undefined;markers=[];pointMarker=undefined;resize?.disconnect()})
}
function refreshMarkers(){
 if(!map||fallback.value)return
 markers.forEach(m=>m.remove());markers=[]
 for(const post of points.value){
  const btn=document.createElement('button');btn.type='button';btn.className='map-pin'+(post.id===props.selected?' selected':'');btn.setAttribute('aria-label',post.title);btn.title=post.title
  const dot=document.createElement('span');dot.className='map-pin-dot';dot.textContent='●';btn.append(dot)
  const src=markerPhoto(post);if(src){const img=document.createElement('img');img.className='map-pin-photo';img.alt='';img.src=src;img.decoding='async';img.addEventListener('error',()=>img.remove(),{once:true});btn.append(img)}
  btn.addEventListener('click',e=>{e.stopPropagation();emit('select',post.id)})
  markers.push(new maplibregl.Marker({element:btn}).setLngLat(post.location!.coordinates).addTo(map))
 }
}
function refreshPoint(){if(!map||fallback.value)return;pointMarker?.remove();pointMarker=undefined;if(validPoint(props.point))pointMarker=new maplibregl.Marker({color:'#8a60ef'}).setLngLat(props.point).addTo(map)}
function fit(){
 if(fallback.value){offlineFit();return}
 if(!map)return
 if(points.value.length>0){
  const bounds=new maplibregl.LngLatBounds();for(const p of points.value)bounds.extend(p.location!.coordinates)
  map.fitBounds(bounds,{padding:50,maxZoom:10,duration:0})
 }else if(validPoint(props.point)){map.jumpTo({center:props.point,zoom:9})}
}
function reportBounds(){
 if(fallback.value){emit('bounds',offlineBounds.value.join(','));return}
 if(!map)return
 const b=map.getBounds()
 // Clamp to valid WGS84 bounds and avoid ambiguous anti-meridian wraps.
 const west=b.getWest(),east=b.getEast()
 const bbox=[west<-180||east>180?-180:west,Math.max(-90,b.getSouth()),west<-180||east>180?180:east,Math.min(90,b.getNorth())]
 emit('bounds',bbox.join(','))
}
onMounted(()=>{
 if(!el.value)return
 try{
  map=new maplibregl.Map({container:el.value,style:import.meta.env.VITE_MAP_STYLE_URL||style,center:[35,48],zoom:3,minZoom:1,maxZoom:19,attributionControl:{compact:true},renderWorldCopies:false})
  map.addControl(new maplibregl.NavigationControl({showCompass:false}),'top-right')
  startupTimer=setTimeout(()=>{if(!ready.value)switchToOffline()},8000)
  map.on('load',()=>{if(fallback.value)return;clearStartupTimer();ready.value=true;map?.resize();refreshMarkers();refreshPoint();fit();reportBounds()})
  map.on('error',switchToOffline)
  map.on('moveend',reportBounds)
  map.on('click',e=>{if(props.picker)emit('point',[Number(e.lngLat.lng.toFixed(6)),Number(e.lngLat.lat.toFixed(6))])})
  resize=new ResizeObserver(()=>map?.resize());resize.observe(el.value)
 }catch{switchToOffline()}
})
watch(points,()=>{refreshMarkers();if(fallback.value)offlineFit()},{deep:true})
watch(()=>props.selected,()=>{
 refreshMarkers();const post=points.value.find(p=>p.id===props.selected)
 if(post&&map&&!fallback.value)map.easeTo({center:post.location!.coordinates,zoom:Math.max(map.getZoom(),8),duration:400})
})
watch(()=>props.point,()=>{refreshPoint()},{deep:true})
watch(offlineBounds,()=>{if(fallback.value)reportBounds()})
onBeforeUnmount(()=>{alive=false;clearStartupTimer();resize?.disconnect();map?.remove();map=undefined})
defineExpose({fit})
</script>
<template>
 <div class="map-frame">
  <div v-show="!fallback" ref="el" class="map-canvas" :aria-label="picker?'Выберите точку на карте':'Карта фотографий'"></div>
  <div v-if="fallback" ref="offlineEl" class="offline-map" :class="{picker}" aria-label="Резервная координатная сетка" @click="selectOfflinePoint">
   <div class="offline-grid"></div>
   <span class="offline-coord nw">{{coordLabel(offlineBounds[3],true)}} · {{coordLabel(offlineBounds[0],false)}}</span>
   <span class="offline-coord se">{{coordLabel(offlineBounds[1],true)}} · {{coordLabel(offlineBounds[2],false)}}</span>
   <button v-for="post in points" :key="post.id" type="button" class="map-pin offline-pin" :class="{selected:post.id===selected}" :style="pos(post.location!.coordinates)" :title="post.title" :aria-label="post.title" @click.stop="emit('select',post.id)"><span class="map-pin-dot">●</span><img v-if="markerPhoto(post)" class="map-pin-photo" :src="markerPhoto(post)" alt="" decoding="async" @error="($event.target as HTMLImageElement).style.display='none'"></button>
   <span v-if="point&&validPoint(point)" class="offline-point" :style="pos(point)">●</span>
   <div class="offline-controls"><button type="button" aria-label="Увеличить масштаб сетки" @click.stop="offlineZoom(.5)">+</button><button type="button" aria-label="Уменьшить масштаб сетки" @click.stop="offlineZoom(2)">−</button></div>
  </div>
  <span v-if="!ready&&!error" class="map-info">Загружаем карту…</span>
  <span v-if="error" class="map-info map-warning" role="status">{{error}}</span>
  <span v-if="picker&&ready&&!fallback" class="map-info bottom">Нажмите на карту, чтобы выбрать место</span>
 </div>
</template>
