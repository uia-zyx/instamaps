use crate::{auth,enqueue,ApiError,AppState,Result};
use axum::{
    body::Body,
    extract::{Multipart,Path,State},
    http::{header,HeaderMap,StatusCode},
    response::{IntoResponse,Response},
    Json,
};
use image::{codecs::jpeg::JpegEncoder,DynamicImage,GenericImageView,ImageFormat,ImageReader,Limits};
use serde_json::{json,Value};
use std::{io::{Cursor,Write},path::Path as FsPath};
use uuid::Uuid;

pub(crate) const MAX_UPLOAD:usize=16*1024*1024;
const MAX_INPUT_SIDE:u32=8192;
const MAX_INPUT_PIXELS:u64=24_000_000;
const MAX_FULL_SIDE:u32=4096;

#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub(crate) enum Variant { Full,Preview,Thumb }
impl Variant {
    fn suffix(self)->&'static str{
        match self {Self::Full=>".jpg",Self::Preview=>"-preview.jpg",Self::Thumb=>"-thumb.jpg"}
    }
}
pub(crate) fn parse_filename(filename:&str)->Option<(Uuid,Variant)> {
    let (stem,variant)=if let Some(s)=filename.strip_suffix("-thumb.jpg"){(s,Variant::Thumb)}
    else if let Some(s)=filename.strip_suffix("-preview.jpg"){(s,Variant::Preview)}
    else {(filename.strip_suffix(".jpg")?,Variant::Full)};
    let id=Uuid::parse_str(stem).ok()?;
    // Canonical names only, disallow separators, encoding, compact forms or paths.
    if stem!=id.to_string(){return None;}
    Some((id,variant))
}
fn name(id:Uuid,variant:Variant)->String{format!("{id}{}",variant.suffix())}
fn image_json(id:Uuid)->Value {
    json!({"id":id,"thumb_url":format!("/media/{}",name(id,Variant::Thumb)),
        "preview_url":format!("/media/{}",name(id,Variant::Preview)),"full_url":format!("/media/{}",name(id,Variant::Full))})
}
fn decode_photo(bytes:&[u8])->Result<DynamicImage>{
    let reader=ImageReader::new(Cursor::new(bytes)).with_guessed_format().map_err(|_| ApiError::bad("Invalid image"))?;
    let format=reader.format().ok_or(ApiError::bad("Unsupported image format"))?;
    if !matches!(format,ImageFormat::Jpeg|ImageFormat::Png|ImageFormat::WebP){return Err(ApiError::bad("Only JPEG, PNG and WebP are supported"));}
    let (width,height)=reader.into_dimensions().map_err(|_|ApiError::bad("Invalid image dimensions"))?;
    if width==0 || height==0 || width>MAX_INPUT_SIDE || height>MAX_INPUT_SIDE || u64::from(width)*u64::from(height)>MAX_INPUT_PIXELS{
        return Err(ApiError::bad("Image exceeds dimension/pixel limits"));
    }
    let mut reader=ImageReader::with_format(Cursor::new(bytes),format);
    let mut limits=Limits::default();
    limits.max_image_width=Some(MAX_INPUT_SIDE);
    limits.max_image_height=Some(MAX_INPUT_SIDE);
    limits.max_alloc=Some(192*1024*1024);
    reader.limits(limits);
    reader.decode().map_err(|_|ApiError::bad("Image decoding failed"))
}
fn encode_jpg(img:&DynamicImage,side:u32,quality:u8)->Result<(Vec<u8>,u32,u32)>{
    // Do not upscale. Re-encode pixels only, never original bytes or EXIF/GPS metadata.
    let scaled=if img.width()>side || img.height()>side {img.resize(side,side,image::imageops::FilterType::Lanczos3)} else {img.clone()};
    let rgb=scaled.to_rgb8();
    let (w,h)=rgb.dimensions();
    let mut buf=Vec::new();
    JpegEncoder::new_with_quality(&mut buf,quality).encode_image(&rgb).map_err(|_|ApiError::internal())?;
    Ok((buf,w,h))
}
fn file_write(path:&FsPath,bytes:&[u8])->std::io::Result<()>{
    let mut file=std::fs::OpenOptions::new().create_new(true).write(true).open(path)?;
    if let Err(e)=file.write_all(bytes).and_then(|_|file.sync_all()) {
        drop(file);
        let _=std::fs::remove_file(path);
        return Err(e);
    }
    Ok(())
}
fn cleanup(dir:&FsPath,id:Uuid){
    for v in [Variant::Full,Variant::Preview,Variant::Thumb]{let _=std::fs::remove_file(dir.join(name(id,v)));}
}
fn persist_photo(dir:&FsPath,id:Uuid,bytes:&[u8])->Result<(i32,i32)> {
    let image=decode_photo(bytes)?;
    let mut created=Vec::new();
    let mut dimensions=(0,0);
    for (v,side,quality) in [(Variant::Full,MAX_FULL_SIDE,89),(Variant::Preview,1280,84),(Variant::Thumb,400,80)] {
        let result=encode_jpg(&image,side,quality).and_then(|(encoded,w,h)|{
            let path=dir.join(name(id,v));
            file_write(&path,&encoded).map_err(|_|ApiError::internal())?;
            if v==Variant::Full {dimensions=(w as i32,h as i32);}
            created.push(path);
            Ok(())
        });
        if let Err(e)=result {
            for path in created { let _=std::fs::remove_file(path); }
            return Err(e);
        }
    }
    Ok(dimensions)
}
pub(crate) async fn upload(State(s):State<AppState>,headers:HeaderMap,mut multipart:Multipart)->Result<(StatusCode,Json<Value>)>{
    let owner=auth::require_user(&s,&headers).await?;
    let permit=s.media_slots.clone().try_acquire_owned().map_err(|_|ApiError::busy())?;
    let mut file=None;
    while let Some(mut field)=multipart.next_field().await.map_err(|_|ApiError::bad("Invalid multipart upload"))? {
        if field.name()!=Some("file"){continue;}
        if file.is_some(){return Err(ApiError::bad("Only one file per upload"));}
        let mut bytes=Vec::new();
        while let Some(chunk)=field.chunk().await.map_err(|_|ApiError::bad("Invalid multipart data"))? {
            if bytes.len().saturating_add(chunk.len())>MAX_UPLOAD{return Err(ApiError(StatusCode::PAYLOAD_TOO_LARGE,"Image exceeds upload size limit"));}
            bytes.extend_from_slice(&chunk);
        }
        file=Some(bytes);
    }
    let bytes=file.ok_or(ApiError::bad("Multipart field 'file' required"))?;
    let id=Uuid::new_v4();
    let dir=s.media_dir.clone();
    let (width,height)=tokio::task::spawn_blocking(move||{
        let _permit=permit;
        persist_photo(&dir,id,&bytes)
    }).await.map_err(|_|ApiError::internal())??;
    // Files are unreachable until database commit. Insert ownership and event in one transaction.
    let prepared:Result<_> = async {
        let mut tx=s.db.begin().await?;
        let relative=name(id,Variant::Full);
        sqlx::query("INSERT INTO instamaps_v3.media(id,owner_id,relative_path,width,height) VALUES($1,$2,$3,$4,$5)")
            .bind(id).bind(owner).bind(&relative).bind(width).bind(height).execute(&mut *tx).await?;
        enqueue(&mut tx,"media.uploaded",json!({"media_id":id,"relative_path":relative})).await?;
        Ok(tx)
    }.await;
    let tx=match prepared{Ok(tx)=>tx,Err(e)=>{
        let dir=s.media_dir.clone();
        let _=tokio::task::spawn_blocking(move||cleanup(&dir,id)).await;
        return Err(e);
    }};
    // An ambiguous commit error can mean the server committed successfully.
    // Leave inaccessible orphan bytes for reconciliation instead of deleting a live asset.
    tx.commit().await?;
    Ok((StatusCode::CREATED,Json(image_json(id))))
}
pub(crate) async fn serve(State(s):State<AppState>,headers:HeaderMap,Path(filename):Path<String>)->Result<Response>{
    let (id,variant)=parse_filename(&filename).ok_or_else(ApiError::missing)?;
    let viewer=auth::viewer(&s,&headers).await?.unwrap_or(0);
    let public_or_owner=sqlx::query_scalar::<_,bool>(
        "SELECT EXISTS(SELECT 1 FROM instamaps_v3.media m JOIN instamaps_v3.users u ON u.id=m.owner_id AND u.is_active
           WHERE m.id=$1 AND (m.owner_id=$2 OR ($3 AND u.avatar_url=('/media/' || m.id || '-thumb.jpg'))
             OR EXISTS(SELECT 1 FROM instamaps_v3.post_images pi JOIN instamaps_v3.posts p ON p.id=pi.post_id
                JOIN instamaps_v3.users pu ON pu.id=p.author_id AND pu.is_active
                WHERE pi.media_id=m.id AND p.status='published')))")
        .bind(id).bind(viewer).bind(variant==Variant::Thumb).fetch_one(&s.db).await?;
    if !public_or_owner{return Err(ApiError::missing());}
    let path=s.media_dir.join(name(id,variant));
    let file=tokio::fs::File::open(path).await.map_err(|_|ApiError::missing())?;
    let meta=file.metadata().await.map_err(|_|ApiError::missing())?;
    if !meta.is_file(){return Err(ApiError::missing());}
    // Prevent cached private media from surviving an unpublish/delete.
    let body=Body::from_stream(tokio_util::io::ReaderStream::new(file));
    Ok((StatusCode::OK,[(header::CONTENT_TYPE,"image/jpeg".to_string()),
        (header::CACHE_CONTROL,"private, no-store".to_string()),(header::CONTENT_LENGTH,meta.len().to_string())],body).into_response())
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn canonical_names_only(){
        let id=Uuid::new_v4();
        assert_eq!(parse_filename(&name(id,Variant::Thumb)),Some((id,Variant::Thumb)));
        assert!(parse_filename(&format!("../{id}.jpg")).is_none());
        assert!(parse_filename(&format!("{id}.png")).is_none());
        assert!(parse_filename("secret.env").is_none());
    }
    #[test]fn image_roundtrip(){
        let img=DynamicImage::new_rgb8(32,16);
        let (bytes,w,h)=encode_jpg(&img,400,80).unwrap();
        assert_eq!((w,h),(32,16));
        assert_eq!(decode_photo(&bytes).unwrap().dimensions(),(32,16));
        assert!(decode_photo(b"not an image").is_err());
    }
}
