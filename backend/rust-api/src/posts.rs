use crate::{auth, cache, enqueue, ApiError, AppState, Result};
use axum::{extract::{Path, Query, State},http::{header, HeaderMap, StatusCode},Json};
use serde::{Deserialize, Deserializer, Serialize};
use serde_json::{json, Value};
use sqlx::{Postgres, Row, Transaction};
use std::collections::HashSet;
use uuid::Uuid;

#[derive(Clone, Debug, Deserialize, Serialize)]
pub(crate) struct Point {
    #[serde(rename="type")]
    kind: String,
    coordinates: [f64;2],
}
impl Point {
    fn validate(&self)->Result<()> {
        let [lon,lat]=self.coordinates;
        if self.kind!="Point" || !lon.is_finite() || !lat.is_finite() ||
            !(-180.0..=180.0).contains(&lon) || !(-90.0..=90.0).contains(&lat) {
            return Err(ApiError::bad("Location must be a WGS84 GeoJSON Point [longitude,latitude]"));
        }
        Ok(())
    }
}
#[derive(Default, Deserialize)]
#[serde(default,deny_unknown_fields)]
pub(crate) struct Filters {
    title: Option<String>,
    #[serde(alias="query")]
    q: Option<String>,
    status: Option<String>,
    category: Option<String>,
    category_id: Option<i64>,
    author_id: Option<i64>,
    following: bool,
    tags: Option<String>,
    tag_ids: Option<String>,
    #[serde(rename="tag_ids[]")]
    tag_ids_legacy: Option<String>,
    bbox: Option<String>,
    polygon_wkt: Option<String>,
    // Optional radius search (WGS84 metres).
    latitude: Option<f64>,
    longitude: Option<f64>,
    distance: Option<f64>,
    offset: Option<i64>,
    #[serde(alias="skip")]
    skip_offset: Option<i64>,
    limit: Option<i64>,
}
#[derive(Deserialize)]
pub(crate) struct CreatePost {
    title:String,
    #[serde(default)] description:String,
    location:Option<Point>,
    place_name:Option<String>,
    #[serde(default)] category:String,
    #[serde(default)] tags:Vec<String>,
    #[serde(default)] image_ids:Vec<Uuid>,
    status:Option<String>,
}
fn present_nullable<'de,D,T>(d:D)->std::result::Result<Option<Option<T>>,D::Error> where D:Deserializer<'de>,T:Deserialize<'de>{
    Ok(Some(Option::<T>::deserialize(d)?))
}
#[derive(Deserialize)]
pub(crate) struct UpdatePost {
    title:Option<String>,
    description:Option<String>,
    #[serde(default,deserialize_with="present_nullable")] location:Option<Option<Point>>,
    #[serde(default,deserialize_with="present_nullable")] place_name:Option<Option<String>>,
    category:Option<String>,
    tags:Option<Vec<String>>,
    image_ids:Option<Vec<Uuid>>,
    status:Option<String>,
}
#[derive(Deserialize)]
pub(crate) struct CommentInput { text:String }
#[derive(Default,Deserialize)]
#[serde(default)]
pub(crate) struct Page { offset:Option<i64>, limit:Option<i64> }

fn clean_text(raw:&str,max:usize,required:bool)->Result<String>{
    let s=raw.trim();
    if (required && s.is_empty()) || s.chars().count()>max ||
        s.chars().any(|c|c.is_control() && !matches!(c,'\n'|'\r'|'\t')) {
        return Err(ApiError::bad("Invalid text length or characters"));
    }
    Ok(s.into())
}
fn clean_status(v:&str)->Result<String>{
    match v { "published"|"draft"|"archived"=>Ok(v.into()),_=>Err(ApiError::bad("Invalid post status")) }
}
fn require_publish_location(old_status:Option<&str>,new_status:&str,location_set:bool,valid_location:bool)->Result<()> {
    // Existing legacy published rows may be edited without changing their location or status.
    if new_status=="published" && (old_status!=Some("published") || location_set) && !valid_location {
        return Err(ApiError::bad("Published posts require a valid geotag (WGS84 GeoJSON Point)"));
    }
    Ok(())
}
fn clean_tags(vals:Vec<String>)->Result<Vec<String>>{
    if vals.len()>20 {return Err(ApiError::bad("At most 20 tags allowed"));}
    let mut keys=HashSet::new();
    let mut tags=Vec::new();
    for tag in vals {
        let s=clean_text(tag.trim_start_matches('#'),50,true)?;
        if keys.insert(s.to_lowercase()) {tags.push(s);}
    }
    Ok(tags)
}
fn check_images(ids:&[Uuid])->Result<()> {
    if ids.len()>10 || ids.iter().copied().collect::<HashSet<_>>().len()!=ids.len() {
        return Err(ApiError::bad("At most 10 distinct images allowed"));
    }
    Ok(())
}
fn page(offset:Option<i64>,limit:Option<i64>)->Result<(i64,i64)>{
    let (offset,limit)=(offset.unwrap_or(0),limit.unwrap_or(20));
    if !(0..=100_000).contains(&offset) || !(1..=200).contains(&limit) {return Err(ApiError::bad("Invalid pagination: offset 0–100000, limit 1–200"));}
    Ok((offset,limit))
}
fn literal_pattern(raw:&str)->String{ format!("%{}%",raw.replace('!',"!!").replace('%',"!%").replace('_',"!_")) }
fn parse_bbox(raw:&str)->Result<[f64;4]> {
    let v:Vec<_>=raw.split(',').map(str::trim).map(str::parse::<f64>).collect::<std::result::Result<_,_>>().map_err(|_|ApiError::bad("Invalid bbox"))?;
    let b:[f64;4]=v.try_into().map_err(|_|ApiError::bad("Expected bbox = west,south,east,north"))?;
    let [w,s,e,n]=b;
    if !b.iter().all(|v|v.is_finite()) || !(-180.0..=180.0).contains(&w) || !(-180.0..=180.0).contains(&e) ||
        !(-90.0..=90.0).contains(&s) || !(-90.0..=90.0).contains(&n) || s>=n || w==e {
        return Err(ApiError::bad("Invalid WGS84 bounding box"));
    }
    Ok(b)
}
async fn validate_polygon(s:&AppState,wkt:&str)->Result<()> {
    let text=wkt.trim();
    // Bound byte length, vertex count before GEOS parsing, polygon-only, valid finite WGS84 extent.
    if text.len()>16384 || text.matches(',').count()>300 ||
        !(text.to_ascii_uppercase().starts_with("POLYGON") || text.to_ascii_uppercase().starts_with("MULTIPOLYGON")) {
        return Err(ApiError::bad("Polygon WKT must be a bounded polygon or multipolygon"));
    }
    let valid=sqlx::query_scalar::<_,bool>(
       "WITH g AS (SELECT ST_GeomFromText($1,4326) x) SELECT coalesce(GeometryType(x) IN ('POLYGON','MULTIPOLYGON') AND ST_NDims(x)=2 AND NOT ST_IsEmpty(x) AND ST_IsValid(x) AND ST_NPoints(x)<=320 AND ST_XMin(x)>=-180 AND ST_XMax(x)<=180 AND ST_YMin(x)>=-90 AND ST_YMax(x)<=90,false) FROM g")
        .bind(text).fetch_one(&s.db).await.map_err(|_|ApiError::bad("Invalid polygon WKT"))?;
    if !valid {return Err(ApiError::bad("Invalid or oversized WGS84 polygon"));}
    Ok(())
}

pub(crate) async fn list(State(s):State<AppState>,headers:HeaderMap,Query(f):Query<Filters>)->Result<Json<Value>>{
    let viewer=auth::viewer(&s,&headers).await?.unwrap_or(0);
    let following=f.following;
    if following && viewer==0 {return Err(ApiError::unauthorized());}
    let status=f.status.as_deref().map(clean_status).transpose()?;
    if following && status.as_deref().is_some_and(|st|st!="published"){
        return Err(ApiError::bad("Following feed only supports published posts"));
    }
    if status.as_deref().is_some_and(|st|st!="published") && viewer==0 {
        return Err(ApiError::unauthorized());
    }
    if f.category_id.is_some() || f.tag_ids.is_some() || f.tag_ids_legacy.is_some() {
        return Err(ApiError::bad("Legacy numeric category/tag IDs are not mapped; use category or tags"));
    }
    // Following is a separate, authenticated public-visibility scope: never include
    // the viewer's drafts/archives, even if an author filter selects the viewer.
    let include_own=!following && viewer>0 && (f.author_id==Some(viewer) || status.as_deref().is_some_and(|v|v!="published"));
    let (offset,limit)=page(f.offset.or(f.skip_offset),f.limit)?;
    let search=f.title.or(f.q).map(|v|clean_text(&v,120,false)).transpose()?.filter(|v|!v.is_empty()).map(|v|literal_pattern(&v));
    let category=f.category.map(|v|clean_text(&v,100,false)).transpose()?.filter(|v|!v.is_empty());
    let mut tags=match f.tags { Some(v) if !v.is_empty()=>clean_tags(v.split(',').map(str::to_owned).collect())?,_=>vec![] };
    // SQL array containment is order-independent; canonicalize order for the public key.
    tags.sort_unstable();
    let bbox=f.bbox.as_deref().map(parse_bbox).transpose()?;
    let [w,south,e,n]=bbox.unwrap_or([-180.,-90.,180.,90.]).map(Some);
    let (w,south,e,n)=if bbox.is_some(){(w,south,e,n)}else{(None,None,None,None)};
    if let Some(ref wkt)=f.polygon_wkt {validate_polygon(&s,wkt).await?;}
    let radius=match(f.longitude,f.latitude,f.distance){
        (None,None,None)=>None,
        (Some(lon),Some(lat),r)=>{
            Point{kind:"Point".into(),coordinates:[lon,lat]}.validate()?;
            let d=r.unwrap_or(1000.);
            if !d.is_finite() || !(1.0..=1_000_000.0).contains(&d){return Err(ApiError::bad("Radius must be 1–1000000 metres"));}
            Some((lon,lat,d))
        },_=>return Err(ApiError::bad("Radius search requires longitude and latitude"))
    };
    let (lon,lat,distance)=radius.map(|(x,y,r)|(Some(x),Some(y),Some(r))).unwrap_or((None,None,None));
    // Only public anonymous responses are eligible. Hash canonical *validated bind values*,
    // not raw URLs. Keep exact case for DB collation consistency, normalize absent defaults,
    // and include every filter and pagination field. Any auth/cookie bypasses the shared cache.
    let query_key=if !following && viewer==0 && !headers.contains_key(header::AUTHORIZATION) && !headers.contains_key(header::COOKIE) {
        Some(cache::QueryKey::new(&json!({"status":"published","author":f.author_id,
            "search":&search,"category":&category,"tags":&tags,"bbox":[w,south,e,n],
            "polygon":&f.polygon_wkt,"radius":[lon,lat,distance],"offset":offset,"limit":limit})))
    }else{None};
    let cache_lease=if let Some(ref key)=query_key {s.cache.admit(key).await} else {s.cache.bypass();None};
    // No interpolation of user input; same predicate for total and page.
    const FILTER:&str=" FROM instamaps_v3.posts p JOIN instamaps_v3.users u ON u.id=p.author_id AND u.is_active
      WHERE (p.status='published' OR ($2 AND p.author_id=$1))
      AND ($3::text IS NULL OR p.status=$3)
      AND ($4::bigint IS NULL OR p.author_id=$4)
      AND ($5::text IS NULL OR p.search_text LIKE lower($5) ESCAPE '!')
      AND ($6::text IS NULL OR lower(p.category)=lower($6))
      AND (cardinality($7::text[])=0 OR p.tags_ci @> instamaps_v3.normalized_tags($7))
      AND ($8::float8 IS NULL OR ($8<=$10 AND ST_Intersects(p.location,ST_MakeEnvelope($8,$9,$10,$11,4326))) OR ($8>$10 AND (ST_Intersects(p.location,ST_MakeEnvelope($8,$9,180,$11,4326)) OR ST_Intersects(p.location,ST_MakeEnvelope(-180,$9,$10,$11,4326)))))
      AND ($12::text IS NULL OR ST_Intersects(p.location,ST_GeomFromText($12,4326)))
      AND ($13::float8 IS NULL OR ST_DWithin(p.location::geography,ST_SetSRID(ST_MakePoint($13,$14),4326)::geography,$15))";
    // Append only a static SQL clause for the authenticated following variant.
    // The existing follows primary key (follower_id,following_id) supports this
    // semi-join; the viewer is already $1. No extra binds or public-cache keys.
    // Explicit publication and self exclusion are defense in depth.
    const FOLLOWING_ONLY:&str=" AND p.status='published' AND p.author_id<>$1
      AND EXISTS (SELECT 1 FROM instamaps_v3.follows rel WHERE rel.follower_id=$1 AND rel.following_id=p.author_id)";
    let count_sql=if following{
        format!("SELECT count(*){FILTER}{FOLLOWING_ONLY}")
    }else{
        format!("SELECT count(*){FILTER}")
    };
    // Actual PostGIS benchmark using 60k synthetic posts: at OFFSET 10,000,
    // hydrating only the returned IDs cut the page p50 from 347ms to 6.2ms.
    // Keep the original query for shallower offsets: no measurable win there.
    let list_sql=if offset>=10_000{
        if following{
            format!("WITH page_ids AS MATERIALIZED (SELECT p.id,p.created_at{FILTER}{FOLLOWING_ONLY} ORDER BY p.created_at DESC,p.id DESC LIMIT $16 OFFSET $17) SELECT instamaps_v3.post_json(id,$1) FROM page_ids ORDER BY created_at DESC,id DESC")
        }else{
            format!("WITH page_ids AS MATERIALIZED (SELECT p.id,p.created_at{FILTER} ORDER BY p.created_at DESC,p.id DESC LIMIT $16 OFFSET $17) SELECT instamaps_v3.post_json(id,$1) FROM page_ids ORDER BY created_at DESC,id DESC")
        }
    }else if following{
        format!("SELECT instamaps_v3.post_json(p.id,$1){FILTER}{FOLLOWING_ONLY} ORDER BY p.created_at DESC,p.id DESC LIMIT $16 OFFSET $17")
    }else{
        format!("SELECT instamaps_v3.post_json(p.id,$1){FILTER} ORDER BY p.created_at DESC,p.id DESC LIMIT $16 OFFSET $17")
    };
    let mut tx=s.db.begin().await?;
    sqlx::query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY").execute(&mut *tx).await?;
    let mut store_key=None;
    if let (Some(key),Some(_lease))=(&query_key,&cache_lease) {
        // The revision and subsequent count/list must share exactly this DB snapshot.
        // A visibility change creates a fresh revision in its transaction; old entries
        // cannot become reachable after Redis restarts or transient outages.
        let revision=sqlx::query_scalar::<_,Uuid>("SELECT revision FROM instamaps_v3.public_cache_revision WHERE singleton=true")
            .fetch_optional(&mut *tx).await?;
        if let Some(revision)=revision {
            let key=key.redis_key(revision);
            match s.cache.read(&key).await {
                cache::Read::Hit(value)=>{tx.commit().await?;return Ok(Json(value))},
                cache::Read::Miss=>{store_key=Some(key)},
                cache::Read::Error=>{}, // continue with the same authoritative SQL snapshot
            }
        }else{s.cache.revision_missing();}
    }
    let total=sqlx::query_scalar::<_,i64>(&count_sql).bind(viewer).bind(include_own).bind(&status)
      .bind(f.author_id).bind(&search).bind(&category).bind(&tags).bind(w).bind(south).bind(e).bind(n)
      .bind(&f.polygon_wkt).bind(lon).bind(lat).bind(distance).fetch_one(&mut *tx).await?;
    let found=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(&list_sql).bind(viewer).bind(include_own).bind(&status)
      .bind(f.author_id).bind(&search).bind(&category).bind(&tags).bind(w).bind(south).bind(e).bind(n)
      .bind(&f.polygon_wkt).bind(lon).bind(lat).bind(distance).bind(limit).bind(offset).fetch_all(&mut *tx).await?;
    tx.commit().await?;
    let value=json!({"posts":found.into_iter().map(|r|r.0).collect::<Vec<_>>(),"total_count":total,"total_pages":(total+limit-1)/limit});
    if let Some(ref key)=store_key {s.cache.store(key,&value).await;}
    Ok(Json(value))
}
async fn view_post(s:&AppState,id:i64,viewer:i64)->Result<Value>{
    let res=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "SELECT instamaps_v3.post_json(p.id,$2) FROM instamaps_v3.posts p JOIN instamaps_v3.users u ON u.id=p.author_id AND u.is_active WHERE p.id=$1 AND (p.status='published' OR p.author_id=$2)")
        .bind(id).bind(viewer).fetch_optional(&s.db).await?.ok_or_else(ApiError::missing)?;
    Ok(res.0)
}
pub(crate) async fn detail(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<i64>)->Result<Json<Value>>{
    let v=auth::viewer(&s,&headers).await?.unwrap_or(0);
    Ok(Json(view_post(&s,id,v).await?))
}
async fn replace_images(tx:&mut Transaction<'_,Postgres>,id:i64,owner:i64,images:&[Uuid])->Result<()>{
    check_images(images)?;
    // Every referenced image must belong to this caller; no partial replacement.
    for image in images {
        let owned=sqlx::query_scalar::<_,bool>("SELECT EXISTS(SELECT 1 FROM instamaps_v3.media WHERE id=$1 AND owner_id=$2 AND chat_conversation_id IS NULL)")
            .bind(image).bind(owner).fetch_one(&mut **tx).await?;
        if !owned {return Err(ApiError::forbidden());}
    }
    sqlx::query("DELETE FROM instamaps_v3.post_images WHERE post_id=$1").bind(id).execute(&mut **tx).await?;
    for (pos,image) in images.iter().enumerate() {
        sqlx::query("INSERT INTO instamaps_v3.post_images(post_id,media_id,position) VALUES($1,$2,$3)")
            .bind(id).bind(image).bind(pos as i16).execute(&mut **tx).await?;
    }
    Ok(())
}
pub(crate) async fn create(State(s):State<AppState>,headers:HeaderMap,Json(b):Json<CreatePost>)->Result<(StatusCode,Json<Value>)>{
    let owner=auth::require_user(&s,&headers).await?;
    let title=clean_text(&b.title,200,true)?;
    let description=clean_text(&b.description,5000,false)?;
    let category=clean_text(&b.category,100,false)?;
    let place=b.place_name.as_deref().map(|v|clean_text(v,200,false)).transpose()?;
    let tags=clean_tags(b.tags)?;
    let status=clean_status(b.status.as_deref().unwrap_or("draft"))?;
    check_images(&b.image_ids)?;
    if status=="published" && b.image_ids.is_empty(){return Err(ApiError::bad("Published posts require at least one uploaded image"));}
    if let Some(ref p)=b.location{p.validate()?;}
    require_publish_location(None,&status,true,b.location.is_some())?;
    let (lon,lat)=b.location.map(|p|(Some(p.coordinates[0]),Some(p.coordinates[1]))).unwrap_or((None,None));
    let mut tx=s.db.begin().await?;
    let id=sqlx::query_scalar::<_,i64>("INSERT INTO instamaps_v3.posts(author_id,title,description,place_name,category,tags,status,location) VALUES($1,$2,$3,$4,$5,$6,$7,CASE WHEN $8::float8 IS NULL THEN NULL ELSE ST_SetSRID(ST_MakePoint($8,$9),4326) END) RETURNING id")
        .bind(owner).bind(title).bind(description).bind(place).bind(category).bind(tags).bind(status).bind(lon).bind(lat)
        .fetch_one(&mut *tx).await?;
    replace_images(&mut tx,id,owner,&b.image_ids).await?;
    enqueue(&mut tx,"post.created",json!({"post_id":id})).await?;
    tx.commit().await?;
    Ok((StatusCode::CREATED,Json(view_post(&s,id,owner).await?)))
}
async fn lock_owned(tx:&mut Transaction<'_,Postgres>,id:i64,owner:i64)->Result<(String,bool)>{
    let row=sqlx::query("SELECT author_id,status,coalesce(NOT ST_IsEmpty(location) AND ST_X(location) BETWEEN -180 AND 180 AND ST_Y(location) BETWEEN -90 AND 90,false) AS valid_location FROM instamaps_v3.posts WHERE id=$1 FOR UPDATE")
        .bind(id).fetch_optional(&mut **tx).await?.ok_or_else(ApiError::missing)?;
    if row.try_get::<i64,_>("author_id")?!=owner {return Err(ApiError::forbidden());}
    Ok((row.try_get("status")?,row.try_get("valid_location")?))
}
pub(crate) async fn update(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<i64>,Json(b):Json<UpdatePost>)->Result<Json<Value>>{
    let owner=auth::require_user(&s,&headers).await?;
    let title=b.title.as_deref().map(|v|clean_text(v,200,true)).transpose()?;
    let description=b.description.as_deref().map(|v|clean_text(v,5000,false)).transpose()?;
    let category=b.category.as_deref().map(|v|clean_text(v,100,false)).transpose()?;
    let place_set=b.place_name.is_some();
    let place=b.place_name.flatten().as_deref().map(|v|clean_text(v,200,false)).transpose()?;
    let tags=b.tags.map(clean_tags).transpose()?;
    let status=b.status.as_deref().map(clean_status).transpose()?;
    let location_set=b.location.is_some();
    let location=b.location.flatten();
    if let Some(ref p)=location {p.validate()?;}
    let (lon,lat)=location.map(|p|(Some(p.coordinates[0]),Some(p.coordinates[1]))).unwrap_or((None,None));
    let mut tx=s.db.begin().await?;
    let (old_status,old_valid_location)=lock_owned(&mut tx,id,owner).await?;
    require_publish_location(Some(&old_status),status.as_deref().unwrap_or(&old_status),location_set,if location_set {lon.is_some()} else {old_valid_location})?;
    if let Some(ref imgs)=b.image_ids {replace_images(&mut tx,id,owner,imgs).await?;}
    if status.as_deref().unwrap_or(&old_status)=="published" {
        let images=sqlx::query_scalar::<_,i64>("SELECT count(*) FROM instamaps_v3.post_images WHERE post_id=$1").bind(id).fetch_one(&mut *tx).await?;
        if images==0{return Err(ApiError::bad("Published posts require at least one uploaded image"));}
    }
    sqlx::query("UPDATE instamaps_v3.posts SET title=coalesce($2,title),description=coalesce($3,description),category=coalesce($4,category),place_name=CASE WHEN $5 THEN $6 ELSE place_name END,tags=coalesce($7,tags),status=coalesce($8,status),location=CASE WHEN $9 THEN CASE WHEN $10::float8 IS NULL THEN NULL ELSE ST_SetSRID(ST_MakePoint($10,$11),4326) END ELSE location END,is_edited=true,updated_at=now() WHERE id=$1")
        .bind(id).bind(title).bind(description).bind(category).bind(place_set).bind(place).bind(tags).bind(status).bind(location_set).bind(lon).bind(lat).execute(&mut *tx).await?;
    enqueue(&mut tx,"post.updated",json!({"post_id":id})).await?;
    tx.commit().await?;
    Ok(Json(view_post(&s,id,owner).await?))
}
pub(crate) async fn remove(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<i64>)->Result<StatusCode>{
    let owner=auth::require_user(&s,&headers).await?;
    let mut tx=s.db.begin().await?;
    lock_owned(&mut tx,id,owner).await?;
    sqlx::query("DELETE FROM instamaps_v3.posts WHERE id=$1").bind(id).execute(&mut *tx).await?;
    enqueue(&mut tx,"post.deleted",json!({"post_id":id})).await?;
    tx.commit().await?;
    Ok(StatusCode::NO_CONTENT)
}

async fn lock_visible(tx:&mut Transaction<'_,Postgres>,id:i64,viewer:i64)->Result<()>{
    let found=sqlx::query_scalar::<_,i64>("SELECT p.id FROM instamaps_v3.posts p JOIN instamaps_v3.users u ON u.id=p.author_id AND u.is_active WHERE p.id=$1 AND (p.status='published' OR p.author_id=$2) FOR SHARE OF p")
        .bind(id).bind(viewer).fetch_optional(&mut **tx).await?;
    if found.is_none(){return Err(ApiError::missing());}
    Ok(())
}
async fn mutate_like(s:&AppState,headers:&HeaderMap,id:i64,like:bool)->Result<Json<Value>>{
    let user=auth::require_user(s,headers).await?;
    let mut tx=s.db.begin().await?;
    lock_visible(&mut tx,id,user).await?;
    if like {
        sqlx::query("INSERT INTO instamaps_v3.likes(post_id,user_id) VALUES($1,$2) ON CONFLICT DO NOTHING").bind(id).bind(user).execute(&mut *tx).await?;
    }else{
        sqlx::query("DELETE FROM instamaps_v3.likes WHERE post_id=$1 AND user_id=$2").bind(id).bind(user).execute(&mut *tx).await?;
    }
    let n=sqlx::query_scalar::<_,i64>("SELECT count(*) FROM instamaps_v3.likes WHERE post_id=$1").bind(id).fetch_one(&mut *tx).await?;
    tx.commit().await?;
    Ok(Json(json!({"likes_count":n,"liked_by_me":like})))
}
pub(crate) async fn like(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<i64>)->Result<Json<Value>>{mutate_like(&s,&headers,id,true).await}
pub(crate) async fn unlike(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<i64>)->Result<Json<Value>>{mutate_like(&s,&headers,id,false).await}
pub(crate) async fn comment(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<i64>,Json(body):Json<CommentInput>)->Result<(StatusCode,Json<Value>)>{
    let user=auth::require_user(&s,&headers).await?;
    let text=clean_text(&body.text,2000,true)?;
    let mut tx=s.db.begin().await?;
    lock_visible(&mut tx,id,user).await?;
    let res=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "WITH c AS (INSERT INTO instamaps_v3.comments(post_id,user_id,text) VALUES($1,$2,$3) RETURNING *) SELECT jsonb_build_object('id',c.id::text,'userId',c.user_id::text,'user',u.username,'text',c.text,'createdAt',c.created_at,'editedAt',c.edited_at) FROM c JOIN instamaps_v3.users u ON u.id=c.user_id")
        .bind(id).bind(user).bind(text).fetch_one(&mut *tx).await?;
    tx.commit().await?;
    Ok((StatusCode::CREATED,Json(res.0)))
}
pub(crate) async fn comments(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<i64>,Query(p):Query<Page>)->Result<Json<Value>>{
    let v=auth::viewer(&s,&headers).await?.unwrap_or(0);
    let (offset,limit)=page(p.offset,p.limit)?;
    let mut tx=s.db.begin().await?;
    lock_visible(&mut tx,id,v).await?;
    let res=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "SELECT jsonb_build_object('id',c.id::text,'userId',c.user_id::text,'user',u.username,'text',c.text,'createdAt',c.created_at,'editedAt',c.edited_at) FROM instamaps_v3.comments c JOIN instamaps_v3.users u ON u.id=c.user_id WHERE c.post_id=$1 ORDER BY c.created_at,c.id LIMIT $2 OFFSET $3")
        .bind(id).bind(limit).bind(offset).fetch_all(&mut *tx).await?;
    tx.commit().await?;
    Ok(Json(json!(res.into_iter().map(|j|j.0).collect::<Vec<_>>())))
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn bbox_validates_and_wraps(){
        assert_eq!(parse_bbox("170,-10,-170,10").unwrap(),[170.,-10.,-170.,10.]);
        assert!(parse_bbox("0,0,180,90").is_ok());
        assert!(parse_bbox("NaN,0,180,90").is_err());
        assert!(parse_bbox("0,5,4,0").is_err());
        assert!(parse_bbox("200,0,4,5").is_err());
    }
    #[test] fn publication_requires_a_valid_geotag(){
        assert!(require_publish_location(None,"published",true,false).is_err());
        assert!(require_publish_location(None,"published",true,true).is_ok());
        assert!(require_publish_location(Some("draft"),"published",false,false).is_err());
        assert!(require_publish_location(Some("draft"),"published",false,true).is_ok());
        assert!(require_publish_location(Some("archived"),"published",true,false).is_err());
        assert!(require_publish_location(Some("published"),"published",true,false).is_err());
        assert!(require_publish_location(Some("published"),"published",false,false).is_ok());
        assert!(require_publish_location(Some("published"),"archived",true,false).is_ok());
        assert!(require_publish_location(None,"draft",false,false).is_ok());
        let p=Point{kind:"Point".into(),coordinates:[0.,0.]};
        assert!(p.validate().is_ok());
        for coordinates in [[181.,0.],[0.,91.],[f64::NAN,0.]] {
            assert!(Point{kind:"Point".into(),coordinates}.validate().is_err());
        }
        assert!(Point{kind:"LineString".into(),coordinates:[0.,0.]}.validate().is_err());
    }
    #[test] fn following_filter_is_opt_in_and_composable(){
        let default:Filters=serde_urlencoded::from_str("").unwrap();
        assert!(!default.following);
        let false_scope:Filters=serde_urlencoded::from_str("following=false&limit=5").unwrap();
        assert!(!false_scope.following && false_scope.limit==Some(5));
        let personal:Filters=serde_urlencoded::from_str("following=true&title=forest&author_id=12&offset=2&limit=1&bbox=7,43,8,44&tags=nature").unwrap();
        assert!(personal.following);
        assert_eq!(personal.author_id,Some(12));
        assert_eq!(personal.offset,Some(2));
        assert_eq!(personal.bbox.as_deref(),Some("7,43,8,44"));
        assert_eq!(personal.tags.as_deref(),Some("nature"));
        assert!(serde_urlencoded::from_str::<Filters>("following=invalid").is_err());
    }
    #[test] fn tags_and_null_patch(){
        assert_eq!(clean_tags(vec!["#Forest".into(),"forest".into()]).unwrap(), vec!["Forest"]);
        assert_eq!(literal_pattern("50%_!"),"%50!%!_!!%");
        let p:UpdatePost=serde_json::from_str("{\"location\":null}").unwrap();
        assert!(matches!(p.location,Some(None)));
        let p:UpdatePost=serde_json::from_str("{}").unwrap();
        assert!(p.location.is_none());
    }
}
