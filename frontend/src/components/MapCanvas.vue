<script setup lang="ts">
import {onMounted,onBeforeUnmount,ref,watch,computed,nextTick} from 'vue'
import maplibregl,{type Map,type Marker,type StyleSpecification,type SkySpecification,type TerrainSpecification} from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import {mediaURL,type Post} from '../api'
import {MarkerReconciler,type MarkerPoint} from '../map/markerReconciler'
import {MapReadiness,type StartupOutcome} from '../map/mapReadiness'
import {globeOverview,initialMapViewState,reliefCamera,terrainConfig,type CameraSnapshot,type MapViewMode,type MapViewState,type TerrainStatus} from '../map/viewMode'
const props=defineProps<{posts?:Post[];point?:[number,number]|null;picker?:boolean;selected?:number|null;threeD?:boolean}>()
const emit=defineEmits<{select:[id:number];point:[coords:[number,number]];bounds:[bbox:string];viewState:[state:MapViewState]}>()
const el=ref<HTMLDivElement>(),offlineEl=ref<HTMLDivElement>(),error=ref(''),ready=ref(false),fallback=ref(false)
type PhotoMarker={marker:Marker;button:HTMLButtonElement;image?:HTMLImageElement;click:(event:MouseEvent)=>void}
let map:Map|undefined;let markers:MarkerReconciler<PhotoMarker>|undefined;let pointMarker:Marker|undefined;let pointCoords:[number,number]|undefined;let resize:ResizeObserver|undefined
const readiness=new MapReadiness()
const viewMode=ref<MapViewMode>('2d'),viewMessage=ref(''),terrainStatus=ref<TerrainStatus>('off'),actualProjection=ref('mercator'),actualCamera=ref<CameraSnapshot>(initialMapViewState.camera)
const dem=terrainConfig({
 url:import.meta.env.VITE_MAP_TERRAIN_URL,attribution:import.meta.env.VITE_MAP_TERRAIN_ATTRIBUTION,
 encoding:import.meta.env.VITE_MAP_TERRAIN_ENCODING,maxzoom:import.meta.env.VITE_MAP_TERRAIN_MAXZOOM,tileSize:import.meta.env.VITE_MAP_TERRAIN_TILE_SIZE,
})
const skyDefaults:SkySpecification={'sky-color':'#88c6fc','horizon-color':'#ffffff','fog-color':'#ffffff','fog-ground-blend':0.5,'horizon-fog-blend':0.8,'sky-horizon-blend':0.8,'atmosphere-blend':0.8}
const transparentSky:SkySpecification={...skyDefaults,'sky-color':'transparent','horizon-color':'transparent','fog-color':'transparent','fog-ground-blend':1,'atmosphere-blend':0}
const globeSky:SkySpecification={'sky-color':'#111827','horizon-color':'#6d87b0','fog-color':'#536a91','sky-horizon-blend':0.25,'horizon-fog-blend':0.15,'fog-ground-blend':0.1,'atmosphere-blend':0.75}
let camera2D:CameraSnapshot|null=null,globeCamera:CameraSnapshot|null=null
let baseSky:SkySpecification=transparentSky,baseSkyConfigured=false,baseTerrain:TerrainSpecification|null=null,ownedTerrainSource:string|null=null,activeTerrainSource:string|null=null
const actualTerrainSource=ref('')
let terrainCoverage=false,terrainFailed=false,terrainTimer:ReturnType<typeof setTimeout>|undefined
let adjustedMarkerVisibility=false
function captureCamera(target:Map):CameraSnapshot{
 const center=target.getCenter();return {center:[center.lng,center.lat],zoom:target.getZoom(),pitch:target.getPitch(),bearing:target.getBearing()}
}
function publishViewState(){
 if(!props.threeD)return
 if(map&&!fallback.value){
  actualCamera.value=captureCamera(map)
  const projection=map.getProjection()?.type
  actualProjection.value=typeof projection==='string'?projection:'mercator'
  actualTerrainSource.value=map.getTerrain()?.source||''
 }
 emit('viewState',{mode:viewMode.value,available:ready.value&&!fallback.value&&!!map,fallback:fallback.value,projection:actualProjection.value,camera:actualCamera.value,terrainAvailable:!!dem.source||!!baseTerrain,terrainConfigured:dem.configured||!!baseTerrain,terrainStatus:terrainStatus.value,message:viewMessage.value||dem.reason})
}
function clearTerrainTimer(){if(terrainTimer!==undefined){clearTimeout(terrainTimer);terrainTimer=undefined}}
function syncMarkerVisibility(){
 if(!props.threeD||!el.value||viewMode.value==='2d'&&!adjustedMarkerVisibility)return
 // Native MapLibre sets opacity for markers occluded by the globe/relief.
 // Keep keyboard and pointer interaction on the visible surface only.
 for(const button of el.value.querySelectorAll<HTMLButtonElement>('.maplibregl-marker.map-pin')){
  const hidden=viewMode.value!=='2d'&&button.style.opacity==='0'
  if(hidden){if(button.tabIndex!==-1)button.tabIndex=-1;if(button.getAttribute('aria-hidden')!=='true')button.setAttribute('aria-hidden','true')}
  else{if(button.hasAttribute('tabindex'))button.removeAttribute('tabindex');if(button.hasAttribute('aria-hidden'))button.removeAttribute('aria-hidden')}
 }
 adjustedMarkerVisibility=viewMode.value!=='2d'
}
function stopOptionalTerrain(){
 clearTerrainTimer()
 if(!map)return
 if(map.getTerrain())map.setTerrain(null)
 if(ownedTerrainSource&&map.getSource(ownedTerrainSource))map.removeSource(ownedTerrainSource)
 ownedTerrainSource=null;activeTerrainSource=null;terrainCoverage=false;terrainFailed=false;terrainStatus.value='off'
}
function captureBasePresentation(target:Map){
 const configuredSky=target.getSky()
 baseSkyConfigured=!!configuredSky
 baseSky=configuredSky?{...skyDefaults,...configuredSky}:{...transparentSky}
 baseTerrain=target.getTerrain()
}
function remember2D(){
 if(!map||viewMode.value!=='2d')return
 camera2D=captureCamera(map);globeCamera=null
 captureBasePresentation(map)
}
function restore2D(){
 if(!map)return
 stopOptionalTerrain()
 map.setProjection({type:'mercator'})
 map.setSky(baseSky)
 if(baseTerrain&&map.getSource(baseTerrain.source))map.setTerrain(baseTerrain)
 viewMode.value='2d';terrainStatus.value='off';viewMessage.value=''
 if(camera2D)map.jumpTo(camera2D)
 camera2D=null;globeCamera=null
}
function showGlobe(){
 if(!map)return
 const target=globeCamera||globeOverview(captureCamera(map))
 stopOptionalTerrain()
 map.setProjection({type:'globe'})
 map.setSky(baseSkyConfigured?baseSky:globeSky)
 viewMode.value='globe'
 map.jumpTo(target)
}
function terrainUnavailable(){
 if(!map||viewMode.value!=='terrain'||terrainCoverage)return
 try{showGlobe();viewMessage.value='Не удалось загрузить рельеф. Глобус сохранён.'}
 catch{try{restore2D()}catch{/* The existing map is not destroyed. */};viewMessage.value='Не удалось загрузить рельеф. Переключитесь на 2D.'}
 terrainStatus.value='unavailable';publishViewState()
}
function showTerrain(){
 if(!map||(!dem.source&&!baseTerrain))return
 globeCamera=viewMode.value==='globe'?captureCamera(map):globeOverview(captureCamera(map))
 stopOptionalTerrain()
 map.setProjection({type:'mercator'})
 map.setSky(baseSky)
 viewMode.value='terrain';terrainStatus.value='loading'
 // Set the final viewpoint before attaching the optional DEM source.
 map.jumpTo(reliefCamera(captureCamera(map),camera2D,map.getMaxZoom()))
 const options=dem.source?null:baseTerrain
 if(dem.source){
  let sourceId='instamaps-ui-terrain'
  while(map.getSource(sourceId))sourceId+='-dem'
  ownedTerrainSource=sourceId;activeTerrainSource=sourceId
  map.addSource(sourceId,dem.source)
  map.setTerrain({source:sourceId,exaggeration:1})
 }else if(options){
  activeTerrainSource=options.source;map.setTerrain(options)
 }
 // First DEM decoding and terrain shader compilation may take longer than a flat tile.
 // The camera remains interactive, and switching modes cancels this bounded wait.
 terrainTimer=setTimeout(()=>{if(viewMode.value==='terrain'&&!terrainCoverage)terrainUnavailable()},20000)
}
function setViewMode(mode:MapViewMode){
 if(!props.threeD||!ready.value||fallback.value||!map||mode===viewMode.value)return
 if(mode==='terrain'&&!dem.source&&!baseTerrain)return
 const previous=viewMode.value
 map.stop();viewMessage.value=''
 try{
  remember2D()
  if(mode==='2d')restore2D()
  else if(mode==='globe')showGlobe()
  else showTerrain()
 }catch{
  try{if(previous==='2d')restore2D();else showGlobe()}catch{/* Keep the established map instance; don't claim 3D success. */}
  viewMessage.value='Не удалось переключить режим карты.'
 }
 publishViewState();syncMarkerVisibility()
}
function setViewPitch(degrees:number){
 if(!map||viewMode.value==='2d'||!Number.isFinite(degrees))return
 map.stop();map.easeTo({pitch:Math.max(0,Math.min(map.getMaxPitch(),degrees)),duration:180})
}
function setViewBearing(degrees:number){
 if(!map||viewMode.value==='2d'||!Number.isFinite(degrees))return
 map.stop();map.easeTo({bearing:Math.max(-180,Math.min(180,degrees)),duration:180})
}
function resetGlobe(){
 if(!map||viewMode.value!=='globe')return
 map.stop();map.jumpTo(globeOverview(captureCamera(map)))
}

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
// Subscribe only to marker-facing fields, not deeply to entire Post objects.
const markerPoints=computed<MarkerPoint[]>(()=>points.value.map(post=>({id:post.id,coords:[post.location!.coordinates[0],post.location!.coordinates[1]],title:post.title,photo:markerPhoto(post)})))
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
function destroyMap(){
 clearTerrainTimer()
 resize?.disconnect();resize=undefined
 markers?.clear();markers=undefined
 pointMarker?.remove();pointMarker=undefined;pointCoords=undefined
 map?.remove();map=undefined
}
function switchToOffline(){
 if(fallback.value||!alive)return
 clearStartupTimer()
 fallback.value=true;ready.value=true;viewMode.value='2d';terrainStatus.value='off';actualTerrainSource.value='';error.value='Подложка недоступна. Координатная сетка без картографических данных.'
 offlineFit();publishViewState()
 // MapLibre error callbacks run inside the rendering loop; dispose after it unwinds.
 nextTick(()=>{if(alive)destroyMap()})
}
function setMarkerLabel(handle:PhotoMarker,title:string){
 handle.button.setAttribute('aria-label',title);handle.button.title=title
}
function clearMarkerPhoto(handle:PhotoMarker){
 if(handle.image){handle.image.onerror=null;handle.image.remove();handle.image=undefined}
}
function setMarkerPhoto(handle:PhotoMarker,src:string){
 // A changed URL gets a new img; stale error callbacks cannot delete the replacement.
 clearMarkerPhoto(handle)
 if(!src)return
 const img=document.createElement('img');img.className='map-pin-photo';img.alt='';img.decoding='async'
 handle.image=img
 img.onerror=()=>{img.onerror=null;img.remove();if(handle.image===img)handle.image=undefined}
 handle.button.append(img);img.src=src
}
function createMarkerReconciler(target:Map){
 return new MarkerReconciler<PhotoMarker>({
  create(point,selected){
   const button=document.createElement('button');button.type='button';button.className='map-pin';button.classList.toggle('selected',selected)
   const dot=document.createElement('span');dot.className='map-pin-dot';dot.textContent='●';button.append(dot)
   const click=(event:MouseEvent)=>{event.stopPropagation();emit('select',point.id)}
   button.addEventListener('click',click)
   const handle:PhotoMarker={marker:new maplibregl.Marker({element:button,opacityWhenCovered:props.threeD?'0':undefined}).setLngLat([point.coords[0],point.coords[1]]).addTo(target),button,click}
   setMarkerLabel(handle,point.title);setMarkerPhoto(handle,point.photo)
   return handle
  },
  remove(handle){handle.button.removeEventListener('click',handle.click);clearMarkerPhoto(handle);handle.marker.remove()},
  position(handle,coords){handle.marker.setLngLat([coords[0],coords[1]])},
  label:setMarkerLabel,
  photo:setMarkerPhoto,
  select(handle,selected){handle.button.classList.toggle('selected',selected)},
 })
}
function refreshMarkers(){
 if(!map||fallback.value)return
 if(!markers)markers=createMarkerReconciler(map)
 markers.select(props.selected??null)
 markers.reconcile(markerPoints.value);syncMarkerVisibility()
}
function refreshPoint(){
 if(!map||fallback.value)return
 if(!validPoint(props.point)){
  pointMarker?.remove();pointMarker=undefined;pointCoords=undefined;return
 }
 const [lng,lat]=props.point
 if(pointMarker&&pointCoords?.[0]===lng&&pointCoords[1]===lat)return
 if(pointMarker)pointMarker.setLngLat([lng,lat])
 else pointMarker=new maplibregl.Marker({color:'#8a60ef'}).setLngLat([lng,lat]).addTo(map)
 pointCoords=[lng,lat]
}
const partialWarning='Часть подложки недоступна. Остальная карта сохранена.'
function applyStartup(outcome:StartupOutcome){
 if(fallback.value||!alive)return
 if(outcome==='fallback'){switchToOffline();return}
 if(outcome==='wait'||ready.value)return
 clearStartupTimer();ready.value=true
 if(props.threeD&&map){
  // The main explorer always opens flat; custom styles' sky/terrain are retained.
  if(map.getProjection()?.type==='globe')map.setProjection({type:'mercator'})
  captureBasePresentation(map)
 }
 if(outcome==='partial')error.value=partialWarning
 map?.resize();refreshMarkers();refreshPoint();fit();reportBounds();publishViewState()
}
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
  map.addControl(new maplibregl.NavigationControl({showCompass:!!props.threeD,visualizePitch:!!props.threeD}),'top-right')
  startupTimer=setTimeout(()=>{if(!ready.value)applyStartup(readiness.deadline())},15000)
  map.on('sourcedataloading',event=>{if(event.tile)readiness.tileRequested()})
  map.on('sourcedata',event=>{
   if(event.tile?.hasData?.()){
    const outcome=readiness.tileLoaded()
    if(outcome!=='wait')nextTick(()=>applyStartup(outcome))
    if(viewMode.value==='terrain'&&event.sourceId===activeTerrainSource&&!terrainCoverage){terrainCoverage=true;clearTerrainTimer();terrainStatus.value=terrainFailed?'partial':'ready';publishViewState()}
   }
  })
  map.on('load',()=>{
   if(fallback.value)return
   const hasTiledSource=Object.values(map?.getStyle()?.sources||{}).some(source=>source.type==='raster'||source.type==='vector'||source.type==='raster-dem')
   applyStartup(readiness.loaded(hasTiledSource))
  })
  map.on('error',event=>{
   if(fallback.value)return
   const sourceId=(event as {sourceId?:string}).sourceId
   if(viewMode.value==='terrain'&&sourceId===activeTerrainSource){terrainFailed=true;if(terrainCoverage){terrainStatus.value='partial';viewMessage.value='Часть DEM-тайлов недоступна.';publishViewState()}return}
   if(readiness.error()==='partial')error.value=partialWarning
  })
  map.on('idle',()=>{
   if(viewMode.value==='terrain'&&terrainFailed&&!terrainCoverage)nextTick(()=>{if(alive)terrainUnavailable()})
   syncMarkerVisibility()
  })
  map.on('webglcontextlost',()=>{if(ready.value&&!fallback.value)error.value='Восстановление графического контекста…'})
  map.on('webglcontextrestored',()=>{if(ready.value&&!fallback.value&&error.value==='Восстановление графического контекста…')error.value=''})
  map.on('moveend',()=>{reportBounds();publishViewState();syncMarkerVisibility()})
  map.on('click',e=>{if(props.picker)emit('point',[Number(e.lngLat.lng.toFixed(6)),Number(e.lngLat.lat.toFixed(6))])})
  resize=new ResizeObserver(()=>map?.resize());resize.observe(el.value)
 }catch{switchToOffline()}
})
watch(markerPoints,()=>{refreshMarkers();if(fallback.value)offlineFit()})
watch(()=>props.selected,()=>{
 markers?.select(props.selected??null);const post=points.value.find(p=>p.id===props.selected)
 if(post&&map&&!fallback.value)map.easeTo({center:post.location!.coordinates,zoom:Math.max(map.getZoom(),8),duration:400})
})
watch(()=>props.point,()=>{refreshPoint()},{deep:true})
watch(offlineBounds,()=>{if(fallback.value)reportBounds()})
onBeforeUnmount(()=>{alive=false;clearStartupTimer();destroyMap()})
defineExpose({fit,setViewMode,setViewPitch,setViewBearing,resetGlobe})
</script>
<template>
 <div class="map-frame" :class="{'globe-active':threeD&&viewMode==='globe'}" :data-view-mode="threeD?viewMode:undefined" :data-projection="threeD?actualProjection:undefined" :data-camera="threeD?JSON.stringify(actualCamera):undefined" :data-terrain-source="threeD?actualTerrainSource:undefined">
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

<style scoped>
.map-frame.globe-active{background:#10141e}
.map-frame[data-view-mode="globe"] :deep(.map-pin[style*="opacity: 0;"]),.map-frame[data-view-mode="terrain"] :deep(.map-pin[style*="opacity: 0;"]){pointer-events:none}
</style>
