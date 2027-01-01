use crate::AppState;
use axum::{
    extract::{MatchedPath,Request,State},
    http::{header,StatusCode},
    middleware::Next,
    response::{IntoResponse,Response},
};
use std::{collections::BTreeMap,fmt::Write,sync::Mutex,time::{Duration,Instant}};

const BUCKETS:[f64;10]=[0.005,0.01,0.025,0.05,0.1,0.25,0.5,1.0,2.5,5.0];
#[derive(Default)]
struct Histogram { count:u64, sum:f64, buckets:[u64;10] }
#[derive(Default)]
struct Data {
    requests:BTreeMap<(&'static str,String,u16),u64>,
    durations:BTreeMap<(&'static str,String),Histogram>,
}
#[derive(Default)]
pub(crate) struct Metrics { data:Mutex<Data> }
fn method_label(method:&axum::http::Method)->&'static str{
    match method.as_str(){"GET"=>"GET","POST"=>"POST","PATCH"=>"PATCH","PUT"=>"PUT","DELETE"=>"DELETE","OPTIONS"=>"OPTIONS","HEAD"=>"HEAD",_=>"OTHER"}
}
pub(crate) async fn observe(State(s):State<AppState>,req:Request,next:Next)->Response{
    let route=req.extensions().get::<MatchedPath>().map(|r|r.as_str().to_owned()).unwrap_or_else(||"unmatched".into());
    let method=method_label(req.method());
    let started=Instant::now();
    let result=next.run(req).await;
    if route!="/metrics" {
        let duration=started.elapsed().as_secs_f64();
        if let Ok(mut d)=s.metrics.data.lock(){
            *d.requests.entry((method,route.clone(),result.status().as_u16())).or_default()+=1;
            let h=d.durations.entry((method,route)).or_default();
            h.count+=1;h.sum+=duration;
            for (bucket,upper) in h.buckets.iter_mut().zip(BUCKETS){if duration<=upper{*bucket+=1;}}
        }
    }
    result
}
fn number(out:&mut String,name:&str,help:&str,ty:&str,v:impl std::fmt::Display){
    let _=writeln!(out,"# HELP {name} {help}\n# TYPE {name} {ty}\n{name} {v}");
}
pub(crate) async fn render(State(s):State<AppState>)->Response{
    let mut out=String::new();
    if let Ok(data)=s.metrics.data.lock(){
        let _=writeln!(out,"# HELP instamaps_http_requests_total Completed HTTP requests.\n# TYPE instamaps_http_requests_total counter");
        for ((method,route,status),value) in &data.requests{
            let _=writeln!(out,"instamaps_http_requests_total{{method=\"{method}\",route=\"{route}\",status=\"{status}\"}} {value}");
        }
        let _=writeln!(out,"# HELP instamaps_http_request_duration_seconds HTTP request duration.\n# TYPE instamaps_http_request_duration_seconds histogram");
        for ((method,route),h) in &data.durations{
            for (le,v) in BUCKETS.iter().zip(h.buckets){
                let _=writeln!(out,"instamaps_http_request_duration_seconds_bucket{{method=\"{method}\",route=\"{route}\",le=\"{le}\"}} {v}");
            }
            let _=writeln!(out,"instamaps_http_request_duration_seconds_bucket{{method=\"{method}\",route=\"{route}\",le=\"+Inf\"}} {}",h.count);
            let _=writeln!(out,"instamaps_http_request_duration_seconds_sum{{method=\"{method}\",route=\"{route}\"}} {}",h.sum);
            let _=writeln!(out,"instamaps_http_request_duration_seconds_count{{method=\"{method}\",route=\"{route}\"}} {}",h.count);
        }
    }
    number(&mut out,"instamaps_db_pool_connections","Current SQL pool connections.","gauge",s.db.size());
    number(&mut out,"instamaps_db_pool_idle_connections","Idle SQL pool connections.","gauge",s.db.num_idle());
    number(&mut out,"instamaps_media_slots_available","Available bounded media processing slots.","gauge",s.media_slots.available_permits());
    number(&mut out,"instamaps_password_slots_available","Available bounded password hashing slots.","gauge",s.password_slots.available_permits());
    s.cache.render_metrics(&mut out);
    let pending=tokio::time::timeout(Duration::from_secs(2),
      sqlx::query_scalar::<_,i64>("SELECT count(*) FROM public.instamaps_outbox WHERE published_at IS NULL").fetch_one(&s.db)).await;
    if let Ok(Ok(v))=pending{number(&mut out,"instamaps_outbox_pending","Events awaiting Kafka relay.","gauge",v);}
    out.push_str(&s.messaging.prometheus());
    (StatusCode::OK,[(header::CONTENT_TYPE,"text/plain; version=0.0.4; charset=utf-8"),(header::CACHE_CONTROL,"no-store")],out).into_response()
}
