use crate::{auth, ApiError, AppState, Result};
use axum::{
    extract::{
        ws::{CloseFrame, Message, WebSocket, WebSocketUpgrade},
        Path, Query, State,
    },
    http::{header, HeaderMap, StatusCode, Uri},
    response::Response,
    Json,
};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sqlx::{postgres::PgListener, PgPool, Postgres, Row, Transaction};
use std::{
    collections::{HashMap, HashSet},
    sync::{
        atomic::{AtomicBool, AtomicU64, Ordering},
        Arc, Mutex, OnceLock,
    },
    time::Duration,
};
use tokio::{
    sync::{broadcast, OwnedSemaphorePermit, Semaphore, SemaphorePermit},
    time::{Instant, MissedTickBehavior},
};
use uuid::Uuid;

const NOTIFY_CHANNEL: &str = "instamaps_messages";
const WS_MAX_FRAME: usize = 8192;
const WS_PER_USER: usize = 4;
const MAX_BODY_CHARS: usize = 4000;
const MAX_SAFE_ID: i64 = 9_007_199_254_740_991;

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Signal {
    #[serde(rename = "type")]
    kind: String,
    conversation_id: i64,
    message_id: i64,
    low: i64,
    high: i64,
}
impl Signal {
    fn valid(&self) -> bool {
        matches!(self.kind.as_str(), "message.created" | "message.updated" | "message.deleted" | "conversation.read")
            && valid_id(self.conversation_id) && valid_id(self.message_id)
            && valid_id(self.low) && valid_id(self.high) && self.low < self.high
    }
    fn for_user(&self, user: i64) -> bool { user == self.low || user == self.high }
    fn public(&self) -> Value {
        // Never emit another user's ID unnecessarily, a message body or a token.
        json!({"type":self.kind,"conversation_id":self.conversation_id,"message_id":self.message_id})
    }
}
#[derive(Clone, Debug)]
enum Notice { Event(Signal), Resync }

#[derive(Default)]
struct Telemetry {
    listener_connected: AtomicBool,
    connections: AtomicU64,
    authenticated: AtomicU64,
    events_sent: AtomicU64,
    resync: AtomicU64,
    rejected: AtomicU64,
}

pub(crate) struct Messaging {
    tx: broadcast::Sender<Notice>,
    slots: Arc<Semaphore>,
    users: Arc<Mutex<HashMap<i64, usize>>>,
    stats: Arc<Telemetry>,
    origin: Option<String>,
}
impl Messaging {
    pub fn new(db: PgPool) -> Self {
        let (tx, _) = broadcast::channel(512);
        let stats = Arc::new(Telemetry::default());
        let limit = std::env::var("WS_CONNECTION_LIMIT").ok().and_then(|v| v.parse::<usize>().ok()).unwrap_or(128).clamp(8,512);
        let origin = std::env::var("INSTAMAPS_PUBLIC_ORIGIN").ok().map(|v| v.trim().trim_end_matches('/').to_owned()).filter(|v| !v.is_empty());
        tokio::spawn(listener_loop(db, tx.clone(), stats.clone()));
        Self { tx, slots: Arc::new(Semaphore::new(limit)), users: Arc::new(Mutex::new(HashMap::new())), stats, origin }
    }
    pub fn prometheus(&self) -> String {
        let counters = [
            ("instamaps_ws_connections", "Current upgraded WebSocket connections.", "gauge", self.stats.connections.load(Ordering::Relaxed)),
            ("instamaps_ws_authenticated_connections", "Current authenticated WebSocket connections.", "gauge", self.stats.authenticated.load(Ordering::Relaxed)),
            ("instamaps_ws_listener_connected", "PostgreSQL LISTEN connection state.", "gauge", u64::from(self.stats.listener_connected.load(Ordering::Relaxed))),
            ("instamaps_ws_events_sent_total", "Delivered message invalidation signals.", "counter", self.stats.events_sent.load(Ordering::Relaxed)),
            ("instamaps_ws_resync_total", "Delivered reconciliation signals after listener gaps.", "counter", self.stats.resync.load(Ordering::Relaxed)),
            ("instamaps_ws_rejected_total", "Rejected WebSocket upgrades or authentications.", "counter", self.stats.rejected.load(Ordering::Relaxed)),
        ];
        counters.iter().map(|(name,help,kind,v)|format!("# HELP {name} {help}\n# TYPE {name} {kind}\n{name} {v}\n")).collect()
    }
    fn enter_user(&self, id: i64) -> Option<UserGuard> {
        let mut users = self.users.lock().ok()?;
        let count = users.entry(id).or_default();
        if *count >= WS_PER_USER { return None; }
        *count += 1;
        self.stats.authenticated.fetch_add(1,Ordering::Relaxed);
        Some(UserGuard { id, users:self.users.clone(), stats:self.stats.clone() })
    }
}
struct ConnectionGuard {
    _permit: OwnedSemaphorePermit,
    stats: Arc<Telemetry>,
}
impl ConnectionGuard {
    fn new(permit:OwnedSemaphorePermit,stats:Arc<Telemetry>)->Self {
        stats.connections.fetch_add(1,Ordering::Relaxed);
        Self{_permit:permit,stats}
    }
}
impl Drop for ConnectionGuard {
    fn drop(&mut self){ self.stats.connections.fetch_sub(1,Ordering::Relaxed); }
}
struct UserGuard {
    id:i64, users:Arc<Mutex<HashMap<i64,usize>>>,stats:Arc<Telemetry>
}
impl Drop for UserGuard {
    fn drop(&mut self){
        if let Ok(mut users)=self.users.lock(){
            if let Some(n)=users.get_mut(&self.id){*n-=1;if *n==0{users.remove(&self.id);}}
        }
        self.stats.authenticated.fetch_sub(1,Ordering::Relaxed);
    }
}

async fn listener_loop(db:PgPool,tx:broadcast::Sender<Notice>,stats:Arc<Telemetry>){
    let mut backoff=1;
    loop {
        if db.is_closed(){stats.listener_connected.store(false,Ordering::Relaxed);return;}
        let result=async {
            let mut listener=PgListener::connect_with(&db).await?;
            listener.listen(NOTIFY_CHANNEL).await?;
            Ok::<_,sqlx::Error>(listener)
        }.await;
        match result {
            Ok(mut listener)=>{
                backoff=1;
                stats.listener_connected.store(true,Ordering::Relaxed);
                let _=tx.send(Notice::Resync);
                loop {
                    match listener.try_recv().await {
                        Ok(Some(n))=>{
                            if n.channel()!=NOTIFY_CHANNEL {continue;}
                            if let Ok(signal)=serde_json::from_str::<Signal>(n.payload()){
                                if signal.valid(){let _=tx.send(Notice::Event(signal));}
                            }
                        },
                        Ok(None)=>{
                            // SQLx reconnects/resubscribes; notifications during the gap are not durable.
                            let _=tx.send(Notice::Resync);
                        },
                        Err(_)=>break,
                    }
                }
            },
            Err(_)=>{}
        }
        stats.listener_connected.store(false,Ordering::Relaxed);
        let _=tx.send(Notice::Resync);
        tracing::warn!(component="message_listener","Message notification stream disconnected; REST history remains available");
        tokio::time::sleep(Duration::from_secs(backoff)).await;
        backoff=(backoff*2).min(15);
    }
}

fn valid_id(id:i64)->bool{(1..=MAX_SAFE_ID).contains(&id)}
fn id_required(id:i64)->Result<i64>{
    if valid_id(id){Ok(id)}else{Err(ApiError::bad("Invalid ID"))}
}
fn body_text(raw:&str)->Result<String>{
    let s=raw.trim();
    if s.is_empty() || s.len()>16*1024 || s.chars().count()>MAX_BODY_CHARS ||
        s.chars().any(|c|c.is_control() && !matches!(c,'\n'|'\r'|'\t')){
        return Err(ApiError::bad("Message must contain 1–4000 valid characters"));
    }
    Ok(s.into())
}
fn literal_pattern(raw:&str)->String{format!("%{}%",raw.replace('!',"!!").replace('%',"!%").replace('_',"!_"))}

#[derive(Deserialize)]
pub(crate) struct Search { #[serde(default)] q:String }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateConversation { user_id:i64 }
#[derive(Default,Deserialize)]
#[serde(default,deny_unknown_fields)]
pub(crate) struct ConversationPage { offset:Option<i64>,limit:Option<i64> }
#[derive(Default,Deserialize)]
#[serde(default,deny_unknown_fields)]
pub(crate) struct MessagePage { before:Option<i64>,after:Option<i64>,limit:Option<i64> }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct MessageSearch { q:String,before:Option<i64>,limit:Option<i64> }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct MessageContext { message_id:i64,limit:Option<i64> }

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct SendMessage { #[serde(default)] body:String,client_id:Uuid,reply_to_id:Option<i64>,video_note_id:Option<Uuid> }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct EditMessage { body:String }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ReadMessage { message_id:i64 }

pub(crate) async fn search_users(State(s):State<AppState>,headers:HeaderMap,Query(query):Query<Search>)->Result<Json<Value>>{
    let user=auth::require_user(&s,&headers).await?;
    let q=query.q.trim();
    if q.chars().count()>64 || q.chars().any(char::is_control){return Err(ApiError::bad("Search query too long"));}
    if q.chars().count()<2{return Ok(Json(json!({"users":[]})));}
    let users=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "SELECT jsonb_build_object('id',id,'username',username,'avatar_url',avatar_url,'bio',bio)
         FROM instamaps_v3.users WHERE is_active AND id<>$1 AND lower(username) LIKE lower($2) ESCAPE '!'
         ORDER BY (lower(username)=lower($3)) DESC,username,id LIMIT 20")
        .bind(user).bind(literal_pattern(q)).bind(q).fetch_all(&s.db).await?;
    Ok(Json(json!({"users":users.into_iter().map(|v|v.0).collect::<Vec<_>>()})))
}
async fn conversation(s:&AppState,id:i64,user:i64)->Result<Value>{
    let row=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
       "SELECT instamaps_v3.conversation_json(id,$2) FROM instamaps_v3.conversations WHERE id=$1 AND $2 IN (user_low,user_high)")
       .bind(id).bind(user).fetch_optional(&s.db).await?.ok_or_else(ApiError::missing)?;
    Ok(row.0)
}
pub(crate) async fn create_conversation(State(s):State<AppState>,headers:HeaderMap,Json(body):Json<CreateConversation>)->Result<(StatusCode,Json<Value>)>{
    let user=auth::require_user(&s,&headers).await?;
    let peer=id_required(body.user_id)?;
    if peer==user{return Err(ApiError::bad("Cannot start a conversation with yourself"));}
    let mut tx=s.db.begin().await?;
    let active=sqlx::query_scalar::<_,bool>("SELECT is_active FROM instamaps_v3.users WHERE id=$1 FOR SHARE")
        .bind(peer).fetch_optional(&mut *tx).await?;
    if active!=Some(true){return Err(ApiError::missing());}
    let(low,high)=(user.min(peer),user.max(peer));
    let created=sqlx::query_scalar::<_,i64>(
        "INSERT INTO instamaps_v3.conversations(user_low,user_high) VALUES($1,$2) ON CONFLICT(user_low,user_high) DO NOTHING RETURNING id")
        .bind(low).bind(high).fetch_optional(&mut *tx).await?;
    let(id,status)=match created{
        Some(id)=>(id,StatusCode::CREATED),
        None=>{
            let id=sqlx::query_scalar::<_,i64>("SELECT id FROM instamaps_v3.conversations WHERE user_low=$1 AND user_high=$2")
                .bind(low).bind(high).fetch_one(&mut *tx).await?;
            (id,StatusCode::OK)
        }
    };
    tx.commit().await?;
    Ok((status,Json(conversation(&s,id,user).await?)))
}
pub(crate) async fn list_conversations(State(s):State<AppState>,headers:HeaderMap,Query(page):Query<ConversationPage>)->Result<Json<Value>>{
    let user=auth::require_user(&s,&headers).await?;
    let(offset,limit)=(page.offset.unwrap_or(0),page.limit.unwrap_or(100));
    if !(0..=100_000).contains(&offset) || !(1..=100).contains(&limit){return Err(ApiError::bad("Invalid conversation pagination"));}
    let data=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "SELECT instamaps_v3.conversation_json(c.id,$1) FROM instamaps_v3.conversations c
         WHERE c.user_low=$1 OR c.user_high=$1 ORDER BY c.updated_at DESC,c.id DESC LIMIT $2 OFFSET $3")
        .bind(user).bind(limit+1).bind(offset).fetch_all(&s.db).await?;
    let has_more=data.len() as i64>limit;
    Ok(Json(json!({"conversations":data.into_iter().take(limit as usize).map(|v|v.0).collect::<Vec<_>>(),"has_more":has_more})))
}
struct Pair { low:i64,high:i64,low_read:i64,high_read:i64 }
impl Pair {
    fn peer(&self,id:i64)->i64 {if id==self.low {self.high}else{self.low}}
    fn read(&self,id:i64)->i64 {if id==self.low {self.low_read}else{self.high_read}}
}
async fn pair(tx:&mut Transaction<'_,Postgres>,id:i64,user:i64,write:bool)->Result<Pair>{
    id_required(id)?;
    let sql=if write {
        "SELECT user_low,user_high,low_read_message_id,high_read_message_id FROM instamaps_v3.conversations WHERE id=$1 AND $2 IN (user_low,user_high) FOR UPDATE"
    }else{
        "SELECT user_low,user_high,low_read_message_id,high_read_message_id FROM instamaps_v3.conversations WHERE id=$1 AND $2 IN (user_low,user_high) FOR SHARE"
    };
    let row=sqlx::query(sql).bind(id).bind(user).fetch_optional(&mut **tx).await?.ok_or_else(ApiError::missing)?;
    Ok(Pair{low:row.try_get("user_low")?,high:row.try_get("user_high")?,low_read:row.try_get("low_read_message_id")?,high_read:row.try_get("high_read_message_id")?})
}
async fn notify(tx:&mut Transaction<'_,Postgres>,p:&Pair,kind:&str,cid:i64,mid:i64)->Result<()>{
    let signal=Signal{kind:kind.into(),conversation_id:cid,message_id:mid,low:p.low,high:p.high};
    let text=serde_json::to_string(&signal).map_err(|_|ApiError::internal())?;
    // PostgreSQL transmits NOTIFY only after this transaction commits. Message body stays in the database.
    sqlx::query("SELECT pg_notify($1,$2)").bind(NOTIFY_CHANNEL).bind(text).execute(&mut **tx).await?;
    Ok(())
}
async fn touch(tx:&mut Transaction<'_,Postgres>,cid:i64)->Result<()>{
    sqlx::query("UPDATE instamaps_v3.conversations SET updated_at=clock_timestamp() WHERE id=$1").bind(cid).execute(&mut **tx).await?;
    Ok(())
}
pub(crate) async fn list_messages(State(s):State<AppState>,headers:HeaderMap,Path(cid):Path<i64>,Query(p):Query<MessagePage>)->Result<Json<Value>>{
    let user=auth::require_user(&s,&headers).await?;
    let limit=p.limit.unwrap_or(50);
    if !(1..=100).contains(&limit) || (p.before.is_some() && p.after.is_some()){
        return Err(ApiError::bad("Use either before or after and a limit of 1–100"));
    }
    if let Some(v)=p.before.or(p.after){id_required(v)?;}
    let mut tx=s.db.begin().await?;
    pair(&mut tx,cid,user,false).await?;
    let forward=p.after.is_some();
    let sql=if forward{
        "SELECT instamaps_v3.message_json(m) FROM instamaps_v3.messages m WHERE m.conversation_id=$1 AND m.id>$2 ORDER BY m.id ASC LIMIT $3"
    }else{
        "SELECT instamaps_v3.message_json(m) FROM instamaps_v3.messages m WHERE m.conversation_id=$1 AND ($2::bigint IS NULL OR m.id<$2) ORDER BY m.id DESC LIMIT $3"
    };
    let mut rows=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(sql).bind(cid).bind(p.before.or(p.after)).bind(limit+1).fetch_all(&mut *tx).await?;
    tx.commit().await?;
    let more=rows.len() as i64>limit;
    rows.truncate(limit as usize);
    if !forward {rows.reverse();}
    Ok(Json(json!({"messages":rows.into_iter().map(|v|v.0).collect::<Vec<_>>(),"has_more":more})))
}
// Keep substring scans bounded without adding a global text index or storing
// search terms. One in-flight search per authenticated user, four per replica.
struct SearchLimiter { slots:Semaphore, users:Mutex<HashSet<i64>> }
impl SearchLimiter {
    fn new(max:usize)->Self{Self{slots:Semaphore::new(max),users:Mutex::new(HashSet::new())}}
    fn acquire(&self,user:i64)->Result<SearchGuard<'_>>{
        let permit=self.slots.try_acquire().map_err(|_|ApiError::busy())?;
        let mut users=self.users.lock().map_err(|_|ApiError::internal())?;
        if !users.insert(user){return Err(ApiError::busy());}
        Ok(SearchGuard{_permit:permit,users:&self.users,user})
    }
}
struct SearchGuard<'a>{
    _permit:SemaphorePermit<'a>,
    users:&'a Mutex<HashSet<i64>>,
    user:i64,
}
impl Drop for SearchGuard<'_>{
    fn drop(&mut self){
        if let Ok(mut users)=self.users.lock(){users.remove(&self.user);}
    }
}
static MESSAGE_SEARCH_LIMITER:OnceLock<SearchLimiter>=OnceLock::new();

fn search_pattern(q:&str)->Result<String>{
    let q=q.trim();
    if q.is_empty() || q.len()>480 || q.chars().count()>120 || q.chars().any(char::is_control){
        return Err(ApiError::bad("Message search must contain 1–120 valid characters"));
    }
    Ok(literal_pattern(q))
}

/// Verify participant membership and fetch all read results in one snapshot.
/// Do not lock the conversation row: search must not block sends/read receipts.
/// Membership is immutable for a direct conversation; a concurrent deletion
/// cannot widen visibility outside the authorized participant snapshot.
async fn private_read_snapshot(s:&AppState,cid:i64,user:i64)->Result<Transaction<'static,Postgres>>{
    id_required(cid)?;
    let mut tx=s.db.begin().await?;
    sqlx::query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY").execute(&mut *tx).await?;
    let allowed=sqlx::query_scalar::<_,bool>(
        "SELECT EXISTS(SELECT 1 FROM instamaps_v3.conversations WHERE id=$1 AND $2 IN (user_low,user_high) AND EXISTS(SELECT 1 FROM instamaps_v3.users WHERE id=$2 AND is_active))")
        .bind(cid).bind(user).fetch_one(&mut *tx).await?;
    if !allowed{return Err(ApiError::missing());}
    Ok(tx)
}
fn search_query_error(error:sqlx::Error)->ApiError{
    // Do not surface DB text or bound parameters on timeouts. A large conversation
    // can require scanning many messages; return bounded retryable feedback.
    if matches!(&error,sqlx::Error::Database(d) if d.code().as_deref()==Some("57014")){
        return ApiError::busy();
    }
    ApiError::from(error)
}

/// POST is intentional for a read-only operation: private query text must not
/// appear in an HTTP request URI, gateway/error log, metric label or trace.
pub(crate) async fn search_messages(State(s):State<AppState>,headers:HeaderMap,Path(cid):Path<i64>,Json(b):Json<MessageSearch>)->Result<Json<Value>>{
    let user=auth::require_user(&s,&headers).await?;
    let mut tx=private_read_snapshot(&s,cid,user).await?;
    let pattern=search_pattern(&b.q)?;
    let limit=b.limit.unwrap_or(30);
    if !(1..=50).contains(&limit){return Err(ApiError::bad("Search limit must be 1–50"));}
    if let Some(before)=b.before{id_required(before)?;}
    let _guard=MESSAGE_SEARCH_LIMITER.get_or_init(||SearchLimiter::new(4)).acquire(user)?;
    sqlx::query("SET LOCAL statement_timeout = '2s'").execute(&mut *tx).await?;
    // Literal LIKE pattern is escaped before binding; no interpolation and
    // no global text search. Existing (conversation_id,id) index bounds the scan
    // to the authorized conversation. Deleted text is never searchable.
    let mut rows=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "SELECT instamaps_v3.message_json(m) FROM instamaps_v3.messages m
         WHERE m.conversation_id=$1 AND m.deleted_at IS NULL
           AND ($2::bigint IS NULL OR m.id<$2)
           AND lower(m.body) LIKE lower($3) ESCAPE '!'
         ORDER BY m.id DESC LIMIT $4")
        .bind(cid).bind(b.before).bind(pattern).bind(limit+1)
        .fetch_all(&mut *tx).await.map_err(search_query_error)?;
    tx.commit().await?;
    let has_more=rows.len() as i64>limit;
    rows.truncate(limit as usize);
    Ok(Json(json!({"messages":rows.into_iter().map(|v|v.0).collect::<Vec<_>>(),"has_more":has_more})))
}

fn context_sizes(older:usize,newer:usize,limit:usize)->(usize,usize){
    let rest=limit.saturating_sub(1);
    let older_take=older.min(rest/2);
    let newer_take=newer.min(rest-older_take);
    let older_take=older.min(rest-newer_take);
    (older_take,newer_take)
}

/// Jump to a known search hit, then continue normal history navigation in either
/// direction. Focal deletion/not found is a 404, never an old recovered body.
/// Neighboring deleted rows remain ordinary tombstones with empty body.
pub(crate) async fn message_context(State(s):State<AppState>,headers:HeaderMap,Path(cid):Path<i64>,Query(p):Query<MessageContext>)->Result<Json<Value>>{
    let user=auth::require_user(&s,&headers).await?;
    let mut tx=private_read_snapshot(&s,cid,user).await?;
    let mid=id_required(p.message_id)?;
    let limit=p.limit.unwrap_or(50);
    if !(1..=100).contains(&limit){return Err(ApiError::bad("Context limit must be 1–100"));}
    let target=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "SELECT instamaps_v3.message_json(m) FROM instamaps_v3.messages m
         WHERE m.conversation_id=$1 AND m.id=$2 AND m.deleted_at IS NULL")
        .bind(cid).bind(mid).fetch_optional(&mut *tx).await?.ok_or_else(ApiError::missing)?;
    let mut older=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "SELECT instamaps_v3.message_json(m) FROM instamaps_v3.messages m
         WHERE m.conversation_id=$1 AND m.id<$2 ORDER BY m.id DESC LIMIT $3")
        .bind(cid).bind(mid).bind(limit).fetch_all(&mut *tx).await?;
    let mut newer=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "SELECT instamaps_v3.message_json(m) FROM instamaps_v3.messages m
         WHERE m.conversation_id=$1 AND m.id>$2 ORDER BY m.id ASC LIMIT $3")
        .bind(cid).bind(mid).bind(limit).fetch_all(&mut *tx).await?;
    tx.commit().await?;
    let (older_take,newer_take)=context_sizes(older.len(),newer.len(),limit as usize);
    let has_older=older.len()>older_take;
    let has_newer=newer.len()>newer_take;
    older.truncate(older_take);
    newer.truncate(newer_take);
    older.reverse();
    let mut messages=Vec::with_capacity(older_take+1+newer_take);
    messages.extend(older.into_iter().map(|v|v.0));
    messages.push(target.0);
    messages.extend(newer.into_iter().map(|v|v.0));
    Ok(Json(json!({"messages":messages,"has_older":has_older,"has_newer":has_newer})))
}

async fn owned_message(tx:&mut Transaction<'_,Postgres>,cid:i64,mid:i64,user:i64)->Result<(Option<String>,bool)>{
    id_required(mid)?;
    let row=sqlx::query("SELECT sender_id,body,deleted_at IS NOT NULL AS deleted FROM instamaps_v3.messages WHERE conversation_id=$1 AND id=$2 FOR UPDATE")
        .bind(cid).bind(mid).fetch_optional(&mut **tx).await?.ok_or_else(ApiError::missing)?;
    if row.try_get::<i64,_>("sender_id")?!=user{return Err(ApiError::forbidden());}
    Ok((row.try_get("body")?,row.try_get("deleted")?))
}
async fn message(tx:&mut Transaction<'_,Postgres>,cid:i64,mid:i64)->Result<Value>{
    Ok(sqlx::query_scalar::<_,sqlx::types::Json<Value>>("SELECT instamaps_v3.message_json(m) FROM instamaps_v3.messages m WHERE conversation_id=$1 AND id=$2")
       .bind(cid).bind(mid).fetch_optional(&mut **tx).await?.ok_or_else(ApiError::missing)?.0)
}
pub(crate) async fn send_message(State(s):State<AppState>,headers:HeaderMap,Path(cid):Path<i64>,Json(b):Json<SendMessage>)->Result<(StatusCode,Json<Value>)>{
    let user=auth::require_user(&s,&headers).await?;
    let body=if b.video_note_id.is_some()&&b.body.trim().is_empty(){String::new()}else{body_text(&b.body)?};
    if b.client_id.is_nil(){return Err(ApiError::bad("client_id must be a non-nil UUID"));}
    if let Some(reply)=b.reply_to_id{id_required(reply)?;}
    let mut tx=s.db.begin().await?;
    let p=pair(&mut tx,cid,user,true).await?;
    // First accepted request wins; retries with the same client UUID return the same durable row,
    // including subsequent edits/deletion, and never notify a second time.
    let prior=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "SELECT instamaps_v3.message_json(m) FROM instamaps_v3.messages m WHERE conversation_id=$1 AND sender_id=$2 AND client_id=$3")
        .bind(cid).bind(user).bind(b.client_id).fetch_optional(&mut *tx).await?;
    if let Some(prior)=prior{tx.commit().await?;return Ok((StatusCode::OK,Json(prior.0)));}
    let peer_active=sqlx::query_scalar::<_,bool>("SELECT is_active FROM instamaps_v3.users WHERE id=$1 FOR SHARE")
        .bind(p.peer(user)).fetch_optional(&mut *tx).await?;
    if peer_active!=Some(true){return Err(ApiError::forbidden());}
    if let Some(reply)=b.reply_to_id{
        let found=sqlx::query_scalar::<_,bool>("SELECT EXISTS(SELECT 1 FROM instamaps_v3.messages WHERE conversation_id=$1 AND id=$2)")
            .bind(cid).bind(reply).fetch_one(&mut *tx).await?;
        if !found{return Err(ApiError::bad("Reply must reference a message in this conversation"));}
    }
    if let Some(note)=b.video_note_id{
        let owned=sqlx::query_scalar::<_,bool>("SELECT EXISTS(SELECT 1 FROM instamaps_v3.media m WHERE m.id=$1 AND m.owner_id=$2 AND m.chat_conversation_id=$3 AND m.kind='video')")
            .bind(note).bind(user).bind(cid).fetch_one(&mut *tx).await?;
        if !owned{return Err(ApiError::missing());}
        let used=sqlx::query_scalar::<_,bool>("SELECT EXISTS(SELECT 1 FROM instamaps_v3.messages WHERE video_note_id=$1)")
            .bind(note).fetch_one(&mut *tx).await?;
        if used{return Err(ApiError::conflict("Video note already belongs to a message"));}
    }
    // Serialize sends per conversation with its row lock: cursor IDs and commit order agree.
    let mid=sqlx::query_scalar::<_,i64>(
        "INSERT INTO instamaps_v3.messages(conversation_id,sender_id,body,client_id,reply_to_id,video_note_id) VALUES($1,$2,$3,$4,$5,$6) RETURNING id")
        .bind(cid).bind(user).bind(body).bind(b.client_id).bind(b.reply_to_id).bind(b.video_note_id).fetch_one(&mut *tx).await?;
    touch(&mut tx,cid).await?;
    notify(&mut tx,&p,"message.created",cid,mid).await?;
    let result=message(&mut tx,cid,mid).await?;
    tx.commit().await?;
    Ok((StatusCode::CREATED,Json(result)))
}
pub(crate) async fn edit_message(State(s):State<AppState>,headers:HeaderMap,Path((cid,mid)):Path<(i64,i64)>,Json(b):Json<EditMessage>)->Result<Json<Value>>{
    let user=auth::require_user(&s,&headers).await?;
    let body=body_text(&b.body)?;
    let mut tx=s.db.begin().await?;
    let p=pair(&mut tx,cid,user,true).await?;
    let (old,deleted)=owned_message(&mut tx,cid,mid,user).await?;
    if deleted{return Err(ApiError::conflict("A deleted message cannot be edited"));}
    if old.as_deref()!=Some(&body){
        sqlx::query("UPDATE instamaps_v3.messages SET body=$3,edited_at=clock_timestamp() WHERE conversation_id=$1 AND id=$2")
            .bind(cid).bind(mid).bind(body).execute(&mut *tx).await?;
        touch(&mut tx,cid).await?;
        notify(&mut tx,&p,"message.updated",cid,mid).await?;
    }
    let result=message(&mut tx,cid,mid).await?;
    tx.commit().await?;
    Ok(Json(result))
}
pub(crate) async fn delete_message(State(s):State<AppState>,headers:HeaderMap,Path((cid,mid)):Path<(i64,i64)>)->Result<Json<Value>>{
    let user=auth::require_user(&s,&headers).await?;
    let mut tx=s.db.begin().await?;
    let p=pair(&mut tx,cid,user,true).await?;
    let (_,deleted)=owned_message(&mut tx,cid,mid,user).await?;
    if !deleted{
        sqlx::query("UPDATE instamaps_v3.messages SET body=NULL,deleted_at=clock_timestamp() WHERE conversation_id=$1 AND id=$2")
            .bind(cid).bind(mid).execute(&mut *tx).await?;
        touch(&mut tx,cid).await?;
        notify(&mut tx,&p,"message.deleted",cid,mid).await?;
    }
    let result=message(&mut tx,cid,mid).await?;
    tx.commit().await?;
    Ok(Json(result))
}
const REACTION_EMOJI: &[&str] = &["👍","❤️","😂","😮","😢","🔥"];
fn valid_reaction(emoji:&str)->bool { REACTION_EMOJI.contains(&emoji) }

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct PutReaction { emoji:String }

async fn change_reaction(s:&AppState,headers:&HeaderMap,cid:i64,mid:i64,emoji:Option<String>)->Result<Json<Value>>{
    let user=auth::require_user(s,headers).await?;
    id_required(mid)?;
    if emoji.as_deref().is_some_and(|v|!valid_reaction(v)){
        return Err(ApiError::bad("Unsupported message reaction"));
    }
    let mut tx=s.db.begin().await?;
    // Serialize against message deletion and other conversation mutations.
    let p=pair(&mut tx,cid,user,true).await?;
    let deleted=sqlx::query_scalar::<_,bool>("SELECT deleted_at IS NOT NULL FROM instamaps_v3.messages WHERE conversation_id=$1 AND id=$2 FOR UPDATE")
        .bind(cid).bind(mid).fetch_optional(&mut *tx).await?.ok_or_else(ApiError::missing)?;
    if deleted{return Err(ApiError::conflict("A deleted message cannot receive reactions"));}
    let changed=match emoji {
        Some(emoji)=>sqlx::query("INSERT INTO instamaps_v3.message_reactions(conversation_id,message_id,user_id,emoji) VALUES($1,$2,$3,$4)
            ON CONFLICT(message_id,user_id) DO UPDATE SET emoji=EXCLUDED.emoji WHERE message_reactions.emoji IS DISTINCT FROM EXCLUDED.emoji")
            .bind(cid).bind(mid).bind(user).bind(emoji).execute(&mut *tx).await?.rows_affected(),
        None=>sqlx::query("DELETE FROM instamaps_v3.message_reactions WHERE conversation_id=$1 AND message_id=$2 AND user_id=$3")
            .bind(cid).bind(mid).bind(user).execute(&mut *tx).await?.rows_affected(),
    };
    // A reaction does not bump the chat order or unread state. No content in the WS hint.
    if changed>0{notify(&mut tx,&p,"message.updated",cid,mid).await?;}
    let result=message(&mut tx,cid,mid).await?;
    tx.commit().await?;
    Ok(Json(result))
}
pub(crate) async fn put_reaction(State(s):State<AppState>,headers:HeaderMap,Path((cid,mid)):Path<(i64,i64)>,Json(b):Json<PutReaction>)->Result<Json<Value>>{
    change_reaction(&s,&headers,cid,mid,Some(b.emoji)).await
}
pub(crate) async fn delete_reaction(State(s):State<AppState>,headers:HeaderMap,Path((cid,mid)):Path<(i64,i64)>)->Result<Json<Value>>{
    change_reaction(&s,&headers,cid,mid,None).await
}
pub(crate) async fn mark_read(State(s):State<AppState>,headers:HeaderMap,Path(cid):Path<i64>,Json(b):Json<ReadMessage>)->Result<Json<Value>>{
    let user=auth::require_user(&s,&headers).await?;
    let mid=id_required(b.message_id)?;
    let mut tx=s.db.begin().await?;
    let p=pair(&mut tx,cid,user,true).await?;
    let exists=sqlx::query_scalar::<_,bool>("SELECT EXISTS(SELECT 1 FROM instamaps_v3.messages WHERE conversation_id=$1 AND id=$2)")
        .bind(cid).bind(mid).fetch_one(&mut *tx).await?;
    if !exists{return Err(ApiError::bad("Read cursor must reference a message in this conversation"));}
    let previous=p.read(user);
    if mid>previous{
        sqlx::query("UPDATE instamaps_v3.conversations SET low_read_message_id=CASE WHEN user_low=$2 THEN GREATEST(low_read_message_id,$3) ELSE low_read_message_id END,high_read_message_id=CASE WHEN user_high=$2 THEN GREATEST(high_read_message_id,$3) ELSE high_read_message_id END WHERE id=$1")
            .bind(cid).bind(user).bind(mid).execute(&mut *tx).await?;
        notify(&mut tx,&p,"conversation.read",cid,mid).await?;
    }
    tx.commit().await?;
    Ok(Json(json!({"message_id":previous.max(mid)})))
}

fn origin_allowed(headers:&HeaderMap,configured:Option<&str>)->bool {
    if crate::native_client::origin(headers,crate::native_client::enabled()).is_some(){return true;}
    if headers.get_all(header::ORIGIN).iter().count()!=1{return false;}
    let Some(origin)=headers.get(header::ORIGIN).and_then(|v|v.to_str().ok())else{return false;};
    let Ok(uri)=origin.parse::<Uri>()else{return false;};
    let Some(authority)=uri.authority()else{return false;};
    let Some(scheme)=uri.scheme_str()else{return false;};
    if !matches!(scheme,"http"|"https") || authority.as_str().contains('@') || uri.query().is_some()
        || uri.path()!="/" {return false;}
    if let Some(expected)=configured{return origin==expected;}
    let Some(host)=headers.get(header::HOST).and_then(|v|v.to_str().ok())else{return false;};
    // Forwarded proto is set by the trusted, private gateway; direct backend access defaults to HTTP.
    let proto=headers.get("x-forwarded-proto").and_then(|v|v.to_str().ok()).unwrap_or("http");
    matches!(proto,"http"|"https") && scheme==proto && authority.as_str().eq_ignore_ascii_case(host)
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct FirstFrame { #[serde(rename="type")] kind:String,token:String }

pub(crate) async fn websocket(State(s):State<AppState>,headers:HeaderMap,uri:Uri,ws:WebSocketUpgrade)->Result<Response>{
    if uri.query().is_some() || !origin_allowed(&headers,s.messaging.origin.as_deref()){
        s.messaging.stats.rejected.fetch_add(1,Ordering::Relaxed);
        return Err(ApiError::forbidden());
    }
    let permit=s.messaging.slots.clone().try_acquire_owned().map_err(|_|{
        s.messaging.stats.rejected.fetch_add(1,Ordering::Relaxed);ApiError::busy()
    })?;
    Ok(ws.read_buffer_size(8192).write_buffer_size(8192).max_write_buffer_size(65536)
        .max_message_size(WS_MAX_FRAME).max_frame_size(WS_MAX_FRAME)
        .on_upgrade(move|socket|socket_session(socket,s,permit)))
}
async fn send_frame(socket:&mut WebSocket,msg:Message)->bool{
    matches!(tokio::time::timeout(Duration::from_secs(5),socket.send(msg)).await,Ok(Ok(())))
}
async fn send_json(socket:&mut WebSocket,value:&Value)->bool{
    send_frame(socket,Message::Text(value.to_string().into())).await
}
async fn close(socket:&mut WebSocket,code:u16,reason:&'static str){
    let _=send_frame(socket,Message::Close(Some(CloseFrame{code,reason:reason.into()}))).await;
}
async fn socket_session(mut socket:WebSocket,s:AppState,permit:OwnedSemaphorePermit){
    let _connection=ConnectionGuard::new(permit,s.messaging.stats.clone());
    let first=tokio::time::timeout(Duration::from_secs(5),socket.recv()).await;
    let frame=match first{
        Ok(Some(Ok(Message::Text(text))))=>serde_json::from_str::<FirstFrame>(text.as_str()).ok(),
        _=>None,
    };
    let Some(frame)=frame.filter(|f|f.kind=="auth")else{
        s.messaging.stats.rejected.fetch_add(1,Ordering::Relaxed);
        close(&mut socket,1008,"Authentication required").await;return;
    };
    let verified=tokio::time::timeout(Duration::from_secs(5),auth::authenticate_token(&s,&frame.token)).await;
    let Ok(Ok((user,exp)))=verified else{
        s.messaging.stats.rejected.fetch_add(1,Ordering::Relaxed);
        close(&mut socket,1008,"Authentication failed").await;return;
    };
    drop(frame); // Token is never retained in the long-lived session or emitted into metrics/logs.
    let Some(_user_guard)=s.messaging.enter_user(user)else{
        s.messaging.stats.rejected.fetch_add(1,Ordering::Relaxed);
        close(&mut socket,1008,"Too many connections").await;return;
    };
    let mut rx=s.messaging.tx.subscribe();
    if !send_json(&mut socket,&json!({"type":"authenticated"})).await{return;}
    if !s.messaging.stats.listener_connected.load(Ordering::Relaxed){
        if !send_json(&mut socket,&json!({"type":"resync"})).await{return;}
        s.messaging.stats.resync.fetch_add(1,Ordering::Relaxed);
    }
    let expiry=tokio::time::sleep(Duration::from_secs(exp.saturating_sub(chrono::Utc::now().timestamp()).max(0) as u64));
    tokio::pin!(expiry);
    let mut heartbeat=tokio::time::interval(Duration::from_secs(25));
    heartbeat.set_missed_tick_behavior(MissedTickBehavior::Delay);
    heartbeat.tick().await;
    let mut last_input=Instant::now();
    let mut rate_start=Instant::now();
    let mut incoming=0u32;
    loop {
        tokio::select! {
            _=&mut expiry=>{close(&mut socket,1008,"Session expired").await;break;},
            _=heartbeat.tick()=>{
                if last_input.elapsed()>Duration::from_secs(75){close(&mut socket,1001,"Heartbeat timeout").await;break;}
                let active=tokio::time::timeout(Duration::from_secs(3),
                    sqlx::query_scalar::<_,bool>("SELECT is_active FROM instamaps_v3.users WHERE id=$1").bind(user).fetch_optional(&s.db)).await;
                if !matches!(active,Ok(Ok(Some(true)))){close(&mut socket,1008,"Session unavailable").await;break;}
                if !send_frame(&mut socket,Message::Ping(Vec::new().into())).await{break;}
            },
            frame=socket.recv()=>{
                last_input=Instant::now();
                if rate_start.elapsed()>=Duration::from_secs(10){rate_start=Instant::now();incoming=0;}
                incoming+=1;
                if incoming>30{close(&mut socket,1008,"Frame rate exceeded").await;break;}
                match frame{
                    Some(Ok(Message::Pong(_)|Message::Ping(_)))=>{},
                    Some(Ok(Message::Close(_)))|None|Some(Err(_))=>break,
                    // REST is the durable write path. No binary frames, typing spam or second token accepted.
                    _=>{close(&mut socket,1008,"Unsupported message").await;break;}
                }
            },
            notice=rx.recv()=>{
                // Prevent a queued event from crossing the exact JWT expiration boundary.
                if chrono::Utc::now().timestamp()>=exp{close(&mut socket,1008,"Session expired").await;break;}
                match notice{
                    Ok(Notice::Event(signal)) if signal.for_user(user)=>{
                        if !send_json(&mut socket,&signal.public()).await{break;}
                        s.messaging.stats.events_sent.fetch_add(1,Ordering::Relaxed);
                    },
                    Ok(Notice::Event(_))=>{},
                    Ok(Notice::Resync)|Err(broadcast::error::RecvError::Lagged(_))=>{
                        if !send_json(&mut socket,&json!({"type":"resync"})).await{break;}
                        s.messaging.stats.resync.fetch_add(1,Ordering::Relaxed);
                    },
                    Err(broadcast::error::RecvError::Closed)=>break,
                }
            }
        }
    }
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn reaction_allowlist_is_exact(){
        for emoji in REACTION_EMOJI { assert!(valid_reaction(emoji)); }
        for emoji in ["","❤","👍🏻","👍👍"," 🔥","anything"] { assert!(!valid_reaction(emoji)); }
        assert!(serde_json::from_str::<PutReaction>(r#"{"emoji":"👍","user_id":2}"#).is_err());
    }
    #[test]fn ids_and_body(){
        assert!(!valid_id(0));assert!(!valid_id(-1));assert!(!valid_id(i64::MAX));
        assert_eq!(body_text(" Привет! ").unwrap(),"Привет!");
        assert!(body_text(" ").is_err());assert!(body_text("hi\0there").is_err());
        assert!(body_text(&"x".repeat(4001)).is_err());
        assert_eq!(literal_pattern("50%_!"),"%50!%!_!!%");
    }
    #[test]fn durable_notification_contains_no_message_body(){
        let n=Signal{kind:"message.created".into(),conversation_id:42,message_id:56,low:3,high:8};
        assert!(n.valid());assert!(n.for_user(3));assert!(n.for_user(8));assert!(!n.for_user(4));
        assert_eq!(n.public(),json!({"type":"message.created","conversation_id":42,"message_id":56}));
    }
    #[test]fn origin_is_exact_and_port_sensitive(){
        let mut h=HeaderMap::new();
        h.insert(header::HOST,"127.0.0.1:8080".parse().unwrap());
        h.insert(header::ORIGIN,"http://127.0.0.1:8080".parse().unwrap());
        assert!(origin_allowed(&h,None));
        h.insert(header::ORIGIN,"http://127.0.0.1:8081".parse().unwrap());
        assert!(!origin_allowed(&h,None));
        h.insert(header::ORIGIN,"null".parse().unwrap());assert!(!origin_allowed(&h,None));
        h.insert(header::ORIGIN,"https://photos.example".parse().unwrap());
        assert!(origin_allowed(&h,Some("https://photos.example")));
        h.append(header::ORIGIN,"https://evil.example".parse().unwrap());
        assert!(!origin_allowed(&h,Some("https://photos.example")));
    }
}

#[cfg(test)]
mod private_search_tests{
    use super::*;
    #[test]fn bounded_literal_search(){
        assert_eq!(search_pattern(" 50%_! ").unwrap(),"%50!%!_!!%");
        assert_eq!(search_pattern("Ж").unwrap(),"%Ж%");
        assert!(search_pattern("").is_err() && search_pattern("   ").is_err());
        assert!(search_pattern("x\0y").is_err());
        assert!(search_pattern(&"x".repeat(121)).is_err());
        assert!(search_pattern(&"🌳".repeat(120)).is_ok());
    }
    #[test]fn context_window_fills_available_neighbors(){
        assert_eq!(context_sizes(10,10,5),(2,2));
        assert_eq!(context_sizes(10,0,5),(4,0));
        assert_eq!(context_sizes(0,10,5),(0,4));
        assert_eq!(context_sizes(1,10,5),(1,3));
        assert_eq!(context_sizes(10,1,5),(3,1));
        assert_eq!(context_sizes(1,1,5),(1,1));
        assert_eq!(context_sizes(100,100,1),(0,0));
    }
    #[test]fn search_permits_released_after_request(){
        let limiter=SearchLimiter::new(2);
        let a=limiter.acquire(1).unwrap();
        assert!(limiter.acquire(1).is_err());
        let b=limiter.acquire(2).unwrap();
        assert!(limiter.acquire(3).is_err());
        drop(a);
        assert!(limiter.acquire(1).is_ok());
        drop(b);
        assert!(limiter.acquire(3).is_ok());
    }
}
