//! Optional, exact CORS for bundled Capacitor clients. This never authorizes
//! requests: bearer authentication and all per-resource ACLs remain required.
use axum::{
    extract::Request,
    http::{header, HeaderMap, HeaderValue, Method, StatusCode},
    middleware::Next,
    response::{IntoResponse,Response},
};

const ORIGINS:[&str;2]=["https://localhost","capacitor://localhost"];
const METHODS:&str="GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS";
const HEADERS:&str="authorization, content-type, range, if-range, if-none-match, if-modified-since, x-request-id";
const EXPOSE:&str="content-length, content-range, accept-ranges, etag, x-request-id";

pub(crate) fn enabled()->bool { std::env::var("INSTAMAPS_NATIVE_CLIENTS").as_deref()==Ok("1") }
pub(crate) fn origin(headers:&HeaderMap,allow:bool)->Option<HeaderValue>{
    if !allow || headers.get_all(header::ORIGIN).iter().count()!=1{return None;}
    let v=headers.get(header::ORIGIN)?;
    let value=v.to_str().ok()?;
    ORIGINS.contains(&value).then(||v.clone())
}
fn allowed_path(path:&str)->bool{
    path.starts_with("/api/v1/")||path.starts_with("/media/")||matches!(path,"/health/live"|"/health/ready")
}
fn allowed_preflight(headers:&HeaderMap)->bool{
    if headers.get_all(header::ACCESS_CONTROL_REQUEST_METHOD).iter().count()!=1{return false;}
    let Some(method)=headers.get(header::ACCESS_CONTROL_REQUEST_METHOD).and_then(|v|v.to_str().ok()) else{return false;};
    if !METHODS.split(", ").any(|m|m==method){return false;}
    if headers.get_all(header::ACCESS_CONTROL_REQUEST_HEADERS).iter().count()>1{return false;}
    let Some(requested)=headers.get(header::ACCESS_CONTROL_REQUEST_HEADERS) else{return true;};
    requested.to_str().ok().is_some_and(|s|s.split(',').all(|name|{
        let name=name.trim();
        !name.is_empty()&&HEADERS.split(", ").any(|h|h.eq_ignore_ascii_case(name))
    }))
}
pub(crate) async fn cors(req:Request,next:Next)->Response{
    if !enabled()||!allowed_path(req.uri().path()){return next.run(req).await;}
    let allowed=origin(req.headers(),true);
    let preflight=req.method()==Method::OPTIONS&&req.headers().contains_key(header::ACCESS_CONTROL_REQUEST_METHOD);
    let mut res=if preflight&&allowed.is_some(){
        if allowed_preflight(req.headers()){StatusCode::NO_CONTENT.into_response()}
        else{return (StatusCode::FORBIDDEN,[(header::CACHE_CONTROL,"no-store")]).into_response();}
    }else{next.run(req).await};
    let h=res.headers_mut();
    h.append(header::VARY,HeaderValue::from_static("Origin"));
    if let Some(origin)=allowed{
        h.insert(header::ACCESS_CONTROL_ALLOW_ORIGIN,origin);
        h.insert(header::ACCESS_CONTROL_EXPOSE_HEADERS,HeaderValue::from_static(EXPOSE));
        if preflight {
            h.insert(header::ACCESS_CONTROL_ALLOW_METHODS,HeaderValue::from_static(METHODS));
            h.insert(header::ACCESS_CONTROL_ALLOW_HEADERS,HeaderValue::from_static(HEADERS));
            h.insert(header::ACCESS_CONTROL_MAX_AGE,HeaderValue::from_static("600"));
            h.insert(header::CACHE_CONTROL,HeaderValue::from_static("no-store"));
            h.append(header::VARY,HeaderValue::from_static("Access-Control-Request-Method, Access-Control-Request-Headers"));
        }
    }
    res
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn exact_bundled_origins_only_when_enabled(){
        let mut h=HeaderMap::new();
        for v in ORIGINS{
            h.insert(header::ORIGIN,v.parse().unwrap());
            assert!(origin(&h,true).is_some());
            assert!(origin(&h,false).is_none());
        }
        for v in ["null","http://localhost","https://localhost:3000","https://localhost.evil.test","capacitor://localhost/"]{
            h.insert(header::ORIGIN,v.parse().unwrap());
            assert!(origin(&h,true).is_none());
        }
        h.insert(header::ORIGIN,"https://localhost".parse().unwrap());
        h.append(header::ORIGIN,"https://evil.test".parse().unwrap());
        assert!(origin(&h,true).is_none());
        assert!(!allowed_path("/metrics"));
    }
    #[test]fn preflight_accepts_only_expected_methods_headers(){
        let mut h=HeaderMap::new();
        h.insert(header::ACCESS_CONTROL_REQUEST_METHOD,"POST".parse().unwrap());
        h.insert(header::ACCESS_CONTROL_REQUEST_HEADERS,"Authorization, Content-Type".parse().unwrap());
        assert!(allowed_preflight(&h));
        h.insert(header::ACCESS_CONTROL_REQUEST_HEADERS,"Authorization, X-Forwarded-Proto".parse().unwrap());
        assert!(!allowed_preflight(&h));
        h.remove(header::ACCESS_CONTROL_REQUEST_HEADERS);
        h.insert(header::ACCESS_CONTROL_REQUEST_METHOD,"TRACE".parse().unwrap());
        assert!(!allowed_preflight(&h));
    }
}
