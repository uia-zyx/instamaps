// Public discovery; SQL bind parameters only. No raw search terms in routes, logs or metrics.
// Query ranking deliberately lexical (weighted bilingual dictionaries + literal + trigram), not AI.
use crate::{auth, ApiError, AppState, Result};
use axum::{extract::State, http::HeaderMap, Json};
use chrono::NaiveDate;
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::{Postgres, QueryBuilder};

#[derive(Clone, Copy, PartialEq, Deserialize, Debug, Default)]
#[serde(rename_all="lowercase")]
enum Kind { #[default] Posts, Users, Albums }
impl Kind { fn name(self)->&'static str { match self { Self::Posts=>"posts",Self::Users=>"users",Self::Albums=>"albums" } } }
#[derive(Clone, Copy, PartialEq, Deserialize, Debug, Default)]
#[serde(rename_all="lowercase")]
enum Sort { #[default] Relevance, Recent }
#[derive(Clone, Copy, PartialEq, Deserialize, Debug)]
#[serde(rename_all="lowercase")]
enum Media { Image, Video }
impl Media { fn name(self)->&'static str{match self{Self::Image=>"image",Self::Video=>"video"}} }
#[derive(Default, Deserialize)]
#[serde(default,deny_unknown_fields)]
pub(crate) struct SearchInput {
    q:String,
    #[serde(rename="type")] kind:Kind,
    media:Option<Media>,
    sort:Sort,
    limit:Option<i64>,
    offset:Option<i64>,
    tags:Vec<String>,
    bbox:Option<[f64;4]>,
    from:Option<String>,
    to:Option<String>,
    category:Option<String>,
}
struct Validated {
    q:String,pattern:String,typo:bool,kind:Kind,sort:Sort,limit:i64,offset:i64,
    media:Option<Media>,tags:Vec<String>,bbox:Option<[f64;4]>,
    from:Option<NaiveDate>,to:Option<NaiveDate>,category:Option<String>,
}
fn normalize(input:&str,cap:usize)->Result<String>{
    if input.chars().count()>cap||input.chars().any(|c|c.is_control()&&!c.is_whitespace()){
        return Err(ApiError::bad("Invalid search text length or characters"));
    }
    Ok(input.split_whitespace().collect::<Vec<_>>().join(" ").to_lowercase())
}
fn literal(q:&str)->String{format!("%{}%",q.replace('!',"!!").replace('%',"!%").replace('_',"!_"))}
fn date(raw:Option<String>)->Result<Option<NaiveDate>>{
    raw.map(|s|{
        if s.len()!=10{return Err(ApiError::bad("Date must use YYYY-MM-DD"))}
        let parsed=NaiveDate::parse_from_str(&s,"%Y-%m-%d").map_err(|_|ApiError::bad("Date must use YYYY-MM-DD"))?;
        if !(NaiveDate::from_ymd_opt(1900,1,1).unwrap()..=NaiveDate::from_ymd_opt(2200,12,31).unwrap()).contains(&parsed){
            return Err(ApiError::bad("Date outside supported range"));
        }
        Ok(parsed)
    }).transpose()
}
fn validate(x:SearchInput)->Result<Validated>{
    let q=normalize(&x.q,160)?;
    let (limit,offset)=(x.limit.unwrap_or(20),x.offset.unwrap_or(0));
    if !(1..=50).contains(&limit)||!(0..=2000).contains(&offset){
        return Err(ApiError::bad("Search pagination: limit 1–50, offset 0–2000"));
    }
    if x.kind!=Kind::Posts&&(x.media.is_some()||!x.tags.is_empty()||x.bbox.is_some()||x.from.is_some()||x.to.is_some()||x.category.is_some()){
        return Err(ApiError::bad("Media, tags, area, date and category apply only to posts"));
    }
    if x.tags.len()>10{return Err(ApiError::bad("Search accepts at most ten tags"));}
    // Existing generated tags_ci lowercases tags but preserves their internal whitespace.
    let mut tags=Vec::new();
    for raw in x.tags{
        let t=raw.trim().trim_start_matches('#');
        if t.is_empty()||t.chars().count()>50||t.chars().any(char::is_control){return Err(ApiError::bad("Invalid search tag"));}
        tags.push(t.to_lowercase());
    }
    tags.sort_unstable();tags.dedup();
    if let Some([w,s,e,n])=x.bbox{
        if !(-180.0..=180.0).contains(&w)||!(-180.0..=180.0).contains(&e)||!(-90.0..=90.0).contains(&s)||!(-90.0..=90.0).contains(&n)||w==e||s>=n{
            return Err(ApiError::bad("Invalid WGS84 bbox"));
        }
    }
    let from=date(x.from)?;let to=date(x.to)?;
    if from.zip(to).is_some_and(|(a,b)|a>b){return Err(ApiError::bad("Date range is reversed"));}
    let category=x.category.map(|s|normalize(&s,100)).transpose()?.filter(|s|!s.is_empty());
    let typo=q.split_whitespace().any(|term|term.chars().filter(|c|c.is_alphanumeric()).count()>=4)&&q.chars().count()<=80;
    Ok(Validated{pattern:literal(&q),q,typo,kind:x.kind,sort:x.sort,limit,offset,media:x.media,tags,bbox:x.bbox,from,to,category})
}
fn build(v:&Validated,viewer:i64)->QueryBuilder<'static,Postgres>{
    // QueryBuilder inserts only constants or binds. The same MVCC snapshot provides
    // both exact total and the limited page; rich objects are produced for that page only.
    let mut qb=QueryBuilder::new("WITH terms AS (SELECT ");
    qb.push_bind(v.q.clone()).push("::text AS term,");
    qb.push_bind(v.pattern.clone()).push("::text AS pattern,");
    qb.push_bind(v.typo).push("::boolean AS typo), language AS (SELECT term,pattern,typo,       (plainto_tsquery('pg_catalog.russian'::regconfig,term) || plainto_tsquery('pg_catalog.english'::regconfig,term)) AS ts FROM terms), matched AS MATERIALIZED (");
    let (table,source,name,body)=match v.kind{
        Kind::Posts=>("instamaps_v3.posts"," FROM instamaps_v3.posts p JOIN instamaps_v3.users u ON u.id=p.author_id CROSS JOIN language q WHERE p.status='published' AND u.is_active","p.title","p.search_text"),
        Kind::Users=>("instamaps_v3.users"," FROM instamaps_v3.users p CROSS JOIN language q WHERE p.is_active","p.username","(lower(p.username) || ' ' || lower(p.bio))"),
        Kind::Albums=>("instamaps_v3.albums"," FROM instamaps_v3.albums p JOIN instamaps_v3.users u ON u.id=p.owner_id CROSS JOIN language q WHERE p.visibility='public' AND u.is_active","p.title","(lower(p.title) || ' ' || lower(p.description))"),
    };
    qb.push("SELECT p.id,p.created_at,CASE WHEN q.term='' THEN 0::double precision ELSE ");
    // exact title > title/place/category/tag literal > weighted lexical rank >
    // description literal > typo. The relevance score does not use likes or private viewer data.
    qb.push("CASE WHEN lower(").push(name).push(")=q.term THEN 100.0 ELSE 0.0 END +       CASE WHEN lower(").push(name).push(") LIKE q.pattern ESCAPE '!' THEN 15.0 ELSE 0.0 END +       CASE WHEN p.discovery_lookup LIKE q.pattern ESCAPE '!' THEN 6.0 ELSE 0.0 END +       CASE WHEN p.discovery_vector @@ q.ts THEN 3.0+12.0*ts_rank_cd(p.discovery_vector,q.ts,32) ELSE 0.0 END +       CASE WHEN ").push(body).push(" LIKE q.pattern ESCAPE '!' THEN 1.0 ELSE 0.0 END +       CASE WHEN q.typo AND p.discovery_lookup %> q.term THEN word_similarity(q.term,p.discovery_lookup) ELSE 0.0 END END::double precision AS rank").push(source);
    // Empty search is browsing, punctuation-only searches still work as literal strings.
    if !v.q.is_empty(){
        qb.push(" AND (p.discovery_vector @@ q.ts OR p.discovery_lookup LIKE q.pattern ESCAPE '!'");
        // Posts already have a legacy full-document trigram index. For users/albums,
        // body text contributes via the weighted GIN vector, avoiding an unindexed
        // full-table substring alternative in the candidate predicate.
        if v.kind==Kind::Posts{qb.push(" OR ").push(body).push(" LIKE q.pattern ESCAPE '!'");}
        if v.typo{qb.push(" OR p.discovery_lookup %> q.term");}
        qb.push(")");
    }
    if v.kind==Kind::Posts{
        if let Some(m)=v.media{
            qb.push(" AND EXISTS (SELECT 1 FROM instamaps_v3.post_images pi JOIN instamaps_v3.media m ON m.id=pi.media_id WHERE pi.post_id=p.id AND m.kind=")
                .push_bind(m.name()).push(")");
        }
        if !v.tags.is_empty(){qb.push(" AND p.tags_ci @> ").push_bind(v.tags.clone());}
        if let Some(ref cat)=v.category{qb.push(" AND lower(p.category)=").push_bind(cat.clone());}
        if let Some(from)=v.from{qb.push(" AND p.created_at >= (").push_bind(from).push("::date::timestamp AT TIME ZONE 'UTC')");}
        if let Some(to)=v.to{qb.push(" AND p.created_at < ((").push_bind(to).push("::date+1)::timestamp AT TIME ZONE 'UTC')");}
        if let Some([w,s,e,n])=v.bbox{
            qb.push(" AND (ST_Intersects(p.location,ST_MakeEnvelope(").push_bind(w).push(",").push_bind(s).push(",").push_bind(if w>e{180.0}else{e}).push(",").push_bind(n).push(",4326))");
            if w>e{qb.push(" OR ST_Intersects(p.location,ST_MakeEnvelope(-180,").push_bind(s).push(",").push_bind(e).push(",").push_bind(n).push(",4326))");}
            qb.push(")");
        }
    }
    let order=if v.sort==Sort::Relevance&&!v.q.is_empty(){"rank DESC, created_at DESC,id DESC"}else{"created_at DESC,id DESC"};
    qb.push("), page AS MATERIALIZED (SELECT id,rank,created_at FROM matched ORDER BY ").push(order)
        .push(" LIMIT ").push_bind(v.limit).push(" OFFSET ").push_bind(v.offset)
        .push(") SELECT (SELECT count(*) FROM matched) AS total_count,coalesce((SELECT jsonb_agg(result ORDER BY ");
    // Qualify ordering explicitly; both selected row and joined entity have id/created_at.
    qb.push(if v.sort==Sort::Relevance&&!v.q.is_empty(){"p.rank DESC,p.created_at DESC,p.id DESC"}else{"p.created_at DESC,p.id DESC"})
      .push(") FROM (SELECT p.id,p.rank,p.created_at,");
    match v.kind{
        Kind::Posts=>{qb.push("instamaps_v3.post_json(p.id,").push_bind(viewer).push(") AS result FROM page p");},
        Kind::Users=>{qb.push("jsonb_build_object('id',entity.id,'username',entity.username,'bio',entity.bio,'avatar_url',entity.avatar_url) AS result FROM page p JOIN ").push(table).push(" entity ON entity.id=p.id");},
        Kind::Albums=>{qb.push("instamaps_v3.album_json(entity,0::bigint) AS result FROM page p JOIN ").push(table).push(" entity ON entity.id=p.id");},
    }
    qb.push(") p),'[]'::jsonb) AS results");
    qb
}
pub(crate) async fn search(State(s):State<AppState>,headers:HeaderMap,Json(input):Json<SearchInput>)->Result<Json<Value>>{
    let v=validate(input)?;
    let viewer=auth::viewer(&s,&headers).await?.unwrap_or(0);
    // Search is read-only, no query persistence. Short DB budget avoids expensive public
    // broad searches occupying the pool indefinitely; PostgreSQL enforces statement_timeout.
    let mut tx=s.db.begin().await?;
    sqlx::query("SET TRANSACTION READ ONLY").execute(&mut *tx).await?;
    sqlx::query("SET LOCAL statement_timeout='5s'").execute(&mut *tx).await?;
    sqlx::query("SET LOCAL pg_trgm.word_similarity_threshold=0.45").execute(&mut *tx).await?;
    let mut sql=build(&v,viewer);
    let (total_count,results):(i64,sqlx::types::Json<Value>)=sql.build_query_as().fetch_one(&mut *tx).await?;
    tx.commit().await?;
    Ok(Json(json!({"type":v.kind.name(),"results":results.0,"total_count":total_count,"has_more":v.offset+v.limit<total_count})))
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn literal_and_validation(){
        assert_eq!(literal("100%_!"),"%100!%!_!!%");
        let v=validate(SearchInput{q:"  ОзёРА\tLake  ".into(),..Default::default()}).unwrap();
        assert_eq!(v.q,"озёра lake");assert!(v.typo);
        assert!(validate(SearchInput{limit:Some(51),..Default::default()}).is_err());
        assert!(validate(SearchInput{kind:Kind::Users,media:Some(Media::Video),..Default::default()}).is_err());
        assert!(validate(SearchInput{q:"x".repeat(161),..Default::default()}).is_err());
        assert!(validate(SearchInput{from:Some("2027-01-02".into()),to:Some("2027-01-01".into()),..Default::default()}).is_err());
        assert!(validate(SearchInput{bbox:Some([170.,-5.,-170.,5.]),..Default::default()}).is_ok());
        assert!(validate(SearchInput{bbox:Some([0.,-5.,0.,5.]),..Default::default()}).is_err());
    }
    #[test] fn sql_cannot_interpolate_query_or_sort(){
        let v=validate(SearchInput{q:"'; DROP TABLE users; --".into(),..Default::default()}).unwrap();
        let qb=build(&v,0);let sql=qb.sql();
        assert!(!sql.contains("DROP TABLE"));
        assert!(sql.contains("p.status='published' AND u.is_active"));
        assert!(sql.contains("ORDER BY rank DESC, created_at DESC,id DESC"));
        assert!(sql.contains("post_json"));
    }
}
