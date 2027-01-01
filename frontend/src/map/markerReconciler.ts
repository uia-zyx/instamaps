/**
 * A keyed, presentation-only marker reconciler. The adapter owns the concrete
 * MapLibre/DOM handles; we own their lifecycle and compare only visible inputs.
 * No object identity comparisons: API refreshes often recreate equivalent posts.
 */
export type MarkerPoint = {
 id:number
 coords:readonly [number,number]
 title:string
 photo:string
}
export type MarkerAdapter<Handle> = {
 create(point:MarkerPoint,selected:boolean):Handle
 remove(handle:Handle):void
 position(handle:Handle,coords:readonly [number,number]):void
 label(handle:Handle,title:string):void
 photo(handle:Handle,url:string):void
 select(handle:Handle,selected:boolean):void
}
type Entry<Handle>={handle:Handle;point:MarkerPoint}
function snapshot(point:MarkerPoint):MarkerPoint{
 return {id:point.id,coords:[point.coords[0],point.coords[1]],title:point.title,photo:point.photo}
}
export class MarkerReconciler<Handle>{
 private readonly adapter:MarkerAdapter<Handle>
 private readonly entries=new Map<number,Entry<Handle>>()
 private selected:number|null=null
 constructor(adapter:MarkerAdapter<Handle>){this.adapter=adapter}
 reconcile(points:readonly MarkerPoint[]){
  const retained=new Set<number>()
  for(const point of points){
   // Post IDs are unique. Guard duplicate API rows deterministically rather than
   // creating a second marker/listener for the same key.
   if(retained.has(point.id))continue
   retained.add(point.id)
   const entry=this.entries.get(point.id)
   if(!entry){
    const value=snapshot(point)
    this.entries.set(point.id,{handle:this.adapter.create(value,point.id===this.selected),point:value})
    continue
   }
   const previous=entry.point
   const moved=previous.coords[0]!==point.coords[0]||previous.coords[1]!==point.coords[1]
   const relabeled=previous.title!==point.title
   const rephotographed=previous.photo!==point.photo
   if(moved)this.adapter.position(entry.handle,point.coords)
   if(relabeled)this.adapter.label(entry.handle,point.title)
   if(rephotographed)this.adapter.photo(entry.handle,point.photo)
   if(moved||relabeled||rephotographed)entry.point=snapshot(point)
  }
  for(const [id,entry] of this.entries){
   if(!retained.has(id)){this.adapter.remove(entry.handle);this.entries.delete(id)}
  }
 }
 /** Change at most two DOM classes, without scanning or rebuilding the collection. */
 select(id:number|null){
  if(id===this.selected)return
  const previous=this.selected===null?undefined:this.entries.get(this.selected)
  const next=id===null?undefined:this.entries.get(id)
  if(previous)this.adapter.select(previous.handle,false)
  if(next)this.adapter.select(next.handle,true)
  this.selected=id
 }
 clear(){
  for(const entry of this.entries.values())this.adapter.remove(entry.handle)
  this.entries.clear()
  this.selected=null
 }
}
