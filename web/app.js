'use strict'
const $ = id => document.getElementById(id)
const video = $('video')
const modeNames = {zh:'普通话', news:'新闻播报', en:'English'}
const modeNotes = {
  zh:'适合普通话对话、自拍或演讲。',
  news:'适合中文新闻播音员的正面近景。',
  en:'适合英语对话或演讲，输出英文。'
}
const icons = {
  chain:'<path d="m10 13 4-4m-6 2-3 3a4.25 4.25 0 0 0 6 6l4-4a4.25 4.25 0 0 0 0-6M16 13l3-3a4.25 4.25 0 0 0-6-6L9 8a4.25 4.25 0 0 0 0 6"/>',
  cloud:'<path d="M7 18H5.8a4.8 4.8 0 0 1-.3-9.6A6.8 6.8 0 0 1 18.6 10a4 4 0 0 1-.6 8h-1"/><path d="m8.5 14.7 2.4 2.4 4.6-5.2"/>',
  chip:'<rect x="5" y="5" width="14" height="14" rx="3"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3"/>',
  list:'<path d="M9 6h12M9 12h12M9 18h12M3 6h1M3 12h1M3 18h1"/>',
  upload:'<path d="M12 16V3 M6 9l6-6 6 6 M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>',
  help:'<circle cx="12" cy="12" r="9.3"/><path d="M9.3 9a2.75 2.75 0 0 1 5.4.6c0 2.3-2.7 2-2.7 4M12 17h.01"/>',
  info:'<circle cx="12" cy="12" r="9.4"/><path d="M12 11v5m0-9h.01"/>',
  shield:'<path d="M12 2.2 20 5v6c0 5.6-3.7 8.5-8 10.8C7.7 19.5 4 16.6 4 11V5Z M8.6 11.7l2.3 2.3 4.7-4.8"/>',
  alert:'<path d="M10.6 4.3a1.6 1.6 0 0 1 2.8 0l8.2 14.2A1.65 1.65 0 0 1 20.2 21H3.8a1.65 1.65 0 0 1-1.4-2.5ZM12 9v4m0 4h.01"/>',
  camera:'<rect x="2" y="5.5" width="13.5" height="13" rx="2.5"/><path d="m15.5 10 5-3.4Q22 6 22 7.5v9q0 1.5-1.5.9l-5-3.4"/>',
  focus:'<path d="M8 3H4a1 1 0 0 0-1 1v4m13-5h4a1 1 0 0 1 1 1v4M8 21H4a1 1 0 0 1-1-1v-4m13 5h4a1 1 0 0 0 1-1v-4"/><circle cx="12" cy="9.5" r="3"/><path d="M7 17c1-4.8 9-4.8 10 0"/>',
  scan:'<path d="M8 3H4a1 1 0 0 0-1 1v4m13-5h4a1 1 0 0 1 1 1v4M8 21H4a1 1 0 0 1-1-1v-4m13 5h4a1 1 0 0 0 1-1v-4M3 12h18"/>',
  circlePlay:'<circle cx="12" cy="12" r="9.3"/><path d="m10 8 6 4-6 4Z" fill="currentColor" stroke-width="1"/>',
  play:'<path d="M6.5 4.5 19 12 6.5 19.5Z" fill="currentColor"/>',
  pause:'<path d="M8 5v14M16 5v14" stroke-width="3.5"/>',
  muted:'<path d="M11 4 5.8 9H2.5v6h3.3l5.2 5ZM16 9l6 6m0-6-6 6"/>',
  copy:'<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M15 5V4a1 1 0 0 0-1-1H5a2 2 0 0 0-2 2v9q0 1 1 1h1"/>',
  save:'<path d="M12 3v12m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>',
  cut:'<circle cx="6" cy="6" r="3.2"/><circle cx="6" cy="18" r="3.2"/><path d="M8 8l12 12M8 16 20 4"/>',
  cc:'<rect x="2" y="4" width="20" height="16" rx="3"/><path d="M10 10a2.5 2.5 0 1 0 0 4m8-4a2.5 2.5 0 1 0 0 4"/>',
  expand:'<path d="M3 9V4h5m8 0h5v5m0 6v5h-5m-8 0H3v-5"/>',
  down:'<path d="m6.5 9 5.5 5.5L17.5 9"/>',
  close:'<path d="M6 6l12 12M6 18 18 6"/>',
  ok:'<circle cx="12" cy="12" r="9.2"/><path d="m8 12 3 3 5-6"/>'
}
function icon(name) {
  return '<svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'+icons[name]+'</svg>'
}
document.querySelectorAll('i[data-icon]').forEach(i=>{i.innerHTML=icon(i.dataset.icon)})
function make(tag, cls, text) {
  const el = document.createElement(tag)
  if(cls) el.className = cls
  if(text !== undefined) el.textContent = text
  return el
}
function visible(id, yes){ $(id).hidden = !yes }
const pad = (n,w=2)=>String(n).padStart(w,'0')
const clamp = (x,a,b)=>Math.min(b,Math.max(a,x))
function timecode(t, precise=false) {
  const ms = Math.max(0,Math.round(t*1000))
  const h = Math.floor(ms/3600000)
  return (h ? pad(h)+':' : '')+pad(Math.floor(ms/60000)%60)+':'+pad(Math.floor(ms/1000)%60)+(precise?'.'+Math.floor(ms%1000/100):'')
}
function srtTime(t) {
  const n = Math.round((S.offset+t)*1000)
  return pad(Math.floor(n/3600000))+':'+pad(Math.floor(n/60000)%60)+':'+pad(Math.floor(n/1000)%60)+','+pad(n%1000,3)
}
function canvasSize(canvas) {
  const {width:w,height:h}=canvas.getBoundingClientRect()
  if(!w||!h)return null
  const ratio=Math.min(3,window.devicePixelRatio||1)
  canvas.width=Math.round(w*ratio)
  canvas.height=Math.round(h*ratio)
  const ctx=canvas.getContext('2d')
  ctx.scale(ratio,ratio)
  return [ctx,w,h]
}

// The empty viewer uses a parametric lip contour. Once a clip has been read,
// its own measured aperture replaces the illustration on the timeline.
function drawLips() {
  const view=canvasSize($('lipArt'))
  if(!view)return
  const [ctx,w,h]=view
  ctx.translate(w/2,h/2)
  const scale=Math.min(w/335,h/146)
  ctx.scale(scale,scale)
  ctx.lineWidth=1.5
  ctx.strokeStyle='#78a8cf87'
  for(const side of [-1,1]) for(const v of [-1,1]){
    ctx.beginPath()
    ctx.moveTo(side*132,v*57)
    ctx.lineTo(side*147,v*57)
    ctx.quadraticCurveTo(side*152,v*57,side*152,v*52)
    ctx.lineTo(side*152,v*38)
    ctx.stroke()
  }
  const grad=ctx.createLinearGradient(-120,0,120,0)
  grad.addColorStop(0,'#4d92ff')
  grad.addColorStop(.45,'#88f6f2')
  grad.addColorStop(1,'#51b5ec')
  ctx.fillStyle=grad
  ctx.strokeStyle=grad
  function contour(x,top,j) {
    const u=Math.abs(x),s=Math.max(0,1-u*u)
    const inner=top?(-7*s-3*Math.exp(-((u-.28)**2)/.03)+2*s*u):10*s**1.65
    const outer=top?-(36+13*Math.exp(-((u-.245)**2)/.032))*s**1.65:44*s**1.7
    return inner+(outer-inner)*j+(1.25*Math.sin(8*x)+2.5)*s-1
  }
  for(const top of [true,false]){
    for(let j=0;j<=10;j++){
      ctx.beginPath()
      for(let i=-52;i<=52;i++){
        const u=i/52, x=118*u
        const y=contour(u,top,j/10)
        ctx.lineTo(x,y)
      }
      ctx.globalAlpha=j===10?.72:j===0?.61:.19
      ctx.lineWidth=j===10?1:0.65
      ctx.stroke()
      for(let k=-38;k<=38;k++){
        const u=Math.sin(k/39*1.42), x=118*u
        const y=contour(u,top,j/10)
        ctx.beginPath()
        ctx.globalAlpha=.5+.4*Math.cos(k*.1-j*.33)**2
        const r=(j%5===0?1.35:.94)*(1-.56*u*u)
        ctx.arc(x,y,r,0,2*Math.PI)
        ctx.fill()
      }
    }
  }
  ctx.globalAlpha=1
}

const state={
  file:null, url:null, name:'', sourcePage:'', selection:null, duration:0, offset:0, mode:'zh', report:null, busy:null, dirty:false, phrases:[],
  live:null, recorder:null, recording:false, keepVideo:false, pendingId:0, pendingStream:false,
  closing:false, focus:null, marking:false, stopAt:null, timer:null, startClock:0, worker:null
}
const S=state
const proof={provider:'deepseek',choice:'deepseek',source:null,saved:false,local:false,budget:null,
  readError:false,ready:false,requesting:false,fromRun:false,revision:0}
let toastId
function toast(text) {
  clearTimeout(toastId)
  $('toast').textContent=text
  visible('toast',true)
  toastId=setTimeout(()=>visible('toast',false),2800)
}
function error(text) {
  visible('error',!!text)
  $('error').querySelector('span').textContent=text||''
  if(text)$('error').scrollIntoView({block:'nearest',behavior:'instant'})
}
function confirmAction(head,body,action='继续') {
  if($('confirm').open)return Promise.resolve(false)
  return new Promise(resolve=>{
    const d=$('confirm')
    $('confirmHead').textContent=head
    $('confirmBody').textContent=body
    $('proceed').textContent=action
    d.returnValue=''
    d.onclose=()=>resolve(d.returnValue==='ok')
    d.showModal()
    $('stay').focus()
  })
}
async function canReplace() {
  if(!S.dirty&&!S.keepVideo)return true
  return confirmAction('要替换当前视频吗？','尚未导出的文字或未另存的录像会丢失。','替换')
}

function chooseMode(mode) {
  S.mode=mode
  document.querySelectorAll('[data-mode]').forEach(btn=>btn.setAttribute('aria-pressed',String(btn.dataset.mode===mode)))
  $('modeNote').textContent=modeNotes[mode]
  refresh()
}
function refresh() {
  const ready=!!S.file&&!S.live
  const blocked=!!S.busy||S.pendingStream
  const reading=S.busy==='read'
  const loading=S.busy==='load'
  visible('landing',!ready&&!S.live)
  visible('video',ready||S.live)
  visible('sourceActions',ready)
  visible('controls',ready&&!S.marking)
  visible('videoBadge',ready&&!S.marking)
  visible('cameraPanel',S.live)
  visible('clipline',ready)
  visible('samples',!ready&&!S.live)
  visible('saveRecording',ready&&S.file?.recorded)
  visible('shortlist',ready&&S.mode==='zh')
  $('shortlist').disabled=blocked||S.marking
  $('relink').disabled=blocked||S.marking
  $('shortlist').querySelector('span').textContent=S.phrases.length?'比对 '+S.phrases.length+' 句':'短句比对'
  $('shortlist').classList.toggle('configured',S.phrases.length>0)
  visible('rangeEdit',ready&&$('trim').getAttribute('aria-expanded')==='true')
  visible('pending',loading||S.pendingStream)
  visible('working',reading)
  visible('blank',!reading&&!S.report)
  visible('report',!reading&&S.report)
  $('player').classList.toggle('view',ready||!!S.live)
  $('run').disabled=!ready||blocked||S.marking
  $('correct').disabled=blocked
  $('readingStyle').disabled=blocked||!!S.live
  $('topic').disabled=blocked||!!S.live
  showReadingOptions()
  $('modelSettings').disabled=blocked||!!S.live
  $('run').querySelector('span').textContent=reading?'正在识别':S.report?'重新识别':'开始识别'
  for(const id of ['replace','cameraAgain','linkAgain','clear','trim','mark','openFile','openLink','openCamera','sampleEn','sampleZh','from','to','setFrom','setTo','allTime']){
    $(id).disabled=blocked
  }
  document.querySelectorAll('[data-mode]').forEach(b=>b.disabled=blocked)
  $('subtitles').disabled=!S.report
  if(!S.report){
    $('blankTitle').textContent=S.live?'等待录制完成':ready?'已准备好识别':'等待导入视频'
    $('blankHint').innerHTML=S.live?'录制完成后可预览视频，<br>再选择语言并开始识别。':ready?'选择语言和场景，点击「开始识别」。<br>结果会显示在这里。':'识别后可按时间回放、修改文字，<br>再导出 TXT 或 SRT 字幕。'
  }
  refreshTextActions()
  if(!ready&&!S.live)drawLips()
  updateFocus()
  updatePlay()
}
function refreshTextActions(){
  const ready=S.report&&!S.busy&&!S.live
  const hasText=ready&&S.report.segments.some(r=>r.text.trim())
  $('copy').disabled=$('txt').disabled=$('srt').disabled=!hasText
  // The comparison still contains both saved versions if every draft was erased.
  $('export').disabled=!hasText&&!(ready&&S.report.correction?.backend)
  if($('export').disabled)hideMenu()
}
function discardReport() {
  S.report=null
  S.dirty=false
  $('rows').replaceChildren()
  $('summary').replaceChildren()
  visible('correctionStatus',false)
  $('warnings').textContent=''
  visible('caption',false)
  drawWave()
}
function releaseFile() {
  video.pause()
  video.removeAttribute('src')
  video.srcObject=null
  video.load()
  if(S.url)URL.revokeObjectURL(S.url)
  Object.assign(S,{file:null,url:null,name:'',duration:0,offset:0,sourcePage:'',selection:null,stopAt:null,focus:null,marking:false,keepVideo:false})
  S.phrases=[]
  $('phraseInput').value=''
  $('topic').value=''
  $('trim').setAttribute('aria-expanded','false')
  $('filename').textContent=''
  $('filename').title=''
  $('seek').value=0
  discardReport()
}
function resetRange(){
  $('from').value=S.selection?.start??S.offset
  $('to').value=S.selection?.end??Number((S.offset+S.duration).toFixed(3))
}
function range() {
  const a=Number(($('from').valueAsNumber-S.offset).toFixed(3))
  const b=Number(($('to').valueAsNumber-S.offset).toFixed(3))
  if(!Number.isFinite(a)||!Number.isFinite(b)||a<0||b>S.duration+0.002||b-a<0.48){
    throw new Error(S.sourcePage?'请在预览范围内选取至少半秒。需要其他画面时点「另选时段」。':'请在视频时长内选取至少半秒的有效片段。')
  }
  if(b-a>300.001)throw new Error('每次最多识别 5 分钟，请在「截取片段」里调整起止时间。')
  return [a,b]
}
function timeAt() {return S.offset+Math.round(video.currentTime*1000)/1000}
function startJob(kind) {
  S.busy=kind
  S.worker={id:crypto.randomUUID().replaceAll('-',''),controller:new AbortController()}
  error('')
  refresh()
  return S.worker
}
async function endJob(job) {
  if(job.cancelling)await job.cancelling
  if(S.worker!==job)return
  S.busy=null
  S.worker=null
  refresh()
}
function cancelJob() {
  const job=S.worker
  if(!job||job.cancelling)return
  if(S.busy==='read')$('phase').textContent='正在停止识别'
  else if(S.busy==='link')$('linkPhase').textContent='正在停止载入'
  else $('pendingText').textContent='正在取消'
  job.cancelling=fetch('cancel?id='+job.id,{method:'POST',signal:AbortSignal.timeout(15000)}).catch(()=>{})
  job.controller.abort()
}
async function request(job, endpoint, file, params={}) {
  const query=new URLSearchParams({id:job.id,...params})
  const headers={'Content-Type':'application/octet-stream'}
  if(endpoint==='analyse'&&params.lang==='zh'&&S.phrases.length){
    const bytes=new TextEncoder().encode(JSON.stringify(S.phrases))
    headers['X-LipTrace-Choices']=btoa(String.fromCharCode(...bytes))
  }
  if(endpoint==='analyse'&&params.provider==='deepseek'&&params.correct==='1'&&params.style==='meaning'){
    const hint=$('topic').value.trim()
    if(hint)headers['X-LipTrace-Topic']=btoa(String.fromCharCode(...new TextEncoder().encode(hint)))
  }
  const res=await fetch(endpoint+'?'+query,{method:'POST',body:file,signal:job.controller.signal,headers})
  if(!res.ok) {
    const info=await res.json().catch(()=>({}))
    throw new Error(info.error||'本机服务暂时不可用，请重新启动唇迹。')
  }
  return res
}
function explain(e) {
  return e instanceof TypeError?'无法连接本机识别服务，请关闭窗口并重新启动唇迹。':e.message
}
function probe(url,signal,durationHint) {
  return new Promise((resolve,reject)=>{
    const test=document.createElement('video')
    test.muted=true
    test.preload='auto'
    const deadline=setTimeout(()=>done(null),9000)
    const aborted=()=>done(null)
    function done(value) {
      clearTimeout(deadline)
      signal.removeEventListener('abort',aborted)
      test.onloadeddata=test.ondurationchange=test.onerror=test.onseeked=null
      test.removeAttribute('src')
      test.load()
      if(signal.aborted)return reject(new DOMException('已取消','AbortError'))
      resolve(value)
    }
    signal.addEventListener('abort',aborted,{once:true})
    test.onerror=()=>done(null)
    let loaded=false
    function resolveIfReady() {
      if(!loaded||!test.videoWidth)return
      if(Number.isFinite(test.duration)&&test.duration>0)done(test.duration)
    }
    test.onloadeddata=()=>{
      loaded=true
      if(!test.videoWidth)return done(null)
      if(!Number.isFinite(test.duration)||!test.duration) {
        // Chromium's streaming WebM lacks duration until a seek to EOF.
        test.onseeked=()=>done(Number.isFinite(test.duration)&&test.duration>0?test.duration:(durationHint||null))
        test.currentTime=86400
      }else resolveIfReady()
    }
    test.ondurationchange=resolveIfReady
    test.src=url
  })
}
async function importFile(file,{mode,recorded=false,hint,confirmed=false}={}) {
  if(!file||S.busy||S.live||S.pendingStream)return
  if(file.size>512*1024*1024)return error('文件过大，请选择 512 MB 以内的视频。')
  if(!file.size)return error('视频为空，请检查文件或重新录制。')
  if(!confirmed&&!await canReplace())return
  video.pause()
  $('pendingText').textContent='正在读取视频'
  const job=startJob('load')
  try{
    await mountFile(file,job,{mode,recorded,hint})
  }catch(e){
    if(e.name!=='AbortError')error(explain(e))
  }finally{
    await endJob(job)
    syncTime()
  }
}
async function mountFile(file,job,{mode,recorded=false,hint,clip}={}){
  let url=URL.createObjectURL(file)
  try{
    let length=await probe(url,job.controller.signal,hint)
    if(!length){
      $(clip?'linkPhase':'pendingText').textContent='正在本机转换静音预览'
      const converted=await request(job,'preview',file)
      const mp4=await converted.blob()
      URL.revokeObjectURL(url)
      url=URL.createObjectURL(mp4)
      length=await probe(url,job.controller.signal)
    }
    if(!length||!Number.isFinite(length))throw new Error('浏览器无法播放这段视频，请转换成 H.264 MP4。')
    job.controller.signal.throwIfAborted()
    const offset=clip?.offset||0
    if(clip&&Math.min(offset+length,clip.end)-clip.start<0.479){
      throw new Error('所选时间内可用画面不足半秒，请调整起止时间。')
    }
    releaseFile()
    Object.assign(S,{file,url,offset,duration:length,name:file.name||'视频',keepVideo:recorded})
    S.sourcePage=clip?.bilibili||''
    if(clip)S.selection={start:clip.start,end:Number(Math.min(offset+length,clip.end).toFixed(3))}
    $('previewLabel').textContent=S.sourcePage?'B 站片段 · 静音预览':'静音预览'
    visible('relink',!!S.sourcePage)
    S.file.recorded=recorded
    url=null
    $('filename').textContent=S.name
    $('filename').title=S.name
    $('seek').max=length
    $('from').min=$('to').min=offset
    $('from').max=$('to').max=Number((offset+length).toFixed(3))
    resetRange()
    if(clip){
      if(offset||clip.start||clip.end<length-.01)$('trim').setAttribute('aria-expanded','true')
    }else if(length>300){
      $('trim').setAttribute('aria-expanded','true')
      $('to').value=300
      toast('已选取前 5 分钟，可以调整起止时间。')
    }
    video.src=S.url
    if(clip&&clip.start>offset)video.currentTime=clip.start-offset
    video.muted=true
    video.playbackRate=1
    $('speed').textContent='1×'
    if(mode)chooseMode(mode)
    $('subtitles').setAttribute('aria-pressed','true')
    if(recorded)toast('录制完成，确认画面后即可识别。')
  }finally{
    if(url)URL.revokeObjectURL(url)
  }
}
function showLink(value=''){
  if(S.busy||S.live||S.pendingStream||document.querySelector('dialog[open]'))return
  video.pause()
  $('linkForm').reset()
  $('videoLink').value=value.trim()
  visible('linkError',false)
  $('linkDialog').showModal()
  $('videoLink').focus()
}
function linkError(message){
  $('linkError').textContent=message
  visible('linkError',!!message)
}
function progressLink({message,loaded=0,total}){
  $('linkPhase').textContent=message
  const mb=n=>(n/1048576).toFixed(1)
  $('linkBytes').textContent=loaded?(mb(loaded)+(total?' / '+mb(total):'')+' MB'):''
  if(total){
    $('linkMeter').max=total
    $('linkMeter').value=loaded
  }else $('linkMeter').removeAttribute('value')
}
function linkBusy(busy){
  for(const id of ['videoLink','linkFrom','linkTo','loadLink'])$(id).disabled=busy
  $('loadLink').textContent=busy?'正在载入':'载入预览'
  $('cancelLink').textContent=busy?'停止载入':'取消'
  visible('linkNote',!busy)
  visible('linkProgress',busy)
}
function closeLink(){
  if(S.busy==='link')cancelJob()
  else $('linkDialog').close()
}
async function importLink(event){
  event.preventDefault()
  if(S.busy||S.live||S.pendingStream)return
  const url=$('videoLink').value.trim()
  if(!url){
    $('videoLink').focus()
    return linkError('请先粘贴一个视频链接。')
  }
  if(!await canReplace()||!$('linkDialog').open||S.busy)return
  linkError('')
  const job=startJob('link')
  const signal=job.controller.signal
  const endpoint='link?id='+job.id
  const headers={'X-LipTrace-Link':'1','Content-Type':'application/json'}
  const body=JSON.stringify({url,start:$('linkFrom').value.trim(),end:$('linkTo').value.trim()})
  linkBusy(true)
  progressLink({message:'正在解析视频链接'})
  let waiting=true
  async function poll(){
    if(!waiting||signal.aborted)return
    try{
      const status=await fetch(endpoint,{headers,signal})
      if(status.status===200){
        const step=await status.json()
        if(waiting&&!signal.aborted)progressLink(step)
      }
    }catch{/* The POST carries any error. */}
    if(waiting&&!signal.aborted)setTimeout(poll,550)
  }
  setTimeout(poll,450)
  try{
    const response=await fetch(endpoint,{method:'POST',headers,body,signal})
    waiting=false
    if(!response.ok){
      if(response.status===404||response.status===405)throw new Error('请先导出需要的字幕，关闭旧窗口，再双击新版「唇迹.exe」。')
      const msg=await response.json().catch(()=>({}))
      throw new Error(msg.error||'载入失败，请检查视频地址后重试。')
    }
    progressLink({message:'正在准备本机预览'})
    const clip=JSON.parse(response.headers.get('X-LipTrace-Clip'))
    const blob=await response.blob()
    signal.throwIfAborted()
    const file=new File([blob],clip.name,{type:blob.type})
    await mountFile(file,job,{clip})
    $('linkDialog').close()
    toast('视频已载入，确认画面后点击「开始识别」。')
  }catch(err){
    if(!signal.aborted)linkError(explain(err))
  }finally{
    waiting=false
    await endJob(job)
    linkBusy(false)
    syncTime()
    if(signal.aborted)$('linkDialog').close()
    if($('linkDialog').open)$('videoLink').focus()
  }
}
async function sample(mode) {
  if(S.busy||S.live)return
  try{
    const res=await fetch(mode+'.mp4')
    if(!res.ok)throw new Error('本机没有这段样片，请运行安装或修复。')
    const blob=await res.blob()
    await importFile(new File([blob],mode==='zh'?'普通话祝福.mp4':'英语演讲.mp4',{type:'video/mp4'}),{mode})
  }catch(e){error(explain(e))}
}

function stopTracks(){
  const live=S.live
  S.live=null
  if(live)live.getTracks().forEach(t=>t.stop())
  video.srcObject=null
  video.classList.remove('live')
  clearInterval(S.timer)
  S.recording=false
  S.recorder=null
}
function restoreVideo(){
  stopTracks()
  if(S.url){video.src=S.url; video.muted=true}
  refresh()
  syncTime()
}
async function openCamera(){
  if(S.busy||S.live||S.pendingStream||!await canReplace())return
  if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){
    return error('当前浏览器不支持摄像头录制。请使用新版 Edge 或 Chrome，或直接导入视频。')
  }
  video.pause()
  const id=++S.pendingId
  S.pendingStream=true
  $('pendingText').textContent='正在等待摄像头权限'
  error('')
  refresh()
  try{
    const live=await navigator.mediaDevices.getUserMedia({audio:false,video:{
      facingMode:'user',width:{ideal:1280},height:{ideal:720},frameRate:{ideal:25,max:30}
    }})
    if(id!==S.pendingId||S.closing){live.getTracks().forEach(t=>t.stop());return}
    S.live=live
    S.marking=false
    video.classList.add('live')
    video.removeAttribute('src')
    video.srcObject=live
    video.muted=true
    video.playbackRate=1
    $('record').classList.remove('active')
    $('record').querySelector('b').textContent='开始录制'
    $('record').disabled=false
    $('timer').textContent='00:00 / 01:00'
    $('camTips').textContent='正对镜头，保持整张脸清晰可见'
    visible('caption',false)
    await video.play()
    live.getVideoTracks()[0].onended=()=>{
      if(S.live!==live)return
      if(S.recording)finishRecording()
      else restoreVideo()
      error('摄像头已断开。请检查连接后重试。')
    }
  }catch(e){
    if(id!==S.pendingId)return
    if(S.live)restoreVideo()
    const reasons={NotAllowedError:'摄像头权限未开启。请允许当前窗口使用摄像头，或直接导入视频。',
      NotFoundError:'没有找到摄像头。请连接设备后重试，或直接导入视频。',
      NotReadableError:'摄像头可能正被其他应用占用，请关闭占用摄像头的程序后重试。'}
    error(reasons[e.name]||'无法打开摄像头。请检查设备和浏览器权限。')
  }finally{
    if(id===S.pendingId){S.pendingStream=false;refresh()}
  }
}
function finishRecording(){
  if(S.recorder?.state==='recording'){
    $('record').disabled=true
    clearInterval(S.timer)
    S.recorder.stop()
  }
}
function record(){
  if(S.recording)return finishRecording()
  if(!S.live)return
  try{
    const mime=['video/webm;codecs=vp8','video/webm;codecs=vp9','video/webm','video/mp4'].find(v=>MediaRecorder.isTypeSupported(v))
    if(!mime)throw new Error()
    const recorder=new MediaRecorder(S.live,{mimeType:mime,videoBitsPerSecond:4200000})
    const chunks=[]
    recorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data)}
    recorder.onerror=()=>{
      restoreVideo()
      error('录制中断，请检查摄像头后重试。')
    }
    recorder.onstop=async()=>{
      if(S.recorder!==recorder||S.closing)return
      const elapsed=(performance.now()-S.startClock)/1000
      const fmt=mime.split(';')[0]
      const file=new File(chunks,'摄像头录制.'+(fmt.endsWith('mp4')?'mp4':'webm'),{type:fmt})
      restoreVideo()
      if(!file.size||elapsed<0.5)return error('录像太短，请至少录制一句完整的话。')
      await importFile(file,{recorded:true,hint:elapsed,confirmed:true})
    }
    recorder.start(250)
    S.recorder=recorder
    S.recording=true
    S.startClock=performance.now()
    $('record').classList.add('active')
    $('record').querySelector('b').textContent='结束录制'
    $('camTips').textContent='正在录制画面 · 麦克风关闭'
    S.timer=setInterval(()=>{
      const sec=(performance.now()-S.startClock)/1000
      $('timer').textContent=timecode(Math.min(60,sec))+' / 01:00'
      if(sec>=60)finishRecording()
    },125)
  }catch{
    restoreVideo()
    error('此设备无法录制视频，建议改用导入视频。')
  }
}

function updatePlay(){
  const paused=video.paused||video.ended
  $('play').innerHTML=icon(paused?'play':'pause')
  $('play').setAttribute('aria-label',paused?'播放':'暂停')
}
function drawWave(){
  const view=canvasSize($('wave'))
  if(!view||!S.report||!S.duration)return
  const [ctx,w,h]=view
  const {fps,trace,start}=S.report
  const x0=w*start/S.duration, scale=w/(S.duration*fps)
  ctx.beginPath()
  let drawing=false
  trace.forEach((y,i)=>{
    if(y===null){drawing=false;return}
    const px=x0+i*scale, py=h-1-clamp(y*2.25,0,1)*(h-3)
    if(drawing)ctx.lineTo(px,py)
    else ctx.moveTo(px,py)
    drawing=true
  })
  ctx.lineJoin='round'
  ctx.strokeStyle='#80f1e8cc'
  ctx.lineWidth=1.55
  ctx.stroke()
}
function syncTime(){
  if(S.live||!S.file||!S.duration)return
  const t=video.currentTime||0
  $('clock').textContent=timecode(S.offset+t)+' / '+timecode(S.offset+S.duration)
  $('seek').value=t
  $('seek').style.setProperty('--played',clamp(t/S.duration*100,0,100)+'%')
  const rows=S.report?.segments||[]
  const idx=rows.findIndex(v=>v.start<=t&&t<v.end)
  const caption=idx>=0?rows[idx].text:''
  if($('caption').textContent!==caption)$('caption').textContent=caption
  visible('caption',caption&&$('subtitles').getAttribute('aria-pressed')==='true'&&!S.marking)
  $('rows').querySelectorAll('.row').forEach((el,i)=>el.classList.toggle('active',i===idx))
  if(S.stopAt!==null&&t>=S.stopAt){
    const limit=S.stopAt
    S.stopAt=null
    video.pause()
    if(t-limit>0.04)video.currentTime=limit
  }
}
function playTick(){
  if(video.paused||S.live||video.ended)return
  syncTime()
  requestAnimationFrame(playTick)
}
async function playToggle(){
  if(S.live||!S.file||S.marking)return
  S.stopAt=null
  if(!video.paused){video.pause();return}
  try{
    if(S.selection){
      const [begin,end]=range()
      if(video.ended||video.currentTime<begin||video.currentTime>=end-.01)video.currentTime=begin
      S.stopAt=end
    }else if(video.ended||video.currentTime>=S.duration-.01)video.currentTime=0
    await video.play()
  }catch(e){error(e.name==='Error'?e.message:'无法播放预览，请重新导入视频。')}
}
function videoRect(){
  const rect=video.getBoundingClientRect()
  if(!video.videoWidth||!video.videoHeight)return null
  const k=Math.min(rect.width/video.videoWidth,rect.height/video.videoHeight)
  const w=k*video.videoWidth,h=k*video.videoHeight
  return {x:(rect.width-w)/2,y:(rect.height-h)/2,w,h,rect}
}
function updateFocus(){
  const show=S.file&&!S.live&&(S.marking||S.focus)
  visible('focusLayer',show)
  visible('focusHint',S.marking)
  $('focusLayer').classList.toggle('done',!S.marking)
  $('mark').setAttribute('aria-pressed',String(!!show))
  $('mark').querySelector('span').textContent=S.marking?'取消框选':S.focus?'清除框选':'框选人物'
  visible('focusBox',S.focus&&show)
  const rect=show&&videoRect()
  if(!rect||!S.focus)return
  const [x,y,r,b]=S.focus
  Object.assign($('focusBox').style,{left:(rect.x+x*rect.w)+'px',top:(rect.y+y*rect.h)+'px',width:((r-x)*rect.w)+'px',height:((b-y)*rect.h)+'px'})
}
let anchor=null
function point(event){
  const r=videoRect()
  if(!r)return null
  return [clamp((event.clientX-r.rect.left-r.x)/r.w,0,1),clamp((event.clientY-r.rect.top-r.y)/r.h,0,1)]
}
function markMove(event){
  if(!anchor||!S.marking)return
  const p=point(event)
  if(!p)return
  S.focus=[Math.min(p[0],anchor[0]),Math.min(p[1],anchor[1]),Math.max(p[0],anchor[0]),Math.max(p[1],anchor[1])]
  updateFocus()
}
$('mark').onclick=()=>{
  if(!S.file||S.busy)return
  video.pause()
  S.marking=!(S.marking||S.focus)
  S.focus=null
  anchor=null
  error('')
  refresh()
  syncTime()
}
$('focusLayer').onpointerdown=e=>{
  if(!S.marking||e.button!==0)return
  anchor=point(e)
  $('focusLayer').setPointerCapture(e.pointerId)
}
$('focusLayer').onpointermove=markMove
$('focusLayer').onpointerup=e=>{
  if(!anchor||!S.marking)return
  markMove(e)
  anchor=null
  if(!S.focus||S.focus[2]-S.focus[0]<.04||S.focus[3]-S.focus[1]<.04){
    S.focus=null
    toast('范围太小，请拖框圈住一张完整的脸。')
  }else{
    S.marking=false
    toast('已框选人物，识别时只分析框内画面。')
  }
  refresh()
}
$('focusLayer').onpointercancel=()=>{anchor=null;S.focus=null;updateFocus()}
$('trim').onclick=()=>{
  const opening=$('rangeEdit').hidden
  $('trim').setAttribute('aria-expanded',String(opening))
  visible('rangeEdit',opening)
  if(opening)$('rangeEdit').scrollIntoView({block:'nearest'})
}
function rangeLabel(){
  const partial=Number($('from').value)>0.001||Math.abs(Number($('to').value)-S.offset-S.duration)>.003
  $('trim').innerHTML=icon('cut')+(partial?'已选片段':'截取片段')
}
$('from').oninput=$('to').oninput=rangeLabel
$('setFrom').onclick=()=>{$('from').value=Number(timeAt().toFixed(3));rangeLabel()}
$('setTo').onclick=()=>{$('to').value=Number(Math.min(timeAt(),S.offset+S.duration).toFixed(3));rangeLabel()}
$('allTime').onclick=()=>{resetRange();rangeLabel()}
$('play').onclick=playToggle
video.onclick=playToggle
video.onplay=()=>{updatePlay();requestAnimationFrame(playTick)}
video.onpause=video.onended=()=>{updatePlay();syncTime()}
video.ontimeupdate=syncTime
video.onloadedmetadata=()=>{updateFocus();syncTime();rangeLabel()}
$('seek').oninput=()=>{S.stopAt=null;video.currentTime=Number($('seek').value);syncTime()}
$('speed').onclick=()=>{
  const rates=[1,.75,.5,1.25,1.5,2]
  video.playbackRate=rates[(rates.indexOf(video.playbackRate)+1)%rates.length]
  $('speed').textContent=video.playbackRate+'×'
}
$('subtitles').onclick=()=>{
  $('subtitles').setAttribute('aria-pressed',String($('subtitles').getAttribute('aria-pressed')!=='true'))
  syncTime()
}
$('fullscreen').onclick=async()=>{
  try{
    if(document.fullscreenElement)await document.exitFullscreen()
    else await $('player').requestFullscreen()
  }catch{toast('当前窗口不支持全屏。')}
}
async function read(rawOnly=false) {
  if(S.busy||!S.file||S.live||S.marking)return
  if(!rawOnly&&$('correct').checked&&proof.provider==='deepseek'&&!proof.source){
    openProofSettings(true)
    return
  }
  let bounds
  try{bounds=range()}catch(e){
    if($('rangeEdit').hidden)$('trim').click()
    return error(e.message)
  }
  if(S.dirty&&!await confirmAction('要重新识别吗？','新的结果将覆盖当前字幕中的手动修改。','重新识别'))return
  const [start,end]=bounds
  const params={lang:S.mode,start,end,provider:proof.provider,correct:!rawOnly&&$('correct').checked?'1':'0'}
  if(params.provider==='deepseek'&&params.correct==='1')params.style=$('readingStyle').value
  if(S.focus)params.focus=S.focus.join(',')
  video.pause()
  S.stopAt=null
  updateProgress('正在读取本机视频',0)
  $('abort').disabled=false
  const job=startJob('read')
  if(window.innerWidth<=900)$('working').scrollIntoView({block:'nearest'})
  try{
    const res=await request(job,'analyse',S.file,params)
    const reader=res.body.pipeThrough(new TextDecoderStream()).getReader()
    let buffer='',result=null
    while(true){
      const data=await reader.read()
      if(data.done)break
      buffer+=data.value
      const lines=buffer.split('\n')
      buffer=lines.pop()
      for(const line of lines){
        if(!line.trim())continue
        const event=JSON.parse(line)
        if(event.type==='error')throw new Error(event.error)
        if(event.type==='progress')updateProgress(event.message,event.progress)
        if(event.type==='result')result=event.result
      }
    }
    if(job.controller.signal.aborted)return
    if(!result)throw new Error('处理意外中止，请重试。')
    S.report=result
    S.dirty=false
    video.currentTime=result.segments[0].start
    renderResult()
    $('subtitles').setAttribute('aria-pressed','true')
  }catch(e){
    if(e.name==='AbortError')toast('已取消识别。')
    else error(explain(e))
  }finally{
    await endJob(job)
    if(params.provider==='deepseek'&&params.correct==='1')ping()
    syncTime()
    drawWave()
    resizeTexts()
  }
}
function updateProgress(message,ratio) {
  $('phase').textContent=message
  $('bar').style.width=(ratio*100)+'%'
  $('percent').textContent=Math.round(ratio*100)+'%'
}
function resizeText(area){
  area.style.height='auto'
  area.style.height=(area.scrollHeight+4)+'px'
}
function resizeTexts(){document.querySelectorAll('.row textarea').forEach(resizeText)}
function proofStatus(stats) {
  const box=$('correctionStatus')
  visible('proofTxt',!!stats?.backend)
  visible('correctionStatus',!!stats)
  if(!stats)return
  box.className=''
  const online=stats.provider==='deepseek'
  const label=online?'DeepSeek V4.1 Flash':'本机 Qwen 4B'
  const budget=[]
  if(online&&stats.input_tokens)budget.push('预估 '+yuan(stats.cost_micro))
  if(online&&stats.held_micro)budget.push('预留 '+yuan(stats.held_micro))
  if(!stats.enabled||!stats.backend){
    const state=stats.enabled?label+' 未校对':'已关闭大模型纠错'
    box.textContent=[state,'显示识别原文',...budget].join(' · ')
    box.title=''
    return
  }
  const parts=[label]
  if(online)parts.push(stats.style==='meaning'?'语义还原':'保守校对')
  if(stats.with_topic)parts.push('已参考场景提示')
  if(stats.inferred)parts.push('推测 '+stats.inferred+' 段')
  if(stats.revised)parts.push('修订 '+stats.revised+' 段')
  if(stats.formatted)parts.push('整理标点或大小写 '+stats.formatted+' 段')
  if(stats.rejected)parts.push(stats.rejected+' 段未采纳改动')
  if(!stats.inferred&&!stats.revised&&!stats.formatted&&!stats.rejected)parts.push('已校对，保留原文')
  if(stats.unavailable)parts.push(stats.unavailable+' 段未校对')
  parts.push(stats.seconds.toFixed(1)+' s')
  parts.push(...budget)
  box.replaceChildren()
  parts.forEach((part,i)=>{
    box.append(make('span','',(i?' · ':'')+part))
    if(i+1<parts.length)box.append(' ')
  })
  const detail=online?(stats.input_tokens+' 输入 / '+stats.output_tokens+' 输出 token · 按高峰价估算'):
    (stats.backend==='vulkan'?'显卡加速':'CPU')
  box.title=stats.model+' · '+detail+' · 统计为本次识别完成时的结果'
  box.className='proofed'
}

function comparisonBox(row,area,changed){
  const box=make('div','versions')
  box.hidden=true
  const draftName=row.correction==='inferred'?'推测稿':'纠错稿'
  for(const [i,label] of ['识别原文',draftName].entries()){
    const version=i?row.draft:row.raw_text
    const line=make('section')
    const head=make('div','versionHead',label)
    const use=make('button','link',i?'采用'+draftName:'恢复原文')
    use.onclick=async()=>{
      if(area.value!==row.draft&&area.value!==row.raw_text&&
        !await confirmAction('要替换这段字幕吗？','当前段落的编辑会被替换。','替换'))return
      area.value=version
      changed()
    }
    head.append(use)
    const text=make('p')
    for(const pair of row.changes){
      if(!pair[i])continue
      text.append(pair[0]===pair[1]?document.createTextNode(pair[i]):make('mark','',pair[i]))
    }
    line.append(head,text)
    box.append(line)
  }
  return box
}
function renderResult(){
  const data=S.report
  const summary=$('summary')
  summary.innerHTML=icon('ok')
  summary.append(make('span','',modeNames[data.lang]+' · '+data.segments.length+' 段'),
     make('span','metrics',' / '+data.seconds.toFixed(1)+' s'))
  const coverage=make('span','', ' · '+Math.round(data.coverage*100)+'% 的帧定位到嘴部')
  coverage.title='成功定位嘴部的采样画面占比，与文字准确率无关。'
  summary.append(coverage)
  proofStatus(data.correction)
  $('warnings').textContent=data.warnings.join(' ')
  visible('warnings',data.warnings.length)
  const list=make('div')
  list.id='rowsInner'
  $('rows').replaceChildren(list)
  data.segments.forEach((row,idx)=>{
    row.draft=row.text
    row.raw_text??=row.text
    const item=make('article','row')
    const head=make('div','rowhead')
    const jump=make('button','stamp')
    jump.innerHTML=icon('circlePlay')
    jump.append(timecode(S.offset+row.start,true)+' – '+timecode(S.offset+row.end,true))
    jump.title='重播这一段'
    jump.onclick=async()=>{
      if(S.live||S.marking||S.busy)return
      video.currentTime=row.start
      S.stopAt=row.end
      try{await video.play()}catch{toast('请点击视频播放按钮。')}
    }
    const badges=make('div','flags')
    const state=make('span','proofState')
    badges.append(state)
    row.flags.forEach(f=>{
      const chip=make('span','',f)
      if(f==='解码分歧较大')chip.title='根据唇动直接选字和结合上下文的结果相差较大，请仔细核对。'
      badges.append(chip)
    })
    head.append(jump,badges)
    const area=make('textarea')
    area.rows=1
    area.value=row.text
    area.placeholder='点击输入这段字幕'
    area.spellcheck=false
    area.setAttribute('aria-label','第 '+(idx+1)+' 段字幕')
    const inferred=row.correction==='inferred'
    const unsure=make('div','uncertain','待核对')
    for(const term of row.uncertain||[])unsure.append(make('span','',term))
    const actions=make('div','rowtail')
    const show=make('button','link')
    const undo=make('button','link',inferred?'恢复推测稿':row.changes?'恢复纠错稿':'恢复原文')
    undo.hidden=true
    const alts=make('div','alts')
    alts.hidden=true
    const replay=make('div','replay')
    const diff=make('button','link','对照原文')
    const versions=row.changes?comparisonBox(row,area,changed):make('div')
    diff.hidden=!row.changes
    function toggleDiff(open){
      versions.hidden=!open
      diff.setAttribute('aria-expanded',String(open))
      diff.textContent=open?'收起对照':'对照原文'
    }
    toggleDiff(false)
    diff.onclick=()=>{
      if(versions.hidden){toggleReplay(false);toggleAlternatives(false)}
      toggleDiff(versions.hidden)
      if(!versions.hidden)versions.scrollIntoView({block:'nearest'})
    }
    const replayLabel=data.lang==='en'?'逐词回放':'逐字回放'
    const inspect=make('button','link',replayLabel)
    inspect.hidden=!row.cues?.length
    inspect.setAttribute('aria-expanded','false')
    replay.hidden=true
    function toggleReplay(open){
      replay.hidden=!open
      inspect.setAttribute('aria-expanded',String(open))
      inspect.textContent=open?'收起回放':replayLabel
    }
    if(row.cues?.length){
      const buttons=make('div','cueButtons')
      const intro=make('p','',row.cues.some(c=>c.different)?
        '点字词回放估算位置附近的口型。橙色表示候选有分歧。':'点字词回放估算位置附近的口型。')
      if(row.changes)intro.prepend('按识别原文定位。')
      for(const cue of row.cues){
        const b=make('button',cue.different?'different':'',cue.word)
        b.title='约 '+timecode(S.offset+cue.at,true)+(cue.different?' · 候选有分歧':'')
        b.setAttribute('aria-label','回放 '+cue.word+'，'+b.title)
        b.onclick=async()=>{
          if(S.live||S.marking||S.busy)return
          const half=data.lang==='en'?.68:.46
          const begin=Math.max(row.start,cue.at-half)
          buttons.querySelectorAll('button').forEach(n=>n.classList.toggle('current',n===b))
          video.pause()
          S.stopAt=null
          video.currentTime=begin
          S.stopAt=Math.min(row.end,cue.at+half)
          try{await video.play()}catch{S.stopAt=null;toast('无法开始回放，请再次点击。')}
        }
        buttons.append(b)
      }
      replay.append(intro,buttons)
      inspect.onclick=()=>{
        if(replay.hidden){toggleAlternatives(false);toggleDiff(false)}
        toggleReplay(replay.hidden)
      }
    }
    function versionState(){
      const draft=row.text===row.draft
      const raw=row.text===row.raw_text
      undo.hidden=draft
      inspect.hidden=!row.cues?.length||(!raw&&!draft)
      if(inspect.hidden)toggleReplay(false)
      unsure.hidden=!draft||!row.uncertain?.length
      state.classList.toggle('inferred',draft&&inferred)
      state.textContent=!draft?(raw?'识别原文':'已编辑'):
        ({inferred:'语境推测',revised:'已修订',formatted:'已排版',rejected:'保留原文',unavailable:'未校对'})[row.correction]||''
      state.hidden=!state.textContent
      state.title=draft&&inferred?'用上下文推断的大意。可展开「对照原文」查看或恢复。':
        draft&&row.correction==='rejected'?'模型没有给出可安全采用的修改，保留原始预测。':''
      const buttons=versions.querySelectorAll('button')
      if(buttons.length){buttons[0].disabled=raw;buttons[1].disabled=draft}
    }
    versionState()
    function changed(){
      row.text=area.value
      versionState()
      S.dirty=S.report.segments.some(s=>s.text!==s.draft)
      resizeText(area)
      syncTime()
      refreshTextActions()
    }
    area.oninput=changed
    undo.onclick=()=>{area.value=row.draft;changed()}
    function toggleAlternatives(value){
      alts.hidden=!value
      show.setAttribute('aria-expanded',String(value))
      show.textContent=value?'收起候选':'其他候选 ('+row.alternatives.length+')'
      show.insertAdjacentHTML('beforeend',icon('down'))
    }
    toggleAlternatives(false)
    if(!row.alternatives.length)show.hidden=true
    show.onclick=()=>{
      if(alts.hidden){toggleReplay(false);toggleDiff(false)}
      toggleAlternatives(alts.hidden)
    }
    for(const t of row.alternatives){
      const use=make('button','',t)
      use.title='采用这条候选'
      use.onclick=()=>{
        area.value=t
        changed()
        toggleAlternatives(false)
        toast('已采用另一条候选，可继续编辑。')
      }
      alts.append(use)
    }
    actions.append(show,undo,inspect,diff)
    item.append(head,area,unsure,actions,alts,replay,versions)
    if(row.comparison){
      const match=row.comparison
      const extra=make('div','comparison')
      const label=make('div','comparisonTitle','短句比对')
      extra.append(label)
      if(match.choice){
        extra.append(make('strong','',match.choice))
        const apply=make('button','link','用作字幕')
        apply.onclick=async()=>{
          if(area.value!==row.draft&&area.value!==match.choice&&
            !await confirmAction('要改用这句话吗？','当前段落的修改会被替换。','替换'))return
          area.value=match.choice
          changed()
          toast('已采用你提供的短句。')
        }
        label.append(apply)
      }
      extra.append(make('p','',match.message))
      item.append(extra)
    }
    list.append(item)
  })
  $('rows').scrollTop=0
}

function exportText(subtitles=false){
  return S.report.segments.filter(s=>s.text.trim()).map((row,i)=>{
    const text=row.text.trim().replace(/\r?\n\s*\n/g,'\n')
    if(!subtitles)return text
    return (i+1)+'\n'+srtTime(row.start)+' --> '+srtTime(row.end)+'\n'+text
  }).join(subtitles?'\n\n':'\n')
}
function save(blob,name){
  const objectUrl=URL.createObjectURL(blob)
  const a=make('a')
  a.download=name
  a.href=objectUrl
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(()=>URL.revokeObjectURL(objectUrl),30000)
}
function downloadText(kind){
  if(!S.report)return
  const data=exportText(kind==='srt').replace(/\r?\n/g,'\r\n')+'\r\n'
  const name=S.name.replace(/\.[^.]+$/,'')+'-唇迹.'+kind
  save(new Blob([data],{type:'text/plain;charset=utf-8'}),name)
  hideMenu()
  S.dirty=false
}
function downloadComparison(){
  if(!S.report?.correction?.backend)return
  const status={inferred:'语境推测，需核对',revised:'已修订',formatted:'只调整标点或大小写',unchanged:'原文未变',
    rejected:'保留原文',unavailable:'未完成校对'}
  const summary='唇迹 · 纠错对照\n'+modeNames[S.report.lang]+' · '+S.report.correction.model+
    (S.report.correction.style==='meaning'?' · 语义还原':'')+
    '\n以下均为字幕草稿，请结合原片核对。'
  const sections=S.report.segments.map((row,i)=>[
    (i+1)+'  '+srtTime(row.start)+' --> '+srtTime(row.end)+'  '+status[row.correction],
    '【识别原文】'+row.raw_text,
    (row.correction==='inferred'?'【推测稿】':'【纠错稿】')+(row.correction==='unavailable'?'未生成':row.draft),
    ...(row.uncertain?.length?['【草稿待核对】'+row.uncertain.join(' / ')]:[]),
    '【当前字幕】'+(row.text.trim()||'（已清空）')
  ].join('\n'))
  const data=[summary,...sections].join('\n\n').replace(/\r?\n/g,'\r\n')+'\r\n'
  save(new Blob([data],{type:'text/plain;charset=utf-8'}),S.name.replace(/\.[^.]+$/,'')+'-纠错对照.txt')
  hideMenu()
}
function hideMenu(){
  visible('menu',false)
  $('export').setAttribute('aria-expanded','false')
}
$('copy').onclick=async()=>{
  try{await navigator.clipboard.writeText(exportText());toast('字幕已复制。')}
  catch{toast('无法访问剪贴板，请选择文字后复制，或使用导出。')}
}
$('export').onclick=()=>{
  const opening=$('menu').hidden
  visible('menu',opening)
  $('export').setAttribute('aria-expanded',String(opening))
  if(opening)$('menu').querySelector('button:not([hidden]):enabled')?.focus()
}
$('txt').onclick=()=>downloadText('txt')
$('srt').onclick=()=>downloadText('srt')
$('proofTxt').onclick=downloadComparison
$('readingStyle').onchange=()=>{
  showReadingOptions()
  if(S.report)toast('还原方式对下次识别生效，当前字幕保持不变。')
}
$('correct').onchange=()=>{
  updateProofLabel()
  if(S.report)toast('下次识别将'+($('correct').checked?'开启':'关闭')+'大模型纠错，当前字幕保持不变。')
}
$('saveRecording').onclick=()=>{save(S.file,S.name);S.keepVideo=false}
$('openFile').onclick=$('replace').onclick=()=>{$('file').value='';$('file').click()}
$('file').onchange=()=>importFile($('file').files[0])
$('openLink').onclick=$('linkAgain').onclick=()=>showLink()
$('relink').onclick=()=>{
  if(!S.sourcePage||S.busy)return
  showLink(S.sourcePage)
  $('linkFrom').value=$('from').value
  $('linkTo').value=$('to').value
  $('linkFrom').select()
}
$('linkForm').onsubmit=importLink
$('linkForm').oninput=()=>linkError('')
$('videoLink').onpaste=event=>{
  const text=event.clipboardData?.getData('text/plain')||''
  if(!/[\r\n]/.test(text))return
  event.preventDefault()
  $('videoLink').value=text.trim().replace(/[\r\n]+/g,' ')
  linkError('')
}
$('closeLink').onclick=$('cancelLink').onclick=closeLink
$('linkDialog').oncancel=event=>{event.preventDefault();closeLink()}
$('linkDialog').onclose=()=>$('linkForm').reset()
$('openCamera').onclick=$('cameraAgain').onclick=openCamera
$('record').onclick=record
$('exitCamera').onclick=()=>{
  if(S.recorder?.state==='recording'){
    S.recorder.onstop=null
    S.recorder.stop()
  }
  restoreVideo()
}
$('abortLoad').onclick=()=>{
  if(S.pendingStream){S.pendingStream=false;S.pendingId++;refresh()}
  else cancelJob()
}
$('clear').onclick=async()=>{
  if((S.keepVideo||S.report)&&!await confirmAction('要清空工作区吗？','当前草稿和未另存的录像会移除，原视频文件保持不变。','清空'))return
  releaseFile()
  $('file').value=''
  error('')
  refresh()
}
$('help').onclick=()=>$('guide').showModal()
$('shortlist').onclick=()=>{
  video.pause()
  $('phraseInput').value=S.phrases.join('\n')
  visible('phraseError',false)
  $('phraseDialog').showModal()
  $('phraseInput').focus()
}
$('closePhrases').onclick=()=>$('phraseDialog').close()
function usePhrases(phrases){
  S.phrases=phrases
  $('phraseInput').value=''
  $('phraseDialog').close()
  refresh()
  toast(phrases.length?'下次识别会单独比对这 '+phrases.length+' 句。':'已清空比对短句。')
}
$('clearPhrases').onclick=()=>usePhrases([])
$('usePhrases').onclick=()=>{
  const entries=$('phraseInput').value.split(/\r?\n/).filter(v=>v.trim()).map(s=>s.replace(/[\s，。！？、：；…,.!?:;“”‘’《》]/g,''))
  let message=''
  if(entries.length<2||entries.length>12)message='请填写 2 至 12 句，每行一句。'
  else if(entries.some(s=>!/^([\u3400-\u9fff]){2,40}$/u.test(s)))message='每行需要 2 至 40 个汉字，数字请写成汉字。'
  else if(new Set(entries).size!==entries.length)message='短句内容重复，请删除重复行。'
  if(message){
    $('phraseError').textContent=message
    visible('phraseError',true)
    return
  }
  usePhrases(entries)
}
$('closeHelp').onclick=()=>$('guide').close()
$('stay').onclick=()=>$('confirm').close()
$('proceed').onclick=()=>$('confirm').close('ok')
$('closeError').onclick=()=>error('')
$('run').onclick=()=>read()
$('abort').onclick=()=>{$('abort').disabled=true;cancelJob()}
$('sampleZh').onclick=()=>sample('zh')
$('sampleEn').onclick=()=>sample('en')
document.querySelectorAll('[data-mode]').forEach(b=>b.onclick=()=>chooseMode(b.dataset.mode))
document.addEventListener('click',e=>{if(!e.target.closest('.textActions'))hideMenu()})
document.addEventListener('keydown',e=>{
  if(document.querySelector('dialog[open]'))return
  if(e.key==='Escape'){
    hideMenu()
    if(S.marking)$('mark').click()
  }
  if(e.code==='Space'&&!e.target.closest('button,input,textarea,select,dialog')){
    e.preventDefault()
    playToggle()
  }
})
let dragDepth=0
function offerLink(text){
  if(/https?:\/\/|^(?:(?:www|m|player)\.)?(?:b23\.tv|bilibili\.com)\/|^(?:BV\w{10}|av\d+)$/i.test(text.trim())){
    showLink(text)
  }
}
document.addEventListener('paste',event=>{
  if(event.target.closest('input,textarea,select,dialog,[contenteditable]'))return
  offerLink((event.clipboardData?.getData('text/plain')||'').replace(/[\r\n]+/g,' '))
})
document.addEventListener('dragenter',e=>{
  if(!e.dataTransfer.types.includes('Files'))return
  e.preventDefault()
  dragDepth++
  if(!S.busy&&!S.live&&!S.pendingStream)visible('dropMask',true)
})
document.addEventListener('dragover',e=>e.preventDefault())
document.addEventListener('dragleave',()=>{dragDepth=Math.max(0,dragDepth-1);if(!dragDepth)visible('dropMask',false)})
document.addEventListener('drop',e=>{
  e.preventDefault()
  dragDepth=0
  visible('dropMask',false)
  if(document.querySelector('dialog[open]'))return
  if(e.dataTransfer.files.length)importFile(e.dataTransfer.files[0])
  else offerLink(e.dataTransfer.getData('text/uri-list').split('\n').find(s=>s&&!s.startsWith('#'))||e.dataTransfer.getData('text/plain'))
})
new ResizeObserver(()=>{drawLips();updateFocus();drawWave();resizeTexts()}).observe($('player'))
new ResizeObserver(resizeTexts).observe($('rows'))
window.addEventListener('beforeunload',e=>{
  if(S.dirty||S.keepVideo||S.recording){e.preventDefault();e.returnValue=true}
})
window.addEventListener('pagehide',()=>{
  S.closing=true
  S.sourcePage=''
  $('apiKey').value=''
  $('videoLink').value=''
  if(S.recorder?.state==='recording'){S.recorder.onstop=null;S.recorder.stop()}
  stopTracks()
  if(S.url)URL.revokeObjectURL(S.url)
  navigator.sendBeacon('leave','')
})
// Only the password field holds a new key. The local service returns state, never the key.
function yuan(micro) {
  return '¥'+(micro/1e6).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:6})
}
function updateProofProfile(info){
  proof.source=info.deepseek?.source||null
  proof.saved=!!info.deepseek?.saved
  proof.readError=!!info.deepseek?.read_error
  proof.local=!!info.local
  proof.budget=info.budget||null
  proof.ready=true
  updateProofLabel()
  if($('proofDialog').open)renderProofState()
}
function showReadingOptions(){
  const online=$('correct').checked&&proof.provider==='deepseek'
  visible('readingStyle',online)
  visible('topicBar',online&&$('readingStyle').value==='meaning'&&!!S.file&&!S.live)
}
function updateProofLabel(){
  const online=proof.provider==='deepseek'
  const enabled=$('correct').checked
  $('modelIcon').innerHTML=icon(online?'cloud':'chip')
  $('modelLabel').textContent=online?'DeepSeek V4.1 Flash':'本地 Qwen 4B'
  const configured=online?proof.source:proof.local
  $('keyBadge').textContent=!enabled?'已关闭':!proof.ready?'设置':!configured?(online?'设置密钥':'未安装'):
    online?'在线 · 设置':'离线 · 设置'
  $('modelSettings').classList.toggle('off',!enabled)
  showReadingOptions()
  $('transferNote').textContent=!enabled?'仅在本机识别，保留原始字幕':
    online?'发送字幕和候选 · 按量计费':'字幕仅在本机校对 · 无需联网'
}
function keyMessage(text,ok=false){
  $('keyMessage').textContent=text
  $('keyMessage').classList.toggle('success',ok)
  visible('keyMessage',!!text)
}
function renderProofState(){
  const sources={saved:'已为当前 Windows 用户加密保存',session:'仅本次窗口使用',env:'来自环境变量 DEEPSEEK_API_KEY'}
  $('keyState').textContent=proof.source?sources[proof.source]:
    proof.readError?'现有密钥无法读取，请重新填写。':'留空时无法使用在线校对'
  if(proof.source==='session'&&proof.saved)$('keyState').textContent+='，下次使用原密钥'
  $('apiKey').placeholder=proof.source?'已配置，留空继续使用':'粘贴 DeepSeek API 密钥'
  visible('forgetKey',proof.saved||proof.source==='session')
  const b=proof.budget
  $('budgetSummary').textContent=b?
    '预估已用 '+yuan(b.spent)+(b.held?' · 预留 '+yuan(b.held):'')+' / '+yuan(b.cap):
    '本机预算记录暂时不可用，在线校对已暂停'
  $('budgetBar').max=b?.cap||1
  $('budgetBar').value=b?.cap?Math.min(b.cap,b.spent+b.held):1
  $('localState').textContent=proof.local?'已检测到本机模型。识别时会核验文件。':
    '本机尚未安装离线模型。请在项目目录运行「安装或修复.cmd --local」，完成后重新打开程序。'
  $('applyProof').disabled=proof.requesting||(proof.choice==='local'&&!proof.local)
}
function budgetEditor(open){
  $('editBudget').setAttribute('aria-expanded',String(open))
  $('editBudget').textContent=open?'取消修改':'修改上限'
  visible('limitEditor',open)
  if(open){
    $('budgetLimit').value=((proof.budget?.cap||0)/1e6).toFixed(2)
    $('budgetLimit').focus()
  }
}
function selectProvider(choice){
  proof.choice=choice
  for(const b of document.querySelectorAll('[data-provider]')){
    b.setAttribute('aria-pressed',String(b.dataset.provider===choice))
  }
  visible('cloudSettings',choice==='deepseek')
  visible('localSettings',choice==='local')
  if(choice==='local')$('apiKey').value=''
  keyMessage('')
  budgetEditor(false)
  renderProofState()
}
function openProofSettings(fromRun=false){
  if(S.busy||S.live||proof.requesting)return
  proof.fromRun=fromRun
  $('apiKey').value=''
  $('rememberKey').checked=proof.saved
  $('skipProof').textContent=fromRun?'本次只识别原文':'关闭纠错'
  selectProvider(proof.provider)
  $('proofDialog').showModal()
  $('proofDialog').scrollTop=0
  if(fromRun)keyMessage('请先设置密钥'+(proof.local?'或选择本地模型':'')+'。也可以直接识别原文。')
  if(proof.choice==='deepseek'&&!proof.source)$('apiKey').focus()
  ping()
}
async function changeSettings(action,values={}){
  if(proof.requesting)return false
  proof.revision++
  proof.requesting=true
  const controls=$('proofDialog').querySelectorAll('button,input')
  controls.forEach(el=>el.disabled=true)
  keyMessage(action==='verify'?'正在查询官方模型列表…':'正在更新本机设置…',true)
  try{
    const result=await fetch('settings',{method:'POST',
      headers:{'Content-Type':'application/json','X-LipTrace-Settings':'1'},
      body:JSON.stringify({action,...values}),signal:AbortSignal.timeout(20000)})
    const info=await result.json()
    if(!result.ok){keyMessage(info.error||'无法更新设置。');return false}
    updateProofProfile(info)
    keyMessage('')
    return true
  }catch{
    keyMessage('设置请求未完成，请检查本机服务后重试。')
    return false
  }finally{
    proof.requesting=false
    proof.revision++
    controls.forEach(el=>el.disabled=false)
    renderProofState()
  }
}
function clearKeyInput(){
  $('apiKey').value=''
  keyMessage('')
}
function closeProofSettings(){
  // The dialog's native close event runs later. Clear the secret in this task.
  clearKeyInput()
  $('proofDialog').close()
}
$('modelSettings').onclick=()=>openProofSettings()
$('closeProof').onclick=closeProofSettings
$('proofDialog').oncancel=e=>{
  if(proof.requesting){e.preventDefault();return}
  clearKeyInput()
}
$('proofDialog').onclose=()=>{if(!$('proofDialog').open)clearKeyInput()}
$('apiKey').oninput=()=>keyMessage('')
for(const b of document.querySelectorAll('[data-provider]')){
  b.onclick=()=>selectProvider(b.dataset.provider)
}
$('verifyKey').onclick=async()=>{
  const key=$('apiKey').value.trim()
  if(!key&&!proof.source){keyMessage('请先填写密钥。');$('apiKey').focus();return}
  if(await changeSettings('verify',{key})){
    keyMessage('已连接 DeepSeek，模型列表包含 Flash。本次检查未生成文字。'+
      (key?'点击「应用设置」后使用这把密钥。':''),true)
  }
}
$('forgetKey').onclick=async()=>{
  if(!await confirmAction('移除唇迹中的密钥？','会清除本次窗口和本机保存的密钥。DeepSeek 账户、环境变量与已用预算不变。','移除'))return
  if(await changeSettings('forget')){
    $('apiKey').value=''
    $('rememberKey').checked=false
    keyMessage('已移除唇迹保存的密钥。',true)
  }
}
$('editBudget').onclick=()=>budgetEditor($('limitEditor').hidden)
$('saveLimit').onclick=async()=>{
  const input=$('budgetLimit')
  if(!input.value||!input.checkValidity()){keyMessage('请输入 0 至 10000 元，最多两位小数。');return}
  const cents=Math.round(Number(input.value)*100)
  if(cents*10000>(proof.budget?.cap??0)&&!await confirmAction('提高在线校对预算？',
    '累计上限将设为 '+yuan(cents*10000)+'，这个操作不会为账户充值。','提高上限'))return
  if(await changeSettings('budget',{cents})){
    budgetEditor(false)
    keyMessage('本机累计上限已更新。',true)
  }
}
$('applyProof').onclick=async()=>{
  if(proof.choice==='deepseek'){
    const key=$('apiKey').value.trim()
    if(!key&&!proof.source){keyMessage('请填写密钥，或切换到本地 Qwen。');$('apiKey').focus();return}
    if(!$('limitEditor').hidden){keyMessage('请先保存上限或取消预算修改。');return}
    if(key&&!await changeSettings('use',{key,remember:$('rememberKey').checked}))return
  }
  proof.provider=proof.choice
  $('correct').checked=true
  updateProofLabel()
  closeProofSettings()
  toast('设置已应用，下次识别使用'+(proof.provider==='deepseek'?' DeepSeek 在线校对。':'本地 Qwen。'))
}
$('skipProof').onclick=()=>{
  closeProofSettings()
  if(proof.fromRun){read(true);return}
  $('correct').checked=false
  updateProofLabel()
  toast('已关闭纠错，下次只在本机读唇。')
}
async function ping(){
  try{
    const revision=proof.revision
    const response=await fetch('status')
    if(!response.ok)throw new Error()
    const info=await response.json()
    if(revision===proof.revision&&!proof.requesting)updateProofProfile(info)
    visible('sampleZh',info.demos.includes('zh'))
    visible('sampleEn',info.demos.includes('en'))
    $('samples').querySelector('span').textContent=info.demos.length?'试用样片':'正面、单人、光线均匀的视频效果更好。'
  }catch{
    if(!S.closing)error('本机服务已停止。请先导出草稿，再重新启动唇迹。')
  }
}
updateProofLabel()
refresh()
ping()
setInterval(ping,25000)
