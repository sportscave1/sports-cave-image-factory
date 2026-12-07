(function(){
'use strict';
if(window.__scWallPreviewInstalled)return;window.__scWallPreviewInstalled=true;
var api=window.SportsCaveWallArtwork,h=api.helpers,renderProductArtwork=api.render;
var ROOT_SELECTOR='[data-sc-wall-root]';
var clamp=h.clamp;
var clean=h.clean;
var makeId=h.makeId;
var browserSessionId=h.browserSessionId;
var frameName=h.frameName;
var parseSizeInfo=h.parseSizeInfo;
var formatSize=h.formatSize;
var currentFrameFromPicker=h.currentFrameFromPicker;
var currentSizeFromPicker=h.currentSizeFromPicker;
var currentUnitFromPicker=h.currentUnitFromPicker;
var productPickerFor=h.productPickerFor;
var loadImage=h.loadImage;
function init(root){
if(!root||root.scWallOpen||!root.querySelector('[data-sc-wall-overlay]'))return;
var detach=[];function listen(target,type,handler,options){if(!target)return;target.addEventListener(type,handler,options);detach.push(function(){target.removeEventListener(type,handler,options);});}
var overlay=root.querySelector('[data-sc-wall-overlay]');



var closeButton=root.querySelector('[data-sc-wall-close]');

var cameraButton=root.querySelector('[data-sc-wall-camera]');
var uploadButton=root.querySelector('[data-sc-wall-upload]');
var cameraInput=root.querySelector('[data-sc-wall-camera-input]');
var uploadInput=root.querySelector('[data-sc-wall-upload-input]');
var liveCamera=root.querySelector('[data-sc-wall-live-camera]');
var cameraShell=liveCamera?liveCamera.querySelector('.sc-wall-v1__camera-shell'):null;
var cameraVideo=root.querySelector('[data-sc-wall-camera-video]');
var cameraHint=root.querySelector('[data-sc-wall-camera-hint]');
var cameraCapture=root.querySelector('[data-sc-wall-camera-capture]');
var cameraLibrary=root.querySelector('[data-sc-wall-camera-library]');

var deviceNote=root.querySelector('[data-sc-wall-device-note]');
var intro=root.querySelector('[data-sc-wall-intro]');
var editor=root.querySelector('[data-sc-wall-editor]');
var stage=root.querySelector('[data-sc-wall-stage]');

var roomImage=root.querySelector('[data-sc-wall-room]');
var artCanvas=root.querySelector('[data-sc-wall-art]');
var artError=root.querySelector('[data-sc-wall-art-error]');
var artRetry=root.querySelector('[data-sc-wall-art-retry]');
var artFx=root.querySelector('[data-sc-wall-art-fx]');
var roomLight=root.querySelector('[data-sc-wall-room-light]');
var roomAnalysis=null,artEffectsFrame=0;





















var footer=root.querySelector('[data-sc-wall-footer]');
var cartActions=root.querySelector('[data-sc-wall-cart-actions]');
var stickySecure=root.querySelector('[data-sc-wall-sticky-secure]');
var stickyCartLabel=root.querySelector('[data-sc-wall-cart-label]');
var stickyCartError=root.querySelector('[data-sc-wall-cart-error]');
var cartBusy=false,cartAddedUntil=0,cartSuccessTimer=0;
var resizeHandle=root.querySelector('[data-sc-wall-resize]');
var sizeEstimate=root.querySelector('[data-sc-wall-estimate]');
var sizeOptions=root.querySelector('.sc-wall-v1__sizes');
var scaleButton=root.querySelector('[data-sc-wall-set-scale]');
var scaleTitle=root.querySelector('[data-sc-wall-scale-title]');
var measureTools=root.querySelector('[data-sc-wall-scale-help]');
var measureStatus=root.querySelector('[data-sc-wall-scale-status]');
var measureHint=root.querySelector('[data-sc-wall-scale-copy]');
var measureEntry=root.querySelector('[data-sc-wall-scale-entry]');
var measureDistance=root.querySelector('[data-sc-wall-reference-measurement]');
var measureUnit=root.querySelector('[data-sc-wall-unit-select]');
var measureUnitLabel=root.querySelector('[data-sc-wall-measurement-unit]');
var measureError=root.querySelector('[data-sc-wall-flow-error]');
var skipScale=root.querySelector('[data-sc-wall-skip-scale]');
var cancelScale=root.querySelector('[data-sc-wall-scale-cancel]');
var tapDemo=root.querySelector('[data-sc-wall-tap-demo]');
var pointAEl=root.querySelector('[data-sc-wall-point-a]');
var pointBEl=root.querySelector('[data-sc-wall-point-b]');
var measureLine=root.querySelector('[data-sc-wall-measure-line]');
var customSize=null,resizeGesture=null,calibration=null,measurement=null;








var sizeButtons=Array.prototype.slice.call(root.querySelectorAll('[data-sc-wall-size-option]'));
























var saveWrap=root.querySelector('[data-sc-wall-save-wrap]'),saveButton=root.querySelector('[data-sc-wall-save]'),sharePreviewButton=root.querySelector('[data-sc-wall-share-preview]');
var downloadGate=root.querySelector('[data-sc-wall-download-gate]'),downloadName=root.querySelector('[data-sc-wall-download-name]'),downloadEmail=root.querySelector('[data-sc-wall-download-email]'),downloadConsent=root.querySelector('[data-sc-wall-download-consent]'),downloadError=root.querySelector('[data-sc-wall-download-error]'),downloadConfirm=root.querySelector('[data-sc-wall-download-confirm]');
var marketingForm=root.querySelector('[data-sc-wall-marketing-form]');
var sharePreviewLabel=null,dialogSession=0;

var productData={options:[],variants:[]};
var productDataNode=root.querySelector('[data-sc-wall-product-data]');
if(productDataNode){try{productData=JSON.parse(productDataNode.textContent||'{}')||productData;}catch(error){}}
var PRODUCT_OPTS=Array.isArray(productData.options)?productData.options:[];
var VARIANTS=Array.isArray(productData.variants)?productData.variants:[];


var context=artCanvas.getContext('2d');

var objectUrl='';
var assetRevision=0,assetPromise=null,saveTail=Promise.resolve();
var savedBlob=null;
var savedFile=null;
var savedBodyOverflow='';
var savedHtmlOverflow='';
var overlayHomeParent=overlay.parentNode;
var overlayHomeNext=overlay.nextSibling;
var logoUrl=root.getAttribute('data-logo-url')||'';
var cameraStream=null;var cameraRequestGeneration=0;
var cameraTrack=null;
var cameraImageCapture=null;
var cameraCaptureBusy=false;
var cameraHintTimer=0;
var captureFreezeCanvas=null;
var cameraCaptureSeq=0;
var cameraZoomValue=1;
var cameraZoomMin=1;
var cameraZoomMax=3;
var cameraNativeZoom=false;
var cameraPinchStartDistance=0;
var cameraPinchStartZoom=1;
var cameraPendingZoom=1;
var cameraZoomRaf=0;

var cameraArtworkPrimePromise=null;
var photoLoadSeq=0;
var lastActiveElement=null;

var confirmTimer=0,lastArchiveBlob=null;var sessionId=browserSessionId();var state={frame:currentFrameFromPicker(root),unit:currentUnitFromPicker(root)||(root.getAttribute('data-unit')==='in'?'in':'cm'),sizeRaw:'',sizeInfo:null,photoReady:false,centerX:50,centerY:44,artWidthPercent:42,dragging:false,dragPointerId:null,dragStartX:0,dragStartY:0,dragStartCenterX:50,dragStartCenterY:44,pageScrollX:0,pageScrollY:0,isMobileCamera:false,previewChipDismissed:false,upsizeCueArmed:false,upsizeCueConsumed:false,upsizeCueTargetRaw:'',clientPreviewId:makeId('preview'),previewId:'',shareUrl:'',storageSaved:false,storageAccepted:false,archiveStatus:'',confirmed:false,confirming:false,confirmPromptReady:false,hasDraggedPlacement:false,startedAt:new Date().toISOString()};


var DOWNLOAD_IDENTITY_KEY='sc_wall_preview_download_identity_v1',artworkRenderRevision=0;
function sourceUrlFor(frame){return root.getAttribute('data-'+(frame==='unframed'?'black':frame)+'-url')||root.getAttribute('data-black-url')||'';}
function loggedInIdentity(){var email=String(root.getAttribute('data-customer-email')||'').trim().toLowerCase();var name=String(root.getAttribute('data-customer-name')||'').trim();var customerId=String(root.getAttribute('data-customer-id')||'').trim();if(!email&&!customerId) return null;return {email:email,name:name,shopifyCustomerId:customerId,source:'logged_in'};}
function validIdentityEmail(value){return /^[^\s@\/\\]+@[^\s@\/\\]+\.[^\s@\/\\]+$/.test(String(value||'').trim());}
function sessionDownloadIdentity(){try{var raw=window.sessionStorage.getItem(DOWNLOAD_IDENTITY_KEY);if(!raw) return null;var parsed=JSON.parse(raw);var email=String(parsed&&parsed.email||'').trim().toLowerCase();var name=clean(parsed&&parsed.name||'');if(!validIdentityEmail(email)) return null;return {email:email,name:name,shopifyCustomerId:'',source:'guest'};}catch(error){return null;}}
function attributionParams(){var out={referrer:document.referrer||'',landing_url:window.location.href,utm_source:'',utm_medium:'',utm_campaign:'',utm_content:'',utm_term:''};try{var url=new URL(window.location.href);['utm_source','utm_medium','utm_campaign','utm_content','utm_term'].forEach(function(key){out[key]=url.searchParams.get(key)||'';});}catch(error){}return out;}
function isMobileCameraDevice(){var ua=navigator.userAgent||'';var touch=Number(navigator.maxTouchPoints||0)>0;var coarse=false;try{coarse=window.matchMedia&&window.matchMedia('(pointer: coarse)').matches;}catch(error){}return /Android|iPhone|iPad|iPod/i.test(ua)||(touch&&coarse);}
function isImageUploadFile(file){if(!file) return false;var type=String(file.type||'').toLowerCase();if(type.indexOf('image/')===0) return true;var name=String(file.name||'').toLowerCase();return /\.(?:jpe?g|jpe|jfif|png|webp|avif|gif|bmp|heic|heif)$/i.test(name);}
function desktopUploadBlobFromCanvas(canvas,type,quality){return new Promise(function(resolve,reject){try{canvas.toBlob(function(blob){if(blob) resolve(blob);else reject(new Error('Could not normalize desktop image'));},type||'image/jpeg',quality||.96);}catch(error){reject(error);}});}
async function normalizeDesktopUploadFallback(file){

if(!file||state.isMobileCamera) return file;

if(typeof createImageBitmap!=='function') throw new Error('Desktop image decoder unavailable');

var bitmap=null;

try{

try{

bitmap=await createImageBitmap(file,{imageOrientation:'from-image',resizeWidth:4096,resizeQuality:'high'});

}catch(firstError){

try{bitmap=await createImageBitmap(file,{imageOrientation:'from-image'});}

catch(secondError){bitmap=await createImageBitmap(file);}

}

if(!bitmap||!bitmap.width||!bitmap.height) throw new Error('Desktop image could not be decoded');

var maxDim=4096,maxPixels=16000000;

var scale=Math.min(1,maxDim/bitmap.width,maxDim/bitmap.height,Math.sqrt(maxPixels/(bitmap.width*bitmap.height)));

var width=Math.max(1,Math.round(bitmap.width*scale));

var height=Math.max(1,Math.round(bitmap.height*scale));

var canvas=document.createElement('canvas');

canvas.width=width;

canvas.height=height;

var ctx=canvas.getContext('2d');

if(!ctx) throw new Error('Desktop image canvas unavailable');

ctx.imageSmoothingEnabled=true;

ctx.imageSmoothingQuality='high';

ctx.drawImage(bitmap,0,0,width,height);

var sourceType=String(file.type||'').toLowerCase();

var outputType=sourceType==='image/png'?'image/png':'image/jpeg';

var blob=await desktopUploadBlobFromCanvas(canvas,outputType,.96);

try{

var baseName=String(file.name||'wall-photo').replace(/\.[^.]+$/,'');

var extension=outputType==='image/png'?'.png':'.jpg';

return new File([blob],baseName+extension,{type:outputType,lastModified:file.lastModified||Date.now()});

}catch(fileError){

return blob;

}

}finally{

if(bitmap&&typeof bitmap.close==='function'){try{bitmap.close();}catch(error){}}

}

}
function luma(rgb){
 return .2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2];
}
function averageRoomRegion(pixels,x1,y1,x2,y2){
 if(!pixels||x2<=0||y2<=0||x1>=1||y1>=1)return null;
 var size=64,startX=Math.max(0,Math.floor(x1*size)),startY=Math.max(0,Math.floor(y1*size));
 var endX=Math.min(size,Math.ceil(x2*size)),endY=Math.min(size,Math.ceil(y2*size));
 var r=0,g=0,b=0,count=0;
 for(var y=startY;y<endY;y++){
  for(var x=startX;x<endX;x++){
   var i=(y*size+x)*4;
   if(pixels[i+3]<128)continue;
   r+=pixels[i];g+=pixels[i+1];b+=pixels[i+2];count++;
  }
 }
 return count?[r/count,g/count,b/count]:null;
}
function analyseRoom(){
 if(roomAnalysis)return roomAnalysis;
 roomAnalysis={pixels:null,exposure:0,ambient:[145,140,135]};
 try{
  var sample=document.createElement('canvas');sample.width=64;sample.height=64;
  var ctx=sample.getContext('2d',{willReadFrequently:true});
  ctx.drawImage(roomImage,0,0,64,64);
  roomAnalysis.pixels=ctx.getImageData(0,0,64,64).data;
  var ambient=averageRoomRegion(roomAnalysis.pixels,0,0,1,1);
  if(ambient){
   roomAnalysis.ambient=ambient;
   roomAnalysis.exposure=clamp((138-luma(ambient))/240,0,.36);
  }
 }catch(error){}
 return roomAnalysis;
}
function paintRoom(ctx,width,height){
 ctx.drawImage(roomImage,0,0,width,height);
 var room=analyseRoom();
 ctx.save();
 if(room.exposure){
  ctx.globalCompositeOperation='screen';
  ctx.globalAlpha=room.exposure;
  ctx.drawImage(roomImage,0,0,width,height);
 }
 ctx.globalAlpha=1;
 ctx.globalCompositeOperation='soft-light';
 var left=averageRoomRegion(room.pixels,0,0,.35,.7);
 var right=averageRoomRegion(room.pixels,.65,0,1,.7);
 var lightX=width*(left&&right&&luma(right)>luma(left)+10?.78:.22);
 var spread=Math.hypot(width,height)*.82;
 var lighting=ctx.createRadialGradient(lightX,height*.16,0,lightX,height*.16,spread);
 lighting.addColorStop(0,'rgba(255,233,203,.24)');
 lighting.addColorStop(.52,'rgba(128,128,128,0)');
 lighting.addColorStop(1,'rgba(12,15,22,.18)');
 ctx.fillStyle=lighting;
 ctx.fillRect(0,0,width,height);
 ctx.restore();
}
function lightingAtArtwork(x,y,w,h,width,height){
 var room=analyseRoom(),pixels=room.pixels;
 var left=x/width,right=(x+w)/width,top=y/height,bottom=(y+h)/height;
 var padX=clamp(w/width*.12,.035,.12),padY=clamp(h/height*.12,.035,.12);
 var leftLight=averageRoomRegion(pixels,left-padX,top,left,bottom);
 var rightLight=averageRoomRegion(pixels,right,top,right+padX,bottom);
 var topLight=averageRoomRegion(pixels,left,top-padY,right,top);
 var bottomLight=averageRoomRegion(pixels,left,bottom,right,bottom+padY);
 var edges=[leftLight,rightLight,topLight,bottomLight].filter(Boolean);
 var ambient=edges.length?[0,1,2].map(function(channel){
  return edges.reduce(function(sum,edge){return sum+edge[channel];},0)/edges.length;
 }):room.ambient;
 var horizontal=leftLight&&rightLight?luma(leftLight)-luma(rightLight):0;
 var vertical=topLight&&bottomLight?luma(topLight)-luma(bottomLight):0;
 return {
  ambient:ambient.map(Math.round),
  brightness:luma(ambient)/255,
  shadowX:clamp(.34+horizontal/90,-1,1),
  shadowY:clamp(.68+vertical/220,.35,1)
 };
}
function paintArtwork(ctx,width,height){
 var w=width*state.artWidthPercent/100,h=w*artCanvas.height/artCanvas.width;
 var x=width*state.centerX/100-w/2,y=height*state.centerY/100-h/2;
 if(w<=0||h<=0)return;
 var framed=state.frame!=='unframed';
 var light=lightingAtArtwork(x,y,w,h,width,height);
 var edge=Math.min(w,h,width,height);
 var shadowRgb=light.ambient.map(function(value){return Math.round(value*.12);}).join(',');
 var depth=framed?edge*.026:0;
 var dx=depth*light.shadowX,dy=depth*light.shadowY;

 ctx.save();
 ctx.shadowColor='rgba('+shadowRgb+','+(.29+light.brightness*.16)+')';
 ctx.shadowBlur=edge*(framed?.10:.025);
 ctx.shadowOffsetX=light.shadowX*edge*(framed?.05:.012);
 ctx.shadowOffsetY=light.shadowY*edge*(framed?.075:.016);
 ctx.drawImage(artCanvas,x+dx,y+dy,w,h);
 ctx.restore();

 if(framed){
  // The offset face sits behind the artwork so only its side and underside show.
  var side=state.frame==='white'?[149,146,140]:state.frame==='oak'?[116,82,52]:[30,28,27];
  var sideRgb=side.map(function(channel,index){
   return Math.round(channel*.88+light.ambient[index]*.12);
  }).join(',');
  ctx.save();
  ctx.shadowColor='rgba('+shadowRgb+',.44)';
  ctx.shadowBlur=edge*.024;
  ctx.shadowOffsetX=dx*.45;ctx.shadowOffsetY=dy*.55;
  var sideFinish=ctx.createLinearGradient(x,y,x+w,y+h);
  sideFinish.addColorStop(0,'rgb('+sideRgb+')');
  sideFinish.addColorStop(1,'rgb('+side.map(function(channel){return Math.round(channel*.63);}).join(',')+')');
  ctx.fillStyle=sideFinish;
  ctx.fillRect(x+dx,y+dy,w,h);
  ctx.restore();
 }
 ctx.drawImage(artCanvas,x,y,w,h);

 ctx.save();
 ctx.beginPath();ctx.rect(x,y,w,h);ctx.clip();
 var fromLeft=light.shadowX>=0;
 var litX=fromLeft?x:x+w,darkX=fromLeft?x+w:x;
 var ambient=light.ambient.join(',');
 var wash=ctx.createLinearGradient(litX,y,darkX,y+h);
 wash.addColorStop(0,'rgba('+ambient+','+(framed?.075:.045)+')');
 wash.addColorStop(.56,'rgba('+ambient+',0)');
 wash.addColorStop(1,'rgba('+shadowRgb+','+(.055+(1-light.brightness)*.045)+')');
 ctx.fillStyle=wash;ctx.fillRect(x,y,w,h);
 if(framed){
  var rim=Math.max(.55,edge*.005);
  ctx.lineWidth=rim;
  ctx.strokeStyle='rgba(255,255,255,'+(.15+light.brightness*.17)+')';
  ctx.beginPath();
  ctx.moveTo(litX+(fromLeft?rim/2:-rim/2),y+h);
  ctx.lineTo(litX+(fromLeft?rim/2:-rim/2),y+rim/2);
  ctx.lineTo(darkX,y+rim/2);ctx.stroke();
  ctx.strokeStyle='rgba('+shadowRgb+',.22)';
  ctx.beginPath();
  ctx.moveTo(darkX+(fromLeft?-rim/2:rim/2),y);
  ctx.lineTo(darkX+(fromLeft?-rim/2:rim/2),y+h-rim/2);
  ctx.lineTo(litX,y+h-rim/2);ctx.stroke();
  var inset=Math.min(w,h)*.069;
  var glassX=x+inset,glassY=y+inset,glassW=w-2*inset,glassH=h-2*inset;
  var glassLeft=fromLeft?glassX:glassX+glassW;
  var glassRight=fromLeft?glassX+glassW:glassX;
  var reflection=.105+light.brightness*.15;
  var glass=ctx.createLinearGradient(glassLeft,glassY,glassRight,glassY+glassH*.86);
  glass.addColorStop(0,'rgba(250,244,231,0)');
  glass.addColorStop(.17,'rgba(250,244,231,'+(reflection*.30)+')');
  glass.addColorStop(.28,'rgba(250,244,231,'+reflection+')');
  glass.addColorStop(.34,'rgba(250,244,231,'+(reflection*.48)+')');
  glass.addColorStop(.56,'rgba(250,244,231,0)');
  glass.addColorStop(.71,'rgba(230,239,255,'+(reflection*.27)+')');
  glass.addColorStop(.9,'rgba(230,239,255,0)');
  ctx.globalCompositeOperation='screen';
  ctx.fillStyle=glass;
  ctx.fillRect(glassX,glassY,glassW,glassH);
  ctx.globalCompositeOperation='source-over';
  ctx.lineWidth=Math.max(.6,edge*.005);
  ctx.strokeStyle='rgba('+shadowRgb+',.35)';
  ctx.beginPath();
  ctx.moveTo(glassLeft,glassY+glassH);
  ctx.lineTo(glassLeft,glassY);
  ctx.lineTo(glassRight,glassY);
  ctx.stroke();
 }
 ctx.restore();
}
function requestArtworkEffectsSync(){
 if(artEffectsFrame)return;
 artEffectsFrame=window.requestAnimationFrame(function(){artEffectsFrame=0;syncArtworkEffects();});
}
function drawArtwork(){

 state.frame=currentFrameFromPicker(root);var revision=++artworkRenderRevision;

 return renderProductArtwork(root,state.frame).then(function(rendered){

  if(revision!==artworkRenderRevision||overlay.hidden)return;

  state.artworkFailed=false;if(artError)artError.hidden=true;

  artCanvas.width=rendered.width;artCanvas.height=rendered.height;

  context.clearRect(0,0,artCanvas.width,artCanvas.height);context.drawImage(rendered,0,0);

  stage.setAttribute('data-sc-art-frame',state.frame);

  invalidateComposite();
  if(state.photoReady){
   applyPreviewSize();
   artCanvas.hidden=false;
   window.setTimeout(primePreviewActionAsset,30);
  }
  requestArtworkEffectsSync();setPreviewActionState();

 }).catch(function(){

  if(revision!==artworkRenderRevision||overlay.hidden)return;

  state.artworkFailed=true;artCanvas.hidden=true;if(artError)artError.hidden=false;

  context.clearRect(0,0,artCanvas.width,artCanvas.height);requestArtworkEffectsSync();setPreviewActionState();

 });

}
function applyArtworkPosition(){artCanvas.style.left=state.centerX+'%';artCanvas.style.top=state.centerY+'%';requestArtworkEffectsSync();}
function cameraTouchDistance(touches){if(!touches||touches.length<2) return 0;var dx=touches[0].clientX-touches[1].clientX;var dy=touches[0].clientY-touches[1].clientY;return Math.sqrt(dx*dx+dy*dy);}
function configureCameraZoom(){cameraTrack=cameraStream&&cameraStream.getVideoTracks?cameraStream.getVideoTracks()[0]:null;cameraNativeZoom=false;cameraZoomMin=1;cameraZoomMax=3;cameraZoomValue=1;if(cameraTrack&&typeof cameraTrack.getCapabilities==='function'){try{var capabilities=cameraTrack.getCapabilities()||{};if(capabilities.zoom&&Number.isFinite(capabilities.zoom.min)&&Number.isFinite(capabilities.zoom.max)){cameraNativeZoom=true;cameraZoomMin=Number(capabilities.zoom.min);cameraZoomMax=Math.min(Number(capabilities.zoom.max),5);var settings=typeof cameraTrack.getSettings==='function'?cameraTrack.getSettings():{};cameraZoomValue=Number.isFinite(settings.zoom)?clamp(Number(settings.zoom),cameraZoomMin,cameraZoomMax):cameraZoomMin;}}catch(error){cameraNativeZoom=false;}}if(!cameraNativeZoom){cameraZoomMin=1;cameraZoomMax=3;cameraZoomValue=1;}cameraPendingZoom=cameraZoomValue;if(cameraVideo){cameraVideo.style.transform=cameraNativeZoom?'scale(1)':'scale('+cameraZoomValue+')';cameraVideo.style.transformOrigin='50% 50%';}}
async function applyBestCameraImageSettings(){if(!cameraTrack||typeof cameraTrack.getCapabilities!=='function'||typeof cameraTrack.applyConstraints!=='function') return;try{var caps=cameraTrack.getCapabilities()||{};var advanced={};if(Array.isArray(caps.focusMode)&&caps.focusMode.indexOf('continuous')>-1) advanced.focusMode='continuous';if(Array.isArray(caps.exposureMode)&&caps.exposureMode.indexOf('continuous')>-1) advanced.exposureMode='continuous';if(Array.isArray(caps.whiteBalanceMode)&&caps.whiteBalanceMode.indexOf('continuous')>-1) advanced.whiteBalanceMode='continuous';if(caps.exposureCompensation&&Number.isFinite(caps.exposureCompensation.min)&&Number.isFinite(caps.exposureCompensation.max)){advanced.exposureCompensation=clamp(0.25,Number(caps.exposureCompensation.min),Number(caps.exposureCompensation.max));}if(Object.keys(advanced).length){await cameraTrack.applyConstraints({advanced:[advanced]});}}catch(error){}}
async function setCameraZoom(next){next=clamp(Number(next)||cameraZoomMin,cameraZoomMin,cameraZoomMax);cameraZoomValue=next;if(cameraNativeZoom&&cameraTrack&&typeof cameraTrack.applyConstraints==='function'){try{await cameraTrack.applyConstraints({advanced:[{zoom:cameraZoomValue}]});var settings=typeof cameraTrack.getSettings==='function'?cameraTrack.getSettings():{};if(Number.isFinite(settings.zoom)) cameraZoomValue=Number(settings.zoom);if(cameraVideo) cameraVideo.style.transform='scale(1)';return;}catch(error){cameraNativeZoom=false;cameraZoomMin=1;cameraZoomMax=3;cameraZoomValue=clamp(next,1,3);}}if(cameraVideo){cameraVideo.style.transform='scale('+cameraZoomValue+')';cameraVideo.style.transformOrigin='50% 50%';}}
function beginCameraPinch(event){if(!cameraVideo||!cameraStream||!event.touches||event.touches.length!==2) return;cameraPinchStartDistance=cameraTouchDistance(event.touches);cameraPinchStartZoom=cameraZoomValue;if(cameraPinchStartDistance>0) event.preventDefault();}
function moveCameraPinch(event){if(!cameraVideo||!cameraStream||!event.touches||event.touches.length!==2||!cameraPinchStartDistance) return;event.preventDefault();var distance=cameraTouchDistance(event.touches);if(!distance) return;cameraPendingZoom=clamp(cameraPinchStartZoom*(distance/cameraPinchStartDistance),cameraZoomMin,cameraZoomMax);if(cameraZoomRaf) return;cameraZoomRaf=window.requestAnimationFrame(function(){cameraZoomRaf=0;setCameraZoom(cameraPendingZoom);});}
function endCameraPinch(event){if(!event.touches||event.touches.length<2){cameraPinchStartDistance=0;cameraPinchStartZoom=cameraZoomValue;}}
function cameraVisibleRatio(){

var rect=cameraShell&&cameraShell.getBoundingClientRect?cameraShell.getBoundingClientRect():null;

if(rect&&rect.width>1&&rect.height>1) return rect.width/rect.height;

var viewportW=Math.max(1,window.innerWidth||document.documentElement.clientWidth||1),viewportH=Math.max(1,window.innerHeight||document.documentElement.clientHeight||1);

return viewportW/viewportH;

}
function cameraTargetRatio(){return cameraVisibleRatio();}
function cameraCropRect(sourceW,sourceH){var targetRatio=cameraTargetRatio();var cropW=sourceW,cropH=sourceH;if(sourceW/sourceH>targetRatio){cropW=sourceH*targetRatio;}else{cropH=sourceW/targetRatio;}var digitalZoom=cameraNativeZoom?1:Math.max(1,cameraZoomValue);cropW/=digitalZoom;cropH/=digitalZoom;return {x:(sourceW-cropW)/2,y:(sourceH-cropH)/2,w:cropW,h:cropH};}
function freezeVisibleCameraFrame(){if(!cameraVideo||!cameraVideo.videoWidth||!cameraVideo.videoHeight) return null;try{var crop=cameraCropRect(cameraVideo.videoWidth,cameraVideo.videoHeight);var canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(crop.w));canvas.height=Math.max(1,Math.round(crop.h));var ctx=canvas.getContext('2d');if(!ctx) return null;ctx.imageSmoothingEnabled=true;ctx.imageSmoothingQuality='high';ctx.drawImage(cameraVideo,crop.x,crop.y,crop.w,crop.h,0,0,canvas.width,canvas.height);return canvas;}catch(error){return null;}}
function renderCameraSourceToBlob(source,sourceW,sourceH,alreadyCropped){return new Promise(function(resolve,reject){try{var crop=alreadyCropped?{x:0,y:0,w:sourceW,h:sourceH}:cameraCropRect(sourceW,sourceH);var maxDim=3840,maxPixels=12000000;var outScale=Math.min(1,maxDim/crop.w,maxDim/crop.h,Math.sqrt(maxPixels/(crop.w*crop.h)));var capture=document.createElement('canvas');capture.width=Math.max(1,Math.round(crop.w*outScale));capture.height=Math.max(1,Math.round(crop.h*outScale));var captureContext=capture.getContext('2d');if(!captureContext){reject(new Error('Camera canvas unavailable'));return;}captureContext.imageSmoothingEnabled=true;captureContext.imageSmoothingQuality='high';captureContext.drawImage(source,crop.x,crop.y,crop.w,crop.h,0,0,capture.width,capture.height);capture.toBlob(function(blob){if(blob) resolve(blob);else reject(new Error('Camera image unavailable'));},'image/jpeg',.97);}catch(error){reject(error);}});}
function clearCaptureFreeze(){if(captureFreezeCanvas&&captureFreezeCanvas.parentNode){try{captureFreezeCanvas.parentNode.removeChild(captureFreezeCanvas);}catch(error){}}captureFreezeCanvas=null;}
function primeCameraArtwork(){if(!state.isMobileCamera) return;syncFromProductPage(true);artCanvas.hidden=true;cameraArtworkPrimePromise=drawArtwork().catch(function(){return null;});}
function stopLiveCamera(){cameraRequestGeneration+=1;if(cameraZoomRaf){window.cancelAnimationFrame(cameraZoomRaf);cameraZoomRaf=0;}if(cameraHintTimer){window.clearTimeout(cameraHintTimer);cameraHintTimer=0;}if(cameraHint) cameraHint.hidden=true;cameraPinchStartDistance=0;cameraPinchStartZoom=1;cameraPendingZoom=1;cameraImageCapture=null;cameraCaptureBusy=false;if(cameraCapture){cameraCapture.disabled=false;cameraCapture.removeAttribute('aria-busy');cameraCapture.classList.remove('is-shooting');}if(cameraStream){cameraStream.getTracks().forEach(function(track){try{track.stop();}catch(error){}});cameraStream=null;}cameraTrack=null;cameraNativeZoom=false;cameraZoomValue=1;cameraZoomMin=1;cameraZoomMax=3;if(cameraVideo){try{cameraVideo.pause();}catch(error){}cameraVideo.srcObject=null;cameraVideo.style.transform='scale(1)';}if(liveCamera) liveCamera.hidden=true;}
async function startRearCamera(){if(!navigator.mediaDevices||!navigator.mediaDevices.getUserMedia){intro.hidden=false;editor.hidden=true;if(deviceNote){deviceNote.textContent='Camera unavailable. You can choose a wall photo instead.';deviceNote.hidden=false;}if(state.isMobileCamera&&cameraInput){cameraInput.value='';cameraInput.click();}return;}stopLiveCamera();var requestGeneration=cameraRequestGeneration,openedStream=null;if(!cameraArtworkPrimePromise)primeCameraArtwork();if(overlay) overlay.classList.remove('is-photo-ready');if(liveCamera) liveCamera.hidden=false;intro.hidden=true;editor.hidden=true;var baseVideo={facingMode:{ideal:'environment'},width:{ideal:4096},height:{ideal:2160},frameRate:{ideal:24,max:30}};var exactVideo={facingMode:{exact:'environment'},width:{ideal:4096},height:{ideal:2160},frameRate:{ideal:24,max:30}};try{try{openedStream=await navigator.mediaDevices.getUserMedia({audio:false,video:exactVideo});}catch(firstError){if(requestGeneration!==cameraRequestGeneration||firstError.name==='NotAllowedError'||firstError.name==='SecurityError')throw firstError;openedStream=await navigator.mediaDevices.getUserMedia({audio:false,video:baseVideo});}if(requestGeneration!==cameraRequestGeneration||overlay.hidden){openedStream.getTracks().forEach(function(t){t.stop();});return;}cameraStream=openedStream;if(cameraVideo){cameraVideo.srcObject=cameraStream;await cameraVideo.play();engagement.source('camera');engagement.event('wall_preview_camera_open');if(cameraHint){cameraHint.hidden=false;if(cameraHintTimer) window.clearTimeout(cameraHintTimer);cameraHintTimer=window.setTimeout(function(){if(cameraHint) cameraHint.hidden=true;cameraHintTimer=0;},4200);}configureCameraZoom();await applyBestCameraImageSettings();try{if(cameraTrack&&typeof ImageCapture!=='undefined') cameraImageCapture=new ImageCapture(cameraTrack);}catch(imageCaptureError){cameraImageCapture=null;}}}catch(error){if(requestGeneration!==cameraRequestGeneration)return;stopLiveCamera();if(deviceNote){deviceNote.textContent="Camera unavailable. You can choose a wall photo instead.";deviceNote.hidden=false;}if(state.photoReady){editor.hidden=false;setStagePhotoState();}else{intro.hidden=false;}if(state.isMobileCamera&&cameraInput){cameraInput.value='';cameraInput.click();}}}
function captureRearCamera(){if(cameraCaptureBusy||!cameraVideo||!cameraVideo.videoWidth||!cameraVideo.videoHeight)return;if(cameraHintTimer){window.clearTimeout(cameraHintTimer);cameraHintTimer=0;}if(cameraHint)cameraHint.hidden=true;var captureSeq=++cameraCaptureSeq;cameraCaptureBusy=true;if(cameraCapture){cameraCapture.disabled=true;cameraCapture.setAttribute('aria-busy','true');cameraCapture.classList.add('is-shooting');}var frozen=freezeVisibleCameraFrame();if(!frozen){cameraCaptureBusy=false;if(cameraCapture){cameraCapture.disabled=false;cameraCapture.removeAttribute('aria-busy');cameraCapture.classList.remove('is-shooting');}return;}try{cameraVideo.pause();}catch(error){}showCaptureFreeze(frozen);stopLiveCamera();cameraCaptureBusy=true;renderCameraSourceToBlob(frozen,frozen.width,frozen.height,true).then(function(blob){if(captureSeq!==cameraCaptureSeq)return;stopLiveCamera();if(!blob)throw new Error('Camera image unavailable');activatePhoto(blob,true);}).catch(function(){if(captureSeq!==cameraCaptureSeq)return;stopLiveCamera();try{frozen.toBlob(function(blob){if(captureSeq!==cameraCaptureSeq)return;if(blob)activatePhoto(blob,true);else returnToPhotoStart();},'image/jpeg',.97);}catch(error){if(captureSeq===cameraCaptureSeq)returnToPhotoStart();}});}
function chooseUpload(){stopLiveCamera();if(!uploadInput) return;if(deviceNote) deviceNote.hidden=true;uploadInput.value='';uploadInput.click();}
function chooseUploadFromCamera(event){if(event){event.preventDefault();event.stopPropagation();}if(!uploadInput) return;if(cameraHintTimer){window.clearTimeout(cameraHintTimer);cameraHintTimer=0;}if(cameraHint) cameraHint.hidden=true;uploadInput.value='';uploadInput.click();}
function rememberPagePosition(){state.pageScrollX=window.scrollX||window.pageXOffset||0;state.pageScrollY=window.scrollY||window.pageYOffset||0;}
function restorePagePosition(){var x=state.pageScrollX,y=state.pageScrollY;window.requestAnimationFrame(function(){window.scrollTo(x,y);window.setTimeout(function(){window.scrollTo(x,y);},40);});}
async function buildCompositeCanvas(includeBrandOverlay,maxDimOverride,maxPixelsOverride){
 if(typeof includeBrandOverlay==='undefined')includeBrandOverlay=true;
 if(!previewIsReady()||artCanvas.hidden||!roomImage.naturalWidth||!roomImage.naturalHeight)throw new Error('Preview is not ready');
 var sourceW=roomImage.naturalWidth,sourceH=roomImage.naturalHeight;
 var maxDim=Number(maxDimOverride)||6000,maxPixels=Number(maxPixelsOverride)||24000000;
 var scale=Math.min(1,maxDim/sourceW,maxDim/sourceH,Math.sqrt(maxPixels/(sourceW*sourceH)));
 var output=document.createElement('canvas');
 output.width=Math.max(1,Math.round(sourceW*scale));output.height=Math.max(1,Math.round(sourceH*scale));
 var ctx=output.getContext('2d');
 if(!ctx)throw new Error('Canvas is unavailable');
 ctx.imageSmoothingQuality='high';
 paintRoom(ctx,output.width,output.height);
 paintArtwork(ctx,output.width,output.height);
 var artW=output.width*state.artWidthPercent/100,artH=artW*artCanvas.height/artCanvas.width;
 var x=output.width*state.centerX/100-artW/2,y=output.height*state.centerY/100-artH/2;
 if(includeBrandOverlay){
 if(logoUrl){try{var logo=await loadImage(logoUrl);var maxLogoW=artW*.72;var maxLogoH=artH*.34;var logoScale=Math.min(maxLogoW/logo.naturalWidth,maxLogoH/logo.naturalHeight);var logoW=logo.naturalWidth*logoScale;var logoH=logo.naturalHeight*logoScale;ctx.save();ctx.globalAlpha=.17;ctx.drawImage(logo,x+(artW-logoW)/2,y+(artH-logoH)/2,logoW,logoH);ctx.restore();}catch(error){}}
 var credit='@sportscaveshop  •  sportscaveshop.com';var creditFont=Math.max(18,Math.min(34,output.width*.018));ctx.save();ctx.font='700 '+creditFont+'px Montserrat, Arial, sans-serif';ctx.textBaseline='middle';var creditWidth=ctx.measureText(credit).width;var padX=creditFont*.8;var padY=creditFont*.52;var creditBoxW=Math.min(output.width*.88,creditWidth+padX*2);var creditBoxH=creditFont+padY*2;var creditX=(output.width-creditBoxW)/2;var creditY=output.height-creditBoxH-Math.max(18,output.height*.035);var radius=Math.min(creditBoxH/2,creditFont*.7);ctx.beginPath();ctx.moveTo(creditX+radius,creditY);ctx.lineTo(creditX+creditBoxW-radius,creditY);ctx.quadraticCurveTo(creditX+creditBoxW,creditY,creditX+creditBoxW,creditY+radius);ctx.lineTo(creditX+creditBoxW,creditY+creditBoxH-radius);ctx.quadraticCurveTo(creditX+creditBoxW,creditY+creditBoxH,creditX+creditBoxW-radius,creditY+creditBoxH);ctx.lineTo(creditX+radius,creditY+creditBoxH);ctx.quadraticCurveTo(creditX,creditY+creditBoxH,creditX,creditY+creditBoxH-radius);ctx.lineTo(creditX,creditY+radius);ctx.quadraticCurveTo(creditX,creditY,creditX+radius,creditY);ctx.closePath();ctx.fillStyle='rgba(11,11,13,.56)';ctx.fill();ctx.strokeStyle='rgba(212,165,76,.38)';ctx.lineWidth=Math.max(1,output.width*.0009);ctx.stroke();ctx.fillStyle='rgba(255,252,247,.94)';ctx.textAlign='center';ctx.shadowColor='rgba(0,0,0,.30)';ctx.shadowBlur=Math.max(1,output.width*.0015);ctx.fillText(credit,output.width/2,creditY+creditBoxH/2+.5);ctx.restore();
 }
 return output;
}

function canvasToBlob(canvas,type,quality){return new Promise(function(resolve,reject){canvas.toBlob(function(blob){if(blob) resolve(blob);else reject(new Error('Could not create preview image'));},type||'image/jpeg',quality||.94);});}
function previewFilename(){var handle=root.getAttribute('data-product-handle')||'sports-cave';return 'sports-cave-'+handle+'-wall-preview.jpg';}
async function ensureSavedPreviewAsset(retainComposite){

if(savedBlob) return retainComposite?savedBlob:true;

var revision=assetRevision;

if(!assetPromise){

assetPromise=(async function(){try{

var canvas=await buildCompositeCanvas(true,3200,8000000);

var blob=await canvasToBlob(canvas,'image/jpeg',.92);

if(!blob) return null;

if(revision===assetRevision){

savedBlob=blob;

try{savedFile=new File([blob],previewFilename(),{type:'image/jpeg'});}catch(error){savedFile=null;}

}

return blob;

}catch(error){return null;}}());

}

var pending=assetPromise;

try{var blob=await pending;return retainComposite?blob:!!(blob&&revision===assetRevision);}finally{if(assetPromise===pending) assetPromise=null;}

}
function archiveMetadata(identityOverride){

var variant=currentVariant(),identity=identityOverride||loggedInIdentity();

if(!identity||!validIdentityEmail(identity.email)) identity=sessionDownloadIdentity();

var params=new URLSearchParams();

params.set('client_preview_id',state.clientPreviewId);params.set('session_id',sessionId);

params.set('finished_composite','1');

params.set('product_id',String(root.getAttribute('data-product-id')||''));

params.set('variant_id',variant&&variant.id?String(variant.id):'');

params.set('product_handle',String(root.getAttribute('data-product-handle')||''));

params.set('product_title',String(root.getAttribute('data-product-title')||''));

params.set('product_url',shareProductUrl());params.set('frame',frameName(state.frame));

params.set('size',state.sizeInfo?(state.sizeInfo.token+' • '+formatSize(state.sizeInfo,state.unit)):'');

params.set('unit',state.unit||'');

if(root.getAttribute('data-market-country-code')) params.set('market_country_code',root.getAttribute('data-market-country-code'));if(root.getAttribute('data-market-country-name')) params.set('market_country_name',root.getAttribute('data-market-country-name'));

params.set('customer_email',identity&&identity.email||'');params.set('customer_name',identity&&identity.name||'');

params.set('identity_source',identity&&identity.source||'anonymous');

return params;

}
async function archivePreview(blob,timeoutMs,params){



var endpoint=String(root.getAttribute('data-wall-inbox-url')||'').trim();

if(!endpoint||!blob) return {ok:false,skipped:true};



var controller=typeof AbortController!=='undefined'?new AbortController():null;

var timeoutId=controller?window.setTimeout(function(){controller.abort();},Math.max(5000,Number(timeoutMs)||15000)):0;

try{

var response=await fetch(endpoint.replace(/\/$/,'')+'?'+params.toString(),{

method:'POST',

headers:{'Accept':'application/json','Content-Type':'image/jpeg'},

body:blob,

mode:'cors',

credentials:'omit',

signal:controller?controller.signal:undefined

});

if(!response.ok){var failure=new Error('Preview archive failed ('+response.status+')');

failure.status=response.status;
if(response.status===409||response.status===429||response.status===503){var retrySeconds=Number(response.headers.get('Retry-After'));if(Number.isFinite(retrySeconds)&&retrySeconds>0) failure.retryAfterMs=Math.min(retrySeconds,900)*1000+1000;}

throw failure;}



var data=await response.json();

if(data?.ok===true&&data.skipped===true)return data;
if(!data||data.ok!==true||!data.preview_id) throw new Error('Preview was not persisted');

if(params.get('client_preview_id')!==state.clientPreviewId) return data;

state.storageAccepted=true;state.archiveStatus=String(data.archive_status||'accepted');state.storageSaved=state.archiveStatus==='archived';



if(data){

var nested=data.preview&&typeof data.preview==='object'?data.preview:null;

state.previewId=String(data.preview_id||data.id||(nested&&(nested.preview_id||nested.id))||state.previewId||'');

state.shareUrl=String(data.share_url||(nested&&nested.share_url)||state.shareUrl||'');

}

return data||{ok:true};

}finally{

if(timeoutId) window.clearTimeout(timeoutId);

}

}
async function archiveWithRetry(blob,metadata){var delays=[0,600,1800];var lastError=null;for(var i=0;i<delays.length;i+=1){var delay=Math.max(delays[i],lastError&&lastError.retryAfterMs||0);if(delay) await new Promise(function(resolve){window.setTimeout(resolve,delay);});try{return await archivePreview(blob,15000,metadata);}catch(error){lastError=error;if(error.status&&error.status<500&&![409,429].includes(error.status))throw error;}}throw lastError||new Error('Preview archive failed');}
function createEngagementTracker(){

var visit='',visitor='',source='',opened=false,focused=true,pageActive=true,total=0,anchor=0,lastInput=0,timer=0;

try{visitor=sessionStorage.getItem('sc-wall-analytics-visitor')||makeId();sessionStorage.setItem('sc-wall-analytics-visitor',visitor);}catch(_){visitor=makeId();}

function now(){return performance.now();}

function active(){return opened&&focused&&pageActive&&document.visibilityState==='visible'&&!overlay.hidden;}

function accrue(){var t=now();if(anchor)total+=Math.max(0,Math.min(t,lastInput+60000)-anchor);anchor=active()?t:0;}

function send(name,final){try{

 if(!visit)return;accrue();var variant=currentVariant(),page=new URL(location.href),ref;

 var data={event:name,event_id:makeId(),occurred_at:new Date().toISOString(),session_id:sessionId,

  wall_preview_session_id:visit,visitor_id:visitor,client_preview_id:state.clientPreviewId,

  product_id:String(root.getAttribute('data-product-id')||''),product_handle:String(root.getAttribute('data-product-handle')||''),

  variant_id:variant&&variant.id?String(variant.id):'',device_type:state.isMobileCamera?(Math.min(screen.width,screen.height)>=600?'tablet':'mobile'):'desktop',

  capture_source:source,active_seconds:Math.min(86400,Math.round(total)/1000),page_url:page.origin+page.pathname};

 ['utm_source','utm_medium','utm_campaign','utm_content','utm_term'].forEach(function(k){data[k]=(page.searchParams.get(k)||'').slice(0,160);});

 try{ref=new URL(document.referrer);data.referrer=ref.origin+ref.pathname;}catch(_){}

 var endpoint=String(root.getAttribute('data-wall-inbox-url')||'').replace(/\/$/,'')+'/analytics/events',body=JSON.stringify(data);

 // Same immutable event/body for bounded retries. Beacon is best effort, not a delivery claim.

 if(final&&navigator.sendBeacon&&navigator.sendBeacon(endpoint,new Blob([body],{type:'text/plain'})))return;

 function post(attempt){try{fetch(endpoint,{method:'POST',headers:{'Content-Type':'text/plain'},body:body,credentials:'omit',keepalive:true}).then(function(r){

  if(attempt<2&&(r.status===429||r.status>=500)){var raw=r.headers.get('Retry-After'),seconds=Number(raw),delay=raw?(Number.isFinite(seconds)?seconds*1000:Date.parse(raw)-Date.now()):1000*Math.pow(2,attempt);window.setTimeout(function(){post(attempt+1);},Math.max(1000,delay||1000));}

 }).catch(function(){if(attempt<2)window.setTimeout(function(){post(attempt+1);},1000*Math.pow(2,attempt));});}catch(_){}}

 post(0);

}catch(_){} }

function resume(){accrue();lastInput=now();anchor=active()?now():0;}

listen(document,'visibilitychange',function(){accrue();if(document.visibilityState!=='visible')send('wall_preview_active_time',true);else resume();});

listen(window,'blur',function(){accrue();focused=false;anchor=0;send('wall_preview_active_time',true);});

listen(window,'focus',function(){focused=true;resume();});

listen(window,'pagehide',function(){accrue();pageActive=false;anchor=0;send('wall_preview_active_time',true);});

listen(window,'pageshow',function(){pageActive=true;resume();});

['pointerdown','pointermove','keydown'].forEach(function(type){listen(overlay,type,function(){if(now()-lastInput>1000)resume();});});

return {

 click:function(){if(!opened){visit=makeId();source='';total=0;anchor=0;}send('wall_preview_cta_click');},

 open:function(){if(opened)return;if(!visit)visit=makeId();opened=true;resume();send('wall_preview_open');timer=window.setInterval(function(){if(active())send('wall_preview_active_time');},15000);},

 event:function(name){send(name);},

 source:function(value){source=value;},

 close:function(){if(!opened)return;accrue();opened=false;anchor=0;window.clearInterval(timer);send('wall_preview_close',true);visit='';}

};

}
function fireLocalPreviewEvent(name,detail){var variant=currentVariant();var payload=Object.assign({event:name,preview_id:state.previewId||'',client_preview_id:state.clientPreviewId||'',product_id:String(root.getAttribute('data-product-id')||''),product_handle:String(root.getAttribute('data-product-handle')||''),frame:frameName(state.frame),size:state.sizeInfo?state.sizeInfo.token:'',variant_id:variant&&variant.id?String(variant.id):''},detail||{});try{document.dispatchEvent(new CustomEvent('sports-cave:wall-preview',{detail:payload}));}catch(error){}try{window.dataLayer=window.dataLayer||[];window.dataLayer.push(Object.assign({event:name},payload));}catch(error){}}
function queueDownloadedPreview(blob,metadata){

var snapshot=new URLSearchParams(metadata);

// One existing preview UUID per deliberate capture, reused only by its network retries.

// Each capture owns its durable row/job, so rapid saves cannot replace queued images.

// Keep the original archive route compatible with older backend releases.
snapshot.set('capture_mode','save_event');

// Serialize uploads; a failed capture never prevents the next capture from running.

var job=saveTail.catch(function(){}).then(async function(){var image=await blob;if(!image) throw new Error('Preview image unavailable');return archiveWithRetry(image,snapshot);});

saveTail=job;

job.then(function(result){if(result.skipped)return;fireLocalPreviewEvent(result.archive_status==='archived'?'wall_preview_saved':'wall_preview_save_queued',{client_preview_id:snapshot.get('client_preview_id'),archive_status:result.archive_status||'accepted',product_id:snapshot.get('product_id'),variant_id:snapshot.get('variant_id'),frame:snapshot.get('frame'),size:snapshot.get('size')});},function(){try{console.warn('[Sports Cave Wall Preview] preview archive unavailable after bounded retries');}catch(error){}});

return job;

}
function cssEscape(value){value=String(value||'');if(window.CSS&&typeof window.CSS.escape==='function') return window.CSS.escape(value);return value.replace(/"/g,'\\"');}
function optionGroup(optionName){var picker=productPickerFor(root);if(!picker) return null;optionName=String(optionName||'').toLowerCase();var groups=picker.querySelectorAll('.option-selector');for(var i=0;i<groups.length;i++){var name=String(groups[i].getAttribute('data-option')||'').toLowerCase();if(name===optionName) return groups[i];}return null;}
function optionValue(group){if(!group) return null;var picker=productPickerFor(root);var checked=group.querySelector('input.js-option:checked')||group.querySelector('input[type="radio"]:checked')||group.querySelector('input.js-option:not([disabled])');if(!checked) return null;var label=checked.id&&picker?picker.querySelector('label[for="'+cssEscape(checked.id)+'"]'):null;var valueNode=label?label.querySelector('.js-value'):null;return String((valueNode?valueNode.textContent:checked.value)||'').trim();}
function selectedOptions(){return PRODUCT_OPTS.map(function(optionName){var name=String(optionName||'').toLowerCase();if(name.indexOf('size')>-1&&state.sizeRaw) return state.sizeRaw;return optionValue(optionGroup(optionName));});}
function variantFromPageForm(){var picker=productPickerFor(root);var scope=picker&&picker.closest?picker.closest('product-info,.product,.product-info,[data-product-id],[id^="shopify-section-"],.shopify-section'):null;var inputs=(scope||document).querySelectorAll('form[action*="/cart/add"] input[name="id"],input[name="id"][data-variant-id]');for(var i=0;i<inputs.length;i+=1){var id=Number(inputs[i].value||inputs[i].getAttribute('data-variant-id')||0);if(!id) continue;var match=VARIANTS.find(function(v){return v&&Number(v.id)===id;});if(match) return match;}return null;}
function currentVariant(){var chosen=selectedOptions();var exact=VARIANTS.find(function(variant){if(!variant||!variant.options) return false;for(var i=0;i<chosen.length;i++){if(chosen[i]&&String(variant.options[i])!==String(chosen[i])) return false;}return true;});if(exact) return exact;var fromForm=variantFromPageForm();if(fromForm) return fromForm;try{var variantParam=Number(new URL(window.location.href).searchParams.get('variant')||0);if(variantParam){var fromUrl=VARIANTS.find(function(v){return v&&Number(v.id)===variantParam;});if(fromUrl) return fromUrl;}}catch(error){}return VARIANTS[0]||null;}
function shareProductUrl(){try{var url=new URL(window.location.href);url.hash='';var variant=currentVariant();if(variant&&variant.id){url.searchParams.set('variant',String(variant.id));}return url.href;}catch(error){return window.location.href;}}
var acceptedPhoto=null,saveStartedForPhoto=0,layoutObserver=null;
var engagement=createEngagementTracker();
function previewIsReady(){return state.photoReady&&!state.artworkFailed&&!measurement;}
function setStagePhotoState(){
 overlay.classList.toggle('is-photo-ready',state.photoReady);
 footer.hidden=!state.photoReady;
 scaleButton.hidden=!state.photoReady;
}
function syncFromProductPage(skipArtworkDraw){state.frame=currentFrameFromPicker(root);var pageUnit=currentUnitFromPicker(root);if(pageUnit&&!state.photoReady) setUnit(pageUnit);var raw=currentSizeFromPicker(root);var button=raw?findButtonForRaw(raw):null;syncSizeAvailabilityFromPicker();if(button&&!button.disabled) selectSizeButton(button,false);else if(!state.sizeInfo) selectSizeButton(largestSizeButton(),false);if(state.photoReady&&!skipArtworkDraw) drawArtwork();}
function syncArtworkEffects(){
 if(measurement)positionMeasureMarks();
 resizeHandle.hidden=!canResizeArtwork();
 var rect=stage.getBoundingClientRect();
 if(!state.photoReady||!rect.width||!rect.height)return;
 var density=Math.min(window.devicePixelRatio||1,1.5,1440/Math.max(rect.width,rect.height));
 var width=Math.max(1,Math.round(rect.width*density)),height=Math.max(1,Math.round(rect.height*density));
 if(roomLight.hidden||roomLight.width!==width||roomLight.height!==height){
  var roomContext=roomLight.getContext('2d');
  if(roomContext){
   roomLight.width=width;roomLight.height=height;
   roomContext.imageSmoothingQuality='high';
   paintRoom(roomContext,width,height);roomLight.hidden=false;
  }
 }
 var artContext=artFx.getContext('2d');
 var ready=!!artContext&&previewIsReady()&&!artCanvas.hidden;
 artFx.hidden=!ready;stage.classList.toggle('has-rendered-art',ready);
 if(!ready)return;
 if(artFx.width!==width||artFx.height!==height){artFx.width=width;artFx.height=height;}
 artContext.clearRect(0,0,width,height);
 artContext.imageSmoothingQuality='high';
 paintArtwork(artContext,width,height);
 if(!resizeHandle.hidden){
  var artwork=artCanvas.getBoundingClientRect();
  var handleInset=resizeHandle.offsetWidth/2;
  resizeHandle.style.left=clamp(artwork.right-rect.left,Math.min(handleInset,rect.width/2),Math.max(handleInset,rect.width-handleInset))+'px';
  resizeHandle.style.top=clamp(artwork.bottom-rect.top,Math.min(handleInset,rect.height/2),Math.max(handleInset,rect.height-handleInset))+'px';
 }
}
function setPhotoRatio(width,height){
 stage.style.setProperty('--sc-wall-photo-ratio',String(width/height));
}
function autoPlacePhoto(sequence){
 if(sequence!==photoLoadSeq||overlay.hidden||!state.photoReady)return;
 syncFromProductPage(true);
 state.centerX=50;state.centerY=44;applyArtworkPosition();
 return drawArtwork().then(function(){recordPlacedPhoto(sequence);});
}
function recordPlacedPhoto(sequence){
 if(sequence!==photoLoadSeq||overlay.hidden||!previewIsReady()||artCanvas.hidden||saveStartedForPhoto===sequence)return;
 state.confirmed=true;saveStartedForPhoto=sequence;
 fireLocalPreviewEvent('wall_preview_placed');engagement.event('wall_preview_placement_confirmed');
}
function activatePhoto(file,fromCameraTransition,desktopFallbackTried){
 if(!isImageUploadFile(file)||overlay.hidden||acceptedPhoto===file)return;
 acceptedPhoto=file;stopLiveCamera();cameraCaptureSeq+=1;
 var sequence=++photoLoadSeq;
 if(objectUrl)URL.revokeObjectURL(objectUrl);
 objectUrl=URL.createObjectURL(file);savedBlob=null;assetPromise=null;assetRevision+=1;
 state.confirmed=false;state.photoReady=false;
 roomAnalysis=null;roomLight.hidden=true;
 stage.classList.remove('has-rendered-art');
 state.storageSaved=false;state.storageAccepted=false;state.clientPreviewId=makeId();
 state.startedAt=new Date().toISOString();artCanvas.hidden=true;artFx.hidden=true;
 roomImage.onload=function(){
  if(sequence!==photoLoadSeq||overlay.hidden)return;
  roomImage.onerror=null;clearCaptureFreeze();roomImage.style.visibility='';
  state.photoReady=true;
  setPhotoRatio(roomImage.naturalWidth,roomImage.naturalHeight);
  intro.hidden=true;editor.hidden=false;setStagePhotoState();
  engagement.source(fromCameraTransition?'camera':'upload');engagement.event('wall_preview_photo_loaded');
  setPreviewActionState();
  autoPlacePhoto(sequence);
 };
 roomImage.onerror=function(){
  if(sequence!==photoLoadSeq||overlay.hidden)return;
  if(!desktopFallbackTried&&!state.isMobileCamera){
   normalizeDesktopUploadFallback(file).then(function(normalized){
    if(sequence!==photoLoadSeq||overlay.hidden)return;
    acceptedPhoto=null;activatePhoto(normalized,fromCameraTransition,true);
   }).catch(function(){if(sequence===photoLoadSeq)photoFailure();});
  }else photoFailure();
 };
 roomImage.src=objectUrl;
}
function photoFailure(){returnToPhotoStart();deviceNote.textContent='Could not open that photo. Please choose another.';deviceNote.hidden=false;}
function showCaptureFreeze(canvas){
 clearCaptureFreeze();captureFreezeCanvas=canvas;
 canvas.className='sc-wall-v1__room';canvas.setAttribute('aria-hidden','true');
 stage.insertBefore(canvas,stage.firstChild);setPhotoRatio(canvas.width,canvas.height);
 roomImage.style.visibility='hidden';intro.hidden=true;editor.hidden=false;liveCamera.hidden=true;
}
function returnToPhotoStart(){
 photoLoadSeq+=1;artworkRenderRevision+=1;cameraCaptureSeq+=1;stopLiveCamera();clearCaptureFreeze();
 roomImage.onload=null;roomImage.onerror=null;roomImage.removeAttribute('src');roomImage.style.visibility='';
 if(objectUrl){URL.revokeObjectURL(objectUrl);objectUrl='';}
 acceptedPhoto=null;state.photoReady=false;state.confirmed=false;
 roomAnalysis=null;roomLight.hidden=true;roomLight.width=roomLight.height=1;
 artFx.width=artFx.height=1;stage.classList.remove('has-rendered-art');
 endDrag();endResize();
 customSize=null;calibration=null;measurement=null;renderMeasurement();
 savedBlob=null;savedFile=null;assetPromise=null;assetRevision+=1;
 artCanvas.hidden=true;artFx.hidden=true;artError.hidden=true;editor.hidden=true;intro.hidden=false;
 deviceNote.hidden=true;setStagePhotoState();closeDownloadGate();
 setSharePreviewLabel('Share preview');
 if(stickyCartError){stickyCartError.textContent='';stickyCartError.classList.remove('is-visible');}
}
function mountOverlayToBody(){if(overlay.parentNode!==document.body)document.body.appendChild(overlay);}
function restoreOverlayHome(){if(overlayHomeParent?.isConnected)overlayHomeParent.appendChild(overlay);}
function showDialog(selection){
 if(!overlay.hidden)return;
 dialogSession+=1;lastMainCloseAt=0;lastPreviewToolTouchAt=0;lastActiveElement=document.activeElement;rememberPagePosition();syncFromProductPage();
 state.isMobileCamera=isMobileCameraDevice();
 savedBodyOverflow=document.body.style.overflow;savedHtmlOverflow=document.documentElement.style.overflow;
 mountOverlayToBody();document.body.style.overflow='hidden';document.documentElement.style.overflow='hidden';
 overlay.hidden=false;overlay.setAttribute('aria-hidden','false');
 document.querySelectorAll('[data-sc-wall-launch],[data-sc-wall-preview-trigger]').forEach(function(b){b.setAttribute('aria-expanded','true');});
 engagement.click();fireLocalPreviewEvent('WallPreviewStarted');engagement.open();
 closeButton.focus({preventScroll:true});
 if(selection?.file)activatePhoto(selection.file,false);
 else if(selection?.camera)startRearCamera();
}
function closeDialog(){
 if(overlay.hidden)return;
 dialogSession+=1;engagement.close();overlay.hidden=true;overlay.setAttribute('aria-hidden','true');overlay.style.removeProperty('z-index');
 // Published-theme cleanup, adapted only for the external launcher/lightweight shell.
 document.body.style.overflow=savedBodyOverflow;document.documentElement.style.overflow=savedHtmlOverflow;
 try{closeSharePopup();}catch(error){}try{closeDownloadGate();}catch(error){}try{returnToPhotoStart();}catch(error){}
 if(cameraInput)cameraInput.value='';if(uploadInput)uploadInput.value='';
 stage.style.removeProperty('--sc-wall-photo-ratio');
 document.querySelectorAll('[data-sc-wall-launch],[data-sc-wall-preview-trigger]').forEach(function(button){button.setAttribute('aria-expanded','false');});
 restoreOverlayHome();
 restorePagePosition();
 if(lastActiveElement?.isConnected&&!document.body.classList.contains('sc-wall-cart-layer'))lastActiveElement.focus({preventScroll:true});
 lastActiveElement=null;
 window.setTimeout(clearCartLayerIfClosed,0);
}
function setUnit(unit){
 state.unit=unit==='in'?'in':'cm';
 root.setAttribute('data-unit',state.unit);
 renderSizeButtons();
}
function largestSizeButton(){
 return sizeButtons.reduce(function(largest,button){
  if(button.disabled)return largest;
  return !largest||button.__scSizeInfo.widthCm>largest.__scSizeInfo.widthCm?button:largest;
 },null);
}
function findButtonForRaw(raw){raw=clean(raw);var exact=sizeButtons.find(function(btn){return clean(btn.getAttribute('data-size-raw')||'')===raw;});if(exact) return exact;var parsed=parseSizeInfo(raw,0);return sizeButtons.find(function(btn){var info=btn.__scSizeInfo||parseSizeInfo(btn.getAttribute('data-size-raw')||'',Number(btn.getAttribute('data-size-index')||0));return info.token===parsed.token;})||null;}
function sizeGroupFromPicker(){var picker=productPickerFor(root);if(!picker) return null;var group=null;picker.querySelectorAll('.option-selector').forEach(function(item){var name=String(item.getAttribute('data-option')||'').toLowerCase();if(!group&&name.indexOf('size')>-1) group=item;});return group;}
function syncSizeToPicker(raw,token){var group=sizeGroupFromPicker();if(!group) return;var input=Array.prototype.find.call(group.querySelectorAll('input[type="radio"]'),function(item){return clean(item.value)===clean(raw);});if(!input&&token){input=Array.prototype.find.call(group.querySelectorAll('input[type="radio"]'),function(item){return parseSizeInfo(item.value,0).token===token;});}if(!input||input.checked) return;input.checked=true;input.dispatchEvent(new Event('change',{bubbles:true}));}
function estimateSizes(){
 var available=sizeButtons.filter(function(button){return !button.disabled;});
 return (available.length?available:sizeButtons).map(function(button){return button.__scSizeInfo;})
  .sort(function(a,b){return a.widthCm-b.widthCm;});
}
function previewBaseWidth(){
 var photoRatio=roomImage.naturalWidth/roomImage.naturalHeight;
 return Math.min(95,86*(artCanvas.width/artCanvas.height)/photoRatio);
}
function canResizeArtwork(){return previewIsReady()&&!artCanvas.hidden&&!calibration;}
function showSizeEstimate(widthCm,sizes){
 var smallest=sizes[0];
 var nearest=sizes.reduce(function(best,size){
  return Math.abs(size.widthCm-widthCm)<Math.abs(best.widthCm-widthCm)?size:best;
 },smallest);
 var label=widthCm<smallest.widthCm*.9?'Smaller than '+smallest.token:nearest.token;
 var text=label+' (Estimated)';
 if(sizeEstimate.textContent!==text)sizeEstimate.textContent=text;
 sizeEstimate.hidden=false;
}
function resizeArtwork(width){
 if(!canResizeArtwork())return;
 var sizes=estimateSizes(),base=previewBaseWidth(),largest=sizes.at(-1)?.widthCm||87;
 var minWidth=base*(sizes[0]?.widthCm||30)/largest*.55;
 var photoRatio=roomImage.naturalWidth/roomImage.naturalHeight;
 var maxWidth=Math.min(base*1.35,96,96*(artCanvas.width/artCanvas.height)/photoRatio);
 customSize=clamp(width,minWidth,maxWidth)/base;
 invalidateComposite();
 applyPreviewSize();requestArtworkEffectsSync();
 if(sizes.length)showSizeEstimate(customSize*largest,sizes);
}
function beginHandleResize(event){
 if(event.button!==0||event.pointerType==='touch'||!canResizeArtwork())return;
 event.preventDefault();endDrag();
 var art=artCanvas.getBoundingClientRect();
 var x=art.left+art.width/2,y=art.top+art.height/2;
 resizeGesture={pointerId:event.pointerId,x:x,y:y,distance:Math.hypot(event.clientX-x,event.clientY-y),width:state.artWidthPercent};
 resizeHandle.setPointerCapture(event.pointerId);
 resizeArtwork(state.artWidthPercent);
}
function moveHandleResize(event){
 if(resizeGesture?.pointerId!==event.pointerId)return;
 var distance=Math.hypot(event.clientX-resizeGesture.x,event.clientY-resizeGesture.y);
 resizeArtwork(resizeGesture.width*distance/Math.max(1,resizeGesture.distance));
}
function beginArtworkPinch(event){
 if(event.touches.length!==2||!canResizeArtwork())return;
 event.preventDefault();endDrag();
 resizeGesture={distance:cameraTouchDistance(event.touches),width:state.artWidthPercent};
 resizeArtwork(state.artWidthPercent);
}
function moveArtworkPinch(event){
 if(!resizeGesture||resizeGesture.pointerId!==undefined||event.touches.length!==2)return;
 event.preventDefault();
 resizeArtwork(resizeGesture.width*cameraTouchDistance(event.touches)/Math.max(1,resizeGesture.distance));
}
function endArtworkPinch(event){
 if(resizeGesture&&resizeGesture.pointerId===undefined&&event.touches.length!==2)endResize();
}
function endResize(){
 var wasResizing=!!resizeGesture;
 resizeGesture=null;sizeEstimate.hidden=true;
 if(wasResizing)primePreviewActionAsset();
}
function resizeWithKeys(event){
 var direction={ArrowUp:1,ArrowRight:1,ArrowDown:-1,ArrowLeft:-1}[event.key];
 if(!direction)return;
 event.preventDefault();
 resizeArtwork(state.artWidthPercent+previewBaseWidth()*.05*direction);
 primePreviewActionAsset();
}
function positionMeasureMarks(){
 var a=measurement?.a,b=measurement?.b;
 pointAEl.hidden=!a;pointBEl.hidden=!b;measureLine.hidden=!b;
 if(!a)return;
 pointAEl.style.left=a.x*100+'%';pointAEl.style.top=a.y*100+'%';
 if(!b)return;
 pointBEl.style.left=b.x*100+'%';pointBEl.style.top=b.y*100+'%';
 var dx=(b.x-a.x)*stage.clientWidth,dy=(b.y-a.y)*stage.clientHeight;
 measureLine.style.left=a.x*100+'%';measureLine.style.top=a.y*100+'%';
 measureLine.style.width=Math.hypot(dx,dy)+'px';
 measureLine.style.transform='translateY(-50%) rotate('+Math.atan2(dy,dx)+'rad)';
}
function renderMeasurement(){
 var active=!!measurement,awaitingDistance=!!measurement?.b;
 stage.classList.toggle('is-measuring',active);
 stage.classList.toggle('is-calibrating',active&&!awaitingDistance);
 sizeOptions.hidden=active;measureTools.hidden=!active;measureEntry.hidden=!awaitingDistance;
 tapDemo.hidden=!active||!!measurement.a;
 skipScale.hidden=!active;cancelScale.hidden=!active;
 scaleTitle.textContent=calibration?'(to scale)':'(not to scale)';
 scaleButton.textContent=calibration?'Reset true scale':'Set true scale';
 scaleButton.hidden=!state.photoReady||active;
 measureStatus.textContent=awaitingDistance?'What is that distance?':'Measure something you know';
 measureHint.textContent=awaitingDistance?'Enter the real width in '+(measureUnit.value==='in'?'inches':'cm')+'.'
  :measurement?.a?'Tap the other side.':'Tap both sides of an object in your photo that you know the width of — for example a TV, lounge, desk, door or picture frame. Tap the first side.';
 if(!active||awaitingDistance)measureHint.style.minHeight='';
 measureUnitLabel.textContent=measureUnit.value;
 positionMeasureMarks();setPreviewActionState();requestArtworkEffectsSync();
}
function refreshPreviewSize(){
 invalidateComposite();applyPreviewSize();renderMeasurement();primePreviewActionAsset();
}
function startMeasurement(){
 if(measurement||!previewIsReady()||artCanvas.hidden)return;
 endDrag();endResize();measurement={};
 measureDistance.value='';measureUnit.value=calibration?.unit||state.unit;measureError.textContent='';
 renderMeasurement();
 measureHint.style.minHeight=measureHint.getBoundingClientRect().height+'px';
 skipScale.focus({preventScroll:true});
}
function finishMeasurement(){
 measurement=null;measureError.textContent='';
 refreshPreviewSize();scaleButton.focus({preventScroll:true});
}
function tapMeasurePoint(event){
 if(!measurement||measurement.b||event.button!==0)return;
 event.preventDefault();
 var rect=stage.getBoundingClientRect();
 if(!rect.width||!rect.height)return;
 var point={x:clamp((event.clientX-rect.left)/rect.width,0,1),y:clamp((event.clientY-rect.top)/rect.height,0,1)};
 if(!measurement.a){measurement.a=point;renderMeasurement();return;}
 var dx=(point.x-measurement.a.x)*rect.width,dy=(point.y-measurement.a.y)*rect.height;
 if(Math.hypot(dx,dy)<12){measurement.a=null;renderMeasurement();return;}
 measurement.b=point;renderMeasurement();
 var currentMeasurement=measurement;
 window.requestAnimationFrame(function(){
  if(measurement===currentMeasurement)measureDistance.focus({preventScroll:true});
 });
}
function applyMeasurement(){
 if(!measurement?.b)return;
 var raw=measureDistance.value.trim().replace(',','.').replace(/[^0-9.]+/g,'');
 var amount=Number(raw);
 if(!Number.isFinite(amount)||amount<=0){
  measureError.textContent='Enter the distance between your two points.';
  measureDistance.focus({preventScroll:true});measureDistance.select();return;
 }
 var photoRatio=roomImage.naturalWidth/roomImage.naturalHeight;
 var length=Math.hypot(measurement.b.x-measurement.a.x,(measurement.b.y-measurement.a.y)/photoRatio);
 calibration={cm:amount*(measureUnit.value==='in'?2.54:1),length:length,unit:measureUnit.value};
 setUnit(calibration.unit);
 finishMeasurement();
}
function moveDrag(event){if(!state.dragging||event.pointerId!==state.dragPointerId) return;event.preventDefault();var rect=stage.getBoundingClientRect();if(!rect.width||!rect.height) return;var dx=event.clientX-state.dragStartX,dy=event.clientY-state.dragStartY;if(Math.sqrt(dx*dx+dy*dy)>=4) state.hasDraggedPlacement=true;state.centerX=clamp(state.dragStartCenterX+dx/rect.width*100,-100,200);state.centerY=clamp(state.dragStartCenterY+dy/rect.height*100,-100,200);applyArtworkPosition();}
function routeRoot(){var rootPath='/';try{if(window.Shopify&&window.Shopify.routes&&window.Shopify.routes.root) rootPath=window.Shopify.routes.root;}catch(error){}rootPath=String(rootPath||'/');if(rootPath.slice(-1)!=='/') rootPath+='/';return rootPath;}
function route(path){return routeRoot()+String(path||'').replace(/^\//,'');}
function cartDrawer(){return document.querySelector('cart-drawer.js-cart-drawer, cart-drawer, #CartDrawer, #Cart-Drawer, .drawer.js-cart-drawer, .cart-drawer');}
function drawerIsOpen(drawer){if(!drawer) return false;return drawer.getAttribute('aria-hidden')==='false'||drawer.hasAttribute('open')||drawer.classList.contains('is-open')||drawer.classList.contains('active')||drawer.classList.contains('open');}
function clearCartLayerIfClosed(){var drawer=cartDrawer();if(drawerIsOpen(drawer)) return;document.body.classList.remove('sc-wall-cart-layer');if(overlay&&!overlay.hidden) overlay.style.setProperty('z-index','2147483600','important');}
function sectionIds(){var ids=[],seen={};function add(id){id=String(id||'').trim();if(id&&!seen[id]){seen[id]=true;ids.push(id);}}var drawer=cartDrawer();if(drawer){var section=drawer.closest('section[id^="shopify-section-"], .shopify-section[id^="shopify-section-"]');if(section) add(section.id.replace('shopify-section-',''));add(drawer.getAttribute('data-section-id'));drawer.querySelectorAll('[data-section-id]').forEach(function(node){add(node.getAttribute('data-section-id'));});}add('cart-drawer');return ids;}
function innerHTML(html,id){var temp=document.createElement('div');temp.innerHTML=html;var wrap=temp.querySelector('#shopify-section-'+id);return wrap?wrap.innerHTML:html;}
function applySections(sections){if(!sections) return false;var done=false;Object.keys(sections).forEach(function(id){var html=sections[id];if(typeof html!=='string'||!html) return;var host=document.getElementById('shopify-section-'+id);if(host){host.innerHTML=innerHTML(html,id);done=true;return;}if(id==='cart-drawer'){var drawer=cartDrawer();var temp=document.createElement('div');temp.innerHTML=html;var incoming=temp.querySelector('cart-drawer, #CartDrawer, #Cart-Drawer, .drawer.js-cart-drawer, .cart-drawer');if(drawer&&incoming){drawer.replaceWith(incoming);done=true;}}});return done;}
async function fetchCart(){var response=await fetch(route('cart.js'),{headers:{'Accept':'application/json'},credentials:'same-origin'});return response.json();}
function updateCartBubble(count){count=Number(count||0);var selector='#cart-icon-bubble, .cart-count-bubble, [data-cart-count-bubble], #CartCount, .site-header__cart-count, .cart__badge, .header__icon--cart .cart-count';document.querySelectorAll(selector).forEach(function(el){if(el.closest('cart-drawer, #CartDrawer, #Cart-Drawer, .cart-drawer, .drawer.js-cart-drawer')) return;var holder=el.querySelector('[aria-hidden="true"]')||el.querySelector('.cart-count, .cart-count-bubble__text')||el.firstElementChild||el;holder.textContent=String(count);el.setAttribute('data-cart-count',String(count));el.classList.toggle('is-empty',count===0);el.classList.toggle('hidden',count===0);if('hidden' in el) el.hidden=count===0;});}
function markDrawerFilled(count){var drawer=cartDrawer();if(!drawer) return;var show=Number(count||0)>0;['.cart-drawer__content','.cart-drawer__footer'].forEach(function(selector){var el=drawer.querySelector(selector);if(!el) return;el.hidden=!show;el.style.display=show?'':'none';});var empty=drawer.querySelector('.cart-drawer__empty-content');if(empty){empty.hidden=show;empty.style.display=show?'none':'';}drawer.querySelectorAll('.checkout-buttons, .verna-pay, .sc-cart-guarantee').forEach(function(el){el.hidden=!show;el.style.display=show?'':'none';});drawer.setAttribute('data-sc-cart-count',String(count||0));}
function dispatchCartEvents(cart){['cart:updated','cart:refresh','dispatch:cart-drawer:refresh','ajaxProduct:added'].forEach(function(name){try{document.dispatchEvent(new CustomEvent(name,{bubbles:true,detail:{cart:cart,source:'sports-cave-wall-visualizer'}}));}catch(error){}});}
function elevateCartDrawer(){var drawer=cartDrawer();if(!drawer) return false;document.body.classList.add('sc-wall-cart-layer');if(overlay) overlay.style.setProperty('z-index','2147483600','important');var section=drawer.closest('[id^="shopify-section-"],.shopify-section');if(section){section.style.setProperty('position','relative','important');section.style.setProperty('z-index','2147483646','important');}drawer.style.setProperty('z-index','2147483647','important');var backdrop=document.querySelector('[data-sc-cart-backdrop],.sc-cart-backdrop,[data-drawer-overlay]');if(backdrop){backdrop.style.setProperty('z-index','2147483645','important');if(drawer.getAttribute('aria-hidden')==='false'||drawer.classList.contains('is-open')){backdrop.classList.remove('hidden');backdrop.setAttribute('aria-hidden','false');}}return true;}
function verifyCartDrawerLayer(){if(!overlay||overlay.hidden) return;var drawer=cartDrawer();if(!drawer) return;var rect=drawer.getBoundingClientRect();if(rect.width<20||rect.height<20) return;var x=Math.max(2,Math.min(window.innerWidth-2,rect.left+Math.min(rect.width*.5,Math.max(12,rect.width-12))));var y=Math.max(2,Math.min(window.innerHeight-2,rect.top+Math.min(72,Math.max(12,rect.height-12))));var topEl=document.elementFromPoint(x,y);if(topEl&&(topEl===drawer||drawer.contains(topEl))) return;closeDialog();}
function openCartDrawer(){
 var drawer=cartDrawer();
 if(!drawer){closeDialog();return;}
 elevateCartDrawer();
 var detail={source:'sports-cave-wall-visualizer',opener:overlay.hidden?null:stickySecure};
 document.dispatchEvent(new CustomEvent('dispatch:cart-drawer:open',{bubbles:true,detail:detail}));
 document.dispatchEvent(new CustomEvent('cart:open',{bubbles:true,detail:detail}));
 if(!drawerIsOpen(drawer)){
  if(typeof drawer.open==='function')drawer.open(detail.opener);
  else{
   drawer.setAttribute('open','');drawer.setAttribute('aria-hidden','false');drawer.removeAttribute('inert');
   drawer.classList.add('is-open','active','open');document.body.classList.add('drawer-open','cart-drawer-open');
  }
 }
 window.setTimeout(function(){
  if(drawerIsOpen(cartDrawer())){elevateCartDrawer();verifyCartDrawerLayer();}
  else clearCartLayerIfClosed();
 },450);
}
async function renderCart(ids,addJson){if(addJson&&addJson.sections){applySections(addJson.sections);}else if(ids.length){try{var response=await fetch(route('?sections='+encodeURIComponent(ids.join(','))),{headers:{'Accept':'application/json'},credentials:'same-origin'});if(response.ok) applySections(await response.json());}catch(error){}}var cart=null;try{cart=await fetchCart();}catch(error){}var count=cart&&typeof cart.item_count==='number'?cart.item_count:1;updateCartBubble(count);markDrawerFilled(count);dispatchCartEvents(cart);return cart;}
function editionArchived(){return root.getAttribute('data-edition-expired')==='1';}
function setCartLoading(loading){
if(!stickySecure) return;
cartBusy=!!loading;stickySecure.classList.toggle('is-loading',!!loading);
if(loading){
stickySecure.disabled=true;
cartAddedUntil=0;stickySecure.classList.remove('is-added');stickySecure.setAttribute('aria-busy','true');
setStickyCartState();return;
}
stickySecure.removeAttribute('aria-busy');
setStickyCartState();
}
function selectedVariantForCart(){
var variant=currentVariant();
if(variant&&variant.id) return variant;
var picker=productPickerFor(root);
var secure=picker?picker.querySelector('.sc-secure-edition'):null;
var idInput=secure?secure.querySelector('input[name="id"], [data-sc-secure-edition-variant-input]'):null;
var id=Number(idInput&&idInput.value||0);
if(id){
var matched=VARIANTS.find(function(item){return item&&Number(item.id)===id;});
if(matched) return matched;
return {id:id};
}
return VARIANTS[0]||null;
}
async function addSelectedVariantToCart(){
if(!stickySecure||cartBusy||stickySecure.disabled||editionArchived()) return;
var cartSession=dialogSession;
var variant=selectedVariantForCart();
if(!variant||!variant.id||variant.available===false){
if(stickyCartError){stickyCartError.textContent='Could not identify this edition. Please try again.';stickyCartError.classList.add('is-visible');}
return;
}
setCartLoading(true);
if(stickyCartError){stickyCartError.textContent='';stickyCartError.classList.remove('is-visible');}
var ids=sectionIds();
var picker=productPickerFor(root);
var secure=picker?picker.querySelector('.sc-secure-edition'):null;
var pageForm=secure?secure.querySelector('form'):null;
var fd=pageForm?new FormData(pageForm):new FormData();
fd.set('id',String(variant.id));
fd.set('quantity','1');
if(state.previewId) fd.set('properties[_wall_preview_id]',String(state.previewId));
if(state.clientPreviewId) fd.set('properties[_wall_preview_client_id]',String(state.clientPreviewId));
if(ids.length){fd.set('sections',ids.join(','));fd.set('sections_url',window.location.pathname);}
try{
var response=await fetch(route('cart/add.js'),{method:'POST',headers:{'Accept':'application/json'},body:fd,credentials:'same-origin'});
var json=null;
try{json=await response.json();}catch(error){}
if(!response.ok) throw new Error(json&&(json.description||json.message)?(json.description||json.message):'Cart add failed');
cartAddedUntil=Date.now()+1300;stickySecure.classList.remove('is-loading');stickySecure.classList.add('is-added');setStickyCartState();
window.clearTimeout(cartSuccessTimer);cartSuccessTimer=window.setTimeout(function(){cartAddedUntil=0;stickySecure.classList.remove('is-added');setStickyCartState();},1300);
engagement.event('wall_preview_add_to_cart');if(state.previewId) emitPreviewEvent('WallPreviewAddedToCart');
await renderCart(ids,json);
window.setTimeout(openCartDrawer,60);
}catch(error){
if(stickyCartError&&cartSession===dialogSession&&!overlay.hidden){stickyCartError.textContent=(error&&error.message)?error.message:'Could not add this edition. Please try again.';stickyCartError.classList.add('is-visible');}
}finally{
setCartLoading(false);
}
}
function rememberDownloadIdentity(identity){if(!identity||identity.source==='logged_in') return;try{window.sessionStorage.setItem(DOWNLOAD_IDENTITY_KEY,JSON.stringify({email:identity.email,name:identity.name}));}catch(error){}}
function setDownloadError(value){if(downloadError) downloadError.textContent=value||'';}
var downloadConsentError='Tick the box to download your wall preview.';
function updateDownloadConsent(){
 if(!downloadConfirm)return;
 downloadConfirm.setAttribute('aria-disabled',String(!downloadConsent?.checked));
 if(downloadConsent?.checked&&downloadError?.textContent===downloadConsentError)setDownloadError('');
}
function openDownloadGate(){if(!downloadGate||!state.confirmed) return;var identity=loggedInIdentity()||sessionDownloadIdentity();if(downloadName) downloadName.value=identity&&identity.name?identity.name:'';if(downloadEmail) downloadEmail.value=identity&&identity.email?identity.email:'';if(downloadConsent) downloadConsent.checked=true;updateDownloadConsent();setDownloadError('');downloadGate.hidden=false;downloadGate.setAttribute('aria-hidden','false');setPreviewActionState();window.setTimeout(function(){var target=(downloadName&&!downloadName.value)?downloadName:(downloadEmail&&!downloadEmail.value)?downloadEmail:downloadName;if(target&&!overlay.hidden&&!downloadGate.hidden){try{target.focus();}catch(error){}}},30);}
function closeDownloadGate(){if(!downloadGate) return;downloadGate.setAttribute('aria-hidden','true');downloadGate.hidden=true;setDownloadError('');if(downloadConfirm)downloadConfirm.disabled=false;setPreviewActionState();}
function dismissDownloadGate(){
 closeDownloadGate();
 (saveButton||closeButton).focus({preventScroll:true});
}
function downloadIdentityFromGate(){var name=clean(downloadName?downloadName.value:'');var email=String(downloadEmail?downloadEmail.value:'').trim().toLowerCase();if(name.length<2){setDownloadError('Enter your name.');if(downloadName) downloadName.focus();return null;}if(!validIdentityEmail(email)){setDownloadError('Enter a valid email address.');if(downloadEmail) downloadEmail.focus();return null;}var logged=loggedInIdentity();return {email:email,name:name,shopifyCustomerId:logged&&logged.shopifyCustomerId?logged.shopifyCustomerId:'',source:logged&&logged.email===email?'logged_in':'guest'};}
function requestDownloadPreview(event){if(event){event.preventDefault();event.stopPropagation();}if(!saveButton||!ensurePreviewActionPlacement()) return;openDownloadGate();}
async function downloadConfirmedPreview(){
 if(!state.confirmed||!downloadConfirm||downloadConfirm.disabled)return;
 if(!downloadConsent?.checked){
  setDownloadError(downloadConsentError);
  downloadConsent?.focus();
  return;
 }
 var identity=downloadIdentityFromGate();
 if(!identity)return;
 rememberDownloadIdentity(identity);
 downloadConfirm.disabled=true;
 setDownloadError('');
 var downloadSession=dialogSession;
 var revision=assetRevision;
 var metadata=archiveMetadata(identity);
 try{
  var ready=await ensureSavedPreviewAsset();
  if(downloadSession!==dialogSession||overlay.hidden||downloadGate.hidden)return;
  if(!downloadConsent?.checked){
   setDownloadError(downloadConsentError);
   downloadConsent?.focus();
   return;
  }
  if(!ready||!savedBlob||assetRevision!==revision)throw new Error('Preview image unavailable');
  downloadBlob(savedBlob);
  metadata.set('downloaded_at',new Date().toISOString());
  fireLocalPreviewEvent('WallPreviewDownloaded');
  fireLocalPreviewEvent('wall_preview_downloaded');
  engagement.event('wall_preview_downloaded');
  state.clientPreviewId=makeId('preview');
  metadata.set('client_preview_id',state.clientPreviewId);
  state.previewId='';state.shareUrl='';state.storageSaved=false;state.storageAccepted=false;state.archiveStatus='';
  closeDownloadGate();
  // Render immediately from the same placement; only the shopper's copy has branding.
  var staffImage=buildCompositeCanvas(false,3200,8000000).then(function(canvas){return canvasToBlob(canvas,'image/jpeg',.92);});
  staffImage.catch(function(){});
  if(marketingForm)metadata.set('signup_requested','1');
  // Archive the completed image without waiting for Shopify's signup form.
  queueDownloadedPreview(staffImage,metadata).catch(function(){});
  subscribeDownloadIdentity(identity);
 }catch(error){
  if(downloadSession===dialogSession&&!overlay.hidden)setDownloadError('Could not prepare this preview. Please try again.');
 }finally{
  if(downloadSession===dialogSession&&!overlay.hidden)downloadConfirm.disabled=false;
 }
}
function subscribeDownloadIdentity(identity){
 if(!marketingForm)return Promise.resolve(false);
 var parts=identity.name.split(' ');
 return new Promise(function(resolve){
  var settled=false,timer=window.setTimeout(function(){finish(false);},10000);
  function finish(submitted){if(settled)return;settled=true;window.clearTimeout(timer);resolve(submitted);}
  function submit(){
   if(settled||!marketingForm.isConnected){finish(false);return;}
   try{
    marketingForm.elements.namedItem('contact[email]').value=identity.email;
    marketingForm.elements.namedItem('contact[first_name]').value=parts[0];
    marketingForm.elements.namedItem('contact[last_name]').value=parts.slice(1).join(' ');
    marketingForm.submit();
    finish(true);
   }catch(error){finish(false);}
  }
  try{
   var captcha=window.Shopify?.captcha;
   if(captcha?.protect)captcha.protect(marketingForm,submit);
   else submit();
  }catch(error){finish(false);}
 });
}
function downloadBlob(blob){var url=URL.createObjectURL(blob);var link=document.createElement('a');link.href=url;link.download=previewFilename();document.body.appendChild(link);link.click();link.remove();window.setTimeout(function(){URL.revokeObjectURL(url);},1800);}
function canNativeShareFile(file){try{return !!(navigator.share&&navigator.canShare&&navigator.canShare({files:[file]}));}catch(error){return false;}}
function setSharePreviewLabel(text){var label=text||'Share Preview';if(sharePreviewLabel) sharePreviewLabel.textContent=label;if(sharePreviewButton){sharePreviewButton.setAttribute('aria-label',label);sharePreviewButton.setAttribute('title',label);}}
function copyShareText(text){try{if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(text).catch(function(){});return true;}}catch(error){}try{var area=document.createElement('textarea');area.value=text;area.setAttribute('readonly','');area.style.position='fixed';area.style.left='-9999px';document.body.appendChild(area);area.select();var ok=document.execCommand('copy');area.remove();return !!ok;}catch(error){return false;}}
function shareConfirmedPreview(event){
if(event){event.preventDefault();event.stopPropagation();}
if(!sharePreviewButton||!ensurePreviewActionPlacement()) return;
var productUrl=shareProductUrl();
var productTitle=String(root.getAttribute('data-product-title')||'Sports Cave Edition').trim();
var shareText='See '+productTitle+' on my wall. @sportscaveshop\n'+productUrl;
if(!savedFile&&savedBlob){try{savedFile=new File([savedBlob],previewFilename(),{type:'image/jpeg'});}catch(fileError){savedFile=null;}}
try{
sharePreviewButton.disabled=true;
setSharePreviewLabel('Opening Share…');
var shareSession=dialogSession;
var sharePromise=null;
if(savedFile&&canNativeShareFile(savedFile)){
sharePromise=navigator.share({files:[savedFile],title:productTitle+' | Sports Cave',text:shareText});
}else if(navigator.share){
sharePromise=navigator.share({title:productTitle+' | Sports Cave',text:shareText,url:productUrl});
}else{
copyShareText(shareText);
setSharePreviewLabel('Link Copied ✓');
sharePreviewButton.disabled=false;
primePreviewActionAsset();
return;
}
Promise.resolve(sharePromise).then(function(){
if(shareSession!==dialogSession||overlay.hidden)return;
emitPreviewEvent('WallPreviewShared');
setSharePreviewLabel('Shared ✓');
}).catch(function(error){
if(shareSession!==dialogSession||overlay.hidden)return;
if(error&&error.name==='AbortError'){setSharePreviewLabel('Share Preview');}
else{copyShareText(shareText);setSharePreviewLabel('Link Copied ✓');}
}).finally(function(){
window.setTimeout(function(){
if(shareSession===dialogSession&&!overlay.hidden&&state.photoReady&&previewIsReady()&&!artCanvas.hidden){sharePreviewButton.disabled=false;setSharePreviewLabel('Share Preview');}
},900);
});
primePreviewActionAsset();
}catch(error){
copyShareText(shareText);
setSharePreviewLabel('Link Copied ✓');
sharePreviewButton.disabled=false;
primePreviewActionAsset();
}
}
function closeSharePopup(){}
function emitPreviewEvent(name,extra){fireLocalPreviewEvent(name,extra);var aliases={WallPreviewDownloaded:'wall_preview_downloaded',WallPreviewShared:'wall_preview_shared',WallPreviewAddedToCart:'wall_preview_add_to_cart'};if(aliases[name]) fireLocalPreviewEvent(aliases[name],extra);if(!state.previewId||['WallPreviewDownloaded','WallPreviewShared','WallPreviewAddedToCart'].indexOf(name)<0) return;var endpoint=String(root.getAttribute('data-wall-inbox-url')||'').trim();if(!endpoint) return;try{fetch(endpoint+'/'+encodeURIComponent(state.previewId)+'/events',{method:'POST',headers:{'Accept':'application/json','Content-Type':'application/json','X-Wall-Preview-Token':sessionId},body:JSON.stringify({event_name:name,event_id:makeId(),occurred_at:new Date().toISOString()}),mode:'cors',credentials:'omit',keepalive:true}).catch(function(){});}catch(error){}}
function applyPreviewSize(){
 var largest=estimateSizes().at(-1)?.widthCm||87;
 var width=state.sizeInfo?.widthCm||largest;
 state.artWidthPercent=calibration?clamp(100*calibration.length*width/calibration.cm,3,500)
  :previewBaseWidth()*(customSize??width/largest);
 artCanvas.style.width=state.artWidthPercent.toFixed(2)+'%';
}
function beginDrag(event){if(!previewIsReady()||artCanvas.hidden||resizeGesture||state.dragging||event.button!==0)return;event.preventDefault();savedBlob=null;assetRevision+=1;assetPromise=null;savedFile=null;state.dragging=true;state.dragPointerId=event.pointerId;state.dragStartX=event.clientX;state.dragStartY=event.clientY;state.dragStartCenterX=state.centerX;state.dragStartCenterY=state.centerY;artCanvas.classList.add('is-dragging');if(artCanvas.setPointerCapture){try{artCanvas.setPointerCapture(event.pointerId);}catch(error){}}}
function endDrag(event){if(!state.dragging) return;if(event&&state.dragPointerId!==null&&event.pointerId!==state.dragPointerId) return;state.dragging=false;artCanvas.classList.remove('is-dragging');if(event&&artCanvas.releasePointerCapture){try{artCanvas.releasePointerCapture(event.pointerId);}catch(error){}}state.dragPointerId=null;if(state.hasDraggedPlacement){window.setTimeout(primePreviewActionAsset,60);}}
function invalidateComposite(){savedBlob=null;savedFile=null;assetRevision+=1;assetPromise=null;}
function renderSizeButtons(){sizeButtons.forEach(function(button,index){var info=parseSizeInfo(button.getAttribute('data-size-raw')||'',index);button.__scSizeInfo=info;var raw=button.getAttribute('data-size-raw')||'',label=raw.replace(/\s*[-��]\s*\d[\s\S]*$/,'').trim();button.querySelector('span').textContent=label||raw;button.setAttribute('aria-label',raw);button.title=raw;var dims=button.querySelector('[data-sc-wall-size-dims]');if(dims)dims.textContent=formatSize(info,state.unit);});}
function selectSizeButton(button,syncPicker){
 if(!button||button.disabled)return;
 var next=clean(button.getAttribute('data-size-raw')||'');
 if(next!==state.sizeRaw||syncPicker){
  customSize=null;endResize();invalidateComposite();
 }
 state.sizeRaw=next;state.sizeInfo=button.__scSizeInfo||parseSizeInfo(next,0);
 sizeButtons.forEach(function(b){b.setAttribute('aria-pressed',b===button?'true':'false');});
 if(syncPicker)syncSizeToPicker(state.sizeRaw,state.sizeInfo.token);
 if(previewIsReady()&&!artCanvas.hidden){
  applyPreviewSize();
  requestArtworkEffectsSync();
  window.setTimeout(primePreviewActionAsset,30);
 }
 setStickyCartState();
}
function syncSizeAvailabilityFromPicker(){
 var selected=selectedOptions(),sizeIndex=PRODUCT_OPTS.findIndex(function(o){return /size/i.test(o);});
 sizeButtons.forEach(function(button){var value=button.getAttribute('data-size-raw');button.disabled=editionArchived()||!VARIANTS.some(function(v){return v.available&&v.options.every(function(o,i){return i===sizeIndex?o===value:!selected[i]||o===selected[i];});});});
}
function setStickyCartState(){
 if(!stickySecure)return;var variant=currentVariant(),archived=editionArchived();var unavailable=archived||!variant||!variant.available||!previewIsReady()||artCanvas.hidden||!downloadGate.hidden;
 var added=Date.now()<cartAddedUntil;stickySecure.disabled=unavailable||cartBusy||added;stickySecure.setAttribute('aria-disabled',String(stickySecure.disabled));
 stickyCartLabel.textContent=added?'Added':cartBusy?'Adding...':archived?'Edition Archived':(!variant||!variant.available?'Unavailable':'Add to cart');
}
function setPreviewActionState(){
 var ready=previewIsReady()&&!artCanvas.hidden&&downloadGate.hidden;
 saveWrap.hidden=!state.photoReady;
 scaleButton.disabled=state.photoReady&&artCanvas.hidden;
 saveButton.disabled=!ready;
 sharePreviewButton.disabled=!ready;
 if(cartActions)cartActions.hidden=!state.photoReady||!!measurement;
 setStickyCartState();
}
function primePreviewActionAsset(){if(!savedBlob&&previewIsReady()&&!artCanvas.hidden)ensureSavedPreviewAsset();}
function ensurePreviewActionPlacement(){if(!previewIsReady()||artCanvas.hidden)return false;state.confirmed=true;return true;}

root.scWallOpen=showDialog;
root.scWallDestroy=function(){window.clearTimeout(cartSuccessTimer);closeDialog();stopLiveCamera();detach.forEach(function(fn){fn();});layoutObserver?.disconnect();delete root.scWallOpen;};
var lastMainCloseAt=0;
function handleDelegatedMainClose(event){
var target=event.target&&event.target.closest?event.target.closest('[data-sc-wall-close],[data-sc-wall-intro-close],[data-sc-wall-continue]'):null;
if(!target||overlay.hidden||!overlay.contains(target)) return;
if(event.type==='click'&&Date.now()-lastMainCloseAt<700){event.preventDefault();event.stopPropagation();return;}
lastMainCloseAt=Date.now();
event.preventDefault();
event.stopPropagation();
if(event.stopImmediatePropagation) event.stopImmediatePropagation();
closeDialog();
}
// Close on touchend/click, not pointerup: consume the gesture before unmounting.
listen(window,'touchend',handleDelegatedMainClose,{capture:true,passive:false});
listen(window,'click',handleDelegatedMainClose,true);
listen(stickySecure,'click',addSelectedVariantToCart);
listen(document,'cart:close',clearCartLayerIfClosed);
listen(document,'on:cart-drawer:after-close',clearCartLayerIfClosed);
listen(cameraButton,'click',function(){if(!cameraStream&&!cameraCaptureBusy)startRearCamera();});
listen(uploadButton,'click',chooseUpload);listen(cameraLibrary,'click',chooseUploadFromCamera);
listen(cameraCapture,'click',captureRearCamera);

listen(artRetry,'click',function(){autoPlacePhoto(photoLoadSeq);});
[cameraInput,uploadInput].forEach(function(input){listen(input,'change',function(){if(input.files?.[0])activatePhoto(input.files[0],input===cameraInput);});});
listen(cameraVideo,'touchstart',beginCameraPinch,{passive:false});listen(cameraVideo,'touchmove',moveCameraPinch,{passive:false});
listen(cameraVideo,'touchend',endCameraPinch,{passive:true});listen(cameraVideo,'touchcancel',endCameraPinch,{passive:true});
listen(overlay,'click',function(e){if(e.target===overlay)closeDialog();});
listen(document,'keydown',function(e){
 if(overlay.hidden||drawerIsOpen(cartDrawer()))return;if(e.key==='Escape'){e.preventDefault();if(!downloadGate.hidden)dismissDownloadGate();else if(measurement)finishMeasurement();else closeDialog();return;}
 if(e.key!=='Tab')return;
 var items=Array.from((!downloadGate.hidden?downloadGate:overlay).querySelectorAll('button:not([disabled]),a[href],input:not([disabled]),select:not([disabled])')).filter(function(n){return n.getClientRects().length;});
 var first=items[0],last=items[items.length-1];
 if(first&&(!overlay.contains(document.activeElement)||(e.shiftKey&&document.activeElement===first)||(!e.shiftKey&&document.activeElement===last))){e.preventDefault();(e.shiftKey?last:first).focus();}
});
listen(window,'resize',requestArtworkEffectsSync,{passive:true});
sizeButtons.forEach(function(button){listen(button,'click',function(){selectSizeButton(button,true);});});
listen(scaleButton,'click',startMeasurement);
listen(skipScale,'click',function(){calibration=null;finishMeasurement();});
listen(cancelScale,'click',finishMeasurement);
listen(root.querySelector('[data-sc-wall-submit-measurement]'),'click',applyMeasurement);
listen(measureDistance,'keydown',function(event){if(event.key==='Enter'){event.preventDefault();applyMeasurement();}});
listen(measureUnit,'change',renderMeasurement);
listen(stage,'pointerdown',tapMeasurePoint);
listen(stage,'touchstart',beginArtworkPinch,{passive:false});
listen(stage,'touchmove',moveArtworkPinch,{passive:false});
listen(stage,'touchend',endArtworkPinch);
listen(stage,'touchcancel',endArtworkPinch);
listen(resizeHandle,'pointerdown',beginHandleResize);
listen(resizeHandle,'pointermove',moveHandleResize);
listen(resizeHandle,'lostpointercapture',endResize);
listen(resizeHandle,'keydown',resizeWithKeys);
listen(resizeHandle,'blur',function(){if(!resizeGesture)sizeEstimate.hidden=true;});
listen(artCanvas,'pointerdown',beginDrag);listen(artCanvas,'pointermove',moveDrag);listen(artCanvas,'pointerup',endDrag);listen(artCanvas,'pointercancel',endDrag);listen(artCanvas,'lostpointercapture',endDrag);
var lastPreviewToolTouchAt=0;
function handlePreviewToolActivation(event){
var target=event.target&&event.target.closest?event.target.closest('[data-sc-wall-save],[data-sc-wall-share-preview]'):null;
if(!target||target.disabled||overlay.hidden||!overlay.contains(target)) return;
if(event.type==='click'&&Date.now()-lastPreviewToolTouchAt<700){event.preventDefault();event.stopPropagation();return;}
if(event.type==='touchend') lastPreviewToolTouchAt=Date.now();
event.preventDefault();
event.stopPropagation();
if(event.stopImmediatePropagation) event.stopImmediatePropagation();
if(target.hasAttribute('data-sc-wall-save')) requestDownloadPreview(event);
else if(target.hasAttribute('data-sc-wall-share-preview')) shareConfirmedPreview(event);
}
listen(window,'click',function(event){
 if(!downloadGate||downloadGate.hidden||overlay.hidden||!overlay.contains(event.target))return;
 const target=event.target;
 const close=target.closest?.('[data-sc-wall-download-close]');
 if(!close&&target.closest?.('.sc-wall-v1__download-card'))return;
 event.preventDefault();
 event.stopImmediatePropagation();
 dismissDownloadGate();
},true);

// Capture before theme document-level coordinate/search handlers, for these controls only.
listen(window,'touchend',handlePreviewToolActivation,{capture:true,passive:false});
listen(window,'click',handlePreviewToolActivation,true);
function shieldPreviewToolPointer(event){var target=event.target&&event.target.closest?event.target.closest('[data-sc-wall-save],[data-sc-wall-share-preview],[data-sc-wall-close],[data-sc-wall-download-close]'):null;if(target&&!overlay.hidden&&overlay.contains(target))event.stopImmediatePropagation();}
listen(window,'pointerdown',shieldPreviewToolPointer,true);
listen(window,'pointerup',shieldPreviewToolPointer,true);

listen(downloadConsent,'change',updateDownloadConsent);
listen(downloadConfirm,'click',downloadConfirmedPreview);
listen(document,'change',function(e){var picker=productPickerFor(root);if(!picker||!picker.contains(e.target)||!e.target.matches('input[type="radio"],select'))return;invalidateComposite();syncFromProductPage();});
renderSizeButtons();

if(window.ResizeObserver){layoutObserver=new ResizeObserver(requestArtworkEffectsSync);layoutObserver.observe(stage);}
listen(document,'visibilitychange',function(){if(document.hidden&&cameraStream){stopLiveCamera();intro.hidden=false;}});
listen(window,'pagehide',closeDialog);

}
document.addEventListener('sc:wall-preview:hydrate',function(event){init(event.detail.root);});
document.querySelectorAll(ROOT_SELECTOR).forEach(init);
document.addEventListener('shopify:section:load',function(){document.querySelectorAll(ROOT_SELECTOR).forEach(init);});
document.addEventListener('shopify:section:unload',function(event){event.target.querySelectorAll(ROOT_SELECTOR).forEach(function(root){if(root.scWallDestroy)root.scWallDestroy();});});
}());





