//! Public, anonymous feed cache. PostgreSQL's snapshot revision authorizes every hit.
//! Redis is an optional accelerator; no private data, auth tokens, or media bytes are cached.
use redis::{aio::{ConnectionManager,ConnectionManagerConfig},Client};
use serde_json::Value;
use sha2::{Digest,Sha256};
use std::{fmt::Write,io,sync::{Arc,Mutex,atomic::{AtomicU64,Ordering}},time::{Duration,Instant}};
use tokio::sync::{Mutex as AsyncMutex,OwnedMutexGuard,OwnedSemaphorePermit,Semaphore};
use uuid::Uuid;

const MAX_BYTES:usize=2*1024*1024;
const STRIPES:usize=64;
const ADMISSIONS:usize=32;
const OP_TIMEOUT:Duration=Duration::from_millis(80);
const LOCK_TIMEOUT:Duration=Duration::from_millis(100);
const COOLDOWN_MS:u64=1000;
const BUCKETS:[f64;8]=[0.001,0.005,0.01,0.025,0.05,0.1,0.25,1.0];
const REQUEST_RESULTS:[&str;4]=["hit","miss","error","bypass"];
const STORE_RESULTS:[&str;4]=["stored","error","oversize","bypass"];
const OPERATIONS:[&str;2]=["lookup","store"];

#[derive(Default)]
struct Histogram { count:u64, sum:f64, buckets:[u64;8] }
impl Histogram {
    fn add(&mut self, value:f64) {
        self.count+=1;self.sum+=value;
        for (i,bound) in BUCKETS.iter().enumerate(){if value<=*bound{self.buckets[i]+=1;}}
    }
}
#[derive(Default)]
struct CacheMetrics { requests:[AtomicU64;4], stores:[AtomicU64;4], durations:Mutex<[Histogram;2]> }

/// Hash of validated, normalized filters. Do not retain user's query in a Redis key.
#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub(crate) struct QueryKey([u8;32]);
impl QueryKey {
    pub(crate) fn new(filters:&Value)->Self {
        Self(Sha256::digest(filters.to_string().as_bytes()).into())
    }
    fn stripe(&self)->usize {usize::from(self.0[0])%STRIPES}
    pub(crate) fn redis_key(&self,revision:Uuid)->String {
        // Bump this format version if public response structure changes.
        let mut key=format!("instamaps:public-feed:v4:{revision}:");
        for b in self.0{let _=write!(key,"{b:02x}");}
        key
    }
}

/// Fixed-size per-process single-flight admission. No map of unbounded user keys, no tasks spawned.
pub(crate) struct CacheLease { _slot:OwnedSemaphorePermit, _stripe:OwnedMutexGuard<()> }
pub(crate) enum Read { Hit(Value), Miss, Error }

pub(crate) struct PublicCache {
    manager:Option<ConnectionManager>,
    ttl:u64,
    started:Instant,
    cooldown_until:AtomicU64,
    admissions:Arc<Semaphore>,
    stripes:Vec<Arc<AsyncMutex<()>>>,
    metrics:CacheMetrics,
}
impl PublicCache {
    pub(crate) fn from_env()->Self {
        let ttl=std::env::var("CACHE_TTL_SECONDS").ok().and_then(|v|v.parse::<u64>().ok()).unwrap_or(30).clamp(15,60);
        let url=std::env::var("CACHE_REDIS_URL").ok().filter(|v|!v.trim().is_empty());
        let manager=url.as_ref().and_then(|url|{
            let config=ConnectionManagerConfig::new()
                .set_connection_timeout(Some(OP_TIMEOUT))
                .set_response_timeout(Some(OP_TIMEOUT))
                .set_number_of_retries(2)
                .set_min_delay(Duration::from_millis(100))
                .set_max_delay(Duration::from_millis(500))
                .set_pipeline_buffer_size(ADMISSIONS)
                .set_concurrency_limit(ADMISSIONS);
            // Lazy manager means unavailable Redis never delays or prevents API startup.
            // Never include the URL/credentials in logs.
            match Client::open(url.as_str()).and_then(|client|client.get_connection_manager_lazy(config)) {
                Ok(manager)=>Some(manager),
                Err(_)=>{tracing::warn!("Public feed cache configuration invalid; cache disabled");None}
            }
        });
        Self {
            manager,ttl,started:Instant::now(),cooldown_until:AtomicU64::new(0),
            admissions:Arc::new(Semaphore::new(ADMISSIONS)),
            stripes:(0..STRIPES).map(|_|Arc::new(AsyncMutex::new(()))).collect(),
            metrics:CacheMetrics::default(),
        }
    }
    fn now_ms(&self)->u64 {self.started.elapsed().as_millis().min(u128::from(u64::MAX)) as u64}
    fn cooling(&self)->bool {self.now_ms()<self.cooldown_until.load(Ordering::Relaxed)}
    fn error_backoff(&self) {
        self.cooldown_until.fetch_max(self.now_ms().saturating_add(COOLDOWN_MS),Ordering::Relaxed);
    }
    fn request_result(&self,index:usize){self.metrics.requests[index].fetch_add(1,Ordering::Relaxed);}
    fn store_result(&self,index:usize){self.metrics.stores[index].fetch_add(1,Ordering::Relaxed);}
    pub(crate) fn bypass(&self){self.request_result(3);}
    pub(crate) fn revision_missing(&self){self.request_result(2);self.error_backoff();}
    fn observe(&self,operation:usize,started:Instant){
        if let Ok(mut h)=self.metrics.durations.lock(){h[operation].add(started.elapsed().as_secs_f64());}
    }
    pub(crate) async fn admit(&self,key:&QueryKey)->Option<CacheLease>{
        if self.manager.is_none()||self.cooling(){self.bypass();return None}
        let Ok(slot)=self.admissions.clone().try_acquire_owned() else {self.bypass();return None};
        // Lock before starting SQL transaction, so waiters do not pin a DB connection/snapshot.
        let stripe=self.stripes[key.stripe()].clone();
        let Ok(guard)=tokio::time::timeout(LOCK_TIMEOUT,stripe.lock_owned()).await else {self.bypass();return None};
        if self.cooling(){self.bypass();return None}
        Some(CacheLease{_slot:slot,_stripe:guard})
    }
    pub(crate) async fn read(&self,key:&str)->Read {
        let Some(mut conn)=self.manager.clone() else {self.request_result(2);return Read::Error};
        // GET is bounded by the wrapper deadline even while the manager is reconnecting.
        let started=Instant::now();
        let result=tokio::time::timeout(OP_TIMEOUT,redis::cmd("GET").arg(key).query_async::<Option<Vec<u8>>>(&mut conn)).await;
        self.observe(0,started);
        match result {
            Ok(Ok(Some(bytes))) if bytes.len()<=MAX_BYTES => {
                // Reject malformed or non-public payloads; DB remains the source of truth.
                match serde_json::from_slice::<Value>(&bytes) {
                    Ok(value) if public_payload(&value)=>{self.request_result(0);Read::Hit(value)}
                    _=>{self.request_result(2);self.error_backoff();Read::Error}
                }
            }
            Ok(Ok(None))=>{self.request_result(1);Read::Miss}
            _=>{self.request_result(2);self.error_backoff();Read::Error}
        }
    }
    pub(crate) async fn store(&self,key:&str,value:&Value){
        // Defense in depth: only the public list result may be stored.
        if !public_payload(value)||self.cooling(){self.store_result(3);return}
        let Some(mut conn)=self.manager.clone() else {self.store_result(3);return};
        // Cap encoding itself; do not allocate another huge buffer for an oversized page.
        let mut encoded=BoundedJson::default();
        if serde_json::to_writer(&mut encoded,value).is_err(){
            self.store_result(if encoded.oversize{2}else{1});return
        }
        let bytes=encoded.bytes;
        let started=Instant::now();
        let result=tokio::time::timeout(OP_TIMEOUT,redis::cmd("SET").arg(key).arg(bytes).arg("EX").arg(self.ttl).query_async::<()>(&mut conn)).await;
        self.observe(1,started);
        match result {
            Ok(Ok(()))=>self.store_result(0),
            _=>{self.store_result(1);self.error_backoff();}
        }
    }
    pub(crate) fn render_metrics(&self,out:&mut String){
        let _=writeln!(out,"# HELP instamaps_cache_requests_total Public feed cache requests by result.\n# TYPE instamaps_cache_requests_total counter");
        for (i,label) in REQUEST_RESULTS.iter().enumerate(){let _=writeln!(out,"instamaps_cache_requests_total{{result=\"{label}\"}} {}",self.metrics.requests[i].load(Ordering::Relaxed));}
        let _=writeln!(out,"# HELP instamaps_cache_store_total Public feed cache storage attempts by result.\n# TYPE instamaps_cache_store_total counter");
        for (i,label) in STORE_RESULTS.iter().enumerate(){let _=writeln!(out,"instamaps_cache_store_total{{result=\"{label}\"}} {}",self.metrics.stores[i].load(Ordering::Relaxed));}
        let _=writeln!(out,"# HELP instamaps_cache_configured Optional cache connection configured (not a health assertion).\n# TYPE instamaps_cache_configured gauge\ninstamaps_cache_configured {}",u8::from(self.manager.is_some()));
        let _=writeln!(out,"# HELP instamaps_cache_operation_duration_seconds Redis operation duration.\n# TYPE instamaps_cache_operation_duration_seconds histogram");
        if let Ok(hist)=self.metrics.durations.lock(){
            for (i,label) in OPERATIONS.iter().enumerate(){
                let h=&hist[i];
                for (j,bound) in BUCKETS.iter().enumerate(){let _=writeln!(out,"instamaps_cache_operation_duration_seconds_bucket{{operation=\"{label}\",le=\"{bound}\"}} {}",h.buckets[j]);}
                let _=writeln!(out,"instamaps_cache_operation_duration_seconds_bucket{{operation=\"{label}\",le=\"+Inf\"}} {}\ninstamaps_cache_operation_duration_seconds_sum{{operation=\"{label}\"}} {}\ninstamaps_cache_operation_duration_seconds_count{{operation=\"{label}\"}} {}",h.count,h.sum,h.count);
            }
        }
    }
}
#[derive(Default)]
struct BoundedJson {bytes:Vec<u8>,oversize:bool}
impl io::Write for BoundedJson {
    fn write(&mut self,buf:&[u8])->io::Result<usize>{
        if buf.len()>MAX_BYTES.saturating_sub(self.bytes.len()){
            self.oversize=true;return Err(io::Error::other("cache payload too large"))
        }
        self.bytes.extend_from_slice(buf);Ok(buf.len())
    }
    fn flush(&mut self)->io::Result<()>{Ok(())}
}
fn known_keys(value:&Value,keys:&[&str])->bool{
    value.as_object().is_some_and(|object|object.keys().all(|key|keys.contains(&key.as_str())))
}
fn known_array(value:Option<&Value>,keys:&[&str])->bool{
    value.is_some_and(|value|value.as_array().is_some_and(|list|list.iter().all(|entry|known_keys(entry,keys))))
}
// Migrations change the public read model independently of data revision.
// This validator matches migration 0012's metadata-only media contract. It
// rejects arbitrary URL/extra fields even when a Redis payload is corrupt.
fn canonical_media_id(id:&str)->bool{
    id.len()==36&&id.bytes().enumerate().all(|(i,b)|{
        if matches!(i,8|13|18|23){b==b'-'}else{matches!(b,b'0'..=b'9'|b'a'..=b'f')}
    })
}
fn media_path(value:Option<&Value>,id:&str,suffix:&str)->bool{
    value.and_then(Value::as_str).and_then(|v|v.strip_prefix("/media/"))
        .and_then(|v|v.strip_prefix(id))==Some(suffix)
}
fn public_media(value:&Value)->bool{
    if !known_keys(value,&["id","thumb_url","preview_url","full_url","kind","mime_type","width","height","duration_ms","video_url","projection"]){return false}
    let Some(id)=value.get("id").and_then(Value::as_str).filter(|id|canonical_media_id(id)) else{return false};
    let Some(width)=value.get("width").and_then(Value::as_u64) else{return false};
    let Some(height)=value.get("height").and_then(Value::as_u64) else{return false};
    let projection=value.get("projection").and_then(Value::as_str);
    let dimensions=match projection{
        Some("flat")=>(1..=4096).contains(&width)&&(1..=4096).contains(&height),
        Some("equirectangular")=>(1..=8192).contains(&width)&&(1..=4096).contains(&height)&&width==height*2&&value.get("kind").and_then(Value::as_str)==Some("image"),
        _=>false,
    };
    if !dimensions
        ||!media_path(value.get("thumb_url"),id,"-thumb.jpg")
        ||!media_path(value.get("preview_url"),id,"-preview.jpg"){return false}
    match (value.get("kind").and_then(Value::as_str),value.get("mime_type").and_then(Value::as_str)){
        (Some("image"),Some("image/jpeg"))=>
            media_path(value.get("full_url"),id,".jpg")
            &&value.get("duration_ms").is_some_and(Value::is_null)
            &&value.get("video_url").is_some_and(Value::is_null),
        (Some("video"),Some("video/mp4"))=>
            media_path(value.get("full_url"),id,".mp4")
            &&media_path(value.get("video_url"),id,".mp4")
            &&value.get("duration_ms").and_then(Value::as_u64).is_some_and(|n|(1..=120_000).contains(&n)),
        _=>false,
    }
}
// Public aggregate reaction counters only: one exact allowlisted emoji per
// entry, no user IDs, no viewer selection and no unknown fields. Bound counts
// to the exact integer range of the browser JSON number representation.
fn public_reactions(value:&Value)->bool{
    const EMOJIS:[&str;6]=["👍","❤️","😂","😮","😢","🔥"];
    const MAX_COUNT:u64=9_007_199_254_740_991;
    if !value.get("my_reaction").is_some_and(Value::is_null){return false}
    let Some(rows)=value.get("reactions").and_then(Value::as_array).filter(|r|r.len()<=EMOJIS.len()) else{return false};
    let mut seen=0u8;
    for row in rows{
        if !known_keys(row,&["emoji","count"]){return false}
        let Some(index)=row.get("emoji").and_then(Value::as_str).and_then(|emoji|EMOJIS.iter().position(|v|*v==emoji)) else{return false};
        let bit=1u8<<index;
        if seen&bit!=0||!row.get("count").and_then(Value::as_u64).is_some_and(|n|(1..=MAX_COUNT).contains(&n)){return false}
        seen|=bit;
    }
    true
}
fn public_payload(value:&Value)->bool{
    // Status and liked_by_me are emitted by the read model, not supplied by the client.
    // Fail closed on new fields: review cache scope when the public read model changes.
    let Some(list)=value.get("posts").and_then(Value::as_array) else{return false};
    known_keys(value,&["posts","total_count","total_pages"])
        && value.get("total_count").and_then(Value::as_u64).is_some()
        && value.get("total_pages").and_then(Value::as_u64).is_some()
        && list.iter().all(|post|{
            known_keys(post,&["id","title","description","status","author_id","author","location","place_name","category","tags","views","is_edited","created_at","updated_at","likes_count","liked_by_me","images","comments","bookmarked_by_me","comments_count","reactions","my_reaction"])
                &&post.get("status").and_then(Value::as_str)==Some("published")
                &&post.get("liked_by_me").and_then(Value::as_bool)==Some(false)
                &&post.get("bookmarked_by_me").is_none_or(|v|v.as_bool()==Some(false))
                &&public_reactions(post)
                &&post.get("author").is_some_and(|v|known_keys(v,&["id","username","avatar_url"]))
                &&post.get("location").is_none_or(|v|v.is_null()||known_keys(v,&["type","coordinates"]))
                &&post.get("images").and_then(Value::as_array).is_some_and(|assets|assets.len()<=10&&assets.iter().all(public_media))
                &&known_array(post.get("comments"),&["id","userId","user","text","createdAt","editedAt"])
        })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn hashed_keys_are_deterministic_revision_scoped_and_opaque(){
        let query=json!({"search":"private literal","offset":0,"limit":20});
        let a=QueryKey::new(&query);let b=QueryKey::new(&json!({"limit":20,"offset":0,"search":"private literal"}));
        let r1=Uuid::new_v4();let r2=Uuid::new_v4();
        assert_eq!(a,b);assert_ne!(a.redis_key(r1),a.redis_key(r2));
        assert_ne!(a,QueryKey::new(&json!({"search":"other","offset":0,"limit":20})));
        assert!(!a.redis_key(r1).contains("private literal"));
        assert!(a.redis_key(r1).starts_with("instamaps:public-feed:v4:"));
    }
    #[test]
    fn bounded_json_caps_serialization_buffer(){
        let mut out=BoundedJson::default();assert!(serde_json::to_writer(&mut out,&json!("a".repeat(MAX_BYTES))).is_err());
        assert!(out.oversize&&out.bytes.len()<=MAX_BYTES);
    }
    #[test]
    fn payload_rejects_drafts_personalization_and_author_private_fields(){
        let base=json!({"posts":[{"status":"published","liked_by_me":false,"author":{"id":2,"username":"public","avatar_url":null},"images":[],"comments":[],"reactions":[],"my_reaction":null}],"total_count":1,"total_pages":1});
        assert!(public_payload(&base));
        let mut draft=base.clone();draft["posts"][0]["status"]=json!("draft");assert!(!public_payload(&draft));
        let mut personal=base.clone();personal["posts"][0]["liked_by_me"]=json!(true);assert!(!public_payload(&personal));
        let mut leaked=base.clone();leaked["posts"][0]["author"]["email"]=json!("private@example.test");assert!(!public_payload(&leaked));
        let mut unexpected=base.clone();unexpected["posts"][0]["secret"]=json!("must never cache");assert!(!public_payload(&unexpected));
        let mut bookmarked=base.clone();bookmarked["posts"][0]["bookmarked_by_me"]=json!(true);assert!(!public_payload(&bookmarked));
        assert!(public_payload(&json!({"posts":[],"total_count":0,"total_pages":0})));
    }
    #[test]
    fn public_mixed_media_matches_migration_and_rejects_unexpected_or_unsafe_metadata(){
        let id="4087441b-d494-4e1f-b51b-a9068a4bbc91";
        let photo=json!({"id":id,"kind":"image","mime_type":"image/jpeg","projection":"flat","width":640,"height":480,
            "thumb_url":format!("/media/{id}-thumb.jpg"),"preview_url":format!("/media/{id}-preview.jpg"),
            "full_url":format!("/media/{id}.jpg"),"duration_ms":null,"video_url":null});
        let video_id="4087441b-d494-4e1f-b51b-a9068a4bbc92";
        let video=json!({"id":video_id,"kind":"video","mime_type":"video/mp4","projection":"flat","width":128,"height":96,
            "thumb_url":format!("/media/{video_id}-thumb.jpg"),"preview_url":format!("/media/{video_id}-preview.jpg"),
            "full_url":format!("/media/{video_id}.mp4"),"duration_ms":1000,"video_url":format!("/media/{video_id}.mp4")});
        let value=json!({"posts":[{"status":"published","liked_by_me":false,"bookmarked_by_me":false,
          "author":{"id":2,"username":"public","avatar_url":null},"images":[photo,video],"comments":[],"reactions":[{"emoji":"👍","count":1}],"my_reaction":null}],
          "total_count":1,"total_pages":1});
        assert!(public_payload(&value));
        for (field,invalid) in [
            ("owner_email",json!("private@example.test")),("duration_ms",json!(120_001)),
            ("width",json!(0)),("mime_type",json!("video/raw")),("kind",json!("unknown")),
            ("video_url",json!("https://example.test/secret?token=private")),
            ("full_url",json!(format!("/media/{id}.mp4"))),("preview_url",json!("file:///private")),
        ]{
            let mut corrupted=value.clone();corrupted["posts"][0]["images"][1][field]=invalid;assert!(!public_payload(&corrupted),"{field}");
        }
        let mut pano=value.clone();
        pano["posts"][0]["images"][0]["projection"]=json!("equirectangular");
        pano["posts"][0]["images"][0]["width"]=json!(8192);
        pano["posts"][0]["images"][0]["height"]=json!(4096);
        assert!(public_payload(&pano));
        let mut bad_ratio=pano.clone();bad_ratio["posts"][0]["images"][0]["height"]=json!(4095);assert!(!public_payload(&bad_ratio));
        let mut video_pano=value.clone();video_pano["posts"][0]["images"][1]["projection"]=json!("equirectangular");video_pano["posts"][0]["images"][1]["width"]=json!(192);assert!(!public_payload(&video_pano));
        let mut prior=value.clone();prior["posts"][0]["images"][0].as_object_mut().unwrap().remove("projection");assert!(!public_payload(&prior));
        let mut legacy=value.clone();
        let image=legacy["posts"][0]["images"][0].as_object_mut().unwrap();
        for field in ["kind","mime_type","width","height","duration_ms","video_url"]{image.remove(field);}
        assert!(!public_payload(&legacy));
        let mut private=value.clone();private["posts"][0]["status"]=json!("draft");assert!(!public_payload(&private));
        let mut personal=value.clone();personal["posts"][0]["liked_by_me"]=json!(true);assert!(!public_payload(&personal));
    }

    #[test]
    fn public_reactions_accept_aggregates_and_fail_closed_on_private_or_invalid_values(){
        let base=json!({"posts":[{"status":"published","liked_by_me":false,"bookmarked_by_me":false,
          "author":{"id":2,"username":"public","avatar_url":null},"images":[],"comments":[],
          "reactions":[{"emoji":"👍","count":3},{"emoji":"❤️","count":1},{"emoji":"🔥","count":2}],"my_reaction":null}],
          "total_count":1,"total_pages":1});
        assert!(public_payload(&base));
        let mut empty=base.clone();empty["posts"][0]["reactions"]=json!([]);assert!(public_payload(&empty));
        let mut all=base.clone();all["posts"][0]["reactions"]=json!([
          {"emoji":"👍","count":1},{"emoji":"❤️","count":1},{"emoji":"😂","count":1},
          {"emoji":"😮","count":1},{"emoji":"😢","count":1},{"emoji":"🔥","count":1}]);assert!(public_payload(&all));
        for invalid in [
            json!([{"emoji":"👍","count":0}]),json!([{"emoji":"👍","count":-1}]),
            json!([{"emoji":"👍","count":1.5}]),json!([{"emoji":"👍","count":9_007_199_254_740_992u64}]),
            json!([{"emoji":"👍"}]),json!([{"count":1}]),json!([{"emoji":"☠","count":1}]),
            json!([{"emoji":"❤","count":1}]),json!([{"emoji":"👍","count":1},{"emoji":"👍","count":2}]),
            json!([{"emoji":"🔥","count":1,"user_id":42}]),json!([{"emoji":"🔥","count":1,"users":[42]}]),
            json!([{"emoji":"🔥","count":1,"email":"private@example.test"}]),json!(null),json!({"emoji":"👍","count":1}),
        ]{
            let mut corrupted=base.clone();corrupted["posts"][0]["reactions"]=invalid;assert!(!public_payload(&corrupted));
        }
        let mut personal=base.clone();personal["posts"][0]["my_reaction"]=json!("👍");assert!(!public_payload(&personal));
        let mut personal_null_string=base.clone();personal_null_string["posts"][0]["my_reaction"]=json!("null");assert!(!public_payload(&personal_null_string));
        for field in ["my_reaction","reactions"] {
            let mut old=base.clone();old["posts"][0].as_object_mut().unwrap().remove(field);assert!(!public_payload(&old));
        }
    }

}
