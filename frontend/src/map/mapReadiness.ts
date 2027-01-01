/**
 * A single failed tile is not evidence that the whole map has failed.
 * MapLibre reports 'load' when pending source tiles have settled, including
 * sources in the errored state. Track successful source tile data separately.
 * The caller alone owns the actual timeout and graphics-resource disposal.
 */
export type StartupOutcome='wait'|'ready'|'partial'|'fallback'
export class MapReadiness{
 private requested=false
 private covered=false
 private errors=false
 private settled=false
 private waitingForCoverage=false
 tileRequested(){this.requested=true}
 tileLoaded():StartupOutcome{
  this.covered=true
  if(this.settled||!this.waitingForCoverage)return 'wait'
  this.settled=true
  return this.errors?'partial':'ready'
 }
 error():'wait'|'partial'{
  this.errors=true
  return this.settled?'partial':'wait'
 }
 loaded(hasTiledSource:boolean):StartupOutcome{
  if(this.settled)return 'wait'
  // TileJSON errors may happen before any tile request; 404s may be silently
  // handled by MapLibre. If tiled coverage was attempted, zero successful tiles
  // when initial loading completed means there is no usable tiled basemap.
  if(hasTiledSource&&!this.covered){
   if(this.errors)return 'fallback'
   // A load with only canceled/unavailable tiles but no explicit error can
   // occur during an initial camera change. Wait for coverage or deadline.
   if(this.requested){this.waitingForCoverage=true;return 'wait'}
  }
  this.settled=true
  return this.errors?'partial':'ready'
 }
 deadline():StartupOutcome{
  if(this.settled)return 'wait'
  // Some valid coverage is already available; don't discard it just because
  // another source prevents the initial global 'load' event from firing.
  if(this.covered){this.settled=true;return 'partial'}
  return 'fallback'
 }
}
