import {test} from 'node:test'
import assert from 'node:assert/strict'
import {MarkerReconciler} from '../src/map/markerReconciler.ts'
import {MapReadiness} from '../src/map/mapReadiness.ts'

const point=(id,change={})=>({id,coords:[id/10,50+id/1000],title:'Фото '+id,photo:'/media/'+id+'.jpg',...change})
function adapter(){
 const counters={created:0,removed:0,positions:0,labels:0,photos:0,selections:0}
 const handles=new Map()
 const api={
  create(p,selected){counters.created++;const h={id:p.id,coords:[...p.coords],title:p.title,photo:p.photo,selected,removed:false};handles.set(p.id,h);return h},
  remove(h){assert.equal(h.removed,false,'do not remove twice');h.removed=true;counters.removed++;handles.delete(h.id)},
  position(h,coords){counters.positions++;h.coords=[...coords]},
  label(h,title){counters.labels++;h.title=title},
  photo(h,url){counters.photos++;h.photo=url},
  select(h,selected){assert.notEqual(h.selected,selected,'avoid redundant class toggles');counters.selections++;h.selected=selected},
 }
 return {api,counters,handles}
}
for(const count of [100,200])test('keyed selection churn '+count+' markers',()=>{
 const {api,counters,handles}=adapter(),r=new MarkerReconciler(api)
 const rows=Array.from({length:count},(_,i)=>point(i+1))
 r.reconcile(rows)
 const originals=new Map(handles)
 // Twenty different selections, with an equivalent fresh API snapshot after each.
 for(let selected=1;selected<=20;selected++){
  r.select(selected);r.reconcile(rows.map(p=>({...p,coords:[...p.coords]})))
  assert.equal(handles.get(selected).selected,true)
  if(selected>1)assert.equal(handles.get(selected-1).selected,false)
 }
 assert.deepEqual(counters,{created:count,removed:0,positions:0,labels:0,photos:0,selections:39})
 for(const [id,handle] of originals)assert.equal(handles.get(id),handle)
 console.log(JSON.stringify({markers:count,selectionChanges:20,equivalentSnapshots:20,oldSelectionOnly:{created:count*21,removed:count*20},actual:{...counters}}))
 r.clear();assert.equal(counters.removed,count);assert.equal(handles.size,0)
 r.clear();assert.equal(counters.removed,count)
})
test('metadata, coordinate and photo changes mutate only matching field; removal and add are keyed',()=>{
 const {api,counters,handles}=adapter(),r=new MarkerReconciler(api)
 const p=point(1),q=point(2),s=point(3)
 r.select(4);r.reconcile([p,q,s])
 const first=handles.get(1),second=handles.get(2),third=handles.get(3)
 // Same mutable input tuple is defensively snapshotted.
 p.coords[0]=19
 r.reconcile([p,{...q,title:'Новое название'},{...s,photo:'/media/new.jpg'},point(4)])
 assert.equal(counters.positions,1);assert.equal(counters.labels,1);assert.equal(counters.photos,1);assert.equal(counters.created,4)
 assert.equal(handles.get(1),first);assert.equal(handles.get(2),second);assert.equal(handles.get(3),third);assert.equal(handles.get(4).selected,true)
 assert.equal(first.coords[0],19);assert.equal(second.title,'Новое название');assert.equal(third.photo,'/media/new.jpg')
 r.reconcile([point(4),p,{...q,title:'Новое название'},point(4,{title:'Duplicate must not replace first'})])
 assert.equal(counters.removed,1);assert.equal(handles.get(4).title,'Фото 4')
 r.select(3);assert.equal(handles.get(4).selected,false)
 r.reconcile([p,point(3)])
 assert.equal(handles.get(3).selected,true);assert.equal(handles.get(1),first);assert.equal(counters.removed,3)
 r.reconcile([p,point(3,{photo:''})]);assert.equal(handles.get(3).photo,'')
 r.clear();assert.equal(counters.removed,5)
})
test('a tile failure before successful initial coverage is not an immediate global fallback',()=>{
 const readiness=new MapReadiness()
 readiness.tileRequested();assert.equal(readiness.error(),'wait')
 readiness.tileLoaded();assert.equal(readiness.loaded(true),'partial')
 assert.equal(readiness.error(),'partial');assert.equal(readiness.deadline(),'wait')
})
test('initial load with attempted but zero usable tiles falls back; successful tile suppresses it',()=>{
 const zero=new MapReadiness();zero.tileRequested();assert.equal(zero.loaded(true),'wait');assert.equal(zero.deadline(),'fallback')
 const canceled=new MapReadiness();canceled.tileRequested();assert.equal(canceled.loaded(true),'wait');assert.equal(canceled.tileLoaded(),'ready')
 const metadata=new MapReadiness();assert.equal(metadata.error(),'wait');assert.equal(metadata.loaded(true),'fallback')
 const good=new MapReadiness();good.tileRequested();good.tileLoaded();assert.equal(good.loaded(true),'ready')
 assert.equal(good.error(),'partial')
})
test('local source-free style loads normally; timeout only falls back when coverage is unavailable',()=>{
 const local=new MapReadiness();assert.equal(local.loaded(false),'ready');assert.equal(local.error(),'partial')
 const hiddenTiles=new MapReadiness();assert.equal(hiddenTiles.loaded(true),'ready')
 const timeout=new MapReadiness();assert.equal(timeout.deadline(),'fallback')
 const partial=new MapReadiness();partial.tileRequested();partial.tileLoaded();assert.equal(partial.deadline(),'partial');assert.equal(partial.loaded(true),'wait')
})

import {terrainConfig,globeOverview,reliefCamera} from '../src/map/viewMode.ts'
test('DEM is opt-in and accepts a local XYZ or verified-format TileJSON source config',()=>{
 assert.deepEqual(terrainConfig({}),{configured:false,source:null,reason:''})
 const q=terrainConfig({url:'/terrain/{z}/{x}/{y}.png',attribution:'Source <operator>'})
 assert.equal(q.configured,true)
 assert.equal(q.source.type,'raster-dem')
 assert.deepEqual(q.source.tiles,['/terrain/{z}/{x}/{y}.png'])
 assert.equal(q.source.encoding,'mapbox')
 assert.equal(q.source.maxzoom,14)
 assert.equal(q.source.attribution,'Source &lt;operator&gt;')
 const t=terrainConfig({url:'https://dem.example.invalid/tiles.json',attribution:'Operator DEM',encoding:'terrarium',tileSize:'512',maxzoom:'12'})
 assert.equal(t.source.url,'https://dem.example.invalid/tiles.json')
 assert.equal(t.source.encoding,'terrarium')
 assert.equal(t.source.tileSize,512)
 assert.equal(t.source.maxzoom,12)
 for(const env of [
  {url:'https://dem.example.invalid/{z}/{x}/{y}.png'},
  {url:'javascript:alert(1)',attribution:'Bad'},
  {url:'https://user:pass@dem.example.invalid/a',attribution:'Bad'},
  {url:'/dem/{x}.png',attribution:'Bad'},
  {url:'/dem/{z}/{x}/{y}/{token}',attribution:'Bad'},
  {url:'/dem/{z}/{x}/{y}.png',attribution:'Bad',encoding:'custom'},
  {url:'/dem/{z}/{x}/{y}.png',attribution:'Bad',maxzoom:'25'},
  {url:'/dem/{z}/{x}/{y}.png',attribution:'Bad',tileSize:'1'},
 ])assert.equal(terrainConfig(env).source,null)
})
test('native globe and relief cameras keep geographic centre and never mutate 2D snapshot',()=>{
 const original={center:[41.2,43.5],zoom:13,pitch:0,bearing:2}
 const globe=globeOverview(original)
 assert.deepEqual(globe,{center:[41.2,43.5],zoom:1.8,pitch:0,bearing:0})
 const relief=reliefCamera({...globe,center:[42,44],bearing:32},original,19)
 assert.deepEqual(relief,{center:[42,44],zoom:13,pitch:48,bearing:32})
 assert.deepEqual(original,{center:[41.2,43.5],zoom:13,pitch:0,bearing:2})
 assert.notEqual(globe.center,original.center)
})
