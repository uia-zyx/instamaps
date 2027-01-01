//! Optional durable asynchronous media path. Original bytes are private staging
//! objects and cannot be served by media::parse_filename(). Only the worker's
//! successful derivative transaction creates a publishable media row.
use crate::{auth,enqueue,media,ApiError,AppState,Result};
use axum::{extract::{Multipart,Path,State},http::{HeaderMap,StatusCode},Json};
use serde_json::{json,Value};
use sha2::{Digest,Sha256};
use sqlx::Row;
use std::path::PathBuf;
use tokio::io::AsyncWriteExt;
use uuid::Uuid;

const PER_OWNER_PENDING:i64=4;
const MAX_PENDING:i64=64;
const MAX_STAGED_BYTES:i64=1024*1024*1024;
struct Stage(PathBuf);
impl Stage{
    fn new()->Result<Self>{
        let dir=std::env::temp_dir().join(format!("instamaps-async-{}",Uuid::new_v4()));
        let mut builder=std::fs::DirBuilder::new();
        #[cfg(unix)] {use std::os::unix::fs::DirBuilderExt;builder.mode(0o700);}
        builder.create(&dir).map_err(|_|ApiError::internal())?;Ok(Self(dir))
    }
}
impl Drop for Stage{fn drop(&mut self){let _=std::fs::remove_dir_all(&self.0);}}
fn raw_key(id:Uuid)->String{format!("{id}-raw.upload")}
async fn job(s:&AppState,id:Uuid,owner:i64)->Result<Value>{
    let row=sqlx::query("SELECT j.status,j.error_code,m.id AS media_id,m.kind,m.mime_type,m.width,m.height,m.duration_ms,m.projection,m.relative_path
        FROM instamaps_v3.media_upload_jobs j LEFT JOIN instamaps_v3.media m ON m.id=j.id AND m.owner_id=j.owner_id
        WHERE j.id=$1 AND j.owner_id=$2").bind(id).bind(owner).fetch_optional(&s.db).await?.ok_or_else(ApiError::missing)?;
    let status:String=row.try_get("status")?;
    let error:Option<String>=row.try_get("error_code")?;
    let mut response=json!({"id":id,"status":if status=="staging"{"queued"}else{status.as_str()},"media":null,"error":error});
    if status=="ready"{
        let media_id:Option<Uuid>=row.try_get("media_id")?;
        if media_id.is_none(){response["status"]=json!("failed");response["error"]=json!("processing_failed");return Ok(response)}
        let kind:String=row.try_get("kind")?;
        let relative:String=row.try_get("relative_path")?;
        let full_url=format!("/media/{relative}");
        response["media"]=json!({"id":id,"kind":kind,"mime_type":row.try_get::<String,_>("mime_type")?,
            "width":row.try_get::<i32,_>("width")?,"height":row.try_get::<i32,_>("height")?,
            "duration_ms":row.try_get::<Option<i32>,_>("duration_ms")?,"projection":row.try_get::<String,_>("projection")?,
            "full_url":full_url,"video_url":if kind=="video"{Some(full_url)}else{None},
            "preview_url":format!("/media/{id}-preview.jpg"),"thumb_url":format!("/media/{id}-thumb.jpg")});
    }
    Ok(response)
}
pub(crate) async fn status(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<Uuid>)->Result<Json<Value>>{
    let owner=auth::require_user(&s,&headers).await?;Ok(Json(job(&s,id,owner).await?))
}
async fn mark_failed(s:&AppState,id:Uuid){
    let _=sqlx::query("UPDATE instamaps_v3.media_upload_jobs SET status='failed',error_code='processing_failed',updated_at=now() WHERE id=$1 AND status='staging'").bind(id).execute(&s.db).await;
}
pub(crate) async fn submit(State(s):State<AppState>,headers:HeaderMap,mut multipart:Multipart)->Result<(StatusCode,Json<Value>)>{
    let owner=auth::require_user(&s,&headers).await?;
    // Share existing upload admission to bound simultaneous raw staging.
    let _permit=s.media_slots.clone().try_acquire_owned().map_err(|_|ApiError::busy())?;
    let stage=Stage::new()?;
    let mut size=None;let mut digest=None;let mut projection=None;let mut client_id=None;
    while let Some(mut field)=multipart.next_field().await.map_err(|_|ApiError::bad("Invalid multipart upload"))?{
        match field.name(){
            Some("file")=>{
                if size.is_some(){return Err(ApiError::bad("Only one file per upload"))}
                let mut file=tokio::fs::OpenOptions::new().write(true).create_new(true).open(stage.0.join("input")).await.map_err(|_|ApiError::internal())?;
                let mut total=0u64;let mut hash=Sha256::new();
                while let Some(chunk)=field.chunk().await.map_err(|_|ApiError::bad("Invalid multipart data"))?{
                    total=total.saturating_add(chunk.len() as u64);
                    if total>media::MAX_UPLOAD as u64{return Err(ApiError(StatusCode::PAYLOAD_TOO_LARGE,"Media exceeds upload size limit"))}
                    hash.update(&chunk);file.write_all(&chunk).await.map_err(|_|ApiError::internal())?;
                }
                if total==0{return Err(ApiError::bad("Media is empty"))}
                file.sync_all().await.map_err(|_|ApiError::internal())?;
                let mut hex=String::with_capacity(64);
                for b in hash.finalize(){use std::fmt::Write;let _=write!(hex,"{b:02x}");}
                size=Some(total);digest=Some(hex);
            }
            Some("projection")|Some("client_id")=>{
                let name=field.name().unwrap_or("").to_owned();let mut bytes=Vec::new();
                while let Some(chunk)=field.chunk().await.map_err(|_|ApiError::bad("Invalid multipart data"))?{
                    if bytes.len().saturating_add(chunk.len())>64{return Err(ApiError::bad("Invalid upload option"))}bytes.extend_from_slice(&chunk);
                }
                let value=std::str::from_utf8(&bytes).map_err(|_|ApiError::bad("Invalid upload option"))?;
                if name=="projection"{
                    if projection.is_some()||!matches!(value,"flat"|"equirectangular"){return Err(ApiError::bad("Invalid projection"))}projection=Some(value.to_owned());
                }else{
                    if client_id.is_some(){return Err(ApiError::bad("Duplicate client_id"))}
                    let id=Uuid::parse_str(value).map_err(|_|ApiError::bad("Invalid client_id"))?;
                    if id.is_nil(){return Err(ApiError::bad("Invalid client_id"))}client_id=Some(id);
                }
            }
            _=>return Err(ApiError::bad("Unknown upload field")),
        }
    }
    let size=size.ok_or(ApiError::bad("Multipart field file required"))?;
    let digest=digest.ok_or_else(ApiError::internal)?;
    let projection=projection.unwrap_or_else(||"flat".to_owned());
    let store=s.storage.default_id().to_string();
    let mut tx=s.db.begin().await?;
    // Short transaction only (network upload/transcode are outside). Serializes
    // pending-count reservation, never waits for a media processing row lock.
    sqlx::query("SELECT pg_advisory_xact_lock(42674022)").execute(&mut *tx).await?;
    if let Some(client_id)=client_id{
        if let Some(row)=sqlx::query("SELECT id,status,raw_sha256,projection FROM instamaps_v3.media_upload_jobs WHERE owner_id=$1 AND client_id=$2")
            .bind(owner).bind(client_id).fetch_optional(&mut *tx).await?{
            let id:Uuid=row.try_get("id")?;let status:String=row.try_get("status")?;
            if row.try_get::<String,_>("raw_sha256")?!=digest||row.try_get::<String,_>("projection")?!=projection{
                return Err(ApiError::conflict("Upload client_id already used for other media"));
            }
            if status=="staging"{return Err(ApiError::conflict("Upload is still staging; retry shortly"))}
            tx.commit().await?;return Ok((StatusCode::ACCEPTED,Json(job(&s,id,owner).await?)));
        }
    }
    let (global,mine,staged):(i64,i64,i64)=sqlx::query_as("SELECT count(*),count(*) FILTER(WHERE owner_id=$1),coalesce(sum(raw_bytes),0)::bigint FROM instamaps_v3.media_upload_jobs WHERE cleanup_pending")
        .bind(owner).fetch_one(&mut *tx).await?;
    if global>=MAX_PENDING||mine>=PER_OWNER_PENDING||staged.saturating_add(size as i64)>MAX_STAGED_BYTES{return Err(ApiError::busy())}
    let id=Uuid::new_v4();
    sqlx::query("INSERT INTO instamaps_v3.media_upload_jobs(id,owner_id,client_id,store_id,raw_bytes,raw_sha256,projection) VALUES($1,$2,$3,$4,$5,$6,$7)")
        .bind(id).bind(owner).bind(client_id).bind(&store).bind(size as i64).bind(&digest).bind(&projection).execute(&mut *tx).await?;
    tx.commit().await?;
    // Raw object is generated internally under a non-servable suffix. A crash
    // after reservation/put is recovered by the durable stale-staging sweeper.
    let key=raw_key(id);
    if s.storage.put_file(&store,&key,&stage.0.join("input")).await.is_err(){
        mark_failed(&s,id).await;return Err(ApiError(StatusCode::SERVICE_UNAVAILABLE,"Media staging unavailable"));
    }
    let mut tx=s.db.begin().await?;
    let changed=sqlx::query("UPDATE instamaps_v3.media_upload_jobs SET status='queued',updated_at=now() WHERE id=$1 AND owner_id=$2 AND status='staging'")
        .bind(id).bind(owner).execute(&mut *tx).await?.rows_affected();
    if changed!=1{return Err(ApiError::conflict("Upload reservation changed"))}
    enqueue(&mut tx,"media.process_requested",json!({"job_id":id})).await?;
    // Ambiguous commit is never followed by deletion. A retry of the same
    // client_id recovers the committed job; stale staging is swept separately.
    tx.commit().await?;
    Ok((StatusCode::ACCEPTED,Json(job(&s,id,owner).await?)))
}
