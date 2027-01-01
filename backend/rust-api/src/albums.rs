//! Photo/video albums contain references to owned posts; their privacy and
//! current post publication state are checked at every read.
use crate::{auth,ApiError,AppState,Result};
use axum::{extract::{Path,Query,State},http::{header,HeaderMap,StatusCode},Json};
use serde::Deserialize;
use serde_json::{json,Value};
use sqlx::{Postgres,Row,Transaction};

const MAX_SAFE_ID:i64=9_007_199_254_740_991;
type PrivateJson=([(header::HeaderName,&'static str);1],Json<Value>);
fn private_json(value:Value)->PrivateJson {
    ([(header::CACHE_CONTROL,"private, no-store")],Json(value))
}
fn id_required(id:i64)->Result<i64>{
    if (1..=MAX_SAFE_ID).contains(&id){Ok(id)}else{Err(ApiError::bad("Invalid album identifier"))}
}
#[derive(Default,Deserialize)]
#[serde(default,deny_unknown_fields)]
pub(crate) struct Page{before:Option<i64>,limit:Option<i64>}
fn page(p:Page)->Result<(Option<i64>,i64)> {
    let before=p.before.map(id_required).transpose()?;
    let limit=p.limit.unwrap_or(20);
    if !(1..=100).contains(&limit){return Err(ApiError::bad("Invalid album page limit: 1–100"));}
    Ok((before,limit))
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateAlbum{
    title:String,
    #[serde(default)] description:String,
    visibility:Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct UpdateAlbum{
    title:Option<String>,description:Option<String>,visibility:Option<String>,
}
fn text(raw:&str,max:usize,required:bool)->Result<String>{
    let s=raw.trim();
    if (required && s.is_empty()) || s.chars().count()>max ||
        s.chars().any(|c|c.is_control() && !matches!(c,'\n'|'\r'|'\t')) {
        return Err(ApiError::bad("Invalid album text length or characters"));
    }
    Ok(s.into())
}
fn visibility(value:&str)->Result<String>{
    match value {"private"|"public"=>Ok(value.into()),_=>Err(ApiError::bad("Album visibility must be public or private"))}
}
async fn owned(tx:&mut Transaction<'_,Postgres>,aid:i64,owner:i64)->Result<()> {
    id_required(aid)?;
    let found=sqlx::query_scalar::<_,i64>("SELECT a.id FROM instamaps_v3.albums a JOIN instamaps_v3.users u ON u.id=a.owner_id AND u.is_active
           WHERE a.id=$1 AND a.owner_id=$2 FOR UPDATE OF a")
        .bind(aid).bind(owner).fetch_optional(&mut **tx).await?;
    if found.is_none(){return Err(ApiError::missing());}
    Ok(())
}
async fn owner_album(tx:&mut Transaction<'_,Postgres>,aid:i64,owner:i64)->Result<Value>{
    Ok(sqlx::query_scalar::<_,sqlx::types::Json<Value>>("SELECT instamaps_v3.album_json(a,$2) FROM instamaps_v3.albums a WHERE a.id=$1 AND a.owner_id=$2")
       .bind(aid).bind(owner).fetch_optional(&mut **tx).await?.ok_or_else(ApiError::missing)?.0)
}
pub(crate) async fn list(State(s):State<AppState>,headers:HeaderMap,Path(owner):Path<i64>,Query(p):Query<Page>)->Result<PrivateJson>{
    let owner=id_required(owner)?;
    let viewer=auth::viewer(&s,&headers).await?.unwrap_or(0);
    let (before,limit)=page(p)?;
    let mut tx=s.db.begin().await?;
    sqlx::query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY").execute(&mut *tx).await?;
    let active=sqlx::query_scalar::<_,bool>("SELECT EXISTS(SELECT 1 FROM instamaps_v3.users WHERE id=$1 AND is_active)")
        .bind(owner).fetch_one(&mut *tx).await?;
    if !active{return Err(ApiError::missing());}
    let rows=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "SELECT instamaps_v3.album_json(a,$2) FROM instamaps_v3.albums a
        WHERE owner_id=$1 AND (owner_id=$2 OR visibility='public') AND ($3::bigint IS NULL OR id<$3)
        ORDER BY id DESC LIMIT $4")
        .bind(owner).bind(viewer).bind(before).bind(limit+1).fetch_all(&mut *tx).await?;
    tx.commit().await?;
    let more=rows.len()>limit as usize;
    let albums=rows.into_iter().take(limit as usize).map(|r|r.0).collect::<Vec<_>>();
    let next=if more {albums.last().and_then(|a|a["id"].as_i64())}else{None};
    Ok(private_json(json!({"albums":albums,"has_more":more,"next_cursor":next})))
}
pub(crate) async fn detail(State(s):State<AppState>,headers:HeaderMap,Path(aid):Path<i64>,Query(p):Query<Page>)->Result<PrivateJson>{
    let aid=id_required(aid)?;
    let viewer=auth::viewer(&s,&headers).await?.unwrap_or(0);
    let (before,limit)=page(p)?;
    let mut tx=s.db.begin().await?;
    sqlx::query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY").execute(&mut *tx).await?;
    let row=sqlx::query("SELECT a.owner_id,instamaps_v3.album_json(a,$2) AS album FROM instamaps_v3.albums a
        JOIN instamaps_v3.users u ON u.id=a.owner_id AND u.is_active
        WHERE a.id=$1 AND (a.owner_id=$2 OR a.visibility='public')")
        .bind(aid).bind(viewer).fetch_optional(&mut *tx).await?.ok_or_else(ApiError::missing)?;
    let owner:i64=row.try_get("owner_id")?;
    let album:sqlx::types::Json<Value>=row.try_get("album")?;
    let rows=sqlx::query("SELECT ap.position,instamaps_v3.post_json(p.id,$2) AS post
        FROM instamaps_v3.album_posts ap JOIN instamaps_v3.posts p ON p.id=ap.post_id AND p.author_id=$3
        WHERE ap.album_id=$1 AND (p.status='published' OR p.author_id=$2) AND ($4::bigint IS NULL OR ap.position<$4)
        ORDER BY ap.position DESC LIMIT $5")
        .bind(aid).bind(viewer).bind(owner).bind(before).bind(limit+1).fetch_all(&mut *tx).await?;
    tx.commit().await?;
    let more=rows.len()>limit as usize;
    let mut posts=Vec::new();
    let mut last=None;
    for row in rows.iter().take(limit as usize){
        last=Some(row.try_get::<i64,_>("position")?);
        posts.push(row.try_get::<sqlx::types::Json<Value>,_>("post")?.0);
    }
    Ok(private_json(json!({"album":album.0,"posts":posts,"has_more":more,"next_cursor":if more {last}else{None}})))
}
pub(crate) async fn create(State(s):State<AppState>,headers:HeaderMap,Json(b):Json<CreateAlbum>)->Result<(StatusCode,PrivateJson)>{
    let owner=auth::require_user(&s,&headers).await?;
    let title=text(&b.title,120,true)?;
    let description=text(&b.description,2000,false)?;
    let vis=visibility(b.visibility.as_deref().unwrap_or("private"))?;
    let mut tx=s.db.begin().await?;
    let aid=sqlx::query_scalar::<_,i64>("INSERT INTO instamaps_v3.albums(owner_id,title,description,visibility) VALUES($1,$2,$3,$4) RETURNING id")
        .bind(owner).bind(title).bind(description).bind(vis).fetch_one(&mut *tx).await?;
    let album=owner_album(&mut tx,aid,owner).await?;
    tx.commit().await?;
    Ok((StatusCode::CREATED,private_json(album)))
}
pub(crate) async fn update(State(s):State<AppState>,headers:HeaderMap,Path(aid):Path<i64>,Json(b):Json<UpdateAlbum>)->Result<PrivateJson>{
    let owner=auth::require_user(&s,&headers).await?;
    let title=b.title.as_deref().map(|s|text(s,120,true)).transpose()?;
    let description=b.description.as_deref().map(|s|text(s,2000,false)).transpose()?;
    let vis=b.visibility.as_deref().map(visibility).transpose()?;
    let mut tx=s.db.begin().await?;
    owned(&mut tx,aid,owner).await?;
    sqlx::query("UPDATE instamaps_v3.albums SET title=coalesce($2,title),description=coalesce($3,description),visibility=coalesce($4,visibility),updated_at=clock_timestamp()
        WHERE id=$1 AND (title IS DISTINCT FROM coalesce($2,title) OR description IS DISTINCT FROM coalesce($3,description) OR visibility IS DISTINCT FROM coalesce($4,visibility))")
        .bind(aid).bind(title).bind(description).bind(vis).execute(&mut *tx).await?;
    let album=owner_album(&mut tx,aid,owner).await?;
    tx.commit().await?;
    Ok(private_json(album))
}
pub(crate) async fn remove(State(s):State<AppState>,headers:HeaderMap,Path(aid):Path<i64>)->Result<StatusCode>{
    let owner=auth::require_user(&s,&headers).await?;
    let mut tx=s.db.begin().await?;
    owned(&mut tx,aid,owner).await?;
    sqlx::query("DELETE FROM instamaps_v3.albums WHERE id=$1").bind(aid).execute(&mut *tx).await?;
    tx.commit().await?;
    Ok(StatusCode::NO_CONTENT)
}
async fn membership(s:&AppState,headers:&HeaderMap,aid:i64,pid:i64,added:bool)->Result<PrivateJson>{
    let owner=auth::require_user(s,headers).await?;
    id_required(pid)?;
    let mut tx=s.db.begin().await?;
    owned(&mut tx,aid,owner).await?;
    let changed=if added {
        let own=sqlx::query_scalar::<_,i64>("SELECT id FROM instamaps_v3.posts WHERE id=$1 AND author_id=$2 FOR SHARE")
           .bind(pid).bind(owner).fetch_optional(&mut *tx).await?;
        if own.is_none(){return Err(ApiError::missing());}
        sqlx::query("INSERT INTO instamaps_v3.album_posts(album_id,post_id) VALUES($1,$2) ON CONFLICT(album_id,post_id) DO NOTHING")
            .bind(aid).bind(pid).execute(&mut *tx).await?.rows_affected()
    }else{
        // Idempotently remove only a membership in the caller's own album, without
        // checking existence of an outsider's post.
        sqlx::query("DELETE FROM instamaps_v3.album_posts WHERE album_id=$1 AND post_id=$2")
            .bind(aid).bind(pid).execute(&mut *tx).await?.rows_affected()
    };
    if changed>0{
        sqlx::query("UPDATE instamaps_v3.albums SET updated_at=clock_timestamp() WHERE id=$1")
            .bind(aid).execute(&mut *tx).await?;
    }
    tx.commit().await?;
    Ok(private_json(json!({"album_id":aid,"post_id":pid,"added":added})))
}
pub(crate) async fn add_post(State(s):State<AppState>,headers:HeaderMap,Path((aid,pid)):Path<(i64,i64)>)->Result<PrivateJson>{
    membership(&s,&headers,aid,pid,true).await
}
pub(crate) async fn remove_post(State(s):State<AppState>,headers:HeaderMap,Path((aid,pid)):Path<(i64,i64)>)->Result<PrivateJson>{
    membership(&s,&headers,aid,pid,false).await
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn bounds_and_validation(){
        assert_eq!(page(Page{before:Some(3),limit:Some(2)}).unwrap(),(Some(3),2));
        assert!(page(Page{before:Some(0),limit:None}).is_err());
        assert!(page(Page{before:None,limit:Some(101)}).is_err());
        assert!(visibility("friends").is_err());
        assert!(text(" ",120,true).is_err());
        assert!(text("🎞",120,true).is_ok());
        assert!(serde_json::from_str::<CreateAlbum>(r#"{"title":"Test","owner_id":5}"#).is_err());
    }
}
