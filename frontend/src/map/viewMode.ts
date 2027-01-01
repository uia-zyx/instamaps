import type {RasterDEMSourceSpecification} from 'maplibre-gl'
export type MapViewMode='2d'|'globe'|'terrain'
export type TerrainStatus='off'|'loading'|'ready'|'partial'|'unavailable'
export type CameraSnapshot={center:[number,number];zoom:number;pitch:number;bearing:number}
export type MapViewState={
 mode:MapViewMode
 available:boolean
 fallback:boolean
 projection:string
 camera:CameraSnapshot
 terrainAvailable:boolean
 terrainConfigured:boolean
 terrainStatus:TerrainStatus
 message:string
}
export const initialMapViewState:MapViewState={
 mode:'2d',available:false,fallback:false,projection:'mercator',
 camera:{center:[35,48],zoom:3,pitch:0,bearing:0},
 terrainAvailable:false,terrainConfigured:false,terrainStatus:'off',message:'',
}
type TerrainEnv={url?:string;attribution?:string;encoding?:string;maxzoom?:string;tileSize?:string}
export type TerrainConfig={configured:boolean;source:RasterDEMSourceSpecification|null;reason:string}
function escapeText(text:string){return text.replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]||char))}
export function terrainConfig(env:TerrainEnv):TerrainConfig{
 const raw=env.url?.trim()||''
 if(!raw)return {configured:false,source:null,reason:''}
 const invalid=(reason:string):TerrainConfig=>({configured:true,source:null,reason})
 // A root-relative local URL or explicit HTTP(S) source is supported. TileJSON
 // and XYZ templates are both valid; never invent an online DEM provider.
 if(!/^https?:\/\//i.test(raw)&&!/^\/(?!\/)/.test(raw))return invalid('Для DEM нужен HTTPS/HTTP URL или путь от корня сайта.')
 const isTemplate=['{z}','{x}','{y}'].every(key=>raw.includes(key))
 if(/[{}]/.test(raw)&&!isTemplate)return invalid('Шаблон DEM должен содержать {z}, {x} и {y}.')
 if(isTemplate&&/[{}]/.test(raw.replace(/\{[xyz]\}/g,'')))return invalid('Шаблон DEM содержит неподдерживаемые параметры.')
 try{
  const parsed=new URL(raw.replace(/\{[xyz]\}/g,'0'),'https://instamaps.invalid')
  if(!['http:','https:'].includes(parsed.protocol)||parsed.username||parsed.password)return invalid('URL DEM не должен содержать учётные данные.')
 }catch{return invalid('Некорректный URL DEM.')}
 const attribution=env.attribution?.trim()
 if(!attribution)return invalid('Укажите атрибуцию источника DEM.')
 const encoding=env.encoding?.trim()||'mapbox'
 if(encoding!=='mapbox'&&encoding!=='terrarium')return invalid('Поддерживается DEM Mapbox RGB или Terrarium.')
 const maxzoom=env.maxzoom?.trim()?Number(env.maxzoom):14
 if(!Number.isInteger(maxzoom)||maxzoom<0||maxzoom>22)return invalid('Максимальный зум DEM должен быть целым числом 0–22.')
 const tileSize=env.tileSize?.trim()?Number(env.tileSize):256
 if(tileSize!==256&&tileSize!==512)return invalid('Размер DEM-тайла должен быть 256 или 512.')
 const source:RasterDEMSourceSpecification={type:'raster-dem',encoding,maxzoom,tileSize,attribution:escapeText(attribution),...(isTemplate?{tiles:[raw]}:{url:raw})}
 return {configured:true,source,reason:''}
}
export function globeOverview(camera:CameraSnapshot):CameraSnapshot{
 // A native globe is visibly spherical at overview zoom. At higher zoom
 // MapLibre's globe projection adaptively transitions to a flat local surface.
 return {center:[...camera.center],zoom:Math.min(camera.zoom,1.8),pitch:0,bearing:0}
}
export function reliefCamera(current:CameraSnapshot,previous2D:CameraSnapshot|null,maxZoom:number):CameraSnapshot{
 return {center:[...current.center],zoom:Math.min(maxZoom,Math.max(7,current.zoom,previous2D?.zoom||0)),pitch:48,bearing:current.bearing}
}
