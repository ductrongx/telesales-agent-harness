(() => {
'use strict';
const $ = (q, r=document) => r.querySelector(q);
const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const iconPaths={
'layout':'<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 3v18M9 9h12"/>',
'inbox':'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 13h5l2 3h4l2-3h5"/>',
'queue':'<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
'audio':'<path d="M2 10v4M6 6v12M10 3v18M14 7v10M18 5v14M22 10v4"/>',
'chart':'<path d="M3 3v18h18M7 16v-4M12 16V7M17 16V4"/>',
'settings':'<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.05.05-2.87 2.87-.05-.05a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1 1.6V21H10v-.09a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.87.34l-.05.05-2.87-2.87.05-.05A1.7 1.7 0 0 0 4.6 15a1.7 1.7 0 0 0-1.6-1H3v-4h.09a1.7 1.7 0 0 0 1.6-1 1.7 1.7 0 0 0-.34-1.87L4.3 7.1 7.17 4.2l.05.05A1.7 1.7 0 0 0 9.1 4.6a1.7 1.7 0 0 0 1-1.6V3H14v.09a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.87-.34l.05-.05 2.87 2.87-.05.05A1.7 1.7 0 0 0 19.4 9a1.7 1.7 0 0 0 1.6 1h.09v4H21a1.7 1.7 0 0 0-1.6 1Z"/>',
'flask':'<path d="M9 3h6M10 3v6l-6.2 9.4A2 2 0 0 0 5.5 21h13a2 2 0 0 0 1.7-2.6L14 9V3M7.5 15h9"/>',
'arrow':'<path d="M5 12h14m-6-6 6 6-6 6"/>',
'chevron':'<path d="m9 18 6-6-6-6"/>',
'chevron-down':'<path d="m6 9 6 6 6-6"/>',
'check':'<path d="m5 12 4 4L19 6"/>',
'play':'<path d="m8 5 11 7-11 7V5Z"/>',
'pause':'<path d="M9 4v16M15 4v16"/>',
'copy':'<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/>',
'reset':'<path d="M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5"/>',
'search':'<circle cx="11" cy="11" r="7"/><path d="m16 16 5 5"/>',
'panel':'<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M15 3v18"/>',
'sliders':'<path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="2"/><circle cx="16" cy="17" r="2"/>',
'code':'<path d="m8 8-4 4 4 4m8-8 4 4-4 4M14 4l-4 16"/>',
'route':'<circle cx="6" cy="5" r="2"/><circle cx="18" cy="19" r="2"/><path d="M6 7v8a4 4 0 0 0 4 4h6M18 17V9a4 4 0 0 0-4-4h-6"/>',
'clock':'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l4 2"/>',
'shield':'<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/><path d="m9 12 2 2 4-4"/>',
'link':'<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
'alert':'<path d="M12 2 2 21h20L12 2Z"/><path d="M12 9v5m0 3h.01"/>',
'spark':'<path d="m12 3 1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7L12 3ZM19 16l.7 2.3L22 19l-2.3.7L19 22l-.7-2.3L16 19l2.3-.7L19 16Z"/>',
'file':'<path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9l-7-7Z"/><path d="M13 2v7h7M8 13h8M8 17h6"/>',
'plus':'<path d="M12 5v14M5 12h14"/>',
'menu':'<path d="M4 6h16M4 12h16M4 18h16"/>',
'cross':'<path d="M6 6l12 12M18 6 6 18"/>',
'message':'<path d="M21 11.5a8 8 0 0 1-8 8c-1.3 0-2.6-.3-3.7-.9L3 21l2.3-6.3A8 8 0 1 1 21 11.5Z"/>',
'help':'<circle cx="12" cy="12" r="9"/><path d="M9.5 9.3a2.7 2.7 0 1 1 4 2.4c-1.3.8-1.5 1.4-1.5 2.5M12 17h.01"/>',
'filter':'<path d="M4 7h16M7 12h10M10 17h4"/>',
'download':'<path d="M12 3v12m-4-4 4 4 4-4M4 17v3h16v-3"/>',
'eye':'<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
'user':'<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
'folder':'<path d="M3 7h7l2 2h9v11H3V7ZM3 7V4h7l2 3"/>',

'phone':'<path d="M22 16.9v3a2 2 0 0 1-2.2 2A19.7 19.7 0 0 1 2 4.2 2 2 0 0 1 4 2h3a2 2 0 0 1 2 1.7l.4 2.9a2 2 0 0 1-.6 1.7L7 10a16 16 0 0 0 7 7l1.7-1.8a2 2 0 0 1 1.7-.6l2.9.4a2 2 0 0 1 1.7 1.9Z"/>',
'headphones':'<path d="M3 14v-3a9 9 0 0 1 18 0v3"/><rect x="2" y="13" width="4" height="7" rx="2"/><rect x="18" y="13" width="4" height="7" rx="2"/>',
'brain':'<path d="M12 17V5a3 3 0 0 0-5.8-1A4 4 0 0 0 4 11a4 4 0 0 0 2 7 4 4 0 0 0 6 2m0-15a3 3 0 0 1 5.8-1A4 4 0 0 1 20 11a4 4 0 0 1-2 7 4 4 0 0 1-6 2"/>',
'minimize':'<path d="M8 3v5H3M16 3v5h5M8 21v-5H3M16 21v-5h5"/>',
'maximize':'<path d="M8 3H3v5M16 3h5v5M3 16v5h5M21 16v5h-5"/>',
'book':'<path d="M4 19.5c1.7-1 3.2-1.2 5-.7l3 1 3-1c1.8-.5 3.3-.3 5 .7V4c-1.7-1-3.2-1.2-5-.7l-3 1-3-1C7.2 2.8 5.7 3 4 4v15.5ZM12 4.3V20"/>',
'graduation':'<path d="m2 10 10-5 10 5-10 5-10-5Zm4 3v5c3 2 9 2 12 0v-5M22 10v7"/>',
'users':'<circle cx="9" cy="8" r="3"/><path d="M2 20a7 7 0 0 1 14 0M16 4a3 3 0 0 1 0 6M17 14a6 6 0 0 1 5 6"/>',
'channels':'<rect x="3" y="3" width="8" height="8" rx="1"/><rect x="13" y="3" width="8" height="8" rx="1"/><rect x="3" y="13" width="8" height="8" rx="1"/><rect x="13" y="13" width="8" height="8" rx="1"/>',
'clipboard':'<rect x="5" y="4" width="14" height="18" rx="2"/><rect x="9" y="2" width="6" height="4" rx="1"/><path d="M9 11h6m-6 4h6"/>',
'calendar':'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4M17 3v4M3 10h18"/>',
'bell':'<path d="M18 8a6 6 0 0 0-12 0c0 8-3 8-3 10h18c0-2-3-2-3-10ZM10 21h4"/>'
};
const ic=(n,size=17)=>`<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${iconPaths[n]||iconPaths.help}</svg>`;
const root=$('#app'),toastEl=$('#toast');
function safelyGet(k,fallback){try{let v=JSON.parse(localStorage.getItem(k));return v??fallback}catch{return fallback}}
const settings={theme:'light',density:'standard',corners:'medium',apiBase:'',staffId:'',...safelyGet('sudo.product.ui.v1',{})};
const demoMode=new URLSearchParams(location.search).get('demo')==='1';
document.body.dataset.demo=demoMode?'true':'false';
if(demoMode)settings.staffId='reviewer';
const pg={message:'',channel:'hotline',identity:'unresolved',memory:true,handoff:true,goal:'consultation',context:'{}',tab:'result',inspectorTab:'json',last:null,history:[],mode:'preview',busy:false,callDate:new Date().toISOString().slice(0,10),identifier:'',allowWrites:false};
const source={status:'idle',conversations:[],handoffs:[],lastError:null,lastChecked:null,
  hasMore:false,loadingMore:false,queueStatus:'queued',queueLoading:false,queueError:null,handoffDetail:null};
let sidebarOpen=false,currentFilter='all',activeConversation=null,ctxTab='handoff',settingsDirty=false;
/* Nhóm khách đã xác minh đang thu gọn; mặc định mở để không giấu phiên nào. */
const collapsedGroups=new Set();
/* Read markers are local to this browser, API and staff identity. */
function readMarkerKey(){return 'sudo.inbox.read.v1:'+JSON.stringify([demoMode?'demo':apiBaseUrl(),settings.staffId||''])}
function readMarkers(){const data=safelyGet(readMarkerKey(),{});return data&&typeof data==='object'&&!Array.isArray(data)?data:{}}
function conversationUnread(c){
  const m=c&&c.last_message;if(!m||!m.id)return false;
  const seen=readMarkers()[c.id];if(!seen)return true;
  if(Number.isFinite(m.sequence)&&Number.isFinite(seen.sequence))return m.sequence>seen.sequence;
  return m.id!==seen.id;
}
function markConversationRead(id,messages){
  const last=messages.filter(m=>m.id&&!m.pending).slice(-1)[0];if(!last)return;
  const markers=readMarkers();markers[id]={id:last.id,sequence:last.sequence};
  try{localStorage.setItem(readMarkerKey(),JSON.stringify(markers))}catch{}
}
/* ═══════════════ TẦNG DỮ LIỆU · nối thẳng FastAPI của dự án ═══════════════
   Hợp đồng lấy từ mã nguồn:
     api/chat.py           · /conversations, /staff/*          (13 trường public)
     api/audio.py          · POST /audio/recordings            (multipart file+metadata)
     api/improvement.py    · /improvement/status|proposals     (C.5)
   Không có endpoint nào được bịa thêm; lỗi hiển thị nguyên trạng, không thay bằng dữ liệu mẫu. */
const ERROR_TEXT={
  network_error:'Không kết nối được máy chủ. Kiểm tra địa chỉ API và CORS trong Cài đặt.',
  chat_not_configured:'Máy chủ chưa cấu hình dịch vụ hội thoại (API_CHAT_DB).',
  conversation_not_found:'Không tìm thấy cuộc hội thoại.',
  handoff_not_found:'Không tìm thấy yêu cầu bàn giao.',
  backend_unavailable:'Dịch vụ hiện không khả dụng.',
  backend_timeout:'Máy chủ hết thời gian phản hồi.',
  backend_error:'Máy chủ không xử lý được yêu cầu.',
  staff_not_assigned:'Bạn chưa được phân công phiên này.',
  conversation_closed:'Phiên đã kết thúc.',
  handoff_already_assigned:'Một nhân viên khác đã tiếp nhận yêu cầu này.',
  message_conflict:'Mã tin nhắn đã dùng cho nội dung khác.',
  invalid_handoff_state:'Dữ liệu bàn giao chưa hợp lệ.',
  handoff_conflict:'Kết quả bàn giao không khớp với yêu cầu đã ghi nhận.',
  validation_error:'Dữ liệu gửi lên không hợp lệ.',
  internal_error:'Máy chủ gặp lỗi nội bộ.',
  request_too_large:'Nội dung vượt giới hạn dung lượng.',
  upload_too_large:'Tệp vượt giới hạn 20 MiB.',
  invalid_audio:'Tệp hỏng hoặc không chứa âm thanh hợp lệ.',
  audio_too_long:'Bản ghi vượt giới hạn thời lượng.',
  no_speech:'Không nhận ra lời nói trong bản ghi.',
  asr_unavailable:'Máy chủ chưa sẵn sàng nhận dạng giọng nói.',
  diarization_unavailable:'Chức năng tách người nói chưa sẵn sàng.',
  diarization_failed:'Không tách được người nói.',
  alignment_failed:'Không căn chỉnh được lời thoại với người nói.',
  audio_timeout:'Xử lý bản ghi vượt thời gian cho phép.',
  audio_processing_failed:'Không hoàn tất được quá trình xử lý bản ghi.',
  improvement_not_configured:'Máy chủ chưa cấu hình kho đề xuất (API_IMPROVEMENT_DB).',
  proposal_not_found:'Không tìm thấy đề xuất.',
  proposal_review_conflict:'Đề xuất đã được xử lý ở nơi khác. Hãy tải lại danh sách.',
  managed_conversation_requires_chat_api:'Phiên này phải dùng API hội thoại.',
  voice_not_configured:'Máy chủ chưa bật dịch vụ cuộc gọi (cần API_CHAT_DB).',
  voice_unavailable:'Máy chủ chưa có model giọng nói (STT/TTS).',
  voice_busy:'Tổng đài đang có quá nhiều cuộc gọi cùng lúc. Vui lòng gọi lại sau.',
  offer_failed:'Không thiết lập được kết nối âm thanh với tổng đài.',
  audio_connected:'Cuộc gọi này đã có kết nối âm thanh.',
  call_not_found:'Không tìm thấy cuộc gọi.',
  call_ended:'Cuộc gọi đã kết thúc.'
};
function errText(code,status){
  if(ERROR_TEXT[code])return ERROR_TEXT[code];
  if(status===404)return 'Không tìm thấy dữ liệu yêu cầu.';
  if(status===409)return 'Yêu cầu xung đột với trạng thái hiện tại.';
  if(status===413)return 'Nội dung vượt giới hạn dung lượng.';
  if(status===422)return 'Dữ liệu gửi lên không hợp lệ.';
  if(status===503)return 'Dịch vụ hiện không khả dụng.';
  if(status>=500)return 'Máy chủ gặp lỗi khi xử lý yêu cầu.';
  return 'Yêu cầu không thực hiện được.';
}
/* Trang do FastAPI phục vụ thì API nằm cùng origin: không cần nhập gì trong Cài đặt.
   Mở bằng file:// hoặc một static server khác thì phải nhập địa chỉ backend. */
function apiBaseUrl(){const saved=String(settings.apiBase||'').trim().replace(/\/+$/,'');
  if(saved)return saved;
  return /^https?:$/.test(location.protocol)?location.origin:''}
function apiBaseIsSameOrigin(){return !String(settings.apiBase||'').trim()&&!!apiBaseUrl()}
async function api(path,opts){
  opts=opts||{};
  if(demoMode)return window.SudoDemoApi(path,opts);
  const base=apiBaseUrl();
  if(!/^https?:\/\//i.test(base))return {ok:false,status:0,code:'no_base',message:'Chưa cấu hình địa chỉ API trong Cài đặt.'};
  const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),opts.timeout||130000);
  let res;
  try{
    res=await fetch(base+path,{method:opts.method||'GET',signal:ctl.signal,credentials:'same-origin',
      headers:opts.body?{'Content-Type':'application/json'}:undefined,
      body:opts.form?opts.form:(opts.body?JSON.stringify(opts.body):undefined)});
  }catch(err){
    clearTimeout(timer);source.status='error';
    source.lastError=err&&err.name==='AbortError'?'Hết thời gian chờ máy chủ.':ERROR_TEXT.network_error;
    return {ok:false,status:0,code:'network_error',message:source.lastError};
  }
  clearTimeout(timer);
  let data=null;try{data=await res.json()}catch{}
  if(res.ok){source.lastChecked=new Date().toLocaleTimeString('vi-VN');return {ok:true,status:res.status,data}}
  const code=(data&&data.error&&data.error.code)||'';
  return {ok:false,status:res.status,code,data,message:errText(code,res.status)};
}
const newClientId=()=>'cm-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,8);
const CHANNELS=[{id:'chat_fanpage',label:'Facebook'},{id:'zalo_oa',label:'Zalo OA'},{id:'hotline',label:'Hotline'}];
const chLabel=id=>{const c=CHANNELS.find(x=>x.id===id);return c?c.label:(id||'—')};
const chIcon=id=>({hotline:'phone',web_chat:'message',chat_fanpage:'users',zalo_oa:'message'}[id]||'message');
const IDENT_FIELD={hotline:{key:'phone',label:'Số điện thoại (tuỳ chọn)'},
  zalo_oa:{key:'zalo_id',label:'Số điện thoại hoặc Zalo ID (tuỳ chọn)'},chat_fanpage:{key:'fb_id',label:'Facebook ID (tuỳ chọn)'}};
const todayISO=()=>new Date().toISOString().slice(0,10);
/* IdentifiersInput của backend nhận phone | zalo_id | fb_id. Người dùng thường nhập số điện thoại
   ở mọi kênh, nên nhận diện số trước rồi mới dùng khoá mặc định của kênh. */
function identifierPayload(channel,raw){
  const value=String(raw||'').trim();
  if(!value)return {};
  const digits=value.replace(/[\s.()-]/g,'');
  if(/^(0|\+84)\d{8,10}$/.test(digits))return {phone:digits.replace(/^\+84/,'0')};
  const key=(IDENT_FIELD[channel]||IDENT_FIELD.hotline).key;
  return {[key]:value};
}
const hhmm=v=>{const d=v?new Date(v):null;return d&&!isNaN(d)?d.toLocaleTimeString('vi-VN',{hour:'2-digit',minute:'2-digit'}):''};
const dayTime=v=>{const d=v?new Date(v):null;return d&&!isNaN(d)?d.toLocaleString('vi-VN',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}):'—'};
const vnum=n=>new Intl.NumberFormat('vi-VN',{maximumFractionDigits:0}).format(n);
const vvnd=n=>Number.isFinite(n)?vnum(n)+' ₫':'—';
/* Brief của agent có cả chuỗi, danh sách và object; hiển thị đúng kiểu, không JSON thô. */
function briefEmpty(v){
  return v==null||v===''||v==='None'||(Array.isArray(v)&&!v.length)||(typeof v==='object'&&!Array.isArray(v)&&!Object.keys(v).length);
}
function briefValue(key,value){
  if(key==='price_quoted_vnd'&&Number.isFinite(Number(value)))return esc(vvnd(Number(value)));
  if(Array.isArray(value))return value.map(x=>esc(typeof x==='object'?JSON.stringify(x):x)).join('<br>');
  if(value&&typeof value==='object')return Object.entries(value).map(([k,v])=>esc(k)+': '+esc(typeof v==='object'?JSON.stringify(v):v)).join('<br>');
  return esc(value);
}
const convTitle=c=>!c?'Cuộc hội thoại':(c.customer_ref?'Khách '+c.customer_ref:'Khách mới · '+String(c.id||'').slice(0,8));
/* trạng thái hội thoại = status + owner_type, đúng như backend trả về */
function convBadge(c){
  if(!c)return '';
  if(c.status==='closed')return '<span class="tag grey">Đã kết thúc</span>';
  if(c.owner_type==='queue')return '<span class="tag amber">Chờ tiếp nhận</span>';
  if(c.owner_type==='staff')return '<span class="tag green">Nhân viên xử lý</span>';
  return '<span class="tag">Trợ lý AI</span>';
}
/* Chi tiết một phiên: hội thoại + staff_context, tải theo yêu cầu */
const conv={id:null,data:null,messages:[],context:null,loading:false,error:null,sending:false,draft:'',closeConfirm:false};
const audio={file:null,running:false,error:null,result:null,tab:'transcript',channel:'hotline',date:todayISO(),recId:'',
  /* phase: idle | uploading | processing | done | failed. progress chỉ có nghĩa ở phase uploading,
     đo từ sự kiện upload thật của XMLHttpRequest, không bao giờ tự tăng theo thời gian. */
  phase:'idle',progress:0,fileName:''};
const cx={convId:null,data:null,messages:[],draft:'',pending:null,loading:false,error:null,starting:false,
  channel:'hotline',identifier:'',callDate:todayISO()};
let stream=null,poll=null,cxRouteKey=null;
let streamGen=0,streamCursor=0,streamDropped=false,reconnectTimer=null,refresh=null;
const STREAM_BACKOFF=[1000,2000,4000,8000,15000,30000];
const SSE_EVENTS=['message.created','message.processed','conversation.closed','conversation.recovery_required',
  'handoff.queued','handoff.accepted','handoff.unknown','handoff.failed','handoff.submitting'];
/* Câu trả lời đang được stream (chat/service.py phát `message_delta` {message_id: tin của khách,
   text: một câu đã qua guard}). Chỉ là bản xem trước: nội dung chính thức vẫn là tin agent trong
   /messages, nên bản nháp tự ẩn khi tin có `in_reply_to` trùng đã về. */
const liveDraft={convId:null,replyTo:null,text:''};
function draftClear(){liveDraft.convId=null;liveDraft.replyTo=null;liveDraft.text=''}
function draftAnswered(messages){return !!liveDraft.replyTo&&messages.some(m=>m.in_reply_to===liveDraft.replyTo)}
function draftAdd(convId,messages,data){
  if(!data||typeof data.text!=='string'||!data.text.trim()||!data.message_id)return false;
  /* SSE phát lại từ đầu khi mở phiên: câu của lượt đã có trả lời thì bỏ qua. */
  if(messages.some(m=>m.in_reply_to===data.message_id))return false;
  if(liveDraft.convId!==convId||liveDraft.replyTo!==data.message_id){liveDraft.convId=convId;liveDraft.replyTo=data.message_id;liveDraft.text=''}
  liveDraft.text=liveDraft.text?liveDraft.text+' '+data.text.trim():data.text.trim();
  return true;
}
function draftRow(convId,messages,space){
  if(liveDraft.convId!==convId||!liveDraft.text||draftAnswered(messages))return '';
  return msgRow({sender_type:'agent',content:liveDraft.text,created_at:new Date().toISOString(),streaming:true},space);
}
/* Gộp các lần tải lại: nhiều sự kiện đến sát nhau (SSE phát lại cả lịch sử khi mở phiên, hoặc một
   lượt phát 3 sự kiện) chỉ tải một lần; sự kiện đến khi đang tải thì tải thêm đúng một lần nữa. */
function coalesce(fn,gap){
  let running=false,again=false,timer=null;
  const run=async()=>{
    if(running){again=true;return}
    running=true;
    try{await fn()}catch{}
    running=false;
    if(again){again=false;run()}
  };
  const poke=()=>{if(timer)return;timer=setTimeout(()=>{timer=null;run()},gap)};
  poke.cancel=()=>{if(timer){clearTimeout(timer);timer=null}again=false};
  return poke;
}
function stopStream(){
  streamGen++;streamCursor=0;streamDropped=false;
  if(stream){try{stream.close()}catch{}stream=null}
  if(poll){clearInterval(poll);poll=null}
  if(reconnectTimer){clearTimeout(reconnectTimer);reconnectTimer=null}
  if(refresh){refresh.cancel();refresh=null}
  draftClear();
}
function startStream(id,onChange,messages){
  stopStream();
  if(demoMode)return;
  const base=apiBaseUrl();
  const gen=streamGen;
  refresh=coalesce(onChange,80);
  if(window.EventSource&&/^https?:\/\//i.test(base)){connectStream(id,base,messages,gen,0);return}
  poll=setInterval(refresh,4000);
}
function connectStream(id,base,messages,gen,attempt){
  if(gen!==streamGen)return;
  try{
    /* Lần đầu mở từ đầu (để thấy lượt đang trả lời dở); nối lại thì từ sự kiện đã nhận, không phát lại lịch sử. */
    const es=new EventSource(base+'/conversations/'+encodeURIComponent(id)+'/events'+(streamCursor?'?after_id='+streamCursor:''));
    stream=es;
    const parse=e=>{try{return JSON.parse(e&&e.data||'null')}catch{return null}};
    const seen=e=>{const n=parseInt(e&&e.lastEventId,10);if(n>streamCursor)streamCursor=n};
    const h=e=>{
      seen(e);
      const data=parse(e);
      /* Lượt kết thúc (kể cả lỗi, không có tin agent): bỏ bản nháp của lượt đó. */
      if(e&&e.type==='message.processed'&&data&&data.message_id===liveDraft.replyTo)draftClear();
      refresh&&refresh();
    };
    /* Tên sự kiện lấy từ chat/store.py:_event_add — không đoán theo quy ước. */
    SSE_EVENTS.forEach(t=>es.addEventListener(t,h));
    es.addEventListener('message_delta',e=>{seen(e);if(messages&&draftAdd(id,messages(),parse(e)))render()});
    es.onmessage=()=>refresh&&refresh();
    es.onopen=()=>{
      attempt=0;
      if(poll){clearInterval(poll);poll=null}
      /* Vừa nối lại sau khi rớt: lấy phần đã lỡ trong lúc mất kết nối. */
      if(streamDropped){streamDropped=false;refresh&&refresh()}
    };
    es.onerror=()=>{
      streamDropped=true;
      /* Trong lúc mất kết nối, hỏi định kỳ để không lỡ tin; onopen sẽ tắt vòng này. */
      if(!poll&&refresh)poll=setInterval(refresh,4000);
      /* Trình duyệt tự nối lại khi đang CONNECTING; chỉ khi nó bỏ cuộc (CLOSED, vd. lỗi HTTP) mới tự mở lại với độ trễ tăng dần. */
      if(es.readyState===2){
        try{es.close()}catch{}
        if(stream===es)stream=null;
        const wait=STREAM_BACKOFF[Math.min(attempt,STREAM_BACKOFF.length-1)];
        if(reconnectTimer)clearTimeout(reconnectTimer);
        reconnectTimer=setTimeout(()=>{reconnectTimer=null;connectStream(id,base,messages,gen,attempt+1)},wait);
      }
    };
    return;
  }catch{}
  if(!poll&&refresh)poll=setInterval(refresh,4000);
}
async function fetchMessages(id,after){
  /* Lặp theo cursor như apps/contact_center/state.py: lỗi giữa chừng vẫn giữ phần đã tải. */
  let cursor=Math.max(0,after||0),rows=[],guard=0;
  for(;;){
    const res=await api('/conversations/'+encodeURIComponent(id)+'/messages?after_sequence='+cursor+'&limit=100');
    if(!res.ok)return {ok:rows.length>0,rows,message:res.message};
    const page=(res.data&&res.data.messages)||[];
    if(!page.length)return {ok:true,rows};
    const next=page.reduce((mx,m)=>Math.max(mx,m.sequence||0),cursor);
    if(next<=cursor)return {ok:true,rows,message:'Lịch sử chưa đúng thứ tự; giữ nguyên phần đã tải.'};
    rows=rows.concat(page);cursor=next;
    if(page.length<100||++guard>=20)return {ok:true,rows};
  }
}
function mergeMessages(existing,incoming){
  const map=new Map(existing.filter(m=>!m.pending).map(m=>[m.id||('s'+m.sequence),m]));
  for(const m of incoming)map.set(m.id||('s'+m.sequence),m);
  return [...map.values()].sort((a,b)=>(a.sequence||0)-(b.sequence||0));
}
async function openConversation(id){
  if(activeConversation===id&&conv.data&&!conv.error)return;
  activeConversation=id;
  conv.id=id;conv.data=null;conv.messages=[];conv.context=null;conv.error=null;conv.draft='';conv.closeConfirm=false;conv.loading=true;
  renderConversation();
  await reloadConversation(id,true);
  startStream(id,()=>reloadConversation(id,false),()=>conv.messages);
}
async function reloadConversation(id,fresh){
  if(conv.id!==id)return;
  const after=fresh?0:conv.messages.filter(m=>!m.pending).reduce((mx,m)=>Math.max(mx,m.sequence||0),0);
  const [c,m,ctx]=await Promise.all([
    api('/conversations/'+encodeURIComponent(id)),
    fetchMessages(id,after),
    api('/staff/conversations/'+encodeURIComponent(id)+'/context')]);
  conv.loading=false;
  if(!c.ok){conv.error=c.message;renderConversation();return}
  conv.error=null;
  conv.data=(c.data&&c.data.conversation)||c.data;
  if(m.rows.length)conv.messages=fresh?m.rows:mergeMessages(conv.messages,m.rows);
  else if(fresh&&m.ok)conv.messages=[];
  if(ctx.ok)conv.context=ctx.data;
  if(m.ok&&conv.id===id)markConversationRead(id,conv.messages);
  renderConversation();
}
async function acceptHandoff(handoffId,conversationId){
  if(!settings.staffId){toast('Nhập mã nhân viên trong Cài đặt trước khi nhận phiên.');go('/workspace/settings');return}
  const res=await api('/staff/handoffs/'+encodeURIComponent(handoffId)+'/accept',{method:'POST',body:{staff_id:settings.staffId}});
  if(!res.ok){toast(res.message);return}
  toast('Đã tiếp nhận phiên.');
  await refreshData(true);
  if(conversationId){if(route!=='/workspace')go('/workspace');await openConversation(conversationId)}
}
async function sendStaffMessage(){
  const box=$('#staff-input'),val=(box&&box.value||'').trim();
  if(!val||!conv.data)return;
  if(!settings.staffId){toast('Nhập mã nhân viên trong Cài đặt trước khi trả lời.');return}
  conv.sending=true;render();
  const res=await api('/staff/conversations/'+encodeURIComponent(conv.data.id)+'/messages',
    {method:'POST',body:{client_message_id:newClientId(),content:val,staff_id:settings.staffId}});
  conv.sending=false;
  if(!res.ok){toast(res.message);render();return}
  conv.draft='';
  await reloadConversation(conv.data.id,false);
}
async function closeConversation(){
  if(!conv.data||!conv.closeConfirm)return;
  const res=await api('/conversations/'+encodeURIComponent(conv.data.id)+'/close',{method:'POST'});
  if(!res.ok){toast(res.message);return}
  conv.closeConfirm=false;
  toast('Đã kết thúc phiên.');
  await reloadConversation(conv.data.id,false);
  refreshData(true);
}
/* fetch() không báo tiến độ upload, nên dùng XMLHttpRequest để lấy số byte đã gửi thật.
   Không có XHR (môi trường kiểm thử cũ) thì lui về api() và bỏ qua phần trăm. */
function uploadRecording(form,onProgress,onUploadComplete){
  if(demoMode)return window.SudoDemoApi('/audio/recordings',{method:'POST',form});
  if(typeof XMLHttpRequest!=='function')return api('/audio/recordings',{method:'POST',form,timeout:200000});
  const base=apiBaseUrl();
  if(!/^https?:\/\//i.test(base))return Promise.resolve({ok:false,status:0,code:'no_base',message:ERROR_TEXT.no_base||'Chưa cấu hình địa chỉ API trong Cài đặt.'});
  return new Promise(resolve=>{
    const xhr=new XMLHttpRequest();
    xhr.open('POST',base+'/audio/recordings');
    xhr.timeout=200000;
    if(xhr.upload&&xhr.upload.addEventListener){
      xhr.upload.addEventListener('progress',ev=>{
        onProgress(ev&&ev.lengthComputable&&ev.total?Math.min(100,Math.floor(ev.loaded/ev.total*100)):null);
      });
      xhr.upload.addEventListener('load',onUploadComplete);
    }
    xhr.addEventListener('load',()=>{
      let data=null;try{data=JSON.parse(xhr.responseText||'null')}catch{}
      if(xhr.status>=200&&xhr.status<300){source.lastChecked=new Date().toLocaleTimeString('vi-VN');return resolve({ok:true,status:xhr.status,data})}
      const code=(data&&data.error&&data.error.code)||'';
      resolve({ok:false,status:xhr.status,code,data,message:ERROR_TEXT[code]||data?.error?.message||errText(code,xhr.status)});
    });
    xhr.addEventListener('error',()=>resolve({ok:false,status:0,code:'network_error',message:ERROR_TEXT.network_error}));
    xhr.addEventListener('timeout',()=>resolve({ok:false,status:0,code:'audio_timeout',message:'Hết thời gian chờ máy chủ.'}));
    xhr.send(form);
  });
}
/* Cập nhật thanh tiến trình tại chỗ: không render lại cả trang nên tiến độ không bị giật/đặt lại. */
function paintAudioProgress(){
  const bar=$('#audio-progress-bar'),pct=$('#audio-progress-pct'),track=$('#audio-progress-track');
  if(audio.progress==null){render();return}
  if(bar)bar.style.width=audio.progress+'%';
  if(pct)pct.textContent=audio.progress+'%';
  if(track){track.classList.remove('is-indeterminate');track.setAttribute('aria-valuenow',String(audio.progress))}
}
async function runAudio(){
  if(!audio.file||audio.running)return;
  if(audio.file.size>20*1048576){audio.error='Tệp vượt giới hạn 20 MiB.';render();return}
  audio.running=true;audio.error=null;audio.result=null;
  audio.phase='uploading';audio.progress=typeof XMLHttpRequest==='function'?0:null;audio.fileName=audio.file.name||'uploaded-audio';render();
  const form=new FormData();
  form.append('file',audio.file,'uploaded-audio');
  form.append('metadata',JSON.stringify({recording_id:(audio.recId||('audio-'+Date.now().toString(36))).replace(/\s+/g,''),
    channel:audio.channel,call_date:audio.date}));
  const res=await uploadRecording(form,pct=>{
    if(audio.phase!=='uploading')return;
    audio.progress=pct;paintAudioProgress();
  },()=>{if(audio.running&&audio.phase==='uploading'){audio.phase='processing';render()}});
  audio.running=false;
  if(!res.ok||!res.data){audio.phase='failed';audio.error=res.message||'Máy chủ không trả về kết quả phân tích.';render();return}
  audio.phase='done';audio.result=res.data;audio.tab='transcript';render();
}
/* ── Không gian khách /chat ── */
const CX_KEY=demoMode?'sudo.customer.demo.session.v1':'sudo.customer.session.v1';
function cxSave(){if(demoMode)return;try{localStorage.setItem(CX_KEY,JSON.stringify({convId:cx.convId,pending:cx.pending}))}catch{}}
function cxLoad(){if(demoMode)return {};try{return JSON.parse(localStorage.getItem(CX_KEY)||'{}')}catch{return{}}}
async function cxOpen(){
  cx.starting=true;cx.error=null;render();
  const ident=identifierPayload(cx.channel,cx.identifier);
  const res=await api('/conversations',{method:'POST',body:{channel:cx.channel,call_date:cx.callDate,identifiers:ident}});
  cx.starting=false;
  if(!res.ok){cx.error=res.message;render();return}
  const c=(res.data&&res.data.conversation)||res.data;
  cx.data=c;cx.convId=c.id;cx.messages=[];cx.identifier='';cxSave();
  go('/chat/'+c.id);
}
async function cxLoadRoute(){
  cxRouteKey=route;
  const saved=cxLoad();
  const id=(route.startsWith('/chat/')?route.slice(6):'')||saved.convId||null;
  if(!id){cx.data=null;cx.convId=null;cx.messages=[];render();return}
  if(saved.pending&&saved.convId===id)cx.pending=saved.pending;
  cx.convId=id;cx.loading=true;cx.error=null;render();
  const [c,m]=await Promise.all([api('/conversations/'+encodeURIComponent(id)),fetchMessages(id,0)]);
  cx.loading=false;
  if(!c.ok){
    cx.data=null;
    cx.error=c.status===404?'Không tìm thấy cuộc trò chuyện này. Bạn có thể bắt đầu cuộc mới.':c.message;
    if(c.status===404){cx.convId=null;cxSave()}
    render();return;
  }
  cx.data=(c.data&&c.data.conversation)||c.data;
  cx.messages=m.rows||[];
  render();
  startStream(id,()=>cxRefresh(id),()=>cx.messages);
}
async function cxRefresh(id){
  if(cx.convId!==id)return;
  const after=cx.messages.filter(m=>!m.pending).reduce((mx,m)=>Math.max(mx,m.sequence||0),0);
  const [c,m]=await Promise.all([api('/conversations/'+encodeURIComponent(id)),fetchMessages(id,after)]);
  if(c.ok)cx.data=(c.data&&c.data.conversation)||c.data;
  if(m.rows.length)cx.messages=mergeMessages(cx.messages.filter(x=>!x.pending),m.rows);
  const last=cx.messages[cx.messages.length-1];
  if(cx.pending&&last&&last.sender_type!=='customer'){cx.pending=null;cxSave()}
  render();
}
async function cxSend(){
  const box=$('#cx-input'),val=(box&&box.value||'').trim();
  if(!val||!cx.data||cx.pending)return;
  const cid=newClientId();
  cx.pending={cid,content:val};cx.draft='';
  cx.messages=cx.messages.concat([{id:'local-'+cid,sequence:9e9,sender_type:'customer',content:val,created_at:new Date().toISOString(),pending:true}]);
  cxSave();customerScrollToEnd=true;render();
  const res=await api('/conversations/'+encodeURIComponent(cx.data.id)+'/messages',{method:'POST',body:{client_message_id:cid,content:val}});
  await cxReceipt(res);
}
async function cxRetry(){
  if(!cx.pending||!cx.data)return;
  const res=await api('/conversations/'+encodeURIComponent(cx.data.id)+'/messages',
    {method:'POST',body:{client_message_id:cx.pending.cid,content:cx.pending.content}});
  await cxReceipt(res);
}
async function cxReceipt(res){
  const body=res.data||{},receipt=body&&body.status?body:null;
  if(receipt&&receipt.status==='processing'){cx.error=null;cxSave();render();await cxRefresh(cx.data.id);return}
  if(receipt&&['completed','staff_owned','closed','queued'].includes(receipt.status)){cx.pending=null;cx.error=null;cxSave();await cxRefresh(cx.data.id);return}
  if(receipt&&receipt.status==='failed'){cx.pending=null;cx.error='Hệ thống chưa trả lời được tin này. Tin của bạn vẫn được lưu.';cxSave();await cxRefresh(cx.data.id);return}
  if(receipt&&receipt.status==='interrupted'){cx.pending=null;cx.error='Lượt xử lý bị gián đoạn. Hệ thống không tự chạy lại để tránh trùng giao dịch.';cxSave();await cxRefresh(cx.data.id);return}
  cx.error=res.message||'Không gửi được tin nhắn.';
  if(res.code==='message_conflict'){cx.pending=null;cxSave()}
  render();
  if(cx.data)await cxRefresh(cx.data.id);
}
async function cxClose(){
  if(!cx.data)return;
  const res=await api('/conversations/'+encodeURIComponent(cx.data.id)+'/close',{method:'POST'});
  if(!res.ok){toast(res.message);return}
  cx.pending=null;cxSave();
  await cxRefresh(cx.data.id);
  toast('Cuộc trò chuyện đã kết thúc.');
}

function saveSettings(){if(demoMode)return;try{localStorage.setItem('sudo.product.ui.v1',JSON.stringify(settings))}catch{}}
function applyPrefs(){document.body.dataset.theme=settings.theme;document.body.dataset.density=settings.density;document.body.dataset.corners=settings.corners;document.documentElement.style.setProperty('--fontscale',settings.density==='compact'?'0.96':settings.density==='relaxed'?'1.04':'1')}
const isLocal=()=>!/^https?:$/.test(location.protocol);
const getPath=()=>location.hash.startsWith('#/')?location.hash.slice(1).split('?')[0]:isLocal()?'/workspace':(location.pathname==='/'?'/workspace':decodeURI(location.pathname));
let route=getPath();
function go(path){if(path==='/workspace/overview')path='/workspace';if(path==='/workspace/knowledge')path='/workspace/knowledge/documents';sidebarOpen=false;if(isLocal()){location.hash='#'+path}else{history.pushState({},'',path+(demoMode?'?demo=1':''));route=path;render()} }
window.addEventListener('popstate',()=>{route=getPath();render()});
window.addEventListener('hashchange',()=>{if(isLocal()){route=getPath();render()}});
function toast(s){toastEl.textContent=s;toastEl.classList.add('show');clearTimeout(toast._t);toast._t=setTimeout(()=>toastEl.classList.remove('show'),3600)}
const ROUTES=[
{path:'/workspace',label:'Hội thoại',icon:'inbox',title:'Hội thoại',sub:'Xử lý cuộc trao đổi với khách hàng'},
{path:'/workspace/queue',label:'Hàng đợi bàn giao',icon:'queue',title:'Hàng đợi bàn giao',sub:'Yêu cầu cần nhân viên tiếp nhận'},
{path:'/workspace/calls',label:'Cuộc gọi',icon:'phone',title:'Quản lý cuộc gọi',sub:'Thông tin thoại và trạng thái bàn giao'},
{path:'/workspace/callbacks',label:'Lịch hẹn gọi lại',icon:'calendar',title:'Lịch hẹn gọi lại',sub:'Các cuộc cần gọi lại khách theo lịch'},
{path:'/workspace/channels',label:'Kênh tương tác',icon:'channels',title:'Kênh tương tác',sub:'Kênh xuất hiện trong các hội thoại đã tải'},
{path:'/workspace/contacts',label:'Liên hệ',icon:'users',title:'Liên hệ',sub:'Thông tin liên hệ theo dữ liệu phiên được cho phép'},
{path:'/workspace/recordings',label:'Audio',icon:'audio',title:'Audio',sub:'Tiếp nhận audio và kết quả phân tích'},
{path:'/workspace/knowledge/documents',label:'Tài liệu Policy',icon:'file',title:'Tài liệu Policy',sub:'Biên tập tài liệu trước khi phát hành'},
{path:'/workspace/skills',label:'Skills',icon:'code',title:'Skills',sub:'Hướng dẫn nghiệp vụ của Agent'},
{path:'/workspace/learning',label:'Bài học & Cải tiến',icon:'graduation',title:'Bài học & Cải tiến',sub:'Góp ý và đề xuất có kiểm duyệt'},
{path:'/workspace/settings',label:'Cài đặt & Giao diện',icon:'settings',title:'Cài đặt & Giao diện',sub:'Tùy chỉnh giao diện và kết nối'},
{path:'/workspace/playground',label:'Playground',icon:'flask',title:'Playground',sub:'Khu thử nghiệm độc lập'}];

const getActive=()=>ROUTES.find(x=>x.path===route)||(route.startsWith('/workspace/calls/')&&ROUTES.find(x=>x.path==='/workspace/calls'))||ROUTES[0];
function sideLink(item){let active=route===item.path||(item.path==='/workspace'&&/^\/workspace\/[^/]{20,}$/.test(route))||(item.path==='/workspace/calls'&&route.startsWith('/workspace/calls/'));return `<a class="navlink ${active?'active':''}" href="${isLocal()?'#'+item.path:item.path+(demoMode?'?demo=1':'')}" data-nav="${item.path}" ${active?'aria-current="page"':''}>${ic(item.icon)}<span>${item.label}</span>${item.path==='/workspace/queue'&&source.handoffs.length?`<span class="count">${source.handoffs.length}</span>`:''}</a>`}
function sidebar(){
 const group=(heading,items)=>`<div class="v11-side-label">${heading}</div><nav class="nav-group">${items.map(sideLink).join('')}</nav>`;
 return `<div class="sidebar-overlay ${sidebarOpen?'visible':''}" data-action="close-menu"></div><aside class="sidebar v11-sidebar ${sidebarOpen?'open':''}" aria-label="Điều hướng nhân viên">
 <div class="brand"><div class="logo">${ic('layout',23)}</div><div><strong>SUDO CODE 2026</strong><small>OPERATIONS PLATFORM</small></div></div>
 <div class="v11-side-scroll">${group('KHÁCH HÀNG',ROUTES.slice(0,6))}${group('TRỢ LÝ & TRI THỨC',ROUTES.slice(6,10))}${group('HỆ THỐNG',[ROUTES[10]])}</div>
 <div class="side-bottom"><div class="v11-lab-label">CÔNG CỤ NỘI BỘ</div>${sideLink(ROUTES[11])}</div></aside>`}
function topbar(){let act=getActive();return `<header class="topbar v11-topbar"><div class="top-left"><button class="iconbtn mobile-menu" aria-label="Mở menu" data-action="menu">${ic('menu')}</button><div><div class="top-title">${esc(act.title)}</div><div class="top-sub">${esc(act.sub)}</div></div></div><div class="v11-search-wrap"><button class="v11-command-trigger" data-v11-action="command" aria-label="Tìm nhanh trang chức năng">${ic('search',16)}<span>Tìm trang, chức năng...</span><kbd>Ctrl K</kbd></button></div><div class="top-actions"><span class="status-pill ${source.status==='connected'?'connected':''}"><span class="dot"></span>${demoMode?'Dữ liệu mẫu':source.status==='connected'?'Đã kết nối API':source.status==='loading'?'Đang tải dữ liệu...':'Chưa kết nối API'}</span><button class="iconbtn hide-mobile" title="Tải lại dữ liệu" data-action="refresh">${ic('reset')}</button><button class="iconbtn" title="Cài đặt" data-nav="/workspace/settings">${ic('settings')}</button><span class="avatar">NV</span></div></header>`}

function shell(content,wide=false){return `<div class="app">${sidebar()}<div class="main">${topbar()}${demoMode?'<div class="demo-banner">DỮ LIỆU MẪU · Thao tác mô phỏng trong trình duyệt, không kết nối Agent hoặc ghi dữ liệu thật.</div>':''}<main id="main-content" class="body">${content}</main></div></div>`}
function empty(i,title,desc){return `<div class="empty"><div class="empty-icon">${ic(i,24)}</div><strong>${esc(title)}</strong><p>${esc(desc)}</p></div>`}
function inlineNotice(text,variant=''){return `<div class="notice ${variant}">${ic(variant==='warning'?'alert':'shield') }<span>${text}</span></div>`}
function statusBadge(s){const map={queued:['Chờ tiếp nhận','amber'],staff_owned:['Nhân viên xử lý','green'],closed:['Đã kết thúc','grey'],processing:['Đang xử lý',''],active:['Đang hoạt động','green']};let x=map[s]||[s||'Chưa rõ','grey'];return `<span class="tag ${x[1]}">${esc(x[0])}</span>`}
function renderWorkspace(){
  const c=conv.data;
  const mine=c&&c.owner_type==='staff'&&c.assigned_staff_id===settings.staffId;
  const canSend=c&&c.status==='active'&&mine&&!!settings.staffId;
  const gate=!c?'Chọn một phiên để xem nội dung'
    :c.status==='closed'?'Phiên đã kết thúc — lịch sử được giữ nguyên'
    :c.owner_type==='agent'?'Trợ lý AI đang phụ trách; bạn đang theo dõi'
    :c.owner_type==='queue'?'Phiên đang chờ tiếp nhận — nhận phiên trước khi trả lời'
    :!settings.staffId?'Chưa đặt mã nhân viên trong Cài đặt'
    :!mine?('Phiên do '+c.assigned_staff_id+' phụ trách'):'Chỉ gửi được khi máy chủ xác nhận quyền sở hữu phiên';
  return `<section class="workspace-grid" id="ws-grid">
    <div class="ws-card"><div class="ws-head"><span class="ws-title">Danh sách hội thoại</span>
      <span class="tag ${source.status==='error'?'amber':'grey'}">${source.status==='connected'?source.conversations.length+' đã tải':source.status==='error'?'Dữ liệu có thể đã cũ':'Chưa tải'}</span></div>
      <div class="ws-search v11-inbox-search"><input id="ws-search" class="input" placeholder="Tìm mã phiên, khách..." aria-label="Tìm kiếm hội thoại" />
        <select class="select v11-inbox-channel" id="v11-inbox-channel" title="Lọc theo kênh" aria-label="Lọc theo kênh">
          <option value="all">Mọi kênh</option>
          ${[...new Set(source.conversations.map(x=>x.channel).filter(Boolean))].sort().map(x=>`<option value="${esc(x)}" ${extra.inboxChannel===x?'selected':''}>${esc(chLabel(x))}</option>`).join('')}</select></div>
      <div class="ws-filters">${[['all','Tất cả'],['ai','Trợ lý AI'],['queued','Chờ tiếp nhận'],['mine','Của tôi'],['closed','Đã kết thúc']]
        .map(f=>`<button data-filter="${f[0]}" class="${currentFilter===f[0]?'selected':''}">${f[1]}</button>`).join('')}</div>
      <div class="ws-body" id="conversation-list">${conversationList()}</div>
      <div style="padding:10px 15px;border-top:1px solid var(--edge);font-size:10px;color:var(--muted);display:flex;align-items:center;gap:8px;justify-content:space-between">
        <span>${source.status==='connected'?source.conversations.length+' phiên đã tải — lọc phía máy chủ, không phải toàn bộ cơ sở dữ liệu':'Dữ liệu xuất hiện khi API được kết nối'}</span>
        ${source.hasMore?`<button class="btn btn-sm" data-app-action="load-more" ${source.loadingMore?'disabled':''}>${ic('chevron-down',14)} ${source.loadingMore?'Đang tải…':'Tải thêm'}</button>`:''}</div></div>
    <div class="splitter" data-split="ws-left" title="Kéo thay đổi chiều rộng"></div>
    <div class="ws-card" id="conversation-card">${conversationCard()}</div>
    <div class="splitter" data-split="ws-right" title="Kéo thay đổi chiều rộng"></div>
    <div class="ws-card" id="context-card">${contextCard()}</div></section>`;
}
function conversationCard(){
  const c=conv.data;
  const mine=c&&c.owner_type==='staff'&&c.assigned_staff_id===settings.staffId;
  const canSend=c&&c.status==='active'&&mine&&!!settings.staffId;
  const gate=!c?'Chọn một phiên để xem nội dung'
    :c.status==='closed'?'Phiên đã kết thúc — lịch sử được giữ nguyên'
    :c.owner_type==='agent'?'Trợ lý AI đang phụ trách; bạn đang theo dõi'
    :c.owner_type==='queue'?'Phiên đang chờ tiếp nhận — nhận phiên trước khi trả lời'
    :!settings.staffId?'Chưa đặt mã nhân viên trong Cài đặt'
    :!mine?('Phiên do '+c.assigned_staff_id+' phụ trách'):'Chỉ gửi được khi máy chủ xác nhận quyền sở hữu phiên';
  return `    <div class="ws-head conv-head">
      <div class="conv-head-main"><div class="ws-title conv-title" title="${c?esc(convTitle(c)):''}">${c?esc(convTitle(c)):'Hội thoại'}</div>
        <div class="conv-meta">${c?`<span class="convo-channel">${ic(chIcon(c.channel),12)}${esc(chLabel(c.channel))}</span><span>${esc(String(c.id).slice(0,8))}</span><span>${esc(dayTime(c.updated_at||c.created_at))}</span>`:'Chưa chọn phiên'}</div></div>
      <div class="hstack conv-actions">${c?convBadge(c):''}
        ${c&&['queued','unknown'].includes(c.handoff_status)&&c.handoff_id?`<button class="btn btn-sm btn-primary" data-app-action="accept" data-handoff="${esc(c.handoff_id)}" data-cid="${esc(c.id)}">${ic('check',14)} Nhận phiên</button>`:''}
        ${c&&c.status==='active'?`<button class="btn btn-sm" data-app-action="close-conv" ${conv.closeConfirm?'':'disabled'} title="Tích xác nhận bên cột ngữ cảnh trước">${ic('check',14)} Kết thúc</button>`:''}
        <button class="iconbtn" title="Làm mới" data-action="refresh">${ic('reset')}</button></div></div>
      <div class="ws-body" id="conversation-body">${conversationBody()}</div>
      <div class="composer">
        <textarea id="staff-input" placeholder="${canSend?'Nhập tin nhắn gửi khách...':'Chưa thể gửi trong trạng thái hiện tại'}" ${!canSend?'disabled':''} aria-label="Nội dung trả lời">${esc(conv.draft)}</textarea>
        <div class="composerfoot"><span class="tiny muted">${esc(gate)}</span>
          <button class="btn btn-primary btn-sm" data-app-action="staff-send" ${!canSend||conv.sending?'disabled':''}>${ic('arrow')} ${conv.sending?'Đang gửi…':'Gửi trả lời'}</button></div></div>`;
}
function contextCard(){
  const c=conv.data;
  return `    <div class="ws-head"><div><span class="ws-title">Ngữ cảnh khách hàng</span>
      <div class="tiny muted">Để tiếp nối cuộc trò chuyện, không phải hỏi khách lại từ đầu</div></div></div>
      <div class="chattabs"><button data-context-tab="handoff" class="${ctxTab==='handoff'?'active':''}">Bàn giao</button>
        <button data-context-tab="profile" class="${ctxTab==='profile'?'active':''}">Hồ sơ</button>
        <button data-context-tab="history" class="${ctxTab==='history'?'active':''}">Lịch sử</button></div>
      <div class="ws-body" id="context-body">${contextBody()}</div>
      ${c&&c.status==='active'?`<div style="padding:11px 15px;border-top:1px solid var(--edge)">
        <label class="hstack" style="cursor:pointer;font-size:11px"><input type="checkbox" data-app-change="close-confirm" ${conv.closeConfirm?'checked':''} /> Xác nhận đã trao đổi xong với khách</label>
        <button class="btn btn-sm" style="margin-top:8px;width:100%" data-app-action="close-conv" ${conv.closeConfirm?'':'disabled'}>${ic('check',14)} Kết thúc phiên</button></div>`:''}`;
}
function pickId(c){return c.id||c.conversation_id||''}
/* Gom nhóm CHỈ theo danh tính đã xác minh. Hàng hội thoại của backend chỉ mang identity_status
   và customer_ref; store.py chỉ cho phép customer_ref khi identity_status = "resolved", nên đó là
   trạng thái xác minh thật của hệ thống, không phải suy diễn từ việc có customer_ref.
   Tên khách, số điện thoại hay thông tin giống nhau KHÔNG bao giờ là căn cứ gom nhóm. */
function verifiedCustomerKey(c){
  if(!c||c.identity_status!=='resolved')return null;
  const ref=String(c.customer_ref||'').trim();
  return ref?ref:null;
}
/* Mỗi phiên chưa xác minh đứng riêng, khoá hiển thị là chính id phiên. */
function inboxGroups(rows){
  const groups=[],index={};
  rows.forEach(c=>{
    const ref=verifiedCustomerKey(c);
    const key=ref?('cus:'+ref):('ses:'+c.id);
    if(ref&&index[key]!==undefined){groups[index[key]].rows.push(c);return}
    index[key]=groups.length;
    groups.push({key,ref,rows:[c]});
  });
  return groups;
}
/* nested = phiên nằm trong khung của một nhóm khách đã xác minh. Nhóm cha đã đại diện cho khách
   nên dòng con bỏ avatar và tên lặp lại, chỉ còn kênh, nội dung, trạng thái và giờ. */
const initials=v=>{const w=String(v||'').trim().split(/\s+/).filter(Boolean);if(!w.length)return 'KH';
  return ((w[0][0]||'')+(w.length>1?(w[w.length-1][0]||''):(w[0][1]||''))).toUpperCase()};
function convRow(c,nested){
  const id=c.id,msg=(c.last_message&&c.last_message.content)||'',t=c.last_message?c.last_message.created_at:(c.updated_at||c.created_at);
  const selected=activeConversation===id?'is-selected':'';
  const unread=conversationUnread(c)?'is-unread':'';
  const flag=c.handoff_status==='unknown'?'<span class="tag amber">Ticket cần kiểm tra</span>':'';
  if(nested)return `<button class="convo-session ${selected} ${unread}" data-conversation="${esc(id)}" type="button">
    <span class="convo-session-channel" title="${esc(chLabel(c.channel))}">${ic(chIcon(c.channel),15)}</span>
    <span class="v11-convo-main"><span class="convo-line"><strong>${esc(chLabel(c.channel))}</strong><span class="v11-convo-time">${esc(hhmm(t))}</span></span>
    <small class="convo-preview">${esc(msg||'Chưa có tin nhắn')}</small>
    <span class="convo-chips">${convBadge(c)}${flag}</span></span></button>`;
  return `<button class="list-row v11-convo-row ${selected} ${unread}" data-conversation="${esc(id)}" type="button">
    <span class="v11-convo-avatar">${esc(initials(c.customer_ref))}</span>
    <span class="v11-convo-main"><span class="convo-line"><strong>${esc(convTitle(c))}</strong><span class="v11-convo-time">${esc(hhmm(t))}</span></span>
    <small class="convo-preview">${esc(msg||'Chưa có tin nhắn')}</small>
    <span class="convo-chips"><i class="convo-channel">${ic(chIcon(c.channel),12)}${esc(chLabel(c.channel))}</i>${convBadge(c)}${flag}</span></span></button>`;
}
function conversationList(){
 if(source.status==='idle')return empty('link','Chưa kết nối dữ liệu','Nhập địa chỉ API trong Cài đặt, sau đó chọn Tải dữ liệu.');
 if(source.status==='loading')return empty('reset','Đang tải hội thoại','Đang đọc GET /conversations từ máy chủ.');
 if(source.status==='error')return empty('alert','Không thể tải hội thoại',source.lastError||'Kiểm tra kết nối và thử lại.');
 if(!source.conversations.length)return empty('inbox','Chưa có hội thoại','Danh sách trống. Không dùng dữ liệu minh họa thay thế.');
 let rows=source.conversations.filter(c=>extra.inboxChannel==='all'||c.channel===extra.inboxChannel);
 if(!rows.length)return empty('filter','Không có phiên phù hợp','Bộ lọc được áp dụng phía máy chủ; thử bộ lọc hoặc kênh khác.');
 return inboxGroups(rows).map(g=>{
   if(g.rows.length===1)return convRow(g.rows[0]);
   const open=!collapsedGroups.has(g.key);
   const latest=g.rows.reduce((a,b)=>((b.updated_at||'')>(a.updated_at||'')?b:a));
   return `<section class="inbox-group ${open?'is-open':''}">
     <button class="inbox-group-head" data-inbox-group="${esc(g.key)}" type="button" aria-expanded="${open}">
       <span class="v11-convo-avatar">${esc(initials(g.ref))}</span>
       <span class="v11-convo-main"><strong>Khách ${esc(g.ref)}</strong>
         <small><span class="inbox-group-verified">${ic('check',11)} danh tính đã xác minh</span></small></span>
       <span class="inbox-group-meta"><span class="tag">${g.rows.length} phiên</span>
         <span class="inbox-group-chevron">${ic('chevron-down',14)}</span></span></button>
     <div class="inbox-group-sessions" ${open?'':'hidden'}>${g.rows.map(r=>convRow(r,true)).join('')}</div>
     <div class="inbox-group-collapsed" ${open?'hidden':''}>Gần nhất ${esc(hhmm(latest.updated_at||latest.created_at))} · ${esc(chLabel(latest.channel))}</div></section>`;
 }).join('');
}
function conversationBody(){
 if(!activeConversation)return `<div class="chat-welcome"><div class="chat-welcome-inner"><div class="orb">${ic('message',26)}</div>
   <h2>Chọn một cuộc hội thoại</h2><p>Nội dung, trạng thái tiếp nhận và ngữ cảnh khách được đọc trực tiếp từ máy chủ. Không có tin nhắn mô phỏng trong màn hình vận hành.</p>
   <button class="btn" data-nav="/workspace/queue">${ic('queue')} Xem hàng đợi bàn giao</button></div></div>`;
 if(conv.loading&&!conv.data)return empty('reset','Đang tải hội thoại','Đọc chi tiết phiên và lịch sử tin nhắn.');
 if(conv.error&&!conv.data)return empty('alert','Không tải được phiên',conv.error);
 if(!conv.messages.length)return empty('message','Phiên chưa có tin nhắn','Khi khách gửi tin, nội dung sẽ xuất hiện tại đây.');
 return `<div class="chat-messages">${conv.messages.map(m=>msgRow(m,'staff')).join('')}${draftRow(conv.id,conv.messages,'staff')}</div>`;
}
/* ── Ngữ cảnh khách: Bàn giao · Hồ sơ · Lịch sử ──
   Thứ tự đọc của nhân viên đang có khách chờ: việc cần làm tiếp → vì sao nhận phiên → đã nói gì → còn treo gì → chi tiết phụ.
   Nhãn nằm trên giá trị (không dồn hai bên) để câu dài đọc được trong cột hẹp. */
function ctxHero(name,metaHtml,tagHtml){
  return `<header class="ctx-hero"><span class="v11-convo-avatar">${esc(initials(name))}</span>
    <div class="ctx-hero-text"><strong title="${esc(name)}">${esc(name)}</strong>
      <small>${metaHtml?`<span>${metaHtml}</span>`:''}${tagHtml||''}</small></div></header>`;
}
/* Nguồn của một thông tin nhớ về khách: mã kỹ thuật của cuộc gọi viết gọn lại cho người đọc. */
function factSource(src){
  const m=/^call-[0-9a-f]+?([0-9a-f]{4})-(?:t(\d+)|open)$/.exec(String(src||''));
  return m?'Cuộc gọi …'+m[1]+(m[2]?' · lượt '+m[2]:' · lời chào'):String(src||'');
}
function ctxSection(label,body,cls=''){return `<section class="ctx-section ${cls}"><h3 class="ctx-label">${esc(label)}</h3>${body}</section>`}
function ctxItems(v){
  const flat=y=>typeof y==='object'&&y?JSON.stringify(y):String(y);
  if(Array.isArray(v))return v.map(x=>typeof x==='object'&&x?Object.entries(x).map(([k,y])=>k+': '+flat(y)).join(' · '):String(x));
  if(v&&typeof v==='object')return Object.entries(v).map(([k,y])=>k+': '+flat(y));
  return [String(v)];
}
function ctxBody(key,v,asList){
  if(key==='price_quoted_vnd'&&Number.isFinite(Number(v)))return `<div class="ctx-price">${esc(vvnd(Number(v)))}</div>`;
  const items=ctxItems(v);
  return asList||items.length>1?`<ul class="ctx-list ${asList?'is-open':''}">${items.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`:`<p class="ctx-text">${esc(items[0])}</p>`;
}
const briefPick=(b,...keys)=>{for(const k of keys)if(!briefEmpty(b[k]))return [k,b[k]];return null};
/* Nội dung một brief bàn giao, dùng chung cho cột ngữ cảnh và trang Hàng đợi. */
function briefSections(b,h){
  const next=briefPick(b,'next_action','next_step'),reason=briefPick(b,'escalation_reason','reason'),detail=briefPick(b,'escalation_reason_detail'),
    intent=briefPick(b,'intent'),summary=briefPick(b,'conversation_summary','summary'),open=briefPick(b,'open_questions','pending_question'),
    tried=briefPick(b,'attempted'),product=briefPick(b,'product_advised'),price=briefPick(b,'price_quoted_vnd'),facts=briefPick(b,'facts_confirmed');
  const used=new Set(['next_action','next_step','escalation_reason','reason','escalation_reason_detail','intent','conversation_summary','summary',
    'open_questions','pending_question','attempted','product_advised','price_quoted_vnd','facts_confirmed','customer_name','identity_status',
    'customer_phone','call_date','channel','generated_at','history_refs']);
  const rest=Object.keys(b).filter(k=>!used.has(k)&&!briefEmpty(b[k]));
  const codeLike=v=>typeof v==='string'&&/^[a-z0-9_]+$/.test(v);
  const meta=[b.channel?['Kênh',chLabel(b.channel)]:null,b.customer_phone?['Số điện thoại',b.customer_phone]:null,b.call_date?['Ngày liên hệ',b.call_date]:null,
    !briefEmpty(b.identity_status)?['Tình trạng định danh',b.identity_status]:null,h&&h.external_ticket_id?['Mã phiếu',h.external_ticket_id]:null].filter(Boolean);
  const advised=[product&&['Sản phẩm đã tư vấn',ctxBody(product[0],product[1])],price&&['Giá đã báo',ctxBody(price[0],price[1])]].filter(Boolean);
  const any=next||reason||summary||open||tried||product||price||facts||intent;
  return `${next?`<section class="ctx-callout"><h3 class="ctx-label">Bước tiếp theo</h3>${ctxBody(next[0],next[1])}</section>`:''}
    ${reason?ctxSection('Lý do bàn giao',(codeLike(reason[1])?`<code class="ctx-code">${esc(reason[1])}</code>`:ctxBody(reason[0],reason[1]))
      +(detail?`<p class="ctx-text is-soft">${esc(String(detail[1]))}</p>`:'')):''}
    ${intent?ctxSection('Ý định chính',ctxBody(intent[0],intent[1])):''}
    ${summary?ctxSection('Tóm tắt hội thoại',ctxBody(summary[0],summary[1])):''}
    ${open?ctxSection('Câu hỏi còn treo',ctxBody(open[0],open[1],true),'is-open'):''}
    ${tried?ctxSection('Đã thử những gì',ctxBody(tried[0],tried[1])):''}
    ${advised.length?`<section class="ctx-section ctx-advised">${advised.map(([l,html])=>`<div><h3 class="ctx-label">${esc(l)}</h3>${html}</div>`).join('')}</section>`:''}
    ${facts?ctxSection('Thông tin đã xác nhận',ctxBody(facts[0],facts[1])):''}
    ${any?'':inlineNotice('Brief rỗng — không tự dựng lại nội dung bàn giao.','warning')}
    ${meta.length?`<dl class="ctx-meta">${meta.map(([k,v])=>`<div><dt>${esc(k)}</dt><dd>${esc(String(v))}</dd></div>`).join('')}</dl>`:''}
    ${rest.length?`<details class="ctx-more"><summary>Chi tiết khác</summary>${rest.map(k=>`<div class="ctx-more-row"><span>${esc(k)}</span><b>${esc(typeof b[k]==='object'?JSON.stringify(b[k]):b[k])}</b></div>`).join('')}</details>`:''}`;
}
function ctxHandoff(ctx,c){
  const h=ctx.handoff;
  if(!h)return `<div class="panel-body">${inlineNotice('Chưa có yêu cầu bàn giao nào được công bố. Trợ lý AI vẫn đang phụ trách; không suy diễn nội dung bàn giao từ trace.','warning')}</div>`;
  const b=h.brief_snapshot||{};
  const canAccept=c&&c.status==='active'&&['queued','unknown'].includes(h.status);
  const statusTag=`<span class="tag ${h.status==='queued'?'amber':h.status==='accepted'?'green':'grey'}">${esc(h.status)}</span>`;
  return `<div class="panel-body ctx-stack">
    ${ctxHero(b.customer_name||convTitle(c),esc(chLabel((c&&c.channel)||b.channel))+(b.customer_phone?' · '+esc(b.customer_phone):''),statusTag)}
    <div class="ctx-eyebrow">Handoff Brief</div>
    ${h.status==='unknown'?inlineNotice('Kết quả tạo phiếu bên ngoài chưa chắc chắn. Nhận phiên chỉ chuyển quyền hỗ trợ trong hệ thống này.','warning'):''}
    ${briefSections(b,h)}
    ${canAccept?`<button class="btn btn-primary ctx-accept" data-app-action="accept" data-handoff="${esc(h.id)}" data-cid="${esc(c.id)}">${ic('check',15)} Nhận phiên</button>`
      :h.assigned_staff_id?inlineNotice('Đã tiếp nhận bởi '+h.assigned_staff_id+'.'):''}</div>`;
}
function ctxProfile(ctx){
  const id=ctx.identity||{},mem=ctx.memory||{};
  if(id.status==='ambiguous')return `<div class="panel-body">${inlineNotice('Định danh khớp nhiều khách. Không hiển thị hồ sơ của bất kỳ ứng viên nào để tránh nhầm người.','warning')}</div>`;
  const msg={disabled:'Máy chủ chưa bật bộ nhớ khách (API_MEMORY_DB).',identity_unresolved:'Chưa xác minh được khách nên chưa đọc hồ sơ.',
    error:'Không đọc được hồ sơ. Đây KHÔNG có nghĩa khách chưa có lịch sử — hãy thử lại.'}[mem.status];
  const who=id.customer_ref||(mem.data&&mem.data.profile&&mem.data.profile.customer_ref)||'';
  const verified=id.status==='resolved'||!!who;
  const hero=ctxHero(who?'Khách '+who:'Khách chưa xác định','',
    `<span class="tag ${verified?'green':'grey'}">${verified?'Đã xác minh':'Chưa xác minh'}</span>`);
  if(msg||!mem.data)return `<div class="panel-body ctx-stack">${hero}${inlineNotice(msg||'Khách chưa có hồ sơ được ghi nhớ.','warning')}</div>`;
  const p=mem.data.profile||{},facts=p.data||{},keys=Object.keys(facts);
  const groups=[['usable','Dùng được','green'],['stale','Cần xác nhận lại','amber'],['disputed','Khách đã phủ nhận','grey']];
  const factCard=(k,f)=>`<div class="ctx-fact ${f.status==='disputed'?'is-disputed':''}"><span class="ctx-fact-label">${esc(factLabel(k))}</span>
    <b class="ctx-fact-value">${esc(factValue(k,f.value))}</b>${f.source?`<small class="ctx-fact-source" title="${esc(f.source)}">${esc(factSource(f.source))}</small>`:''}</div>`;
  const sections=groups.map(([st,label,tone])=>{
    const rows=keys.filter(k=>((facts[k]||{}).status||'usable')===st);
    return rows.length?`<section class="ctx-section"><h3 class="ctx-label">${esc(label)} <span class="tag ${tone}">${rows.length}</span></h3>
      <div class="ctx-facts">${rows.map(k=>factCard(k,facts[k]||{})).join('')}</div></section>`:'';
  }).join('');
  return `<div class="panel-body ctx-stack">${hero}
    ${(p.stale_warnings||[]).length?inlineNotice(p.stale_warnings.join(' · '),'warning'):''}
    ${keys.length?sections:inlineNotice('Khách chưa có thông tin nào được ghi nhớ.')}
    ${(p.must_not_ask||[]).length?`<p class="ctx-footnote"><b>Không hỏi lại:</b> ${esc(p.must_not_ask.map(factLabel).join(', '))}</p>`:''}</div>`;
}
function ctxHistory(ctx){
  const id=ctx.identity||{},mem=ctx.memory||{};
  if(id.status==='ambiguous')return `<div class="panel-body">${inlineNotice('Không hiển thị lịch sử khi chưa xác định chính xác khách.','warning')}</div>`;
  if(!mem.data)return `<div class="panel-body">${inlineNotice('Chưa có lịch sử cho khách này.')}</div>`;
  const ep=(mem.data.episodic&&mem.data.episodic.items)||[],com=mem.data.commerce||{};
  const quotes=com.quotes_history||[],orders=com.orders||[];
  return `<div class="panel-body ctx-stack">
    ${ctxSection('Các lần liên hệ',ep.length?`<ol class="ctx-timeline">${ep.map(e=>`<li><div class="ctx-time-head"><b>${esc(e.date||'')}</b><span class="convo-channel">${ic(chIcon(e.channel),12)}${esc(chLabel(e.channel))}</span></div>
      <p class="ctx-text">${esc(e.summary||'Chưa có tóm tắt hoàn thành.')}</p></li>`).join('')}</ol>`:inlineNotice('Chưa có tóm tắt lần liên hệ nào.'))}
    ${quotes.length?`<section class="ctx-section"><h3 class="ctx-label">Giá đã báo <span class="tag amber">không phải giá hiện hành</span></h3>
      <div class="ctx-table">${quotes.map(q=>`<div class="ctx-row"><span><b>${esc(q.variant_sku||q.sku)}</b><small>${esc(q.quoted_on||'')}</small></span><b class="ctx-num">${esc(vvnd(Number(q.price_quoted_vnd)))}</b></div>`).join('')}</div></section>`:''}
    ${orders.length?ctxSection('Đơn đã ghi nhận',`<div class="ctx-table">${orders.map(o=>`<div class="ctx-row"><span><b>${esc(o.order_id)}</b></span><span class="tag grey">${esc(o.status||'')}</span></div>`).join('')}</div>`):''}</div>`;
}
function contextBody(){
  if(!activeConversation)return empty(ctxTab==='history'?'clock':ctxTab==='profile'?'user':'folder',
    ctxTab==='history'?'Lịch sử tương tác':ctxTab==='profile'?'Hồ sơ khách hàng':'Thông tin bàn giao',
    'Chọn một hội thoại để xem thông tin bàn giao, hồ sơ và lịch sử của khách.');
  if(!conv.context)return `<div class="panel-body">${conv.loading?empty('reset','Đang tải ngữ cảnh',''):inlineNotice(conv.error||'Chưa đọc được ngữ cảnh cho phiên này.','warning')}</div>`;
  const ctx=conv.context,c=conv.data;
  if(ctxTab==='handoff')return ctxHandoff(ctx,c);
  if(ctxTab==='profile')return ctxProfile(ctx);
  return ctxHistory(ctx);
}
function renderQueue(){
  const rows=source.handoffs;
  return `<div class="page-head"><div><div class="eyebrow">OPERATIONS</div><h1>Hàng đợi bàn giao</h1>
    <div class="desc">Các cuộc trợ lý AI chuyển sang nhân viên. Bấm Nhận để tiếp quản; nếu người khác nhận trước, hệ thống báo lỗi 409.</div></div>
    <button class="btn" data-action="refresh">${ic('reset')} Tải lại hàng đợi</button></div>
    <div class="ops-tabs scroll-tabs" style="margin-bottom:12px">${[['queued','Đang chờ'],['unknown','Ticket chưa chắc chắn'],['accepted','Đã tiếp nhận'],['all','Tất cả']]
      .map(x=>`<button class="ops-tab ${source.queueStatus===x[0]?'selected':''}" data-app-action="queue-status" data-value="${x[0]}">${x[1]}</button>`).join('')}</div>
    <div class="panel"><div class="panel-head"><h2>${source.queueStatus==='queued'?'Yêu cầu đang chờ':source.queueStatus==='unknown'?'Phiếu chưa chắc chắn':source.queueStatus==='accepted'?'Đã tiếp nhận':'Tất cả yêu cầu'}</h2>
      <span class="tag grey">${source.status==='connected'?rows.length+' bản ghi':'Chưa tải'}</span></div>
      ${source.queueError?inlineNotice(source.queueError,'warning'):''}
      ${rows.length?rows.map(h=>{const b=h.brief_snapshot||{};
        const name=b.customer_name||(b.conversation_summary?String(b.conversation_summary).slice(0,60):'')||'Khách chưa xác định';
        const reason=b.escalation_reason||b.reason||b.intent||'Không có lý do trong brief';
        const next=briefPick(b,'next_action','next_step');
        const open=source.handoffDetail&&source.handoffDetail.id===h.id;
        return `<article class="queue-card">
          <div class="queue-card-head"><span class="v11-convo-avatar">${esc(initials(name))}</span>
            <div class="queue-card-main"><strong>${esc(name)}</strong>
              <p class="queue-reason">${esc(reason)}</p>
              ${next?`<p class="queue-next"><span>Bước tiếp theo</span>${esc(ctxItems(next[1]).join(' · '))}</p>`:''}
              <div class="queue-meta"><span>${esc(h.conversation_id||'')}</span><span>${esc(dayTime(h.created_at))}</span></div></div>
            ${statusBadge(h.status)}</div>
          <div class="queue-actions">
            <button class="btn btn-sm" data-app-action="handoff-detail" data-handoff="${esc(h.id)}">${ic('eye',14)} ${open?'Ẩn chi tiết':'Chi tiết'}</button>
            <button class="btn btn-sm" data-app-action="open-conv" data-cid="${esc(h.conversation_id)}">${ic('inbox',14)} Mở phiên</button>
            ${['queued','unknown'].includes(h.status)?`<button class="btn btn-sm btn-primary" data-app-action="accept" data-handoff="${esc(h.id)}" data-cid="${esc(h.conversation_id)}">${ic('check',14)} Nhận</button>`:''}</div>
          ${open?`<div class="queue-detail ctx-stack">${briefSections(b,source.handoffDetail)}
            <dl class="ctx-meta"><div><dt>provider / ticket</dt><dd>${esc(source.handoffDetail.provider||'—')} · ${esc(source.handoffDetail.external_ticket_id||'chưa có')}</dd></div>
              <div><dt>turn_id · call_id</dt><dd class="mono">${esc(source.handoffDetail.turn_id||'—')} · ${esc(source.handoffDetail.call_id||'—')}</dd></div>
              <div><dt>Cập nhật</dt><dd>${esc(dayTime(source.handoffDetail.updated_at))}</dd></div></dl></div>`:''}</article>`}).join('')
        :empty('queue','Chưa có yêu cầu nào',source.status==='connected'?'Máy chủ không trả yêu cầu bàn giao nào đang chờ.':'Kết nối API để nhận danh sách. Không tạo hàng đợi giả.')}</div>
    ${inlineNotice('Nhận phiên chỉ chuyển quyền hỗ trợ trong hệ thống này. Với phiếu có trạng thái unknown, kết quả bên ngoài vẫn chưa chắc chắn.','warning')}`;
}
function renderRecordings(){
  const r=audio.result;
  return `<div class="page-head"><div><div class="eyebrow">VOICE OPERATIONS</div><h1>Audio</h1>
    <div class="desc">Phân tích bản ghi đã có bằng pipeline offline của hệ thống: nhận dạng tiếng nói, tách người nói, chuẩn hoá và trích xuất thông tin. Không chạy luồng bán hàng, không ghi bộ nhớ khách.</div></div></div>
  <div class="two-cols" style="margin-top:0">
    <div class="panel"><div class="panel-head"><h2>Tải tệp audio</h2>${ic('audio')}</div>
      <div class="panel-body stack">
        <label class="field"><span class="field-label">Chọn tệp audio</span><input id="audio-upload" class="input" type="file" accept="audio/*" ${audio.running?'disabled':''} /></label>
        <div id="audio-preview" class="notice">${ic('file')} ${audio.file?esc(audio.file.name)+' · '+(audio.file.size/1048576).toFixed(2)+' MiB':'Chưa chọn tệp.'}</div>
        ${audio.error?inlineNotice(audio.error,'warning'):''}
        <div class="cols2">
          <label class="field"><span class="field-label">Ngày liên hệ</span><input class="input" type="date" value="${esc(audio.date)}" data-app-input="audio-date" /></label>
          <label class="field"><span class="field-label">Kênh</span><select class="select" data-app-change="audio-channel">${CHANNELS.map(c=>`<option value="${c.id}" ${audio.channel===c.id?'selected':''}>${c.label}</option>`).join('')}</select></label></div>
        <label class="field"><span class="field-label">Mã bản ghi</span><input class="input" value="${esc(audio.recId)}" placeholder="để trống sẽ tự sinh" data-app-input="audio-id" /></label>
        <button class="btn btn-primary" data-app-action="audio-run" ${!audio.file||audio.running?'disabled':''}>${ic('arrow')} ${audio.running?'Đang xử lý…':'Gửi phân tích'}</button>
        <span class="tiny muted">Tối đa 20 MiB. Tên tệp gốc không được gửi đi (luôn là uploaded-audio). Quá trình chạy trên máy chủ, có thể mất tới 2 phút.</span></div></div>
    <div class="panel"><div class="panel-head"><h2>Kết quả xử lý</h2>
      <span class="tag ${r?'green':'grey'}">${r?'Đã có kết quả':'Chưa có dữ liệu'}</span></div>
      ${audio.running?`<div class="panel-body stack">${empty('reset',audio.phase==='uploading'?'Đang tải lên':'Đang xử lý',
            audio.phase==='uploading'?'Giao diện đang gửi tệp lên máy chủ.':'Máy chủ đang nhận dạng và trích xuất.')}</div>`
        :audio.error?`<div class="panel-body stack">${inlineNotice(audio.error,'warning')}
          <span class="tiny muted">Kiểm tra lỗi và thử gửi lại khi phù hợp.</span></div>`
        :!r?empty('audio','Không có bản phân tích','Kết quả hiển thị khi máy chủ hoàn tất; giao diện không tự sinh transcript.')
        :audioResult(r)}
      ${audioProgress()}</div></div>`;
}
/* Thanh tiến trình nằm trong panel Kết quả xử lý. Phần trăm chỉ hiện ở giai đoạn upload vì đó là
   con số đo được thật; giai đoạn máy chủ xử lý dùng thanh không xác định vì backend không báo tiến
   độ (POST /audio/recordings trả kết quả một lần, không có job status). */
const AUDIO_PHASE={uploading:'Đang tải tệp lên máy chủ',processing:'Đang xử lý audio…',
  done:'Hoàn tất',failed:'Thất bại'};
function audioProgress(){
  if(audio.phase==='idle')return '';
  const uploading=audio.phase==='uploading',processing=audio.phase==='processing',unknown=uploading&&audio.progress==null;
  const tone=audio.phase==='failed'?'is-failed':audio.phase==='done'?'is-done':'';
  return `<div class="audio-progress ${tone}">
    <div class="audio-progress-top">
      <span class="audio-progress-label">${esc(AUDIO_PHASE[audio.phase]||'')}</span>
      <span class="audio-progress-pct" id="audio-progress-pct">${uploading?(unknown?'—':audio.progress+'%'):processing?'—':audio.phase==='done'?'100%':''}</span></div>
    <div id="audio-progress-track" class="audio-progress-track ${processing||unknown?'is-indeterminate':''}" role="progressbar" aria-label="${esc(AUDIO_PHASE[audio.phase]||'')}"
      aria-valuemin="0" aria-valuemax="100" ${uploading&&!unknown?'aria-valuenow="'+audio.progress+'"':''}>
      <div class="audio-progress-bar" id="audio-progress-bar" style="width:${uploading?(audio.progress??0):audio.phase==='idle'?0:100}%"></div></div>
    <div class="audio-progress-foot"><span>${esc(audio.fileName||'')}</span>
      <span>${uploading?'Tải lên xong 100% chưa có nghĩa là đã phân tích xong'
        :processing?'Máy chủ đang nhận dạng và tách người nói; thời gian tuỳ độ dài bản ghi'
        :audio.phase==='failed'?'Có thể chọn lại tệp và gửi lại':'Kết quả bên dưới do máy chủ trả về'}</span></div></div>`;
}
function v11DateValue(v){if(!v)return null;const d=new Date(v);return Number.isFinite(d.getTime())?d:null}
function v11ChannelOf(c){return typeof c.channel==='string'?c.channel.trim():''}
function v11Channels(){let g=new Map();for(let c of source.conversations){let k=v11ChannelOf(c);if(!k)continue;let row=g.get(k)||{name:k,count:0,open:0,last:''};row.count++;if(!['closed','completed'].includes(c.status))row.open++;let d=String(c.updated_at||c.created_at||'');if(d>row.last)row.last=d;g.set(k,row)}return [...g.values()].sort((a,b)=>b.count-a.count)}
function renderV11Channels(){let rows=source.status==='connected'?v11Channels():[];let search=extra.channelSearch.toLowerCase(),filtered=rows.filter(r=>(r.name+' '+chLabel(r.name)).toLowerCase().includes(search));return `${opsHead('CUSTOMER OPERATIONS','Kênh tương tác','Theo dõi các kênh xuất hiện trong hội thoại đã tải. Đây không phải màn hình cấu hình kênh kết nối.',opsBtn('Làm mới','refresh','reset'))}
<section class="v11-card"><div class="v11-table-controls"><div class="v11-search-line">${ic('search',17)}<input id="v11-channel-search" value="${esc(extra.channelSearch)}" placeholder="Tìm theo tên kênh..." aria-label="Tìm kiếm kênh"/></div><span class="v11-muted">Chỉ đọc · Không thay đổi cấu hình kênh</span></div><div class="v11-table-wrap"><table class="v11-table"><thead><tr><th>Kênh</th><th>Hội thoại đã tải</th><th>Chưa kết thúc</th><th>Hoạt động gần nhất</th><th>Khả năng quản trị</th></tr></thead><tbody>${filtered.map(r=>`<tr><td><span class="v11-channel-symbol">${ic('message',16)}</span><b>${esc(chLabel(r.name))}</b> <span class="mono tiny muted">${esc(r.name)}</span></td><td>${r.count}</td><td>${r.open}</td><td>${esc(r.last?new Date(r.last).toLocaleDateString('vi-VN'):'—')}</td><td><span class="tag grey">Chưa có API cấu hình</span></td></tr>`).join('')}</tbody></table>${!filtered.length?empty('channels',source.status==='connected'?'Không tìm thấy kênh':'Chưa có dữ liệu kênh',source.status==='connected'?'Điều chỉnh từ khóa hoặc kiểm tra metadata trong hội thoại.':'Kết nối FastAPI để tải danh sách hội thoại.'):''}</div></section>${opsNotice('Nút kết nối Facebook, Zalo hoặc hotline không được dựng giả. Việc thêm/đổi kênh yêu cầu API quản trị kênh và xác thực riêng.')}`}
function v11Contacts(){
  const map=new Map();
  for(const c of source.conversations){
    const id=typeof c.customer_ref==='string'?c.customer_ref.trim():'';
    if(!id)continue;
    const item=map.get(id)||{id,sessions:0,last:'',identity:c.identity_status||'unknown',channels:new Set()};
    item.sessions++;item.channels.add(c.channel);
    if(c.identity_status==='resolved')item.identity='resolved';
    const d=String(c.updated_at||c.created_at||'');if(d>item.last)item.last=d;
    map.set(id,item);
  }
  return [...map.values()].sort((a,b)=>b.last.localeCompare(a.last));
}
function renderV11Contacts(){
  const rows=source.status==='connected'?v11Contacts():[];
  const term=extra.contactSearch.toLowerCase();
  const filtered=rows.filter(x=>x.id.toLowerCase().includes(term));
  return `${opsHead('CUSTOMER OPERATIONS','Liên hệ','Tổng hợp từ customer_ref của các phiên đã tải. Không ghép hồ sơ theo tên hay số điện thoại, và không sửa được CRM từ đây.',opsBtn('Mở hội thoại','to-inbox','inbox'))}
  <section class="v11-card"><div class="v11-table-controls">
    <div class="v11-search-line">${ic('search',17)}<input id="v11-contact-search" value="${esc(extra.contactSearch)}" placeholder="Tìm theo mã khách..." aria-label="Tìm liên hệ"/></div>
    <span class="v11-muted">Chỉ đọc · Hồ sơ chi tiết nằm trong ngữ cảnh từng phiên</span></div>
  <div class="v11-table-wrap"><table class="v11-table"><thead><tr><th>Khách hàng</th><th>Kênh đã dùng</th><th>Phiên đã tải</th><th>Lần gần nhất</th><th>Nhận dạng</th></tr></thead>
  <tbody>${filtered.map(x=>`<tr><td><div class="v11-contact-cell"><span class="v11-convo-avatar">${esc(initials(x.id))}</span><span class="v11-contact-name"><b>Khách ${esc(x.id)}</b></span></div></td>
    <td><div class="ctx-chips">${[...x.channels].map(ch=>`<span class="convo-channel">${ic(chIcon(ch),12)}${esc(chLabel(ch))}</span>`).join('')}</div></td><td class="ctx-num">${x.sessions}</td>
    <td>${esc(x.last?dayTime(x.last):'—')}</td>
    <td>${opsTag(x.identity==='resolved'?'Đã xác minh':x.identity==='ambiguous'?'Khớp nhiều khách':'Chưa xác minh','muted')}</td></tr>`).join('')}</tbody></table>
  ${!filtered.length?empty('users',source.status==='connected'?'Chưa có liên hệ đủ điều kiện':'Chưa tải dữ liệu',
    source.status==='connected'?'Chỉ phiên đã xác minh danh tính mới có customer_ref.':'Kết nối backend để tra cứu theo phiên.'):''}</div></section>
  ${opsNotice('Hồ sơ, số điện thoại và lịch sử mua hàng chỉ hiển thị trong ngữ cảnh một phiên, sau khi máy chủ kiểm tra identity và quyền truy cập.')}`;
}

/* ── Lịch hẹn gọi lại ── DỮ LIỆU MẪU, chưa nối backend ──
   Căn cứ yêu cầu của BTC:
   · schedule.callback(customer_phone, callback_at, note?) → callback_id, moved_from (tools.schema.json): mỗi hẹn có mã CB, giờ hẹn,
     ghi chú; hẹn bị dời thì giữ giờ gốc và agent phải báo khách giờ mới.
   · LN-01/LN-02: Thứ Hai–Thứ Bảy 08:00–21:00, Chủ nhật 09:00–18:00; 26/10/2026 và 01/01/2027 nghỉ → dời sang khung hợp lệ gần nhất.
   · PB-01: hẹn có ngày và khung giờ cụ thể, nhắc ưu đãi còn hiệu lực, không tạo áp lực giả; sau 3 phiên không chốt chỉ gọi khi khách đã hẹn.
   · Quy trình COD: đơn trên 2.000.000đ gọi xác nhận trong 4 giờ làm việc, tối đa 2 cuộc cách nhau từ 3 giờ.
   Dữ liệu và thao tác chỉ nằm trong trình duyệt; khi có API chỉ cần thay cbSeed() bằng dữ liệu máy chủ. */
const pad2=n=>String(n).padStart(2,'0');
const CB_DOW=['Chủ nhật','Thứ Hai','Thứ Ba','Thứ Tư','Thứ Năm','Thứ Sáu','Thứ Bảy'];
const CB_HOURS={week:[8,21],sunday:[9,18]};
const CB_HOLIDAYS=['2026-10-26','2027-01-01'];
const cbKey=d=>d.getFullYear()+'-'+pad2(d.getMonth()+1)+'-'+pad2(d.getDate());
const cbDay=d=>CB_DOW[d.getDay()]+' '+pad2(d.getDate())+'/'+pad2(d.getMonth()+1);
const cbTime=d=>pad2(d.getHours())+':'+pad2(d.getMinutes());
const cbWindow=d=>d.getDay()===0?CB_HOURS.sunday:CB_HOURS.week;
function cbAt(d,days,h,m=0){const x=new Date(d);x.setDate(x.getDate()+days);x.setHours(h,m,0,0);return x}
/* Cùng luật với schedule.callback của BTC: ngày nghỉ → ngày kế; ngoài giờ → khung gần nhất; trả giờ gốc nếu bị dời. */
function cbNormalize(input){
  const original=new Date(input);let d=new Date(input);const reasons=[];
  for(let i=0;i<14;i++){
    if(CB_HOLIDAYS.includes(cbKey(d))){reasons.push('ngày nghỉ '+pad2(d.getDate())+'/'+pad2(d.getMonth()+1)+'/'+d.getFullYear());d=cbAt(d,1,d.getHours(),d.getMinutes());continue}
    const [open,close]=cbWindow(d),h=d.getHours()+d.getMinutes()/60;
    const why=d.getDay()===0?'Chủ nhật chỉ làm việc 09:00–18:00':'ngoài giờ làm việc (08:00–21:00)';
    if(h<open){reasons.push(why);d.setHours(open,0,0,0);continue}
    if(h>=close){reasons.push(why);d=cbAt(d,1,8);continue}
    break;
  }
  return {at:d,movedFrom:d.getTime()===original.getTime()?null:original,reasons:[...new Set(reasons)]};
}
function cbSeed(now){
  const round5=d=>{const x=new Date(d);x.setMinutes(Math.round(x.getMinutes()/5)*5,0,0);return x};
  const mins=m=>round5(new Date(now.getTime()+m*60000));
  const nextSunday=cbAt(now,(7-now.getDay())%7||7,22);
  const mk=(id,o)=>{
    const n=o.request?cbNormalize(o.request):null;
    return Object.assign({id,status:'pending',attempts:0,sessions:1,open:[],type:'customer',created:new Date(now.getTime()-86400000)},o,
      {at:n?n.at:o.at,moved:n&&n.movedFrom?{from:n.movedFrom,reasons:n.reasons}:null});
  };
  return [
    mk('CB0007',{name:'Nguyễn Thị Lan',honorific:'chị',phone:'0901234567',channel:'zalo_oa',at:mins(-95),sessions:2,
      note:'Khách đang họp, hẹn gọi lại sau để chốt máy lọc cho phòng khách 28 m².',product:'Máy lọc không khí AirPure Y',price:5200000,
      promo:'tặng màng lọc, còn đến 30/11',open:['Xác nhận diện tích phòng khoảng 28 m²','Khách hỏi bảo hành màng lọc'],
      ai:'Dạ em đã ghi hẹn gọi lại chị sau giờ họp ạ.'}),
    mk('CB0009',{name:'Trần Minh Khoa',honorific:'anh',phone:'0912345678',channel:'hotline',request:mins(135),
      note:'Cần hỏi vợ về ngân sách 5 triệu rồi quyết định giữa AirPure X và Samsung AX40.',product:'Máy lọc không khí AirPure X',price:4890000,
      promo:'miễn phí giao nội thành',open:['Ngân sách tối đa 5 triệu','So sánh với Samsung AX40'],
      ai:'Dạ em đã hẹn gọi lại anh vào khung giờ này ạ.'}),
    mk('CB0010',{name:'Phạm Thu Hà',honorific:'chị',phone:'0933221100',channel:'zalo_oa',type:'cod',at:mins(60),attempts:1,orderId:'ORD-4821',amount:3490000,
      note:'Đơn COD trên 2.000.000đ: gọi xác nhận trong 4 giờ làm việc kể từ khi tạo đơn. Lần 1 khách chưa nghe máy.',
      open:['Xác nhận sản phẩm và số lượng','Xác nhận địa chỉ giao','Khung giờ nhận hàng'],sessions:1}),
    mk('CB0011',{name:'Lê Hoàng Nam',honorific:'anh',phone:'0987001122',channel:'chat_fanpage',request:nextSunday,
      note:'Khách hẹn gọi lại vào tối Chủ nhật để chốt đơn quạt.',product:'Quạt đứng Senko TS16',price:1390000,
      open:['Chốt màu và số lượng'],ai:'Dạ giờ gọi bên em là từ 09:00 đến 18:00 Chủ nhật nên em dời sang khung gần nhất, em báo anh ạ.'}),
    mk('CB0012',{name:'Đỗ Quốc Việt',honorific:'anh',phone:'0966554433',channel:'hotline',request:cbAt(now,1,10),sessions:3,
      note:'Khách hỏi đổi size giày RunLite, hẹn gọi lại sau khi thử size.',product:'Giày RunLite 2 Pro',price:1190000,
      open:['Size khách đã thử','Còn trong hạn đổi 14 ngày không'],ai:'Dạ em hẹn gọi lại anh lúc 10 giờ sáng mai ạ.'}),
    mk('CB0013',{name:'Vũ Ngọc Anh',honorific:'chị',phone:'0944778899',channel:'zalo_oa',request:cbAt(now,3,9,30),
      note:'Chờ người nhà cân đối ngân sách rồi báo lại.',product:'Máy lọc không khí AirPure Mini',price:2190000,
      open:['Ngân sách sau khi hỏi người nhà']}),
    mk('CB0014',{name:'Bùi Thanh Tùng',honorific:'anh',phone:'0977112233',channel:'hotline',request:new Date(2027,0,1,10,0),
      note:'Khách hẹn gọi lại đúng ngày đầu năm để quyết định.',product:'Nồi chiên không dầu 6L',price:1850000,open:['Chọn dung tích 4L hay 6L']}),
    mk('CB0006',{name:'Ngô Thanh Bình',honorific:'anh',phone:'0905667788',channel:'chat_fanpage',at:cbAt(now,-1,10,30),status:'noanswer',attempts:1,
      note:'Gọi lần 1 chưa nghe máy. Cần gọi lại trong khung giờ khách thường rảnh.',product:'Máy lọc nước RO Karofi 9 lõi',price:3290000,open:['Xác nhận nhu cầu lọc nước cho nhà 4 người']}),
    mk('CB0005',{name:'Hoàng Mai Phương',honorific:'chị',phone:'0918990011',channel:'zalo_oa',at:cbAt(now,-1,15),status:'done',
      note:'Khách hẹn gọi lại để chốt máy lọc phòng ngủ.',product:'Máy lọc không khí AirPure Mini',price:2190000,outcome:'Đã chốt 1 máy AirPure Mini, giao COD.'}),
    mk('CB0004',{name:'Lý Gia Hân',honorific:'chị',phone:'0922334455',channel:'hotline',at:cbAt(now,-2,14),status:'cancelled',
      note:'Khách hẹn gọi lại hỏi giá bình hâm sữa.',outcome:'Khách tự hủy: đã mua nơi khác.'}),
  ];
}
const cb={items:null,filter:'open',type:'all',search:'',selected:null,form:null};
const CB_TABS=[['open','Cần gọi'],['today','Hôm nay'],['overdue','Quá hạn'],['moved','Đã dời'],['done','Đã xử lý'],['all','Tất cả']];
const cbEnsure=()=>{if(!cb.items)cb.items=cbSeed(new Date())};
const cbIsOpen=c=>c.status==='pending'||c.status==='noanswer';
const cbOverdue=c=>cbIsOpen(c)&&c.at<new Date();
const cbMask=p=>String(p).replace(/^(\d{3})\d+(\d{3})$/,'$1••••$2');
const cbSelected=()=>cb.items.find(c=>c.id===cb.selected)||null;
function cbRel(at){
  const diff=Math.round((at-new Date())/60000),a=Math.abs(diff);
  const t=a<60?a+' phút':a<1440?Math.floor(a/60)+' giờ'+(a%60?' '+a%60+' phút':''):Math.floor(a/1440)+' ngày';
  return diff<0?'quá hạn '+t:'còn '+t;
}
function cbMatches(c,filter){
  const endToday=cbAt(new Date(),0,23,59);
  return filter==='open'?cbIsOpen(c):filter==='today'?cbIsOpen(c)&&c.at<=endToday:filter==='overdue'?cbOverdue(c):filter==='moved'?!!c.moved
    :filter==='done'?!cbIsOpen(c):true;
}
function cbFiltered(){
  cbEnsure();
  const q=cb.search.trim().toLowerCase();
  return cb.items.filter(c=>cbMatches(c,cb.filter)&&(cb.type==='all'||c.type===cb.type)
    &&(!q||[c.name,c.phone,c.id,c.product,c.note,c.orderId].join(' ').toLowerCase().includes(q))).sort((a,b)=>a.at-b.at);
}
function cbGroups(rows){
  const now=new Date(),tomorrow=cbAt(now,1,0),after=cbAt(now,2,0);
  const g=[['Quá hạn','overdue',[]],['Hôm nay · '+cbDay(now),'',[]],['Ngày mai · '+cbDay(tomorrow),'',[]],['Sắp tới','',[]],['Đã xử lý','done',[]]];
  rows.forEach(c=>{
    if(!cbIsOpen(c))g[4][2].unshift(c);
    else if(cbOverdue(c))g[0][2].push(c);
    else if(c.at<tomorrow)g[1][2].push(c);
    else if(c.at<after)g[2][2].push(c);
    else g[3][2].push(c);
  });
  return g.filter(x=>x[2].length);
}
function cbStatusTag(c){
  if(c.status==='done')return '<span class="tag green">Đã gọi</span>';
  if(c.status==='cancelled')return '<span class="tag grey">Đã hủy</span>';
  if(cbOverdue(c))return '<span class="tag red">Quá hạn</span>';
  if(c.status==='noanswer')return '<span class="tag amber">Không nghe máy</span>';
  return '<span class="tag">Chờ gọi</span>';
}
function cbRow(c){
  const sel=cb.selected===c.id?'is-selected':'',late=cbOverdue(c)?'is-overdue':'';
  return `<button class="cb-row ${sel} ${late}" type="button" data-app-action="cb-select" data-value="${esc(c.id)}">
    <span class="cb-time"><b>${esc(cbTime(c.at))}</b><small>${esc(pad2(c.at.getDate())+'/'+pad2(c.at.getMonth()+1))}</small></span>
    <span class="cb-main"><span class="cb-name"><strong>${esc(c.name)}</strong>${cbStatusTag(c)}</span>
      <span class="cb-reason">${esc(c.note)}</span>
      <span class="cb-chips"><i class="convo-channel">${ic(chIcon(c.channel),12)}${esc(chLabel(c.channel))}</i>
        ${c.type==='cod'?'<i class="cb-chip is-cod">Xác nhận COD</i>':''}
        ${c.moved?'<i class="cb-chip is-moved">Đã dời lịch</i>':''}
        ${c.attempts?`<i class="cb-chip">Đã gọi ${c.attempts} lần</i>`:''}</span></span></button>`;
}
function cbListHtml(){
  const rows=cbFiltered();
  if(!rows.length)return empty('calendar','Không có cuộc hẹn nào','Thử đổi bộ lọc hoặc xóa từ khóa tìm kiếm.');
  return cbGroups(rows).map(([title,tone,list])=>`<section class="cb-group"><h3 class="cb-group-title ${tone==='overdue'?'is-overdue':''}">${esc(title)} <span>${list.length}</span></h3>${list.map(cbRow).join('')}</section>`).join('');
}
function cbTabsHtml(){
  cbEnsure();
  return CB_TABS.map(([id,label])=>`<button class="${cb.filter===id?'selected':''}" data-app-action="cb-filter" data-value="${id}">${label}<span>${cb.items.filter(c=>cbMatches(c,id)).length}</span></button>`).join('');
}
function cbNextHtml(){
  cbEnsure();
  const open=cb.items.filter(cbIsOpen).sort((a,b)=>a.at-b.at);
  const late=open.filter(cbOverdue).length,next=open.find(c=>!cbOverdue(c));
  const today=open.filter(c=>c.at<=cbAt(new Date(),0,23,59)).length;
  const head=`<b>${today?`Hôm nay còn ${today} cuộc cần gọi`:'Hôm nay không còn cuộc nào cần gọi'}</b>${late?` · <span class="cb-late">${late} quá hạn</span>`:''}`;
  const first=open[0];
  return `<div class="cb-next"><div class="cb-next-text">${head}${first?`<small>${cbOverdue(first)?'Cần gọi trước: ':'Tiếp theo: '}${esc(first.name)} · ${esc(cbTime(first.at))} · ${esc(cbRel(first.at))}</small>`:''}</div>
    ${first?`<button class="btn btn-sm btn-primary" data-app-action="cb-select" data-value="${esc(first.id)}">Xem cuộc này</button>`:''}</div>`;
}
function cbHoursHtml(){
  const open=!cbNormalize(new Date()).movedFrom;
  return `<div class="cb-hours"><span class="tag ${open?'green':'grey'}">${open?'Tổng đài đang trong giờ làm việc':'Ngoài giờ làm việc'}</span>
    <small>Giờ gọi hợp lệ: Thứ Hai–Thứ Bảy 08:00–21:00 · Chủ nhật 09:00–18:00 · Nghỉ 26/10/2026 và 01/01/2027. Hẹn ngoài khung này tự dời sang khung gần nhất và phải báo khách.</small></div>`;
}
function cbScript(c){
  const who=(c.honorific?c.honorific+' ':'')+c.name.split(' ').slice(-1)[0];
  if(c.type==='cod')return `Chào ${who}, em gọi xác nhận đơn ${c.orderId} thanh toán khi nhận hàng ${vvnd(c.amount)}: sản phẩm, số lượng, địa chỉ và khung giờ nhận. Đơn chưa xác nhận được sau 2 cuộc sẽ được giữ 3 ngày rồi hủy.`;
  return `Chào ${who}, em gọi lại theo lịch hẹn lúc ${cbTime(c.at)} ạ.${c.product?` Hôm trước mình đang xem ${c.product}.`:''}${c.promo?` Hiện còn ưu đãi ${c.promo}.`:''}${c.open[0]?` Em xin hỏi thêm: ${c.open[0].charAt(0).toLowerCase()+c.open[0].slice(1)}.`:''}`;
}
function cbDetailHtml(){
  if(cb.form)return cbFormHtml();
  const c=cbSelected();
  if(!c)return `<div class="cb-detail-empty">${empty('calendar','Chọn một cuộc hẹn','Chi tiết, nội dung nên nói khi gọi và các việc cần làm sẽ hiện ở đây.')}</div>`;
  const open=cbIsOpen(c),late=cbOverdue(c);
  const meta=[['Mã hẹn',c.id],['Số điện thoại',c.phone],['Kênh',chLabel(c.channel)],['Số phiên đã trao đổi',c.sessions+(c.sessions>=3?' (chưa chốt)':'')],
    c.orderId?['Đơn hàng',c.orderId+' · '+vvnd(c.amount)]:null,['Tạo lúc',dayTime(c.created)]].filter(Boolean);
  return `<div class="ws-head"><div><span class="ws-title">Chi tiết cuộc hẹn</span><div class="tiny muted">${esc(c.id)} · ${esc(c.type==='cod'?'Xác nhận đơn COD':'Khách hẹn gọi lại')}</div></div>${cbStatusTag(c)}</div>
    <div class="ws-body"><div class="panel-body ctx-stack">
      ${ctxHero(c.name,esc(cbMask(c.phone))+' · '+esc(chLabel(c.channel)),'')}
      <section class="cb-when ${late?'is-overdue':''}"><div class="cb-when-time">${esc(cbTime(c.at))}</div>
        <div><b>${esc(cbDay(c.at))}</b><small>${open?esc(cbRel(c.at)):esc(c.outcome||'Đã xử lý')}</small></div></section>
      ${c.moved?`<div class="cb-moved">${ic('alert',16)}<span>Đã dời từ <b>${esc(cbDay(c.moved.from)+' '+cbTime(c.moved.from))}</b> vì ${esc(c.moved.reasons.join('; '))}. Khách phải được báo giờ mới.</span></div>`:''}
      ${open?`<section class="ctx-callout"><h3 class="ctx-label">Gợi ý mở đầu khi gọi</h3><p class="ctx-text">${esc(cbScript(c))}</p></section>`:''}
      ${ctxSection('Lý do hẹn',`<p class="ctx-text">${esc(c.note)}</p>`+(c.ai?`<p class="ctx-text is-soft">Trợ lý AI đã nói với khách: “${esc(c.ai)}”</p>`:''))}
      ${c.open.length?ctxSection('Cần làm rõ khi gọi',`<ul class="ctx-list is-open">${c.open.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`,'is-open'):''}
      ${c.product?`<section class="ctx-section ctx-advised"><div><h3 class="ctx-label">Sản phẩm khách quan tâm</h3><p class="ctx-text">${esc(c.product)}</p></div>
        <div><h3 class="ctx-label">Giá đã báo</h3><div class="ctx-price">${esc(vvnd(c.price))}</div></div></section>`:''}
      ${c.promo?ctxSection('Ưu đãi còn hiệu lực',`<p class="ctx-text">${esc(c.promo.charAt(0).toUpperCase()+c.promo.slice(1))}</p>`):''}
      ${c.sessions>=3?inlineNotice('Đã 3 phiên không chốt: chỉ gọi vì khách đã hẹn, không gọi chủ động thêm.','warning'):''}
      ${c.type==='cod'?inlineNotice('Gọi tối đa 2 cuộc, cách nhau tối thiểu 3 giờ. Không xác nhận được thì đơn giữ 3 ngày rồi hủy.'):''}
      <dl class="ctx-meta">${meta.map(([k,v])=>`<div><dt>${esc(k)}</dt><dd>${esc(String(v))}</dd></div>`).join('')}</dl>
      ${open?`<button class="cb-cancel-link" data-app-action="cb-cancel">Hủy cuộc hẹn này</button>`:''}</div></div>
    <div class="cb-actions">${open?`<button class="btn btn-primary cb-call" data-app-action="cb-call">${ic('phone',15)} Gọi ngay</button>
      <button class="btn" data-app-action="cb-done">${ic('check',15)} Đã gọi xong</button>
      <button class="btn" data-app-action="cb-noanswer">Không nghe máy</button>
      <button class="btn" data-app-action="cb-edit">${ic('calendar',15)} Dời lịch</button>`
      :`<button class="btn cb-call" data-app-action="cb-edit">${ic('reset',15)} Đặt lại lịch</button>`}</div>`;
}
/* Biểu mẫu đặt / dời lịch: áp luật giờ làm việc ngay khi gõ, để nhân viên biết trước lịch có bị dời không. */
function cbPreviewHtml(){
  const f=cb.form,at=f&&f.date&&f.time?new Date(f.date+'T'+f.time):null;
  if(!at||isNaN(at))return inlineNotice('Chọn ngày và giờ hẹn.');
  if(at<new Date())return inlineNotice('Thời điểm hẹn đã qua. Chọn một thời điểm sau bây giờ.','warning');
  const n=cbNormalize(at);
  return n.movedFrom?inlineNotice(`Lịch sẽ được dời sang <b>${esc(cbDay(n.at)+' lúc '+cbTime(n.at))}</b> vì ${esc(n.reasons.join('; '))}. Hãy báo khách giờ mới.`,'warning')
    :`<div class="notice">${ic('check')}<span>Hợp lệ: <b>${esc(cbDay(n.at)+' lúc '+cbTime(n.at))}</b>, trong giờ làm việc.</span></div>`;
}
function cbFormHtml(){
  const f=cb.form,editing=!!f.id;
  return `<div class="ws-head"><div><span class="ws-title">${editing?'Dời lịch hẹn':'Đặt lịch hẹn gọi lại'}</span>
      <div class="tiny muted">${editing?esc(f.id):'Tạo cuộc hẹn mới (dữ liệu mẫu)'}</div></div></div>
    <div class="ws-body"><div class="panel-body ctx-stack cb-form">
      ${editing?'':`<label class="field"><span class="field-label">Tên khách</span><input class="input" id="cb-f-name" value="${esc(f.name)}" placeholder="Có thể để trống" /></label>`}
      ${editing?'':`<label class="field"><span class="field-label">Số điện thoại</span><input class="input" id="cb-f-phone" inputmode="numeric" maxlength="10" value="${esc(f.phone)}" placeholder="0901234567" /></label>`}
      <div class="cb-form-row"><label class="field"><span class="field-label">Ngày hẹn</span><input class="input" type="date" id="cb-f-date" value="${esc(f.date)}" /></label>
        <label class="field"><span class="field-label">Giờ hẹn</span><input class="input" type="time" id="cb-f-time" value="${esc(f.time)}" /></label></div>
      <div id="cb-preview">${cbPreviewHtml()}</div>
      <label class="field"><span class="field-label">Ghi chú cho người gọi</span><textarea class="input" id="cb-f-note" rows="3" placeholder="Khách muốn trao đổi gì, cần chuẩn bị gì">${esc(f.note)}</textarea></label>
      ${f.error?inlineNotice(esc(f.error),'warning'):''}
      ${cbHoursHtml()}</div></div>
    <div class="cb-actions"><button class="btn btn-primary" data-app-action="cb-save">${ic('check',15)} ${editing?'Lưu lịch mới':'Đặt lịch hẹn'}</button>
      <button class="btn" data-app-action="cb-form-close">Bỏ qua</button></div>`;
}
function cbPaint(){
  const set=(id,html)=>{const n=document.querySelector('#'+id);if(n)n.innerHTML=html};
  set('cb-next',cbNextHtml());set('cb-tabs',cbTabsHtml());set('cb-list',cbListHtml());set('cb-detail',cbDetailHtml());
}
function renderCallbacks(){
  cbEnsure();
  if(!cb.selected&&!cb.form){const first=cbFiltered()[0];if(first)cb.selected=first.id}
  return `${opsHead('CUSTOMER OPERATIONS','Lịch hẹn gọi lại','Các cuộc cần gọi lại khách: khách hẹn qua trợ lý AI và cuộc gọi xác nhận đơn COD.',
    `<span class="tag amber" title="Chưa nối máy chủ. Thao tác chỉ thay đổi trong trình duyệt và mất khi tải lại trang.">Dữ liệu mẫu</span>
     <button class="btn btn-primary" data-app-action="cb-new">${ic('plus',15)} Đặt lịch hẹn</button>`)}
  <div id="cb-next">${cbNextHtml()}</div>
  <section class="cb-layout"><div class="ws-card cb-list-card">
      <div class="ws-head"><span class="ws-title">Danh sách cuộc hẹn</span>
        <select class="select cb-type" data-app-change="cb-type" aria-label="Lọc theo loại">${[['all','Mọi loại'],['customer','Khách hẹn'],['cod','Xác nhận COD']].map(([v,l])=>`<option value="${v}" ${cb.type===v?'selected':''}>${l}</option>`).join('')}</select></div>
      <div class="ws-search"><input id="cb-search" class="input" placeholder="Tìm tên, số điện thoại, mã hẹn..." value="${esc(cb.search)}" aria-label="Tìm cuộc hẹn" /></div>
      <div class="ws-filters cb-tabs" id="cb-tabs">${cbTabsHtml()}</div>
      <div class="ws-body" id="cb-list">${cbListHtml()}</div></div>
    <div class="ws-card cb-detail-card" id="cb-detail">${cbDetailHtml()}</div></section>
  ${cbHoursHtml()}`;
}
function cbAct(act,el){
  cbEnsure();
  const val=el.dataset.value,c=cbSelected();
  const todo=msg=>toast(msg);
  if(act==='cb-select'){cb.selected=val;cb.form=null}
  else if(act==='cb-filter'){cb.filter=val;cb.selected=null;cb.form=null;const first=cbFiltered()[0];if(first)cb.selected=first.id}
  else if(act==='cb-call')return todo('Gọi ra chưa nối tổng đài. Đây là dữ liệu mẫu.');
  else if(act==='cb-done'&&c){c.status='done';c.outcome=c.outcome||'Đã gọi xong.';todo('Đã ghi nhận đã gọi '+c.name+'.')}
  else if(act==='cb-noanswer'&&c){
    c.attempts+=1;c.status='noanswer';
    if(c.type==='cod'&&c.attempts>=2){c.status='cancelled';c.outcome='Không xác nhận được sau 2 cuộc: đơn giữ 3 ngày rồi hủy.';todo('Đã gọi 2 cuộc không được: đơn được giữ 3 ngày rồi hủy.')}
    else{
      const next=cbNormalize(new Date(Date.now()+(c.type==='cod'?3:2)*3600000));
      c.at=next.at;todo(c.type==='cod'?'Cuộc gọi kế tiếp cách tối thiểu 3 giờ: '+cbTime(next.at)+'.':'Gợi ý gọi lại lúc '+cbTime(next.at)+'.');
    }
  }
  else if(act==='cb-cancel'&&c){c.status='cancelled';c.outcome='Đã hủy hẹn.';todo('Đã hủy hẹn '+c.id+'.')}
  else if(act==='cb-edit'&&c){const d=new Date(Math.max(c.at,new Date()));cb.form={id:c.id,date:cbKey(d),time:cbTime(d),note:'',error:null}}
  else if(act==='cb-new'){const d=cbAt(new Date(),0,new Date().getHours()+1,0);cb.form={id:null,name:'',phone:'',date:cbKey(d),time:cbTime(d),note:'',error:null}}
  else if(act==='cb-form-close')cb.form=null;
  else if(act==='cb-save')return cbSave();
  cbPaint();
}
function cbSave(){
  const f=cb.form;if(!f)return;
  const at=f.date&&f.time?new Date(f.date+'T'+f.time):null;
  const fail=msg=>{f.error=msg;cbPaint()};
  if(!f.id&&!/^0\d{9}$/.test(String(f.phone||'').trim()))return fail('Số điện thoại cần 10 chữ số, bắt đầu bằng 0.');
  if(!at||isNaN(at))return fail('Chọn ngày và giờ hẹn.');
  if(at<new Date())return fail('Thời điểm hẹn đã qua.');
  const n=cbNormalize(at);
  if(f.id){
    const c=cb.items.find(x=>x.id===f.id);
    c.at=n.at;c.moved=n.movedFrom?{from:n.movedFrom,reasons:n.reasons}:null;c.status='pending';c.outcome=null;
    if(f.note.trim())c.note=f.note.trim();
    cb.selected=c.id;
  }else{
    const id='CB'+String(Math.max(...cb.items.map(x=>Number(x.id.slice(2))))+1).padStart(4,'0');
    cb.items.push({id,name:f.name.trim()||'Khách mới',honorific:'',phone:f.phone.trim(),channel:'hotline',type:'customer',at:n.at,
      moved:n.movedFrom?{from:n.movedFrom,reasons:n.reasons}:null,status:'pending',attempts:0,sessions:1,open:[],created:new Date(),
      note:f.note.trim()||'Khách hẹn gọi lại.'});
    cb.selected=id;
  }
  cb.form=null;cb.filter='open';
  toast(n.movedFrom?'Đã đặt lịch nhưng bị dời sang '+cbDay(n.at)+' '+cbTime(n.at)+'. Hãy báo khách.':'Đã đặt lịch hẹn.');
  cbPaint();
}

function renderSettings(){
  return `<div class="page-head"><div><div class="eyebrow">PREFERENCES</div><h1>Cài đặt & Giao diện</h1>
    <div class="desc">Kết nối máy chủ, mã nhân viên và tuỳ chọn hiển thị của máy này.</div></div>
    <button class="btn" data-action="reset-prefs">${ic('reset')} Đặt lại giao diện</button></div>
  <div class="settings-grid">
    <div class="panel"><div class="panel-head"><h2>Giao diện làm việc</h2>${ic('sliders')}</div>
      <div class="panel-body stack">
        <div class="field"><label for="set-theme">Chủ đề màu</label><select class="select" id="set-theme" data-setting="theme">
          <option value="light" ${settings.theme==='light'?'selected':''}>Soft Pastel — sáng</option>
          <option value="midnight" ${settings.theme==='midnight'?'selected':''}>Midnight — nền tối</option></select></div>
        <div class="field"><label for="set-density">Mật độ</label><select class="select" id="set-density" data-setting="density">
          <option value="compact" ${settings.density==='compact'?'selected':''}>Gọn</option>
          <option value="standard" ${settings.density==='standard'?'selected':''}>Tiêu chuẩn</option>
          <option value="relaxed" ${settings.density==='relaxed'?'selected':''}>Thoáng</option></select></div>
        <div class="field"><label for="set-corners">Bo góc</label><select class="select" id="set-corners" data-setting="corners">
          <option value="square" ${settings.corners==='square'?'selected':''}>Vuông</option>
          <option value="medium" ${settings.corners==='medium'?'selected':''}>Mượt</option>
          <option value="soft" ${settings.corners==='soft'?'selected':''}>Bo mềm</option></select></div>
        ${inlineNotice('Kéo đường phân cách trong Hội thoại và Playground để đổi chiều rộng các cột.')}</div></div>
    <div class="panel"><div class="panel-head"><h2>Kết nối nghiệp vụ</h2>${ic('link')}</div>
      <div class="panel-body stack">
        <div class="field"><label for="api-url">Địa chỉ API</label>
          <input class="input" id="api-url" value="${esc(settings.apiBase)}" placeholder="để trống = cùng origin với trang này" spellcheck="false" />
          <small>${apiBaseIsSameOrigin()?'Đang dùng cùng origin: <b>'+esc(apiBaseUrl())+'</b> — trang này do chính FastAPI phục vụ, không cần nhập gì.':'Backend FastAPI của hệ thống. Khác origin thì máy chủ phải bật API_CORS_ORIGINS.'}</small></div>
        <div class="field"><label for="staff-id">Mã nhân viên</label>
          <input class="input" id="staff-id" value="${esc(settings.staffId||'')}" placeholder="vd: sale-01" spellcheck="false" />
          <small><b>Không phải đăng nhập.</b> Hệ thống không có lớp xác thực; mã này là định danh nghiệp vụ để nhận phiên và gửi tin, không được chứa khoảng trắng.</small></div>
        <div class="hstack"><button class="btn btn-primary" data-action="save-api">${ic('check')} Lưu & kết nối</button>
          <button class="btn" data-action="refresh">${ic('reset')} Tải dữ liệu</button></div>
        <div class="ops-status-row"><span>Trạng thái</span><b>${source.status==='connected'?'Đã kết nối · '+esc(source.lastChecked||''):source.status==='error'?'Lỗi: '+esc(source.lastError||''):'Chưa kết nối'}</b></div>
        ${inlineNotice('Giao diện chỉ gọi các endpoint có thật: /conversations, /staff/*, /audio/recordings, /improvement/*. Không gọi trực tiếp commerce MCP, memory MCP hay CRM.','warning')}</div></div></div>`;
}
const templates=[
{id:'price',title:'Hỏi giá sản phẩm',message:'Tôi đang tìm máy lọc không khí cho phòng 20m². Bạn báo giá và gợi ý mẫu phù hợp được không?',identity:'resolved',goal:'consultation'},
{id:'return',title:'Khách quay lại',message:'Hôm trước tôi đã hỏi máy lọc không khí màu trắng, bạn còn nhớ mẫu đó không?',identity:'resolved',goal:'followup'},
{id:'handoff',title:'Yêu cầu nhân viên',message:'Tôi muốn gặp nhân viên tư vấn để trao đổi trực tiếp về đơn hàng.',identity:'resolved',goal:'support'},
{id:'identity',title:'Chưa rõ danh tính',message:'Tôi dùng chung số điện thoại này với gia đình, nhờ kiểm tra đơn trước của tôi.',identity:'ambiguous',goal:'support'}
];
function switchButton(val,label,checked){return `<button type="button" class="toggle ${checked?'on':''}" role="switch" aria-checked="${checked}" aria-label="${label}" data-pg-toggle="${val}"></button>`}
function pgTab(tab,label){return `<button data-pg-tab="${tab}" class="${pg.tab===tab?'active':''}">${label}</button>`}
function renderPlayground(){
  const r=pg.last;
  const status=!r?'<span class="tag grey">Chưa chạy</span>'
    :r.valid?`<span class="tag ${r.kind==='live'?'green':''}">${r.kind==='live'?'Chạy thật':'Xem trước'}</span>`
    :'<span class="tag amber">Cần sửa đầu vào</span>';
  const field=IDENT_FIELD[pg.channel]||IDENT_FIELD.hotline;
  return `<div class="page-head"><div><div class="eyebrow">INTERNAL WORKBENCH / ISOLATED</div>
    <h1>Playground <span class="tag amber" style="vertical-align:middle;margin-left:6px">Khu thử nghiệm</span></h1>
    <div class="desc">Dựng một lượt hội thoại giả định và xem nó đi qua những chặng nào của hệ thống. Mặc định không gọi mô hình và không ghi dữ liệu.</div></div>
    <div class="hstack"><span class="kbd">Ctrl + Enter để chạy</span><button class="btn" data-action="pg-clear">${ic('reset')} Xoá kết quả</button></div></div>
  <div class="playground-layout" id="pg-layout">
    <section class="pg-panel" aria-label="Đầu vào Playground">
      <div class="pg-panel-head"><div><h2>Đầu vào & cấu hình</h2><small>Thiết lập nội dung và ngữ cảnh</small></div>${ic('sliders')}</div>
      <div class="pg-panel-body"><div class="pg-form">
        <div class="field"><span class="field-label">Chế độ chạy</span>
          <select id="pg-mode" class="select" data-pg-field="mode">
            <option value="preview" ${pg.mode==='preview'?'selected':''}>Xem trước cục bộ (không gọi backend)</option>
            <option value="live" ${pg.mode==='live'?'selected':''} ${demoMode?'disabled':''}>${demoMode?'Chạy thật không khả dụng trong chế độ mẫu':'Chạy thật qua API (tốn chi phí mô hình)'}</option></select>
          <small>${pg.mode==='live'?'Tạo hội thoại thật và gửi tin thật trên máy chủ đang kết nối.':'Suy ra đường đi bằng luật cục bộ, minh bạch và không ghi gì.'}</small></div>
        ${pg.mode==='live'?`<div class="switchrow"><div><strong>Cho phép ghi vào máy chủ</strong><small>Bắt buộc bật trước khi chạy thật</small></div>
          ${switchButton('allowWrites','Cho phép ghi',pg.allowWrites)}</div>`:''}
        <div class="field"><span class="field-label">Mẫu tình huống</span>
          <div class="samples">${templates.map(t=>`<button class="sample" data-template="${t.id}" type="button">${esc(t.title)}</button>`).join('')}</div></div>
        <div class="field"><label for="pg-message">Tin nhắn đầu vào <span style="color:var(--danger)">*</span></label>
          <textarea id="pg-message" class="textarea" style="min-height:120px" placeholder="Nhập lời khách cần thử...">${esc(pg.message)}</textarea>
          <small>${pg.message.length} ký tự · Không nên nhập thông tin cá nhân thật.</small></div>
        <div class="cols2">
          <div class="field"><label for="pg-channel">Kênh</label><select id="pg-channel" class="select" data-pg-field="channel">
            ${CHANNELS.map(c=>`<option value="${c.id}" ${pg.channel===c.id?'selected':''}>${c.label}</option>`).join('')}</select></div>
          <div class="field"><label for="pg-identity">Danh tính</label><select id="pg-identity" class="select" data-pg-field="identity">
            ${[['resolved','Đã xác minh qua CRM'],['self_identified','Khách tự khai tên'],['unresolved','Chưa xác minh'],['ambiguous','Khớp nhiều khách']]
              .map(([v,l])=>`<option value="${v}" ${pg.identity===v?'selected':''}>${l}</option>`).join('')}</select></div></div>
        <div class="cols2">
          <div class="field"><label for="pg-goal">Mục tiêu</label><select id="pg-goal" class="select" data-pg-field="goal">
            ${[['consultation','Tư vấn sản phẩm'],['pricing','Hỏi giá / ưu đãi'],['followup','Tiếp nối lần trước'],['order','Đơn hàng'],['support','Hỗ trợ / khiếu nại']]
              .map(([v,l])=>`<option value="${v}" ${pg.goal===v?'selected':''}>${l}</option>`).join('')}</select></div>
          <div class="field"><label for="pg-date">Ngày nghiệp vụ</label><input id="pg-date" class="input" type="date" value="${esc(pg.callDate)}" data-app-input="pg-date" /></div></div>
        <div class="field"><label for="pg-ident">Định danh khách (tuỳ chọn)</label>
          <input id="pg-ident" class="input" value="${esc(pg.identifier||'')}" placeholder="${esc(field.label)}" data-app-input="pg-ident" /></div>
        <div class="switchrow"><div><strong>Cho phép đọc bộ nhớ</strong><small>Chỉ đọc được khi danh tính đã xác minh</small></div>${switchButton('memory','Memory',pg.memory)}</div>
        <div class="switchrow"><div><strong>Cho phép bàn giao</strong><small>Đánh giá tín hiệu theo handoff_rules, chưa tạo phiếu</small></div>${switchButton('handoff','Bàn giao',pg.handoff)}</div>
        <details><summary style="cursor:pointer;color:var(--muted);font-size:11px;font-weight:730">${ic('code')} &nbsp; Ngữ cảnh bổ sung (JSON)</summary>
          <div class="field" style="margin-top:10px"><textarea id="pg-context" class="textarea mono" style="min-height:80px;font-size:11px">${esc(pg.context)}</textarea>
          <small>Chỉ dùng cho xem trước; API thật không nhận trường này.</small></div></details>
      </div></div>
      <div class="pg-bottom"><span class="tiny muted">${ic('shield')} &nbsp; ${pg.mode==='live'?'Sẽ ghi dữ liệu thật':'Không ghi dữ liệu'}</span>
        <button class="btn btn-primary" data-action="pg-run" ${pg.busy?'disabled':''}>${ic('play')} ${pg.busy?'Đang chạy…':(pg.mode==='live'?'Chạy thật':'Phân tích đầu vào')}</button></div></section>
    <div class="splitter" data-split="pg-left" title="Kéo thay đổi chiều rộng"></div>
    <section class="pg-panel" aria-label="Kết quả">
      <div class="pg-panel-head"><div><h2>Kết quả & dòng xử lý</h2><small>Lượt này đi qua những chặng nào</small></div>${status}</div>
      <div class="chattabs">${pgTab('result','Kết quả')}${pgTab('flow','Dòng xử lý')}${pgTab('arch','Kiến trúc')}${pgTab('compare','So sánh')}</div>
      <div class="pg-panel-body" id="pg-result-body">${playgroundResult()}</div>
      <div class="pg-bottom"><span class="tiny muted">${r?`Lượt #${r.runId} · ${esc(r.timestamp)}`:'Chưa có lượt chạy'}</span>
        <button class="btn btn-sm" data-action="pg-copy">${ic('copy')} Sao chép</button></div></section>
    <div class="splitter" data-split="pg-right" title="Kéo thay đổi chiều rộng"></div>
    <section class="pg-panel" aria-label="Inspector">
      <div class="pg-panel-head"><div><h2>Inspector</h2><small>Dữ liệu có cấu trúc & lịch sử</small></div>${ic('code')}</div>
      <div class="chattabs"><button class="${pg.inspectorTab==='json'?'active':''}" data-inspector-tab="json">JSON</button>
        <button class="${pg.inspectorTab==='history'?'active':''}" data-inspector-tab="history">Lượt chạy</button>
        <button class="${pg.inspectorTab==='guide'?'active':''}" data-inspector-tab="guide">Hướng dẫn</button></div>
      <div class="pg-panel-body" id="pg-inspector-body">${inspectorBody()}</div>
      <div class="pg-bottom"><span class="tiny muted">Không lưu nội dung khách vào trình duyệt</span>
        <button class="btn btn-sm" data-action="pg-download">${ic('download')} JSON</button></div></section></div>
  <div style="margin-top:13px">${inlineNotice(pg.mode==='live'
    ?'Chế độ chạy thật tạo hội thoại và gửi tin trên máy chủ đang kết nối, tốn chi phí mô hình và sinh dữ liệu vận hành thật.'
    :'Phân tích cục bộ chỉ dùng quy tắc minh bạch để xem trước luồng xử lý — không phải câu trả lời của mô hình và không phải bằng chứng máy chủ đã thực thi.','warning')}</div>`;
}
function getPlaygroundRequest(){
  let extraCtx;
  try{extraCtx=JSON.parse(pg.context||'{}');if(!extraCtx||Array.isArray(extraCtx)||typeof extraCtx!=='object')throw new Error('JSON phải là object')}
  catch(e){return {error:'Ngữ cảnh JSON không hợp lệ: '+e.message}}
  const ident=identifierPayload(pg.channel,pg.identifier);
  return {
    create_conversation:{method:'POST',path:'/conversations',body:{channel:pg.channel,call_date:pg.callDate,identifiers:ident}},
    send_message:{method:'POST',path:'/conversations/{conversation_id}/messages',body:{client_message_id:'<sinh khi chạy>',content:pg.message}},
    preview_only:{identity_status:pg.identity,goal:pg.goal,allow_memory:pg.memory,allow_handoff:pg.handoff,extra_context:extraCtx},
    safety:{writes_backend:pg.mode==='live'&&!!pg.allowWrites,note:'Khối preview_only không tồn tại trong API thật; chỉ dùng để mô phỏng điều kiện.'}
  };
}
function analyzeInput(){
  const stamp=new Date().toLocaleTimeString('vi-VN'),runId=pg.history.length+1;
  const payload=getPlaygroundRequest();
  if(payload.error)return {runId,timestamp:stamp,kind:'preview',valid:false,error:payload.error,request:null};
  const msg=(pg.message||'').trim();
  if(msg.length<5)return {runId,timestamp:stamp,kind:'preview',valid:false,error:'Nhập ít nhất 5 ký tự để xem được đường đi của lượt này.',request:payload};
  const low=msg.toLowerCase(),has=re=>re.test(low);
  const pii=[];
  if(/(^|\D)(0\d{9})(\D|$)/.test(msg))pii.push('số điện thoại → [[PHONE_1]]');
  if(/[\w.+-]+@[\w-]+\.[\w.]+/.test(msg))pii.push('email → [[EMAIL_1]]');
  let intent='general';
  if(has(/(gặp nhân viên|gặp người|nhân viên tư vấn|người thật|chuyển nhân viên)/))intent='human_support';
  else if(has(/(bé|trẻ sơ sinh|viêm phổi|bệnh|thuốc|dị ứng|an toàn cho bé)/))intent='safety';
  else if(has(/(đơn|vận đơn|giao hàng|đổi size|huỷ đơn|hủy đơn)/))intent='order';
  else if(has(/(giá|báo giá|bao nhiêu|khuyến mãi|ưu đãi|giảm)/))intent='pricing';
  else if(has(/(hôm trước|lần trước|hôm qua|quay lại|đã hỏi|còn nhớ)/))intent='followup';
  else if(has(/(tư vấn|m2|m²|phù hợp|mẫu nào|loại nào)/))intent='consultation';
  const reasons=[];
  if(intent==='human_support')reasons.push('customer_asked');
  if(intent==='safety')reasons.push('safety_PB06');
  if(has(/(lần thứ|vẫn chưa|mãi chưa|nhắc mấy lần|chưa ai)/))reasons.push('repeat_unresolved');
  const verdict=!pg.handoff?'forbidden':reasons.length?'required':'allowed';
  const memoryGate=!pg.memory?'disabled':pg.identity==='resolved'?'allowed':pg.identity==='ambiguous'?'blocked_ambiguous':'blocked_unresolved';
  const tools=[];
  if(pg.identity!=='unresolved')tools.push('crm_get_customer');
  if(intent==='consultation')tools.push('catalog_search','inventory_check');
  if(intent==='pricing'||intent==='followup')tools.push('catalog_search','pricing_get_quote');
  if(intent==='order'){tools.push('order_status');if(has(/(đổi|huỷ|hủy|cập nhật)/))tools.push('order_update')}
  if(has(/(chính sách|bảo hành|đổi trả|vận chuyển|thanh toán)/)||intent==='safety')tools.push('policy_search');
  if(verdict==='required')tools.push('handoff_transfer');
  const blocks=[];
  if(pg.identity==='ambiguous')blocks.push('Không công bố hồ sơ hay đơn của bất kỳ ứng viên nào (identity ambiguous).');
  if(intent==='order'&&pg.identity!=='resolved')blocks.push('Chưa xác minh khách thì đọc đơn sẽ bị từ chối với order_not_owned.');
  if(has(/(đặt|chốt|lên đơn)/)&&tools.indexOf('pricing_get_quote')<0)blocks.push('Action Guard chặn order_create khi lượt này chưa có báo giá.');
  if(intent==='safety')blocks.push('PB-06: không tư vấn y tế, chỉ nêu thông số hãng công bố và chuyển người thật.');
  const route=verdict==='required'?'handoff':pg.identity==='ambiguous'?'verify_identity':intent==='order'?'order_lookup'
    :(intent==='pricing'||intent==='followup')?'quote':'consult';
  const path=['middleware','chat','input_guard','perception','working','orchestrator'];
  if(pg.identity!=='unresolved')path.push('identity');
  if(memoryGate==='allowed')path.push('memory');
  if(tools.indexOf('policy_search')>=0)path.push('retrieval');
  if(tools.length)path.push('tool','observe');
  if(verdict==='required')path.push('handoff');
  path.push('respond');
  if(memoryGate==='allowed')path.push('remember');
  return {runId,timestamp:stamp,kind:'preview',valid:true,request:payload,path,
    decision:{intent_candidate:intent,route_candidate:route,identity_status:pg.identity,memory_candidate:memoryGate,
      handoff_verdict:verdict,handoff_reasons:reasons,tools_expected:[...new Set(tools)],guardrail_notes:blocks,
      pii_masked:pii,provider_executed:false,agent_response:null}};
}
function playgroundResult(){
  const r=pg.last;
  if(pg.tab==='arch')return pgArchitecture(r&&r.valid&&r.path?r.path:null);
  if(!r)return `<div class="pg-output-placeholder"><div><div class="orb">${ic('play')}</div>
    <h3>Bắt đầu với dữ liệu của bạn</h3><p>Chọn một tình huống hoặc nhập nội dung, rồi nhấn “Phân tích đầu vào”. Thẻ Kiến trúc xem được ngay cả khi chưa chạy.</p></div></div>`;
  if(!r.valid)return `<div class="outcome warn">${ic('alert')} <strong>Chưa thể phân tích</strong><div style="margin-top:7px">${esc(r.error)}</div></div>`;
  if(r.kind==='live'){
    const rec=r.receipt||{},agent=rec.agent_message;
    return `<div class="stack"><div class="execution-header" style="margin:-16px -16px 0">${ic(r.valid?'check':'alert')}
      <div><strong>Kết quả chạy thật</strong><div class="tiny muted">receipt: ${esc(rec.status||'—')} · ${esc(r.timestamp)}</div></div></div>
      <div class="mini-stat"><span>conversation_id</span><strong class="mono">${esc(r.conversation_id||'—')}</strong></div>
      ${agent?`<div><div class="bubble-label">PHẢN HỒI CỦA HỆ THỐNG</div><div class="bubble">${esc(agent.content)}</div></div>`
        :`<div class="notice">${ic('help')} Chưa có phản hồi trong receipt. Lượt có thể vẫn đang chạy (tối đa 120 giây) — mở phiên để theo dõi.</div>`}
      ${rec.error?`<div class="outcome warn">${esc(rec.error.code||'')} ${esc(rec.error.message||'')}</div>`:''}
      <div class="hstack"><button class="btn btn-sm" data-app-action="open-conv" data-cid="${esc(r.conversation_id||'')}">${ic('inbox',14)} Mở trong Hội thoại</button>
        <button class="btn btn-sm" data-nav="/chat/${esc(r.conversation_id||'')}">${ic('message',14)} Mở ở trang khách</button></div>
      <div class="notice">${ic('shield')} Dữ liệu là nguyên văn từ API; giao diện không tự diễn giải thành trạng thái đơn hàng hay giá.</div></div>`;
  }
  if(pg.tab==='flow'){
    const inPath=new Set(r.path||[]);
    return `<div style="padding:4px 0"><div class="eyebrow" style="margin-bottom:8px">ĐƯỜNG ĐI QUA HỆ THỐNG</div>
      ${PG_PIPELINE.map(s=>{const on=inPath.has(s.key);
        return `<div class="flow-step" style="${on?'':'opacity:.45'}"><div class="flow-dot">${ic(s.icon,14)}</div>
        <div><strong>${esc(s.name)}${on?'':' · không đi qua'}</strong><small>${esc(s.note)}</small>
        <small style="opacity:.75">${esc(s.where)}</small></div></div>`}).join('')}
      <div class="notice" style="margin-top:10px">${ic('shield')} Thứ tự bám theo agent/harness.py: guardrail bọc mọi node chứ không phải một node riêng; _remember chạy sau khi câu trả lời đã qua kiểm, ngoài ngân sách 120 giây.</div></div>`;
  }
  if(pg.tab==='compare'){
    const h=pg.history.filter(x=>x.valid&&x.kind==='preview').slice(-6).reverse();
    return `<div class="stack"><div class="notice">${ic('help')} Đổi danh tính, bộ nhớ hoặc công tắc bàn giao rồi chạy lại cùng một tin nhắn để thấy khác biệt.</div>
      ${h.length?`<div class="v11-table-wrap"><table class="v11-table"><thead><tr><th>Lượt</th><th>Danh tính</th><th>Bộ nhớ</th><th>Bàn giao</th><th>Hướng xử lý</th></tr></thead>
      <tbody>${h.map(x=>`<tr><td>#${x.runId}</td><td>${esc(x.decision.identity_status)}</td><td>${esc(x.decision.memory_candidate)}</td>
        <td>${esc(x.decision.handoff_verdict)}</td><td><b>${esc(x.decision.route_candidate)}</b></td></tr>`).join('')}</tbody></table></div>`
        :'<div class="notice">Chưa đủ lượt để so sánh.</div>'}
      <div class="mini-stat"><span>Tổng số lượt đã chạy</span><strong>${pg.history.length}</strong></div></div>`;
  }
  const d=r.decision;
  const routeText={handoff:'Chuyển nhân viên',verify_identity:'Xác minh danh tính trước',order_lookup:'Tra cứu đơn hàng',quote:'Báo giá theo ngày nghiệp vụ',consult:'Tư vấn sản phẩm'}[d.route_candidate];
  const intentText={human_support:'Xin gặp người thật',safety:'Câu hỏi an toàn / y tế',order:'Về đơn hàng',pricing:'Hỏi giá hoặc ưu đãi',followup:'Tiếp nối lần trước',consultation:'Tư vấn sản phẩm',general:'Câu hỏi chung'}[d.intent_candidate];
  const memText={allowed:'Được phép đọc',disabled:'Đã tắt ở lượt thử',blocked_unresolved:'Chặn — chưa xác minh khách',blocked_ambiguous:'Chặn — khớp nhiều khách'}[d.memory_candidate];
  return `<div class="stack">
    <div><div class="bubble-label">TIN NHẮN ĐẦU VÀO</div><div class="bubble user">${esc(r.request.send_message.body.content)}</div></div>
    <div class="outcome"><div class="eyebrow" style="margin-bottom:9px;color:inherit">HƯỚNG XỬ LÝ DỰ KIẾN</div>
      <div style="font-size:16px;font-weight:760">${esc(routeText)}</div>
      <div style="margin-top:10px">Tín hiệu nhận ra: <strong>${esc(intentText)}</strong></div></div>
    <div class="mini-stat"><span>Danh tính</span><strong>${esc(d.identity_status)}</strong></div>
    <div class="mini-stat"><span>Bộ nhớ khách</span><strong>${esc(memText)}</strong></div>
    <div class="mini-stat"><span>Bàn giao</span><strong>${esc(d.handoff_verdict)}${d.handoff_reasons.length?' · '+esc(d.handoff_reasons.join(', ')):''}</strong></div>
    <div class="mini-stat"><span>Phiếu bàn giao được tạo?</span><strong>Không — chỉ xem trước</strong></div>
    ${d.tools_expected.length?`<div><div class="eyebrow" style="margin-bottom:7px">TOOL CÓ THỂ ĐƯỢC GỌI</div>
      <div class="samples">${d.tools_expected.map(t=>`<span class="sample" style="cursor:default">${esc(t)}</span>`).join('')}</div></div>`:''}
    ${d.pii_masked.length?`<div class="notice warning">${ic('shield')} Input Guard sẽ che trước khi vào mô hình: ${esc(d.pii_masked.join(' · '))}</div>`:''}
    ${d.guardrail_notes.length?`<div class="outcome warn"><strong>Guardrail sẽ can thiệp</strong><div style="margin-top:7px">${d.guardrail_notes.map(x=>'• '+esc(x)).join('<br>')}</div></div>`:''}
    <div class="notice">${ic('help')} Đây là suy luận bằng luật cục bộ để xem trước đường đi, không phải câu trả lời của mô hình.</div></div>`;
}
function inspectorBody(){
  if(pg.inspectorTab==='guide'){
    const steps=[['Dựng điều kiện','Chọn mẫu hoặc tự nhập, rồi đặt danh tính, bộ nhớ, bàn giao.'],
      ['Phân tích đầu vào','Xem hướng xử lý, tool dự kiến và chỗ guardrail sẽ can thiệp.'],
      ['Đối chiếu kiến trúc','Thẻ Kiến trúc cho thấy toàn bộ tầng và ranh giới; đường đi của lượt gần nhất được tô đậm.'],
      ['Chạy thật khi cần','Đổi chế độ, bật cho phép ghi. Lượt này tạo hội thoại thật và tốn chi phí mô hình.']];
    return `<div class="stack"><div class="eyebrow">CÁCH SỬ DỤNG</div>
      ${steps.map((s,i)=>`<div class="flow-step"><div class="flow-dot">${i+1}</div><div><strong>${esc(s[0])}</strong><small>${esc(s[1])}</small></div></div>`).join('')}
      <div class="notice warning">${ic('alert')} Playground dành cho nhân sự nội bộ. Không dùng kết quả xem trước để trả lời khách.</div></div>`;
  }
  if(pg.inspectorTab==='history'){
    if(!pg.history.length)return empty('clock','Chưa có lịch sử chạy','Các lượt chỉ nằm trong bộ nhớ của tab hiện tại, không lưu dữ liệu cá nhân vào trình duyệt.');
    return `<div class="stack">${pg.history.slice().reverse().map(r=>`<button class="hist-item" data-pg-history="${r.runId}" style="width:100%;text-align:left">
      <span class="flow-dot">${ic(r.kind==='live'?'play':'clock',14)}</span>
      <span><strong>Run #${r.runId} ${r.kind==='live'?'— chạy thật':r.valid?'— '+esc(r.decision.route_candidate):'— dữ liệu lỗi'}</strong>
      <small>${esc(r.timestamp)} · ${r.kind==='live'?(r.valid?'receipt '+((r.receipt&&r.receipt.status)||'—'):'lỗi máy chủ'):(r.valid?'xem trước cục bộ':'không hợp lệ')}</small></span></button>`).join('')}</div>`;
  }
  const data=pg.last||getPlaygroundRequest();
  return `<div class="stack"><div class="hstack" style="justify-content:space-between">
    <span class="eyebrow">${pg.last?'OUTPUT JSON':'REQUEST SẼ GỬI'}</span><span class="tag grey">read-only</span></div>
    <pre class="data-json">${esc(JSON.stringify(data,null,2))}</pre>
    <div class="notice">${ic('shield')} JSON có thể chứa nội dung bạn vừa nhập. Chỉ sao chép hoặc tải về khi bạn chủ động chọn.</div></div>`;
}
function renderCustomer(){
  const connected=source.status!=='error';
  if(!cx.data){
    const field=IDENT_FIELD[cx.channel];
    return `<div class="customer-shell"><section class="customer-card">
      <header class="customer-top"><div class="customer-logo"><span class="logo" style="height:37px;width:37px;color:#fff">${ic('message',21)}</span>
        <div><strong>Trung tâm hỗ trợ khách hàng</strong><small>Chúng tôi sẵn sàng hỗ trợ bạn</small></div></div>
        <span class="status-pill ${connected?'connected':''}"><span class="dot"></span>${connected?'Dịch vụ sẵn sàng':'Dịch vụ chưa sẵn sàng'}</span></header>
      <main class="customer-body"><div style="width:100%;max-width:420px">
        <div class="orb">${ic('message',29)}</div>
        <div class="eyebrow" style="text-align:center">CUSTOMER SERVICE</div>
        <h1 style="text-align:center">Bắt đầu trò chuyện</h1>
        <p style="text-align:center">Chọn kênh liên hệ rồi bắt đầu. Bạn không cần đăng nhập.</p>
        ${cx.error?inlineNotice(cx.error,'warning'):''}
        <div class="field"><label>Kênh liên hệ</label><select class="select" data-app-change="cx-channel">
          ${CHANNELS.map(c=>`<option value="${c.id}" ${cx.channel===c.id?'selected':''}>${c.label}</option>`).join('')}</select></div>
        <div class="field"><label for="cx-ident">${esc(field.label)}</label>
          <input id="cx-ident" class="input" type="password" autocomplete="off" maxlength="64" value="${esc(cx.identifier)}" placeholder="Có thể để trống" data-app-input="cx-ident" />
          <small>Dùng để nhận ra bạn ở lần liên hệ sau, nhờ đó không phải kể lại từ đầu.</small></div>
        ${cx.channel==='hotline'
          ?`<button class="btn btn-primary" style="width:100%" data-app-action="vc-call" ${vc.starting?'disabled':''}>${ic('phone')} ${vc.starting?'Đang gọi…':'Gọi hotline'}</button>
            ${vc.error?inlineNotice(vc.error,'warning'):''}`
          :`<button class="btn btn-primary" style="width:100%" data-app-action="cx-open" ${cx.starting?'disabled':''}>${ic('plus')} ${cx.starting?'Đang mở…':'Bắt đầu hội thoại'}</button>`}
      </div></main>
      <footer class="customer-bottom"><span class="tiny muted">Nội dung trao đổi được lưu để bạn xem lại và để nhân viên tiếp nối khi cần.</span></footer></section></div>`;
  }
  const c=cx.data,locked=c.status==='closed'||!!cx.pending;
  const who=c.owner_type==='staff'?'Nhân viên tư vấn':'Trợ lý AI';
  const note=cx.error?inlineNotice(cx.error,'warning')
    :cx.pending?inlineNotice('Đang gửi và chờ phản hồi… Tin của bạn đã được lưu, hệ thống không tạo mã gửi mới khi kiểm tra lại.','warning')
    :c.status==='closed'?inlineNotice('Cuộc trò chuyện đã kết thúc. Nội dung vẫn được lưu để bạn xem lại.')
    :c.owner_type==='queue'?inlineNotice('Yêu cầu của bạn đang chờ nhân viên tiếp nhận. Bạn vẫn có thể nhắn thêm.','warning')
    :c.owner_type==='staff'?inlineNotice('Nhân viên đã tiếp nhận và đang hỗ trợ bạn trong chính cuộc trò chuyện này.'):'';
  return `<div class="customer-shell is-chat"><section class="customer-card">
    <header class="customer-top"><div class="customer-logo"><span class="logo" style="height:37px;width:37px;color:#fff">${ic('message',21)}</span>
      <div><strong>${esc(who)}</strong><small>${c.status==='closed'?'Đã kết thúc':'Đang hỗ trợ bạn'}</small></div></div>
      <div class="hstack">${c.status==='active'?`<button class="btn btn-sm" data-app-action="cx-close">${ic('check',14)} Kết thúc</button>`:''}
      <button class="btn btn-sm" data-app-action="cx-new">${ic('plus',14)} Cuộc mới</button></div></header>
    <main class="customer-body" style="display:block;padding:0">
      <div class="chat-messages">${cx.messages.length?cx.messages.map(m=>msgRow(m,'customer')).join('')+draftRow(c.id,cx.messages,'customer')
        :`<div class="chat-welcome"><div class="chat-welcome-inner"><div class="orb">${ic('message',26)}</div><h2>Cuộc trò chuyện bắt đầu từ bạn</h2><p>Nhập câu hỏi đầu tiên để được tư vấn.</p></div></div>`}</div></main>
    <footer class="customer-bottom" style="display:block">
      ${note}
      <div class="hstack" style="margin-top:8px">
        <input class="input" id="cx-input" placeholder="${locked?'Ô soạn tin đang tạm khoá…':'Nhập câu hỏi của bạn...'}" value="${esc(cx.draft)}" ${locked?'disabled':''} aria-label="Nhập tin nhắn" />
        ${cx.pending?`<button class="btn" data-app-action="cx-retry">${ic('reset',15)} Kiểm tra lại</button>`:''}
        <button class="btn btn-primary" data-app-action="cx-send" ${locked?'disabled':''}>${ic('arrow')} Gửi</button></div></footer></section></div>`;
}
// ─── Operational modules · V10 ─────────────────────────────────────────────
const ops={
  doc:{title:'',content:'',file:'',version:'Nháp cục bộ',savedAt:null},
  skill:{title:'SKILL.md',content:'',file:'',version:'Nháp cục bộ',savedAt:null},
  preview:'source',skillPreview:'source',
  learningTab:'proposals',
  c5:{status:null,proposals:null,loading:false,error:null,lastChecked:null,filter:'pending',selected:null,detail:null,reviewer:'',reason:''},
  /* Tài liệu policy gốc và chỉ mục RAG: CHỈ ĐỌC từ backend, không liên quan tới bản nháp. */
  policy:{loaded:false,loading:false,error:null,index:null,docs:[],selected:null,doc:null,
    content:null,contentError:null,chunks:[],chunkTotal:0,chunkError:null,chunkLoading:false,chunkSelected:null},
  /* Skill gốc trong repository: CHỈ ĐỌC qua API, tách hẳn khỏi bản nháp Skill trên trình duyệt. */
  skills:{loaded:false,loading:false,error:null,meta:null,list:[],selected:null,item:null,
    content:null,contentError:null}
};
try{let d=JSON.parse(sessionStorage.getItem('sudo.ops.drafts.v10')||'null');if(d?.doc&&d?.skill){ops.doc=d.doc;ops.skill=d.skill}}catch{}
function saveOpsDraft(){try{sessionStorage.setItem('sudo.ops.drafts.v10',JSON.stringify({doc:ops.doc,skill:ops.skill}))}catch{}}
const SKILL_DRAFTS_KEY=demoMode?'sudo.skills.demo.drafts.v1':'sudo.skills.drafts.v1';
let skillDrafts=safelyGet(SKILL_DRAFTS_KEY,[]),skillEditing=false;
let skillAdding=false;
if(!Array.isArray(skillDrafts))skillDrafts=[];
function saveSkillDrafts(){try{localStorage.setItem(SKILL_DRAFTS_KEY,JSON.stringify(skillDrafts));return true}catch{return false}}
async function addSkillFile(file){
  if(!file||skillAdding)return;
  if(!/\.md$/i.test(file.name)){toast('Chỉ hỗ trợ tệp .md.');return}
  if(file.size>60000){toast('Tệp Skills vượt giới hạn 60.000 byte.');return}
  skillAdding=true;render();
  try{
    const content=await file.text();
    if(!content.trim()||content.includes('\u0000')){toast('Tệp Markdown trống hoặc không hợp lệ.');return}
    const res=await api('/skills',{method:'POST',body:{content}});
    if(!res.ok){toast(res.data?.error?.message||res.message);return}
    toast('Đã thêm Skill vào thư mục. Skill chưa được đăng ký trong registry.');
    ops.skills.selected=null;await skillsLoadList(true);await skillsOpen(res.data.skill_id);
  }catch{toast('Không thể đọc hoặc gửi tệp Markdown.')}
  finally{skillAdding=false;render()}
}
function skillDraftAction(action){
  const index=skillDrafts.findIndex(x=>x.id===ops.skill.id);
  if(index<0){toast('Chọn Skills đã lưu trước.');return}
  if(action==='delete'){
    if(!window.confirm('Bạn có chắc chắn muốn xóa không?'))return;
    const previous=skillDrafts;skillDrafts=skillDrafts.filter(x=>x.id!==ops.skill.id);
    if(!saveSkillDrafts()){skillDrafts=previous;toast('Không thể xóa bản nháp trên trình duyệt.');return}
    ops.skill={title:'',content:'',file:'',version:'Nháp cục bộ',savedAt:null};skillEditing=false;saveOpsDraft();render();toast('Đã xóa bản nháp Skills.');return;
  }
  if(!ops.skill.title.trim()||!ops.skill.content.trim()){toast('Nhập tiêu đề và nội dung Skills.');return}
  const previous=skillDrafts.slice();skillDrafts[index]={id:ops.skill.id,title:ops.skill.title.trim(),content:ops.skill.content};
  if(!saveSkillDrafts()){skillDrafts=previous;toast('Không thể lưu bản nháp trên trình duyệt.');return}
  ops.skill.title=skillDrafts[index].title;ops.skill.savedAt=new Date().toLocaleTimeString('vi-VN',{hour:'2-digit',minute:'2-digit'});
  skillEditing=false;ops.skillPreview='preview';saveOpsDraft();render();toast('Đã cập nhật bản nháp Skills.');
}
const POLICY_DRAFTS_KEY=demoMode?'sudo.policy.demo.drafts.v1':'sudo.policy.drafts.v1';
let policyDrafts=safelyGet(POLICY_DRAFTS_KEY,[]);
let policyEditing=false;
let policyAdding=false;
if(!Array.isArray(policyDrafts))policyDrafts=[];
function savePolicyDrafts(){try{localStorage.setItem(POLICY_DRAFTS_KEY,JSON.stringify(policyDrafts));return true}catch{return false}}
try{
  const seedKey=POLICY_DRAFTS_KEY+'.test-actions-v1';
  if(!localStorage.getItem(seedKey)){
    policyDrafts.push({id:'policy-test-add-v1',title:'Policy thử nghiệm 1.md',content:'# Policy thử nghiệm 1\n\nDữ liệu giả để thử thêm và cập nhật.'},
      {id:'policy-test-delete-v1',title:'Policy thử nghiệm 2.md',content:'# Policy thử nghiệm 2\n\nDữ liệu giả để thử xóa.'});
    if(savePolicyDrafts())localStorage.setItem(seedKey,'1');
  }
}catch{}
const POLICY_SAMPLE_ID='policy-example-v1';
try{
  if(policyDrafts.some(x=>x.id===POLICY_SAMPLE_ID)){
    policyDrafts=policyDrafts.filter(x=>x.id!==POLICY_SAMPLE_ID);savePolicyDrafts();
  }
  if(ops.doc.id===POLICY_SAMPLE_ID){ops.doc={title:'',content:'',file:'',version:'Nháp cục bộ',savedAt:null};saveOpsDraft()}
}catch{}
function policyDraftAction(action){
  const d=ops.doc;
  if(action==='add'||action==='update'){
    if(!d.title.trim()||!d.content.trim()){toast('Nhập tiêu đề và nội dung tài liệu.');return}
    const index=policyDrafts.findIndex(x=>x.id===d.id);
    if(action==='update'&&index<0){toast('Chọn tài liệu đã lưu để cập nhật.');return}
    const id=action==='add'?newClientId():d.id;
    const item={id,title:d.title.trim(),content:d.content,...(d.sourceId?{sourceId:d.sourceId}:{})};
    const previous=policyDrafts.slice();
    if(action==='add')policyDrafts.push(item);else policyDrafts[index]=item;
    if(!savePolicyDrafts()){policyDrafts=previous;toast('Không thể lưu bản nháp trên trình duyệt.');return}
    ops.doc={...d,id,title:item.title,savedAt:new Date().toLocaleTimeString('vi-VN',{hour:'2-digit',minute:'2-digit'})};policyEditing=false;ops.preview='preview';
    saveOpsDraft();render();toast(action==='add'?'Đã thêm bản nháp Policy.':'Đã cập nhật bản nháp Policy.');return;
  }
  if(action==='delete'){
    if(!d.id){toast('Chọn tài liệu đã lưu để xóa.');return}
    if(!window.confirm('Bạn có chắc chắn muốn xóa không?'))return;
    const previous=policyDrafts;policyDrafts=policyDrafts.filter(x=>x.id!==d.id);
    if(!savePolicyDrafts()){policyDrafts=previous;toast('Không thể xóa bản nháp trên trình duyệt.');return}
    ops.doc={title:'',content:'',file:'',version:'Nháp cục bộ',savedAt:null};policyEditing=false;
    saveOpsDraft();render();toast('Đã xóa bản nháp Policy.');
  }
}
async function addPolicyFile(file){
  if(!file||policyAdding)return;
  if(!/\.md$/i.test(file.name)){toast('Chỉ hỗ trợ tệp .md.');return}
  if(!/^[A-Za-z0-9][A-Za-z0-9._-]{0,119}\.md$/.test(file.name)){toast('Tên tệp chỉ được chứa chữ không dấu, số, dấu gạch ngang, gạch dưới hoặc dấu chấm.');return}
  if(file.size>60000){toast('Tệp Policy vượt giới hạn 60.000 byte.');return}
  policyAdding=true;render();
  try{
    const content=await file.text();
    if(!content.trim()||content.includes('\u0000')){toast('Tệp Markdown trống hoặc không hợp lệ.');return}
    const res=await api('/policy/documents',{method:'POST',body:{filename:file.name,content},timeout:200000});
    if(!res.ok){toast(res.data?.error?.message||res.message);return}
    toast('Đã thêm Policy và lập lại chỉ mục.');
    ops.policy.selected=null;await policyLoadList(true);
    ops.preview='preview';await policyOpenSource(res.data.doc_id);
  }catch{toast('Không thể đọc hoặc gửi tệp Markdown.');}
  finally{policyAdding=false;render()}
}

// Aco-inspired UI utilities; isolated local editor state, never source of production CRM facts.
const extra={command:false,commandQuery:'',inboxChannel:'all',channelSearch:'',contactSearch:'',drafts:[],feedback:[],feedbackCategory:'Sai/chưa đủ tri thức',feedbackText:'',feedbackSuggestion:''};
function v11DraftBadge(){return extra.drafts.length+(ops.doc.content.trim()?1:0)}
function v11DraftsList(){let list=[...(ops.doc.content.trim()?[{title:ops.doc.title||'Tài liệu đang biên tập',content:ops.doc.content,active:true}]:[]),...extra.drafts.map((d,i)=>({...d,index:i}))];return list}
function v11SourceList(){const docs=v11DraftsList();return docs.length?`<div class="v11-source-list">${docs.map((d,i)=>`<div class="v11-source-row"><div class="v11-source-icon">${ic('file',18)}</div><div class="v11-source-data"><b>${esc(d.title)}</b><small>${d.content.length} ký tự · Bản nháp trong trình duyệt · Chưa index</small></div>${d.active?opsTag('Đang biên tập','blue'):`<button class="btn btn-sm" data-v11-action="draft-open" data-index="${d.index}">Mở</button>`}</div>`).join('')}</div>`:empty('folder','Chưa có tài liệu trong phiên','Nhập Markdown để soạn tài liệu mới. Không có bản ghi nào được đưa vào RAG.')}
function v11RenderCommand(){return `<div class="v11-command-scrim" data-v11-action="command-close"><div class="v11-command-dialog" role="dialog" aria-modal="true" aria-label="Tìm nhanh"><div class="v11-command-input">${ic('search',19)}<input id="v11-command-query" placeholder="Tìm trang hoặc công cụ..." autocomplete="off" value="${esc(extra.commandQuery)}"/><kbd>Esc</kbd></div><div class="v11-command-results">${ROUTES.filter(r=>`${r.title} ${r.label} ${r.sub}`.toLowerCase().includes(extra.commandQuery.toLowerCase())).map(r=>`<button data-v11-action="command-go" data-path="${r.path}">${ic(r.icon,18)}<span><b>${esc(r.label)}</b><small>${esc(r.sub)}</small></span>${ic('arrow',15)}</button>`).join('')||'<div class="v11-command-empty">Không tìm thấy chức năng phù hợp</div>'}</div><div class="v11-command-footer">Chỉ tìm trong các màn hình hệ thống · Không tìm dữ liệu khách</div></div></div>`}

function opsNotice(text){return `<div class="ops-note">${ic('shield',16)}<span>${esc(text)}</span></div>`}
/* Đọc tài liệu policy và chunk đã index từ API chỉ đọc. Không chunk lại, không gọi ingest. */
async function policyLoadList(force){
  const st=ops.policy;
  if(st.loading||(st.loaded&&!force))return;
  if(!demoMode&&!apiBaseUrl()){st.error='Vào Cài đặt để nhập địa chỉ API.';render();return}
  st.loading=true;st.error=null;render();
  const res=await api('/policy/documents');
  st.loading=false;st.loaded=true;
  if(!res.ok){st.error=res.message;st.docs=[];st.index=null;render();return}
  st.error=null;
  st.index=(res.data&&res.data.index)||null;
  st.docs=(res.data&&res.data.documents)||[];
  render();
  /* Deep-link ?policy=<tệp>&tab=chunks để mở sẵn một tài liệu; chỉ đọc, không ghi lại URL. */
  const want=new URLSearchParams(location.search).get('policy');
  const tab=new URLSearchParams(location.search).get('tab');
  if(want&&!st.selected&&st.docs.some(d=>d.doc_id===want)){
    if(tab==='chunks'||tab==='preview')ops.preview=tab;
    policyOpenSource(want);
  }
}
async function policyOpenSource(docId){
  const st=ops.policy;
  if(!docId)return;
  st.selected=docId;st.chunkSelected=null;st.content=null;st.contentError=null;
  st.chunks=[];st.chunkTotal=0;st.chunkError=null;
  st.doc=st.docs.find(d=>d.doc_id===docId)||null;
  if(ops.preview!=='chunks'&&ops.preview!=='preview')ops.preview='source';
  render();
  const res=await api('/policy/documents/'+encodeURIComponent(docId));
  if(st.selected!==docId)return;
  if(!res.ok){st.contentError=res.message;render();return}
  st.doc=(res.data&&res.data.document)||st.doc;
  st.content=res.data?res.data.content:null;
  render();
  policyLoadChunks(docId,true);
}
async function policyLoadChunks(docId,fresh){
  const st=ops.policy;
  if(!docId||st.chunkLoading)return;
  st.chunkLoading=true;if(fresh){st.chunks=[];st.chunkTotal=0}st.chunkError=null;render();
  const offset=fresh?0:st.chunks.length;
  const res=await api('/policy/documents/'+encodeURIComponent(docId)+'/chunks?limit=50&offset='+offset);
  st.chunkLoading=false;
  if(st.selected!==docId)return;
  if(!res.ok){st.chunkError=res.message;render();return}
  const rows=(res.data&&res.data.chunks)||[];
  st.chunks=fresh?rows:st.chunks.concat(rows);
  st.chunkTotal=(res.data&&res.data.total)||st.chunks.length;
  render();
}
/* Đọc skill gốc từ API chỉ đọc. Không ghi, không đổi registry, không ảnh hưởng selector. */
async function skillsLoadList(force){
  const st=ops.skills;
  if(st.loading||(st.loaded&&!force))return;
  if(!demoMode&&!apiBaseUrl()){st.error='Vào Cài đặt để nhập địa chỉ API.';render();return}
  st.loading=true;st.error=null;render();
  const res=await api('/skills');
  st.loading=false;st.loaded=true;
  if(!res.ok){st.error=res.message;st.list=[];st.meta=null;render();return}
  st.error=null;
  st.meta=res.data||null;
  st.list=(res.data&&res.data.skills)||[];
  render();
  const want=new URLSearchParams(location.search).get('skill');
  if(want&&!st.selected&&st.list.some(x=>x.skill_id===want))skillsOpen(want);
}
async function skillsOpen(skillId){
  const st=ops.skills;
  if(!skillId)return;
  st.selected=skillId;st.content=null;st.contentError=null;
  st.item=st.list.find(x=>x.skill_id===skillId)||null;
  ops.skillPreview='preview';
  render();
  const res=await api('/skills/'+encodeURIComponent(skillId));
  if(st.selected!==skillId)return;
  if(!res.ok){st.contentError=res.message;render();return}
  st.item=res.data||st.item;
  st.content=(res.data&&res.data.content)||'';
  render();
}
function opsTag(text,cls=''){return `<span class="ops-tag ${cls}">${esc(text)}</span>`}
function opsHead(eyebrow,title,subtitle,actions=''){return `<div class="page-head ops-page-head"><div><div class="eyebrow">${esc(eyebrow)}</div><h1>${esc(title)}</h1><div class="desc">${esc(subtitle)}</div></div>${actions?`<div class="hstack ops-actions">${actions}</div>`:''}</div>`}
function opsKPI(label,value,sub,ico='chart'){return `<div class="ops-kpi"><div class="ops-kpi-top">${ic(ico,17)}<span>${esc(label)}</span></div><div class="ops-kpi-value">${esc(value)}</div><small>${esc(sub)}</small></div>`}
function opsBtn(text,action,ico='arrow',extra=''){return `<button class="btn ${extra}" data-v10-action="${action}">${ic(ico,15)} ${esc(text)}</button>`}
// ─── Cuộc gọi hotline thời gian thực (/voice) ───────────────────────────────
/* Một cuộc gọi là một chuỗi sự kiện từ GET /voice/calls/{id}/events (SSE, có id tăng dần).
   Màn khách (/chat/call/:id) và màn nhân viên (/workspace/calls/:id) cùng dựng từ chuỗi đó;
   mỗi sự kiện chỉ vẽ lại vài vùng (#vc-*), không dựng lại cả trang. */
const VOICE_EVENTS=['call.state','brief.ready','transcript.partial','transcript.final','turn.commit','agent.sentence',
  'agent.audio','backchannel','tool.call','barge_in','guard.alert','copilot.suggestion','latency.turn','handoff','flush'];
const VC_STATE={connecting:['Đang kết nối','grey'],identifying:['Đang nhận diện','amber'],greeting:['Đang chào','green'],
  listening:['Đang nghe','green'],thinking:['Đang xử lý',''],speaking:['Đang nói','green'],
  handoff_pending:['Chờ nhân viên','amber'],staff_active:['Nhân viên đang nghe máy','green'],ended:['Đã kết thúc','grey']};
const VC_REGIONS=['vc-status','vc-transcript','vc-side','vc-brief','vc-latency','vc-staff'];
const vc={callId:null,call:null,events:[],lastId:0,es:null,demoUnsub:null,starting:false,error:null,sending:false,
  routeKey:null,list:[],listLoaded:false,listLoading:false,listError:null,audioReady:null};

/* ── Âm thanh của cuộc gọi: micro hoặc file kịch bản → WebRTC → tổng đài; giọng bot về qua track WebRTC ──
   Một AudioContext với MediaStreamDestination là track gửi đi duy nhất; nguồn (micro / file) chỉ đổi cách nối vào nó,
   nên đổi nguồn giữa cuộc gọi không cần đàm phán lại. Giọng bot phát bằng thẻ <audio> từ chính MediaStream của
   WebRTC để bộ khử vọng của trình duyệt có tín hiệu tham chiếu (không phát bằng WebAudio). */
const vca={status:'idle',source:null,callId:null,pc:null,ctx:null,dest:null,micStream:null,micNode:null,fileNode:null,
  el:null,error:null,fileName:'',micDenied:false,muted:false,outTrack:null};
/* Chỉ khử vọng. Khử ồn và tự chỉnh âm lượng của trình duyệt làm giọng bị bóp (gần như hết tiếng trên 2 kHz, nền cắt cứng),
   và PhoWhisper nghe sai gần hết chữ; VAD phía server đã có bản khử ồn riêng, còn STT cần âm thanh nguyên gốc. */
const VCA_CONSTRAINTS={audio:{echoCancellation:true,noiseSuppression:false,autoGainControl:false}};
function vcaSupported(){return !demoMode&&typeof RTCPeerConnection!=='undefined'&&!!(window.AudioContext||window.webkitAudioContext)}
function vcaPaint(){const node=document.querySelector('#vc-source');if(node)node.innerHTML=vcSourceHtml()}
function vcaDisconnectSources(){
  for(const k of ['micNode','fileNode']){if(vca[k]){try{vca[k].disconnect()}catch{}}}
  if(vca.fileNode){try{vca.fileNode.onended=null;vca.fileNode.stop()}catch{}vca.fileNode=null}
}
function vcaStop(){
  vcaDisconnectSources();
  if(vca.micStream){vca.micStream.getTracks().forEach(t=>t.stop())}
  if(vca.pc){try{vca.pc.close()}catch{}}
  if(vca.ctx){try{vca.ctx.close()}catch{}}
  if(vca.el){try{vca.el.pause();vca.el.srcObject=null}catch{}}
  Object.assign(vca,{status:'idle',source:null,callId:null,pc:null,ctx:null,dest:null,micStream:null,micNode:null,fileNode:null,
    el:null,error:null,fileName:'',micDenied:false,muted:false,outTrack:null});
}
/* aiortc không nhận ICE trickle: đợi trình duyệt gom xong ứng viên rồi gửi cả bộ trong offer. */
function vcaIceComplete(pc){
  return new Promise(resolve=>{
    if(!pc.iceGatheringState||pc.iceGatheringState==='complete')return resolve();
    const t=setTimeout(resolve,2500);
    pc.addEventListener('icegatheringstatechange',()=>{if(pc.iceGatheringState==='complete'){clearTimeout(t);resolve()}});
  });
}
async function vcaConnect(){
  const callId=vc.callId;
  if(!callId||vca.pc||vca.status==='connecting'||!vc.audioReady||!vcaSupported()||vcEnded())return;
  vca.status='connecting';vca.callId=callId;vca.error=null;vcaPaint();
  try{
    /* Micro trước: được cấp quyền thì Chrome mới đưa địa chỉ IP thật vào ứng viên ICE. */
    try{vca.micStream=await navigator.mediaDevices.getUserMedia(VCA_CONSTRAINTS)}
    catch{vca.micStream=null;vca.micDenied=true}
    const Ctx=window.AudioContext||window.webkitAudioContext;
    vca.ctx=new Ctx({sampleRate:48000});
    vca.dest=vca.ctx.createMediaStreamDestination();
    const pc=new RTCPeerConnection({iceServers:[]});
    vca.pc=pc;
    const out=vca.dest.stream.getAudioTracks()[0];
    vca.outTrack=out;
    pc.addTrack(out,vca.dest.stream);
    pc.createDataChannel('voice');           /* SmallWebRTC giữ kết nối sống bằng kênh này */
    pc.addEventListener('track',ev=>{
      if(!vca.el){vca.el=document.createElement('audio');vca.el.autoplay=true}
      vca.el.srcObject=(ev.streams&&ev.streams[0])||new MediaStream([ev.track]);
      const p=vca.el.play&&vca.el.play();if(p&&p.catch)p.catch(()=>{});
    });
    pc.addEventListener('connectionstatechange',()=>{
      if(vca.pc!==pc)return;
      if(pc.connectionState==='failed'){vca.status='error';vca.error='Mất kết nối âm thanh.';vcaPaint()}
    });
    await pc.setLocalDescription(await pc.createOffer());
    await vcaIceComplete(pc);
    const res=await api('/voice/calls/'+encodeURIComponent(callId)+'/offer',{method:'POST',body:{sdp:pc.localDescription.sdp,type:'offer'}});
    if(vca.pc!==pc)return;                   /* cuộc gọi đã kết thúc trong lúc đàm phán */
    if(!res.ok)throw new Error(res.message||'Không thiết lập được kết nối âm thanh.');
    await pc.setRemoteDescription({type:res.data.type,sdp:res.data.sdp});
    vca.status='live';vcaApplyMute();
    if(vca.micStream)vcaUseMic();else vcaPaint();
  }catch(err){
    const message=(err&&err.message)||'Không thiết lập được kết nối âm thanh.';
    vcaStop();vca.status='error';vca.error=message;vcaPaint();
  }
}
/* Tắt mic: track gửi đi (micro lẫn file kịch bản) ngừng phát tín hiệu, kết nối vẫn giữ nên bật lại là nói tiếp được ngay. */
function vcaApplyMute(){
  if(vca.outTrack)vca.outTrack.enabled=!vca.muted;
}
function vcaToggleMute(){
  if(vca.status!=='live')return;
  vca.muted=!vca.muted;vcaApplyMute();vcaPaint();
}
async function vcaUseMic(){
  if(vca.status!=='live')return;
  if(!vca.micStream){
    try{vca.micStream=await navigator.mediaDevices.getUserMedia(VCA_CONSTRAINTS);vca.micDenied=false}
    catch{vca.micDenied=true;vcaPaint();toast('Không dùng được micro. Hãy cấp quyền micro cho trang này.');return}
  }
  vcaDisconnectSources();
  if(vca.ctx.resume)await vca.ctx.resume();
  vca.micNode=vca.ctx.createMediaStreamSource(vca.micStream);
  vca.micNode.connect(vca.dest);
  vca.source='mic';vca.fileName='';vcaPaint();
}
async function vcaPlayFile(file){
  if(vca.status!=='live'||!file)return;
  try{
    const buffer=await vca.ctx.decodeAudioData(await file.arrayBuffer());
    vcaDisconnectSources();
    if(vca.ctx.resume)await vca.ctx.resume();
    const node=vca.ctx.createBufferSource();
    node.buffer=buffer;node.connect(vca.dest);
    node.onended=()=>{if(vca.fileNode===node){vca.fileNode=null;vca.source=null;vca.fileName='';vcaPaint();if(vca.micStream)vcaUseMic()}};
    vca.fileNode=node;vca.source='file';vca.fileName=file.name||'file';
    node.start();vcaPaint();
  }catch{toast('Không đọc được file âm thanh này.')}
}
function vcSourceHtml(){
  if(!vc.audioReady||!vcaSupported()){
    return `<span class="tiny muted">Nguồn âm:</span>
      <button class="btn btn-sm" disabled title="${esc(vc.audioReady===false?'Máy chủ chưa có model giọng nói (chạy scripts/voice/setup_models.py)':'Trình duyệt này không hỗ trợ gọi bằng âm thanh')}">${ic('audio',14)} Micro</button>
      <button class="btn btn-sm" disabled title="Cần model giọng nói trên máy chủ">${ic('file',14)} File kịch bản</button>
      <span class="tag grey">Nói bằng chữ</span>`;
  }
  const live=vca.status==='live';
  const state={connecting:['Đang kết nối âm thanh…','amber'],live:vca.muted?['Mic đang tắt','amber']:[vca.source==='file'?'Đang phát: '+vca.fileName:vca.source==='mic'?'Đang nghe micro':'Đã kết nối','green'],
    error:['Lỗi âm thanh','red'],idle:['Chưa kết nối','grey']}[vca.status]||['—','grey'];
  return `<button class="btn ${vca.muted?'btn-danger':''}" data-app-action="vc-mute" aria-pressed="${vca.muted}" ${live?'':'disabled'}>${ic('audio',15)} ${vca.muted?'Bật mic':'Tắt mic'}</button>
    <span class="tiny muted">Nguồn âm:</span>
    <button class="btn btn-sm ${vca.source==='mic'?'btn-primary':''}" data-app-action="vc-mic" ${live?'':'disabled'}>${ic('audio',14)} Micro</button>
    <button class="btn btn-sm ${vca.source==='file'?'btn-primary':''}" data-app-action="vc-file" ${live?'':'disabled'}>${ic('file',14)} File kịch bản</button>
    <input type="file" id="vc-file" accept="audio/*" hidden />
    <span class="tag ${state[1]}">${esc(state[0])}</span>
    ${vca.micDenied&&live?'<span class="tiny muted">Không có micro: bạn vẫn nghe tổng đài và có thể gõ chữ.</span>':''}
    ${vca.error?`<span class="tiny" style="color:#c0392b">${esc(vca.error)}</span>`:''}`;
}

/* ── Nhân viên: nhận cuộc gọi, gõ hoặc nói với khách, copilot cảnh báo giá sai ──
   Chữ gõ được copilot kiểm TRƯỚC khi đọc cho khách: có cảnh báo thì giữ lại, nhân viên chọn "Vẫn gửi" hoặc "Sửa".
   Nói bằng micro thì khách nghe ngay; cảnh báo (nếu có) hiện sau và nằm trong cột bên phải. */
const vcs={draft:'',held:null,busy:false,error:null,mic:{status:'idle',pc:null,stream:null,el:null}};
function vcsMine(){const m=vcModel();return m.state==='staff_active'&&!!settings.staffId&&m.staffId===settings.staffId}
function vcsStopMic(){
  const mic=vcs.mic;
  if(mic.stream){mic.stream.getTracks().forEach(t=>t.stop())}
  if(mic.pc){try{mic.pc.close()}catch{}}
  if(mic.el){try{mic.el.pause();mic.el.srcObject=null}catch{}}
  Object.assign(mic,{status:'idle',pc:null,stream:null,el:null});
}
function vcsPaint(){const node=document.querySelector('#vc-staff');if(node)node.innerHTML=vcStaffHtml()}
function vcStaffHtml(){
  const m=vcModel();
  if(m.state==='ended')return '';
  if(m.state==='handoff_pending'){
    return `<div class="notice warning">${ic('alert')}<span>Khách đang chờ nhân viên.</span></div>
      <button class="btn btn-primary" data-app-action="vc-takeover" ${vcs.busy?'disabled':''}>${ic('phone',15)} Nhận cuộc gọi</button>
      ${vcs.error?inlineNotice(vcs.error,'warning'):''}`;
  }
  if(m.state!=='staff_active')return `<p class="tiny muted">Bot đang trả lời. Khi bot chuyển máy, nút Nhận cuộc gọi sẽ hiện ở đây.</p>`;
  if(!vcsMine())return `<div class="notice warning">${ic('alert')}<span>Cuộc gọi đang do nhân viên ${esc(m.staffId||'khác')} giữ.</span></div>`;
  const held=vcs.held;
  const micTag={idle:['Micro tắt','grey'],connecting:['Đang kết nối micro…','amber'],live:['Đang nói qua micro','green'],error:['Lỗi micro','red']}[vcs.mic.status]||['','grey'];
  return `${held?`<div class="notice warning vc-held">${ic('alert')}<span><b>Chưa gửi — copilot thấy con số sai:</b>
      ${held.alerts.map(a=>`<br>${esc(a.rule)} · đúng: <b>${esc(a.expected)}</b>`).join('')}</span></div>
      <div class="hstack"><button class="btn btn-primary" data-app-action="vc-staff-force">${ic('arrow',15)} Vẫn gửi</button>
      <button class="btn" data-app-action="vc-staff-edit">${ic('edit',15)} Sửa</button></div>`:''}
    <div class="hstack"><input class="input flex-1" id="vc-staff-input" value="${esc(vcs.draft)}" placeholder="Gõ lời nói với khách (đọc bằng giọng nhân viên)…" aria-label="Lời nhân viên" />
      <button class="btn btn-primary" data-app-action="vc-staff-say" ${vcs.busy?'disabled':''}>${ic('arrow',15)} Nói với khách</button></div>
    <div class="hstack" style="margin-top:6px"><button class="btn btn-sm ${vcs.mic.status==='live'?'btn-primary':''}" data-app-action="vc-staff-mic" ${vcs.mic.status==='connecting'?'disabled':''}>${ic('audio',14)} ${vcs.mic.status==='live'?'Tắt micro':'Nói bằng micro'}</button>
      <span class="tag ${micTag[1]}">${esc(micTag[0])}</span>${vcs.error?`<span class="tiny" style="color:#c0392b">${esc(vcs.error)}</span>`:''}</div>`;
}
async function vcsTakeover(){
  if(!settings.staffId){toast('Nhập mã nhân viên trong Cài đặt trước khi nhận cuộc gọi.');go('/workspace/settings');return}
  vcs.busy=true;vcs.error=null;vcsPaint();
  const res=await api('/voice/calls/'+encodeURIComponent(vc.callId)+'/takeover',{method:'POST',body:{staff_id:settings.staffId}});
  vcs.busy=false;
  if(!res.ok)vcs.error=res.message||'Không nhận được cuộc gọi.';else vc.call=res.data.call;
  vcsPaint();
}
async function vcsSay(force){
  const box=document.querySelector('#vc-staff-input');
  const text=force&&vcs.held?vcs.held.text:String((box&&box.value)||vcs.draft||'').trim();
  if(!text||vcs.busy||!vcsMine())return;
  vcs.busy=true;vcs.error=null;vcs.draft=text;vcsPaint();
  const body={staff_id:settings.staffId,text};if(force)body.force=true;
  const res=await api('/voice/calls/'+encodeURIComponent(vc.callId)+'/staff/say',{method:'POST',body});
  vcs.busy=false;
  if(!res.ok){vcs.error=res.message||'Không gửi được.';vcsPaint();return}
  if(res.data.sent){vcs.held=null;vcs.draft=''}else vcs.held={text,alerts:res.data.alerts||[]};
  vcsPaint();
}
async function vcsMicToggle(){
  const mic=vcs.mic;
  if(mic.status==='live'){vcsStopMic();vcsPaint();return}
  if(!vcsMine()||!vcaSupported())return;
  mic.status='connecting';vcs.error=null;vcsPaint();
  try{
    mic.stream=await navigator.mediaDevices.getUserMedia(VCA_CONSTRAINTS);
    const pc=new RTCPeerConnection({iceServers:[]});mic.pc=pc;
    mic.stream.getAudioTracks().forEach(t=>pc.addTrack(t,mic.stream));
    pc.createDataChannel('voice');
    pc.addEventListener('track',ev=>{
      if(!mic.el){mic.el=document.createElement('audio');mic.el.autoplay=true}
      mic.el.srcObject=(ev.streams&&ev.streams[0])||new MediaStream([ev.track]);
      const p=mic.el.play&&mic.el.play();if(p&&p.catch)p.catch(()=>{});
    });
    await pc.setLocalDescription(await pc.createOffer());
    await vcaIceComplete(pc);
    const res=await api('/voice/calls/'+encodeURIComponent(vc.callId)+'/staff/offer',{method:'POST',body:{staff_id:settings.staffId,sdp:pc.localDescription.sdp,type:'offer'}});
    if(mic.pc!==pc)return;
    if(!res.ok)throw new Error(res.message||'Không nối được micro.');
    await pc.setRemoteDescription({type:res.data.type,sdp:res.data.sdp});
    mic.status='live';
  }catch(err){
    const message=(err&&err.message)||'Không nối được micro.';
    vcsStopMic();vcs.error=message;
  }
  vcsPaint();
}
function vcStop(){if(vc.es){try{vc.es.close()}catch{}vc.es=null}if(vc.demoUnsub){vc.demoUnsub();vc.demoUnsub=null}}
function vcEnded(){return vcModel().state==='ended'}
function vcFollow(callId){
  if(vc.callId!==callId){vcStop();if(vca.callId!==callId)vcaStop();vc.callId=callId;if(!vc.call||vc.call.call_id!==callId)vc.call=null;vc.events=[];vc.lastId=0;vc.error=null}
  if(vc.es||vc.demoUnsub||vcEnded())return;
  if(demoMode){vc.demoUnsub=window.SudoDemoVoice.subscribe(callId,vc.lastId,vcOnEvent);return}
  const base=apiBaseUrl();
  if(!/^https?:\/\//i.test(base)){vc.error='Chưa cấu hình địa chỉ API trong Cài đặt.';return}
  /* Trình duyệt tự nối lại và gửi Last-Event-ID; khi luồng bị đóng hẳn thì mở lại từ after_id. */
  const es=new EventSource(base+'/voice/calls/'+encodeURIComponent(callId)+'/events'+(vc.lastId?'?after_id='+vc.lastId:''));
  VOICE_EVENTS.forEach(t=>es.addEventListener(t,ev=>{let data=null;try{data=JSON.parse(ev.data)}catch{return}vcOnEvent(data)}));
  es.onerror=()=>{if(es.readyState===2&&vc.es===es){vc.es=null;setTimeout(()=>{if(vc.callId===callId)vcFollow(callId)},2000)}};
  vc.es=es;
}
function vcOnEvent(e){
  if(!e||typeof e.id!=='number'||e.id<=vc.lastId||!e.type)return;
  vc.lastId=e.id;vc.events.push(e);
  if(e.type==='call.state'&&e.state==='ended'){vcStop();vcaStop();vcsStopMic();if(vc.call)vc.call.state='ended';if(route.startsWith('/chat/call/')){render();return}}
  vcPaint();
}
function vcTurn(m,id){if(!m.turns[id]){m.turns[id]={id};m.order.push(id)}return m.turns[id]}
function vcModel(){
  const m={staffId:(vc.call&&vc.call.staff_id)||null,state:vc.call?vc.call.state:'connecting',brief:null,lines:[],partial:{},tools:[],alerts:[],turns:{},order:[],handoff:null};
  for(const e of vc.events){switch(e.type){
    case 'call.state':m.state=e.state;if(e.staff_id)m.staffId=e.staff_id;break;
    case 'brief.ready':m.brief=e;break;
    case 'transcript.partial':m.partial[e.turn_id]=e.text;break;
    case 'transcript.final':delete m.partial[e.turn_id];m.lines.push({who:e.speaker,text:e.text,turn:e.turn_id});break;
    case 'agent.sentence':m.lines.push({who:e.speaker,kind:e.kind,text:e.text,turn:e.turn_id});break;
    case 'barge_in':if(e.class==='interrupt')m.lines.push({cut:true,heard:e.heard,unheard:e.unheard,turn:e.turn_id});break;
    case 'tool.call':m.tools.push(e);break;
    case 'guard.alert':m.alerts.push(e);break;
    case 'handoff':m.handoff=e;break;
    case 'turn.commit':vcTurn(m,e.turn_id).endpoint=e.endpoint_ms;break;
    case 'latency.turn':Object.assign(vcTurn(m,e.turn_id),{ttfa:e.ttfa_ms,content:e.ttfa_content_ms,voice:e.voice||{}});break;
  }}
  return m;
}
function vcPercentile(values,p){const v=values.filter(Number.isFinite).sort((a,b)=>a-b);if(!v.length)return null;return v[Math.min(v.length-1,Math.ceil(p/100*v.length)-1)]}
const vcMs=v=>Number.isFinite(v)?vnum(v)+' ms':'—';
function vcStateTag(state){const x=VC_STATE[state]||[state||'—','grey'];return `<span class="tag ${x[1]}">${esc(x[0])}</span>`}
function vcLines(m,space){
  const rows=m.lines.map(l=>{
    if(l.cut)return `<div class="vc-cut">${ic('alert',13)}<span><b>Khách chen lời.</b> Đã nghe: “${esc(l.heard||'—')}”${l.unheard?` · <s>${esc(l.unheard)}</s>`:''}</span></div>`;
    const bot=l.who==='bot',self=space==='customer'?l.who==='customer':l.who!=='customer';
    const who=bot?'Trợ lý AI':l.who==='staff'?'Nhân viên':space==='customer'?'Bạn':'Khách hàng';
    return `<div class="msg-row ${self?'self':''}"><div class="bubble-label">${esc(who)}${l.kind==='filler'?' · <span class="vc-filler-tag">Câu đệm</span>':''}</div>
      <div class="bubble ${self?'user':''} ${l.kind==='filler'?'vc-filler':''}">${esc(l.text)}</div></div>`;
  });
  Object.values(m.partial).forEach(t=>rows.push(`<div class="msg-row ${space==='customer'?'self':''}"><div class="bubble-label">Đang nghe…</div><div class="bubble vc-partial">${esc(t)}</div></div>`));
  return rows.join('')||`<div class="chat-welcome"><div class="chat-welcome-inner"><div class="orb">${ic('phone',26)}</div><h2>${m.state==='ended'?'Cuộc gọi đã kết thúc':'Đang kết nối cuộc gọi…'}</h2><p>Lời chào của tổng đài sẽ hiện ở đây.</p></div></div>`;
}
function vcBrief(m){
  if(!m.brief)return `<div class="ops-context-block"><div class="ops-subhead">CALL BRIEF</div><p>Đang tra cứu khách hàng…</p></div>`;
  const b=m.brief.brief||{},id=b.identity||{},mem=b.memory||{},data=mem.data||{};
  const facts=Object.entries((data.profile&&data.profile.data)||{}).slice(0,6);
  const last=((data.episodic&&data.episodic.items)||[]).slice(-1)[0];
  const memText={available:'Có lịch sử',identity_unresolved:'Khách mới / chưa nhận diện',disabled:'Bộ nhớ tắt',error:'Lỗi tra cứu'}[mem.status]||mem.status||'—';
  return `<div class="ops-context-block"><div class="ops-subhead">CALL BRIEF <span>sẵn sàng sau ${esc(vcMs(m.brief.latency_ms))}</span></div>
    <div class="ops-status-row"><span>Nhận diện</span><b>${esc(id.status||'—')}</b></div>
    <div class="ops-status-row"><span>Khách</span><b>${esc(id.customer_ref||'—')}</b></div>
    <div class="ops-status-row"><span>Bộ nhớ</span><b>${esc(memText)}</b></div>
    ${facts.map(([k,v])=>`<div class="ops-status-row"><span>${esc(factLabel(k))}</span><b>${esc(factValue(k,v&&typeof v==='object'&&'value' in v?v.value:v))}</b></div>`).join('')}
    ${last?`<p><b>Lần trước:</b> ${esc(last.summary||'—')}</p>`:''}</div>`;
}
function vcSide(m){
  return `<div class="ops-context-block"><div class="ops-subhead">TRẠNG THÁI</div>
    <div class="ops-status-row"><span>Cuộc gọi</span>${vcStateTag(m.state)}</div>
    ${m.handoff?`<div class="ops-status-row"><span>Bàn giao</span><b>${esc(m.handoff.reason)}</b></div>`:''}</div>
  <div class="ops-context-block"><div class="ops-subhead">TOOL ĐÃ GỌI</div>${m.tools.length?m.tools.map(t=>`<div class="ops-status-row"><span class="mono">${esc(t.name)}</span><b>${esc(t.status)}</b></div>`).join(''):'<p>Chưa có.</p>'}</div>
  <div class="ops-context-block"><div class="ops-subhead">CẢNH BÁO COPILOT</div>${m.alerts.length?m.alerts.map(a=>`<div class="notice warning">${ic('alert')}<span>${esc(a.rule)}${a.expected?' · đúng: '+esc(a.expected):''}</span></div>`).join(''):'<p>Không có cảnh báo.</p>'}</div>`;
}
function vcLatency(m){
  const rows=m.order.map(id=>m.turns[id]).filter(t=>t.ttfa!==undefined);
  const ttfa=rows.map(t=>t.ttfa),content=rows.map(t=>t.content);
  return `<div class="ops-panel-header"><div><b>Độ trễ từng lượt</b><small>TTFA: từ lúc khách nói xong tới byte âm thanh đầu tiên</small></div>
    <span class="hstack">${opsTag('p50 '+vcMs(vcPercentile(ttfa,50)))}${opsTag('p95 '+vcMs(vcPercentile(ttfa,95)),vcPercentile(ttfa,95)>2500?'amber':'')}</span></div>
  ${rows.length?`<table class="vc-latency"><thead><tr><th>Lượt</th><th>Chốt lượt</th><th>Câu đầu (agent)</th><th>TTS chunk đầu</th><th>TTFA</th><th>TTFA nội dung</th></tr></thead><tbody>
    ${rows.map(t=>`<tr><td class="mono">${esc(/-open$/.test(t.id)?'Mở đầu':String(t.id).replace(/^.*-t/,'#'))}</td><td>${esc(vcMs(t.endpoint))}</td><td>${esc(vcMs(t.voice.harness_first_sentence_ms))}${t.voice.first_sentence_kind==='filler'?' <small>(đệm)</small>':''}</td><td>${esc(vcMs(t.voice.tts_first_chunk_ms))}</td><td><b>${esc(vcMs(t.ttfa))}</b></td><td>${esc(vcMs(t.content))}</td></tr>`).join('')}</tbody></table>`
    :'<p class="vc-empty-note">Chưa có lượt nào hoàn tất. Gọi bằng chữ thì chưa có âm thanh nên TTFA để trống.</p>'}`;
}
function vcRegion(id,m,space){
  if(id==='vc-status')return vcStateTag(m.state);
  if(id==='vc-transcript')return vcLines(m,space);
  if(id==='vc-side')return vcSide(m);
  if(id==='vc-brief')return vcBrief(m);
  if(id==='vc-latency')return vcLatency(m);
  if(id==='vc-staff')return vcStaffHtml();
  return '';
}
/* Chỉ vẽ lại các vùng đang có trên trang; trang khác thì không đụng tới. */
function vcPaint(){
  const onCall=route.startsWith('/chat/call/')||route.startsWith('/workspace/calls/');
  if(!onCall){if(route==='/workspace/calls')render();return}
  const space=route.startsWith('/chat')?'customer':'staff',m=vcModel();
  let missing=false;
  for(const id of space==='customer'?['vc-status','vc-transcript']:VC_REGIONS){
    const node=document.querySelector('#'+id);
    if(!node){missing=true;continue}
    if(id==='vc-staff'){const key=m.state+'|'+(m.staffId||'');if(vcs.key===key)continue;vcs.key=key}
    node.innerHTML=vcRegion(id,m,space);
    if(id==='vc-transcript')node.scrollTop=node.scrollHeight||0;
  }
  const ended=m.state==='ended',box=document.querySelector('#vc-input'),send=document.querySelector('#vc-say');
  if(box)box.disabled=ended;if(send)send.disabled=ended;
  if(missing)render();
}
async function vcStart(){
  if(vc.starting)return;
  vc.starting=true;vc.error=null;render();
  const phone=String(cx.identifier||'').trim();
  const res=await api('/voice/calls',{method:'POST',body:phone?{call_date:cx.callDate||todayISO(),phone}:{call_date:cx.callDate||todayISO()}});
  vc.starting=false;
  if(!res.ok){vc.error=res.message||'Không gọi được tổng đài.';render();return}
  cx.identifier='';
  vc.call=res.data.call;vc.audioReady=!!res.data.audio_ready;vc.callId=null;
  go('/chat/call/'+vc.call.call_id);
}
async function vcSay(){
  const box=document.querySelector('#vc-input'),text=(box&&box.value||'').trim();
  if(!text||!vc.callId||vc.sending||vcEnded())return;
  vc.sending=true;
  const res=await api('/voice/calls/'+encodeURIComponent(vc.callId)+'/utterance',{method:'POST',body:{text}});
  vc.sending=false;
  if(!res.ok){toast(res.message||'Không gửi được lời nói.');return}
  if(box)box.value='';
}
async function vcHangup(){
  if(!vc.callId)return;
  const res=await api('/voice/calls/'+encodeURIComponent(vc.callId)+'/hangup',{method:'POST'});
  if(!res.ok){toast(res.message||'Không cúp máy được.');return}
  vcResetCall();toast('Đã kết thúc cuộc gọi.');go('/chat');
}
/* Cúp máy: dừng mọi thứ của cuộc gọi (SSE, WebRTC, micro) và quên nó, để /chat về khung ban đầu. */
function vcResetCall(){
  vcStop();vcaStop();vcsStopMic();
  Object.assign(vc,{callId:null,call:null,events:[],lastId:0,error:null,sending:false,starting:false,audioReady:null});
}
async function vcLoadList(){
  vc.listLoading=true;vc.listError=null;
  const res=await api('/voice/calls');
  vc.listLoading=false;vc.listLoaded=true;
  if(res.ok)vc.list=(res.data&&res.data.calls)||[];else vc.listError=res.message;
  if(route==='/workspace/calls')render();
}
function vcEnterRoute(){
  vc.routeKey=route;
  if(route.startsWith('/chat/call/')){vcFollow(route.slice('/chat/call/'.length));vcaConnect()}
  else if(route.startsWith('/workspace/calls/')){vcaStop();vcFollow(route.slice('/workspace/calls/'.length))}
  else{vcStop();vcaStop();vcsStopMic();if(route==='/workspace/calls')vcLoadList()}
}
function renderSoftphone(){
  const m=vcModel(),ended=m.state==='ended';
  return `<div class="customer-shell is-chat"><section class="customer-card">
    <header class="customer-top"><div class="customer-logo"><span class="logo" style="height:37px;width:37px;color:#fff">${ic('phone',21)}</span>
      <div><strong>Hotline · Trợ lý AI</strong><small>Mã cuộc gọi ${esc(vc.callId||'')}</small></div></div>
      <div class="hstack"><div id="vc-status" class="vc-status">${vcStateTag(m.state)}</div>
      ${ended?`<button class="btn btn-sm" data-app-action="vc-back">${ic('message',14)} Về trang chat</button>`
        :`<button class="btn btn-sm btn-danger" data-app-action="vc-hangup">${ic('phone',14)} Cúp máy</button>`}</div></header>
    <main class="customer-body" style="display:block;padding:0"><div class="chat-messages" id="vc-transcript">${vcLines(m,'customer')}</div></main>
    <footer class="customer-bottom" style="display:block">
      ${vc.error?inlineNotice(vc.error,'warning'):ended?inlineNotice('Cuộc gọi đã kết thúc. Lần gọi sau với cùng số điện thoại, tổng đài sẽ nhớ nội dung lần này.'):''}
      <div class="vc-source" id="vc-source">${vcSourceHtml()}</div>
      <div class="hstack" style="margin-top:8px">
        <input class="input" id="vc-input" placeholder="${ended?'Cuộc gọi đã kết thúc':'Gõ điều bạn muốn nói với tổng đài…'}" ${ended?'disabled':''} aria-label="Lời nói dạng chữ" />
        <button class="btn btn-primary" id="vc-say" data-app-action="vc-say" ${ended?'disabled':''}>${ic('arrow')} Nói</button></div></footer></section></div>`;
}
function renderV10Calls(){
  const hotline=source.status==='connected'?source.conversations.filter(c=>c.channel==='hotline').slice(0,20):[];
  return `${opsHead('VOICE OPERATIONS','Cuộc gọi hotline','Cuộc gọi đang diễn ra với trợ lý AI. Mở một cuộc gọi để xem transcript, Call Brief và độ trễ từng lượt theo thời gian thực.',opsBtn('Làm mới','calls-refresh','reset')+opsBtn('Audio','to-recordings','audio'))}
  <div class="ops-call-layout vc-list-layout">
  <section class="ops-surface ops-call-list"><div class="ops-panel-header"><div><b>Đang diễn ra</b><small>GET /voice/calls</small></div>${opsTag(vc.listLoaded?vc.list.length+' cuộc':'…','muted')}</div>
    <div class="ops-call-items">${vc.listError?inlineNotice(vc.listError,'warning'):''}${vc.list.length?vc.list.map(c=>`<button class="ops-call-item" data-nav="/workspace/calls/${esc(c.call_id)}">
      <span class="ops-call-avatar">${ic('phone',18)}</span>
      <span class="ops-call-text"><b>${esc(c.phone||'Số ẩn')}</b><small>${esc(c.call_id)} · ${esc(String(c.turns||0))} lượt</small></span>${vcStateTag(c.state)}</button>`).join('')
      :empty('phone','Không có cuộc gọi nào',vc.listLoading?'Đang tải…':'Khi khách bấm "Gọi hotline" ở trang /chat, cuộc gọi sẽ hiện ở đây.')}</div></section>
  <section class="ops-surface ops-call-center"><div class="ops-panel-header"><div><b>Phiên hotline gần đây</b><small>Lịch sử hội thoại kênh hotline, gồm cả cuộc gọi đã kết thúc</small></div></div>
    <div class="ops-call-items">${hotline.length?hotline.map(c=>`<button class="ops-call-item" data-app-action="open-conv" data-cid="${esc(c.id)}">
      <span class="ops-call-avatar">${ic('inbox',18)}</span>
      <span class="ops-call-text"><b>${esc(convTitle(c))}</b><small>${esc(dayTime(c.updated_at||c.created_at))}</small></span>${convBadge(c)}</button>`).join('')
      :empty('inbox','Chưa có phiên hotline',source.status==='connected'?'Danh sách đã tải không có phiên hotline.':'Kết nối API để tải dữ liệu.')}</div></section>
  </div>`;
}
function renderCallDetail(){
  const m=vcModel(),ended=m.state==='ended';
  return `${opsHead('VOICE OPERATIONS','Cuộc gọi '+(vc.callId||''),'Theo dõi trực tiếp: lời khách, câu trả lời của trợ lý AI (câu đệm có nhãn), tool và độ trễ.',opsBtn('Danh sách cuộc gọi','to-calls','phone'))}
  ${vc.error?inlineNotice(vc.error,'warning'):''}
  <div class="ops-call-layout vc-detail">
    <aside class="ops-surface"><div class="ops-panel-header"><div><b>Khách hàng</b><small>Call Brief và lịch sử</small></div></div><div id="vc-brief">${vcBrief(m)}</div></aside>
    <section class="ops-surface ops-call-center"><div class="ops-panel-header"><div><b>Transcript</b><small>Xám: đang nghe · có nhãn: câu đệm · gạch: phần khách chưa nghe khi chen lời</small></div><div id="vc-status" class="vc-status">${vcStateTag(m.state)}</div></div>
      <div class="chat-messages" id="vc-transcript">${vcLines(m,'staff')}</div>
      <div class="vc-staff" id="vc-staff">${vcStaffHtml()}</div>
      <div class="ops-call-toolbar"><input class="input flex-1" id="vc-input" placeholder="Thử kịch bản: gõ lời khách…" ${ended?'disabled':''} aria-label="Lời khách dạng chữ" />
        <button class="btn" id="vc-say" data-app-action="vc-say" ${ended?'disabled':''}>${ic('arrow',15)} Gửi lời khách</button>
        ${ended?'':`<button class="btn btn-danger" data-app-action="vc-hangup">${ic('phone',15)} Cúp máy</button>`}</div></section>
    <aside class="ops-surface ops-call-right"><div id="vc-side">${vcSide(m)}</div></aside>
  </div>
  <section class="ops-surface vc-latency-panel"><div id="vc-latency">${vcLatency(m)}</div></section>`;
}
function opsMarkdown(raw){
  if(!raw.trim())return '';
  let lines=raw.split(/\r?\n/),out=[],inCode=false;
  const inline=t=>esc(t).replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>').replace(/`([^`]+)`/g,'<code>$1</code>');
  for (const line of lines){
    if(/^```/.test(line.trim())){out.push(inCode?'</code></pre>':'<pre><code>');inCode=!inCode;continue}
    if(inCode){out.push(esc(line)+'\n');continue}
    let h=line.match(/^(#{1,4})\s+(.+)$/);
    if(h){let n=Math.min(h[1].length,4);out.push(`<h${n}>${inline(h[2])}</h${n}>`);continue}
    if(/^\s*[-*]\s+/.test(line)){out.push(`<div class="ops-md-li">• ${inline(line.replace(/^\s*[-*]\s+/,''))}</div>`);continue}
    if(/^\s*\d+\.\s+/.test(line)){out.push(`<div class="ops-md-li">${inline(line)}</div>`);continue}
    if(!line.trim()){out.push('<div class="ops-md-space"></div>');continue}
    out.push(`<p>${inline(line)}</p>`);
  }
  if(inCode)out.push('</code></pre>');return out.join('');
}
/* Ba cột cho trang Tài liệu Policy. Cột trái gộp hai nguồn TÁCH BIỆT: tài liệu policy gốc (chỉ
   đọc, từ API) và bản nháp trên trình duyệt. Cột giữa và Inspector đổi theo thứ đang chọn. */
function policyFileList(){
  const st=ops.policy;
  const srcRows=st.loading&&!st.docs.length?'<div class="ops-editor-help">Đang tải tài liệu policy…</div>'
    :st.error?`<div class="ops-editor-help">${ic('alert',16)}<p>${esc(st.error)}</p></div>`
    :!st.docs.length?'<div class="ops-editor-help">Chưa đọc được tài liệu policy nào từ máy chủ.</div>'
    :st.docs.map(d=>`<button class="ops-file-row ${st.selected===d.doc_id?'active':''}" data-v10-action="policy-src-open" data-id="${esc(d.doc_id)}">
      ${ic('file',18)}<span><b>${esc(d.title||d.doc_id)}</b>
      <small>${esc(d.doc_id)} · ${d.chunk_count} chunk${d.body_available?'':' · nội bộ'}</small></span></button>`).join('');
  const draftRows=policyDrafts.length?policyDrafts.map(item=>`<button class="ops-file-row ${!st.selected&&ops.doc.id===item.id?'active':''}" data-v10-action="policy-open" data-id="${esc(item.id)}">
      ${ic('file',18)}<span><b>${esc(item.title)}</b><small>Bản nháp trên trình duyệt</small></span></button>`).join('')
    :'';
  return `<aside class="ops-surface ops-editor-files">
    <div class="ops-panel-header"><b>Nguồn tài liệu</b>${opsTag('CHỈ ĐỌC','muted')}</div>
    <div class="ops-source-group"><div class="ops-subhead">POLICY CỦA HỆ THỐNG${st.index&&st.index.chunk_count?' · '+st.index.chunk_count+' chunk':''}</div></div>
    ${srcRows}
    ${draftRows}</aside>`;
}
function policyChunkRows(){
  const st=ops.policy;
  if(st.chunkError)return inlineNotice(st.chunkError,'warning');
  if(st.chunkLoading&&!st.chunks.length)return empty('reset','Đang đọc chỉ mục','Lấy các chunk đã lập chỉ mục của tài liệu này.');
  if(!st.chunks.length)return empty('panel','Chưa có chunk trong chỉ mục','Tài liệu này không có bản ghi nào trong outputs/rag/index.json.');
  return `${st.chunks.map(c=>`<section class="ops-chunk ${st.chunkSelected===c.chunk_id?'is-selected':''}" data-v10-action="policy-chunk" data-id="${esc(c.chunk_id)}">
      <div>${esc(c.chunk_id)} · vị trí ${c.position}${c.version?' · '+esc(c.version):''} · ${esc(c.classification)}${(c.metadata&&c.metadata.effective_from)?' · hiệu lực '+esc(c.metadata.effective_from):''}</div>
      <b class="ops-chunk-title">${esc(c.title||'(không có tiêu đề)')}</b>
      <pre>${c.content_withheld&&!c.content?'(nội dung hạn chế không được lưu trong chỉ mục)':esc(c.content)}</pre></section>`).join('')}
    ${st.chunks.length<st.chunkTotal?`<button class="btn btn-sm" data-v10-action="policy-chunk-more" ${st.chunkLoading?'disabled':''}>${ic('chevron-down',14)} ${st.chunkLoading?'Đang tải…':'Tải thêm chunk'}</button>`:''}`;
}
function policySourceMain(){
  const st=ops.policy,d=st.doc||{},pre=ops.preview==='preview'?'preview':ops.preview==='chunks'?'chunks':'source';
  const body=pre==='chunks'?policyChunkRows()
    :st.contentError?inlineNotice(st.contentError,'warning')
    :d.body_available===false?inlineNotice(d.body_withheld_reason||'Nội dung tài liệu này không được phát qua API.','warning')
    :st.content===null?empty('reset','Đang tải nội dung','Đọc nguyên văn tệp từ máy chủ.')
    :pre==='preview'?`<div class="ops-markdown-preview">${opsMarkdown(st.content||'')}</div>`
    :`<pre class="ops-code-editor ops-policy-source">${esc(st.content||'')}</pre>`;
  return `<section class="ops-surface ops-editor-main">
    <div class="ops-panel-header"><div><b>Nội dung Policy</b>
      <small>${esc(d.doc_id||'')}${d.indexed?' · đã lập chỉ mục':' · chưa có trong chỉ mục'}</small></div>
      <div class="hstack">
        <button class="btn" data-v10-action="policy-add" ${policyAdding?'disabled':''}>${ic('plus',15)} Thêm</button>
        <button class="btn" data-v10-action="policy-source-update" ${typeof st.content==='string'?'':'disabled'}>${ic('check',15)} Cập nhật</button>
        <button class="btn btn-danger" data-v10-action="policy-source-delete">${ic('cross',15)} Xóa</button></div></div>
    <div class="ops-editor-meta"><label>Tiêu đề tài liệu<input class="input" value="${esc(d.title||'')}" readonly /></label>
      <div class="ops-editor-badges">${opsTag('POLICY NGUỒN','')}${d.indexed?opsTag(d.chunk_count+' chunk đã index','green'):opsTag('Chưa index','amber')}${d.index_matches_file===false?opsTag('Lệch hash với chỉ mục','amber'):''}</div></div>
    <div class="ops-editor-switch">
      <button class="ops-tab ${pre==='preview'?'selected':''}" data-v10-view="doc:preview">${ic('eye',14)} Xem trước</button>
      <button class="ops-tab ${pre==='source'?'selected':''}" data-v10-view="doc:source">${ic('code',14)} Nội dung gốc</button>
      <button class="ops-tab ${pre==='chunks'?'selected':''}" data-v10-view="doc:chunks">${ic('panel',14)} Chunks đã index</button></div>
    <div class="ops-editor-content">${body}</div>
    <div class="ops-editor-status"><span>${d.size_bytes!==undefined?d.size_bytes+' byte':''}${typeof st.content==='string'?' · '+st.content.split('\n').length+' dòng':''}</span>
      <span>Không có thao tác ghi lên tài liệu nguồn</span></div></section>`;
}
function policyInspector(){
  const st=ops.policy,d=st.doc||{};
  const chunk=st.chunkSelected?st.chunks.find(c=>c.chunk_id===st.chunkSelected):null;
  const row=(k,v)=>`<div class="ops-status-row"><span>${esc(k)}</span><b style="max-width:62%;text-align:right;overflow-wrap:anywhere">${esc(v)}</b></div>`;
  const idx=st.index||{};
  return `<aside class="ops-surface ops-editor-inspector">
    <div class="ops-panel-header"><b>Inspector</b>${opsTag(chunk?'CHUNK ĐÃ INDEX':'POLICY NGUỒN','muted')}</div>
    ${chunk?`<div class="ops-context-block"><div class="ops-subhead">CHUNK ĐÃ LẬP CHỈ MỤC</div>
      ${row('Chunk ID',chunk.chunk_id)}${row('Tài liệu nguồn',chunk.source)}${row('Vị trí',String(chunk.position))}
      ${row('Tiêu đề mục',chunk.title||'—')}${row('Phiên bản',chunk.version||'—')}${row('Phân loại',chunk.classification)}
      ${Object.entries(chunk.metadata||{}).filter(x=>x[1]!==null&&x[1]!==''&&!(Array.isArray(x[1])&&!x[1].length)).map(x=>row(x[0],Array.isArray(x[1])?x[1].join(' · '):String(x[1]))).join('')}</div>`
    :`<div class="ops-context-block"><div class="ops-subhead">TÀI LIỆU NGUỒN</div>
      ${row('Tệp',d.doc_id||'—')}${row('Tiêu đề',d.title||'—')}${row('Đường dẫn',d.path||'—')}
      ${row('Dung lượng',(d.size_bytes||0)+' byte')}${row('SHA-256 tệp',(d.sha256||'').slice(0,24)+'…')}
      ${row('Hash trong chỉ mục',d.indexed_sha256?(d.index_matches_file?'khớp':'LỆCH'):'không có')}
      ${row('Chunk đã index',String(d.chunk_count||0))}
      ${row('Phân loại',Object.entries(d.classifications||{}).map(x=>x[0]+': '+x[1]).join(' · ')||'—')}
      ${row('Phiên bản',(d.versions||[]).join(' · ')||'—')}
      ${row('Hiệu lực từ',(d.effective_from||[]).join(' · ')||'—')}
      ${row('Hiệu lực đến',(d.effective_until||[]).join(' · ')||'—')}
      ${row('Chế độ','chỉ đọc')}</div>`}
    <div class="ops-context-block"><div class="ops-subhead">CHỈ MỤC RAG</div>
      ${row('Tổng tài liệu',String(idx.documents_on_disk!==undefined?idx.documents_on_disk:'—'))}
      ${row('Tài liệu có trong chỉ mục',String(idx.documents_in_index!==undefined?idx.documents_in_index:'—'))}
      ${row('Khớp hash nguồn',String(idx.documents_matching_hash!==undefined?idx.documents_matching_hash:'—'))}
      ${row('Tổng chunk',String(idx.chunk_count!==undefined&&idx.chunk_count!==null?idx.chunk_count:'—'))}
      ${row('Parser',idx.parser_version||'—')}
      ${row('SHA-256 chỉ mục',idx.sha256?idx.sha256.slice(0,24)+'…':'—')}
      ${(idx.documents_hash_mismatch||[]).length?inlineNotice('Lệch hash: '+idx.documents_hash_mismatch.join(', '),'warning'):''}
      ${(idx.documents_missing_from_index||[]).length?inlineNotice('Chưa có trong chỉ mục: '+idx.documents_missing_from_index.join(', '),'warning'):''}
      ${idx.error?inlineNotice(idx.error,'warning'):''}</div>
    <div class="ops-panel-bottom">Giao diện chỉ quan sát. Chunk do scripts/ingest_policy.py tạo; không chạy lại từ đây.</div></aside>`;
}
function policyView(){
  if(!ops.policy.loaded&&!ops.policy.loading&&!demoMode)policyLoadList();
  if(!ops.policy.selected)return `<div class="ops-editor-layout">${policyFileList()}${editorView('doc',true)}</div>`;
  return `<div class="ops-editor-layout">${policyFileList()}${policySourceMain()}${policyInspector()}</div>`;
}
/* Trang Skills: cột trái tách Skill gốc (repository, chỉ đọc) và bản nháp trên trình duyệt. */
function skillsFileList(){
  const st=ops.skills;
  const rows=st.loading&&!st.list.length?'<div class="ops-editor-help">Đang tải Skills…</div>'
    :st.error?`<div class="ops-editor-help">${ic('alert',16)}<p>${esc(st.error)}</p></div>`
    :!st.list.length?'<div class="ops-editor-help">Chưa đọc được Skill nào từ máy chủ.</div>'
    :st.list.map(x=>`<button class="ops-file-row ${st.selected===x.skill_id?'active':''}" data-v10-action="skill-src-open" data-id="${esc(x.skill_id)}">
      ${ic('code',18)}<span><b>${esc(x.name||x.skill_id)}</b>
      <small>${esc(x.skill_id)}/SKILL.md${x.stage_priority?' · ưu tiên '+x.stage_priority:''}${x.loadable?'':' · lỗi nạp'}</small></span></button>`).join('');
  const drafts=skillDrafts.map(item=>`<button class="ops-file-row ${!st.selected&&ops.skill.id===item.id?'active':''}" data-v10-action="skill-open" data-id="${esc(item.id)}">
    ${ic('file',18)}<span><b>${esc(item.title)}</b><small>Bản nháp thử nghiệm</small></span></button>`).join('');
  return `<aside class="ops-surface ops-editor-files">
    <div class="ops-panel-header"><b>Thư viện Skills</b>${opsTag('CHỈ ĐỌC','muted')}</div>
    <div class="ops-source-group"><div class="ops-subhead">SKILL CỦA AGENT${st.meta?' · '+st.meta.total+' skill':''}</div></div>
    ${rows}
    ${drafts}
    </aside>`;
}
function skillsSourceMain(){
  const st=ops.skills,d=st.item||{},pre=ops.skillPreview==='preview'?'preview':'source';
  const body=st.contentError?inlineNotice(st.contentError,'warning')
    :st.content===null?empty('reset','Đang tải nội dung','Đọc nguyên văn SKILL.md từ máy chủ.')
    :pre==='preview'?`<div class="ops-markdown-preview">${opsMarkdown(st.content||'')}</div>`
    :`<pre class="ops-code-editor ops-policy-source">${esc(st.content||'')}</pre>`;
  return `<section class="ops-surface ops-editor-main">
    <div class="ops-panel-header"><div><b>Nội dung Skill</b>
      <small>${esc(d.skill_id||'')}/SKILL.md${d.loadable?' · registry nạp được':' · registry không nạp được'}</small></div>
      <div class="hstack"><button class="btn" data-v10-action="skill-add" ${skillAdding?'disabled':''}>${ic('plus',15)} Thêm</button>
        <button class="btn" data-v10-action="skill-source-update" ${typeof st.content==='string'?'':'disabled'}>${ic('check',15)} Cập nhật</button>
        <button class="btn btn-danger" disabled title="Chỉ xóa bản nháp thử nghiệm">${ic('cross',15)} Xóa</button></div></div>
    <div class="ops-editor-meta"><label>Tên Skill<input class="input" value="${esc(d.name||'')}" readonly /></label>
      <div class="ops-editor-badges">${opsTag('REPOSITORY','')}${d.stage_priority?opsTag('Ưu tiên '+d.stage_priority+'/9','green'):opsTag('Ngoài vòng chọn theo stage','amber')}${d.load_error?opsTag('Lỗi nạp','amber'):''}</div></div>
    <div class="ops-editor-switch">
      <button class="ops-tab ${pre==='preview'?'selected':''}" data-v10-view="skill:preview">${ic('eye',14)} Xem trước</button>
      <button class="ops-tab ${pre==='source'?'selected':''}" data-v10-view="skill:source">${ic('code',14)} Nội dung gốc</button></div>
    <div class="ops-editor-content">${body}</div>
    <div class="ops-editor-status"><span>${d.line_count||0} dòng · ${d.size_bytes||0} byte</span>
      <span>Không có thao tác ghi lên skill gốc</span></div></section>`;
}
function skillsInspector(){
  const st=ops.skills,d=st.item||{},meta=st.meta||{};
  const row=(k,v)=>`<div class="ops-status-row"><span>${esc(k)}</span><b style="max-width:62%;text-align:right;overflow-wrap:anywhere">${esc(v)}</b></div>`;
  return `<aside class="ops-surface ops-editor-inspector">
    <div class="ops-panel-header"><b>Inspector</b>${opsTag('SKILL GỐC','muted')}</div>
    <div class="ops-context-block"><div class="ops-subhead">SKILL TRONG REPOSITORY</div>
      ${row('Mã skill',d.skill_id||'—')}${row('Tên khai báo',d.name||'—')}
      ${row('Đường dẫn',d.path||'—')}${row('Số dòng',String(d.line_count||0))}${row('Số ký tự',String(d.size_bytes||0))}
      ${row('SHA-256',(d.sha256||'').slice(0,24)+(d.sha256?'…':'—'))}
      ${row('Digest registry',d.digest_version||'—')}
      ${row('Cập nhật',d.modified_at?d.modified_at.slice(0,19).replace('T',' '):'—')}
      ${row('YAML frontmatter',d.has_frontmatter?'có':'không')}
      ${row('Registry nạp được',d.loadable?'có':'không — '+(d.load_error||''))}
      ${row('Chế độ','chỉ đọc')}</div>
    <div class="ops-context-block"><div class="ops-subhead">ÁP DỤNG CHO AGENT</div>
      ${row('Thứ tự ưu tiên stage',d.stage_priority?d.stage_priority+' / '+(meta.stage_order||[]).length:'không nằm trong vòng chọn')}
      ${row('Đã chạy trong phiên nào chưa','chưa xác định')}
      <p>Selector chọn skill theo từng lượt dựa trên trạng thái hội thoại. Có tệp SKILL.md không có nghĩa là agent đã dùng, nên giao diện không khẳng định điều đó.</p></div>
    <div class="ops-context-block"><div class="ops-subhead">THƯ VIỆN</div>
      ${row('Tổng skill',String(meta.total!==undefined?meta.total:'—'))}
      ${row('Registry nạp được',String(meta.loadable!==undefined?meta.loadable:'—'))}
      ${row('Thiếu SKILL.md',(meta.missing||[]).join(', ')||'không có')}
      ${row('Thư mục',meta.root||'—')}</div>
    <div class="ops-panel-bottom">Chỉ quan sát: không sửa Skill Loader, Skill Registry hay thứ tự ưu tiên.</div></aside>`;
}
function skillsView(){
  if(!ops.skills.loaded&&!ops.skills.loading&&!demoMode)skillsLoadList();
  if(!ops.skills.selected)return `<div class="ops-editor-layout">${skillsFileList()}${editorView('skill',true)}</div>`;
  return `<div class="ops-editor-layout">${skillsFileList()}${skillsSourceMain()}${skillsInspector()}</div>`;
}
function editorView(kind,withoutFiles){let d=ops[kind],pre=kind==='doc'?ops.preview:ops.skillPreview;let id=kind==='doc'?'rag':'skill';let tokenEst=Math.ceil(d.content.length/4);return `${withoutFiles?'':'<div class="ops-editor-layout">'}${withoutFiles?'':`<aside class="ops-surface ops-editor-files"><div class="ops-panel-header"><b>${kind==='doc'?'Nguồn tài liệu':'Thư viện Skills'}</b></div>${kind==='doc'?policyDrafts.map(item=>`<button class="ops-file-row ${d.id===item.id?'active':''}" data-v10-action="policy-open" data-id="${esc(item.id)}">${ic('file',18)}<span><b>${esc(item.title)}</b><small>Bản nháp trên trình duyệt</small></span></button>`).join('')||'<div class="ops-editor-help">Chưa có bản nháp Policy.</div>':skillDrafts.map(item=>`<button class="ops-file-row ${d.id===item.id?'active':''}" data-v10-action="skill-open" data-id="${esc(item.id)}">${ic('code',18)}<span><b>${esc(item.title)}</b><small>Bản nháp trên trình duyệt</small></span></button>`).join('')}${kind==='doc'?`<div class="ops-editor-help">${ic('shield',17)}<p>Bản nháp chỉ lưu trên trình duyệt; không thay đổi Policy của hệ thống.</p></div>`:''}</aside>`}
<section class="ops-surface ops-editor-main"><div class="ops-panel-header"><div><b>${kind==='doc'?'Biên tập tài liệu Policy':'Biên tập Skills'}</b><small>${esc(d.file||'Bản nháp mới')} · ${esc(d.version||'Nháp')}</small></div><div class="hstack">${kind==='doc'?`<button class="btn" data-v10-action="policy-add" ${policyAdding?'disabled':''}>${ic('plus',15)} Thêm</button>${policyEditing?`<button class="btn btn-primary" data-v10-action="policy-save">${ic('check',15)} Lưu</button>`:`<button class="btn" data-v10-action="policy-update" ${d.id?'':'disabled'}>${ic('check',15)} Cập nhật</button>`}<button class="btn btn-danger" data-v10-action="policy-delete" ${d.id?'':'disabled'}>${ic('cross',15)} Xóa</button>`:`<button class="btn" data-v10-action="skill-add">${ic('plus',15)} Thêm</button>${skillEditing?`<button class="btn btn-primary" data-v10-action="skill-save-changes">${ic('check',15)} Lưu</button>`:`<button class="btn" data-v10-action="skill-update" ${d.id?'':'disabled'}>${ic('check',15)} Cập nhật</button>`}<button class="btn btn-danger" data-v10-action="skill-delete" ${d.id?'':'disabled'}>${ic('cross',15)} Xóa</button>`}</div></div>
<div class="ops-editor-meta"><label>Tiêu đề tài liệu<input class="input" id="${id}-title" value="${esc(d.title)}" ${(kind==='doc'&&!policyEditing)||(kind==='skill'&&!skillEditing)?'readonly':''} maxlength="160" placeholder="Nhập tiêu đề" /></label><div class="ops-editor-badges">${opsTag('DRAFT · LOCAL','muted')}${opsTag('Chưa index','amber')}</div></div>
<div class="ops-editor-switch">${kind==='doc'?`<button class="ops-tab ${pre==='preview'?'selected':''}" data-v10-view="doc:preview">${ic('eye',14)} Xem trước</button><button class="ops-tab ${pre==='source'?'selected':''}" data-v10-view="doc:source">${ic('code',14)} Nội dung gốc</button>`:`<button class="ops-tab ${pre==='preview'?'selected':''}" data-v10-view="skill:preview">${ic('eye',14)} Xem trước</button><button class="ops-tab ${pre==='source'?'selected':''}" data-v10-view="skill:source">${ic('code',14)} Nội dung gốc</button>`}</div>
<div class="ops-editor-content">${pre==='source'?`<textarea spellcheck="false" id="${id}-content" class="ops-code-editor" ${(kind==='doc'&&!policyEditing)||(kind==='skill'&&!skillEditing)?'readonly':''} placeholder="${kind==='doc'?'# Tên tài liệu\n\nNội dung chính sách, hướng dẫn hoặc FAQ...':'# Tên Skill\n\n## Khi nào sử dụng\n\n## Quy trình\n\n## Giới hạn an toàn'}">${esc(d.content)}</textarea>`:`<div class="ops-markdown-preview">${d.content?opsMarkdown(d.content):empty('file','Chưa có nội dung','Nhập nội dung trước khi xem trước.')}</div>`}</div>
<div class="ops-editor-status"><span>${d.content.split('\n').length} dòng · ${d.content.length} ký tự · ~${tokenEst} tokens (ước lượng)</span><span>${d.savedAt?'Đã lưu nháp lúc '+esc(d.savedAt):'Chưa lưu bản nháp'}</span></div></section>
<aside class="ops-surface ops-editor-inspector"><div class="ops-panel-header"><b>Inspector</b>${opsTag('Chưa phát hành','muted')}</div><div class="ops-context-block"><div class="ops-subhead">CHẤT LƯỢNG NỘI DUNG</div><div class="ops-status-row"><span>Tiêu đề Markdown</span><b>${/^#\s/m.test(d.content)?'Có':'Thiếu'}</b></div><div class="ops-status-row"><span>Số ký tự</span><b>${d.content.length}</b></div><div class="ops-status-row"><span>Trạng thái</span><b>Bản nháp</b></div>${kind==='doc'?`<div class="ops-status-row"><span>Vector index</span><b>Chưa tạo</b></div>`:`<div class="ops-status-row"><span>Áp dụng cho Agent</span><b>Chưa áp dụng</b></div>`}</div><div class="ops-context-block"><div class="ops-subhead">QUẢN LÝ PHIÊN BẢN</div><p>Mọi thay đổi ở đây là bản nháp. Khi tích hợp backend, cần kiểm tra version, phân quyền và phê duyệt trước khi xuất bản.</p><button class="btn" disabled title="Chưa có API xuất bản tài liệu đã duyệt">Xuất bản lên hệ thống</button></div><div class="ops-panel-bottom">${kind==='doc'?'Chưa có thao tác embedding/chunking thực tế.':'Chưa cập nhật repository hoặc procedural memory.'}</div></aside>${withoutFiles?'':'</div>'}`}
function renderV10Documents(){return `${opsHead('KNOWLEDGE / DOCUMENTS','Tài liệu Policy','Đọc tài liệu policy gốc và các chunk đã lập chỉ mục; bản nháp tách riêng, không ghi vào dữ liệu nguồn.',opsBtn('Tải lại','policy-reload','reset')+opsBtn('Skills','to-skills','code'))}${policyView()}`}
function renderV10Skills(){return `${opsHead('KNOWLEDGE / SKILLS','Skills','Đọc SKILL.md gốc của agent; bản nháp tách riêng, không ghi vào repository.',opsBtn('Tài liệu Policy','to-docs','file'))}${skillsView()}`}
function c5Rows(){
  const r=ops.c5.proposals;
  if(!r)return '';
  if(!r.length)return empty('inbox','Chưa có đề xuất','Máy chủ không trả đề xuất nào ở trạng thái này.');
  return r.slice(0,50).map((x,i)=>{
    const id=x.id||x.proposal_id||('#'+i);
    const st=x.status||'pending';
    return `<div class="ops-proposal-row ${ops.c5.selected===id?'is-selected':''}">
      <div style="min-width:0"><b>${esc(x.intent||x.title||id)}</b>
      <small>${esc(id)} · ${esc(x.situation||x.summary||'')}</small></div>
      ${opsTag(st==='pending'?'Chờ duyệt':st==='approved'?'Đã duyệt':st==='rejected'?'Từ chối':st,'muted')}
      <button class="btn" data-app-action="c5-select" data-pid="${esc(id)}">${ic('eye',14)} Xem</button></div>`}).join('');
}
function renderV10Learning(){
  const tabs=[['proposals','Đề xuất'],['feedback','Phản hồi'],['gaps','Thiếu hụt tri thức'],['exemplar','Ví dụ tốt'],['reflection','Bài học'],['ab','Kịch bản']];
  const active=ops.learningTab;
  const cards={
    feedback:{title:'Nguồn phản hồi',desc:'Ghi nhận kết quả xử lý và những lần khách phải nhắc lại. Hiện chưa có endpoint tiếp nhận phản hồi, nên bản ghi chỉ xuất ra tệp để đưa vào quy trình offline.',items:['Kết quả xử lý khách hàng','Đánh giá của nhân viên','Khách phải nhắc lại thông tin']},
    gaps:{title:'Thiếu hụt tri thức',desc:'Câu hỏi chưa có câu trả lời cần được bổ sung vào tài liệu, kiểm duyệt rồi chạy lại việc lập chỉ mục RAG ngoài giao diện.',items:['Phát hiện câu hỏi chưa trả lời được','Bổ sung tài liệu nguồn','Lập chỉ mục lại và kiểm tra']},
    exemplar:{title:'Kho ví dụ (Exemplar Bank)',desc:'Ví dụ được rút ra từ cuộc chốt đơn thành công có mã đơn thật và đạt bộ chấm, đã che dữ liệu cá nhân, rồi mới tới người duyệt.',items:['Ứng viên từ phiên đạt chuẩn','Người duyệt kiểm tra nội dung','Gom vào bản phát hành']},
    reflection:{title:'Bài học có cấu trúc',desc:'Bài học sau hội thoại cần dẫn chứng và kiểm tra an toàn trước khi ảnh hưởng tới câu trả lời của trợ lý.',items:['Tóm tắt tình huống','Điều đã làm tốt hoặc chưa tốt','Đề xuất kèm bước kiểm duyệt']},
    ab:{title:'So sánh kịch bản',desc:'So sánh biến thể xử lý dựa trên bộ đánh giá offline; giao diện không tự đổi kịch bản đang chạy.',items:['Tạo biến thể câu trả lời','Chạy bộ đánh giá offline','Duyệt thay đổi hoặc quay lui']}};
  const sel=ops.c5.detail&&ops.c5.detail.id===ops.c5.selected?ops.c5.detail:null;
  const filters=[['pending','Chờ duyệt'],['approved','Đã duyệt'],['rejected','Từ chối'],['all','Tất cả']];
  return `${opsHead('QUALITY & IMPROVEMENT','Bài học & Cải tiến','Vòng cải tiến C.5: phản hồi → đề xuất → người duyệt → bản phát hành. Nội dung được duyệt chỉ có hiệu lực sau khi gom vào release và khởi động lại máy chủ.',opsBtn('Tải lại đề xuất','c5-load','reset'))}
  <div class="ops-learning-tabs scroll-tabs">${tabs.map(x=>`<button class="ops-tab ${active===x[0]?'selected':''}" data-v10-learning="${x[0]}">${x[1]}</button>`).join('')}</div>
  ${active==='proposals'?`<div class="ops-learning-layout">
    <section class="ops-surface"><div class="ops-panel-header"><div><b>Danh sách đề xuất</b><small>GET /improvement/proposals</small></div>
      ${opsTag(ops.c5.proposals?`${ops.c5.proposals.length} đề xuất`:'Chưa tải','muted')}</div>
      <div class="ops-tabs scroll-tabs">${filters.map(f=>`<button class="ops-tab ${(ops.c5.filter||'pending')===f[0]?'selected':''}" data-app-action="c5-filter" data-value="${f[0]}">${f[1]}</button>`).join('')}</div>
      <div class="ops-proposals">${ops.c5.loading?empty('reset','Đang tải','Đọc trạng thái và danh sách đề xuất.')
        :ops.c5.error?empty('alert','Không đọc được đề xuất',ops.c5.error)
        :ops.c5.proposals?c5Rows():empty('inbox','Chưa tải đề xuất','Chọn “Tải lại đề xuất” để đọc từ máy chủ.')}</div></section>
    <aside class="ops-surface"><div class="ops-panel-header"><b>${sel?'Chi tiết đề xuất':'Quy trình phê duyệt'}</b>${ops.c5.status?opsTag(ops.c5.status.proposal_store_configured?'Kho đã cấu hình':'Kho chưa cấu hình','muted'):''}</div>
      ${ops.c5.status?`<div class="ops-context-block"><div class="ops-status-row"><span>Người duyệt mặc định</span><b>${esc(ops.c5.status.default_reviewer||'—')}</b></div>
        <div class="ops-status-row"><span>Kịch bản C.5</span><b class="mono">${esc(ops.c5.status.scene_id||'—')}</b></div>
        <div class="ops-status-row"><span>Chạy demo C.5 trên máy chủ</span><b>${ops.c5.status.demo_enabled?'Đang bật':'Đang tắt'}</b></div>
        <div class="tiny muted" style="margin-top:6px">Người duyệt mặc định là tài khoản hệ điều hành của máy chủ, không phải danh tính đã xác thực. Giao diện không gọi <code>POST /improvement/c5-demo</code> vì thao tác đó chạy mô hình thật.</div></div>`:''}
      ${sel?`<div class="ops-context-block">${proposalDetail(sel)}</div>
        ${(sel.status||'pending')==='pending'?`<div class="ops-context-block">
          <div class="field"><label for="c5-reviewer">Người duyệt</label><input class="input" id="c5-reviewer" value="${esc(ops.c5.reviewer||'')}" data-app-input="c5-reviewer" />
            <small>Chỉ là nhãn ghi nhận; máy chủ không xác thực danh tính người duyệt.</small></div>
          <div class="field"><label for="c5-reason">Lý do (bắt buộc)</label><textarea class="textarea" id="c5-reason" rows="3" data-app-input="c5-reason">${esc(ops.c5.reason||'')}</textarea></div>
          <div class="hstack"><button class="btn btn-primary" data-app-action="c5-review" data-value="approve" ${(ops.c5.reason||'').trim()?'':'disabled'}>${ic('check',15)} Duyệt</button>
            <button class="btn" data-app-action="c5-review" data-value="reject" ${(ops.c5.reason||'').trim()?'':'disabled'}>${ic('cross',15)} Từ chối</button>
            <button class="btn btn-sm" data-app-action="c5-export">${ic('download',14)} JSON</button></div></div>`
          :`<div class="ops-context-block">${inlineNotice('Đề xuất đã được xử lý. Nội dung được duyệt chỉ có hiệu lực sau khi gom vào bản phát hành và khởi động lại máy chủ.')}</div>`}`
      :`<div class="ops-context-block">
        <div class="ops-approval-step"><span>01</span><div><b>Thu thập</b><small>Phản hồi, ví dụ tốt, bài học</small></div></div>
        <div class="ops-approval-step"><span>02</span><div><b>Đề xuất</b><small>Rút ví dụ, che dữ liệu cá nhân</small></div></div>
        <div class="ops-approval-step"><span>03</span><div><b>Người duyệt</b><small>Approve hoặc reject kèm lý do</small></div></div>
        <div class="ops-approval-step"><span>04</span><div><b>Phát hành</b><small>Gom vào release bất biến, khởi động lại mới áp dụng</small></div></div></div>
        <div class="ops-context-block">${inlineNotice('Không có nút sửa hoặc xoá bản phát hành: cơ sở dữ liệu chặn thao tác đó. Quay lui nghĩa là kích hoạt một bản phát hành khác, hiện chỉ làm được bằng công cụ dòng lệnh.','warning')}</div>`}
    </aside></div>`
  :`<div class="ops-feature-panel"><div class="ops-feature-icon">${ic(active==='feedback'?'message':active==='gaps'?'help':active==='exemplar'?'check':active==='reflection'?'brain':'chart',25)}</div>
    <div class="ops-card-kicker">${active.toUpperCase()}</div><h2>${cards[active].title}</h2><p>${cards[active].desc}</p>
    <div class="ops-steps">${cards[active].items.map((x,i)=>`<div><span>0${i+1}</span>${esc(x)}</div>`).join('')}</div>
    ${active==='feedback'?`<div class="v11-feedback-form"><div class="v11-feedback-title">Soạn ghi nhận nghiệp vụ <span class="tag grey">Nháp cục bộ</span></div>
      <div class="field"><label for="v11-feedback-category">Phân loại</label><select id="v11-feedback-category" class="select">
        ${['Sai/chưa đủ tri thức','Phản hồi không phù hợp','Khách phải nhắc lại','Cần nhân viên hỗ trợ'].map(x=>`<option ${extra.feedbackCategory===x?'selected':''}>${x}</option>`).join('')}</select></div>
      <div class="field"><label for="v11-feedback-text">Hiện tượng được ghi nhận</label><textarea id="v11-feedback-text" class="textarea" placeholder="Mô tả tình huống, tránh ghi thông tin cá nhân...">${esc(extra.feedbackText)}</textarea></div>
      <div class="field"><label for="v11-feedback-suggestion">Đề xuất xử lý</label><textarea id="v11-feedback-suggestion" class="textarea" placeholder="Cần bổ sung hoặc chỉnh sửa nội dung nào?">${esc(extra.feedbackSuggestion)}</textarea></div>
      <button class="btn btn-primary" data-v11-action="feedback-export">${ic('download',15)} Xuất nháp JSON</button>
      <p class="v11-muted">Máy chủ chưa có endpoint tiếp nhận phản hồi; tệp này dùng cho quy trình ngoài giao diện.</p></div>`:''}
    ${active==='gaps'?opsBtn('Đi đến tài liệu Policy','to-docs','file'):active==='reflection'?opsBtn('Đi đến Skills','to-skills','code'):''}</div>`}
  ${ops.c5.lastChecked?`<div class="tiny muted" style="margin-top:10px">Cập nhật lúc ${esc(ops.c5.lastChecked)}</div>`:''}`;
}
function downloadMD(kind){let d=ops[kind];if(!d.content.trim()){toast('Tài liệu đang trống.');return}let filename=(d.title|| (kind==='doc'?'tai-lieu-policy':'SKILL')).replace(/[^\p{L}\p{N}_.-]+/gu,'-').slice(0,70);if(!filename.toLowerCase().endsWith('.md'))filename+='.md';const blob=new Blob([d.content],{type:'text/markdown;charset=utf-8'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),1500);toast('Đã xuất bản nháp Markdown, chưa cập nhật backend.')}
async function opsImport(kind, file){if(!file)return;if(file.size>1024*1024){toast('Giới hạn 1 MiB cho bản nháp văn bản.');return}if(!/\.(md|txt|markdown)$/i.test(file.name)){toast('Chỉ hỗ trợ .md / .txt trong trình biên tập này.');return}let text=await file.text();if(text.includes('\u0000')){toast('Tệp không phải văn bản UTF-8 hợp lệ.');return}ops[kind].content=text;ops[kind].title=file.name;ops[kind].file=file.name;ops[kind].savedAt=null;saveOpsDraft();render();toast('Đã mở tài liệu trong trình biên tập cục bộ. Chưa ghi vào backend.')}
async function opsLoadC5(){
  ops.c5.loading=true;ops.c5.error=null;render();
  const q=ops.c5.filter&&ops.c5.filter!=='all'?('?status='+ops.c5.filter):'';
  const [st,pr]=await Promise.all([api('/improvement/status'),api('/improvement/proposals'+q)]);
  ops.c5.loading=false;
  if(st.ok&&st.data){ops.c5.status=st.data;if(!ops.c5.reviewer)ops.c5.reviewer=st.data.default_reviewer||''}
  if(!pr.ok){ops.c5.error=pr.message;ops.c5.proposals=null;render();return}
  ops.c5.proposals=(pr.data&&pr.data.proposals)||[];
  ops.c5.lastChecked=new Date().toLocaleString('vi-VN');
  if(ops.c5.selected&&!ops.c5.proposals.some(p=>(p.id||p.proposal_id)===ops.c5.selected)){ops.c5.selected=null;ops.c5.detail=null}
  render();
}
function handleV10Click(el){const action=el.dataset.v10Action;switch(action){case 'refresh':refreshData();break;
case 'to-inbox':go('/workspace');break;case 'to-recordings':go('/workspace/recordings');break;case 'to-calls':go('/workspace/calls');break;case 'calls-refresh':vcLoadList();refreshData(true);break;case 'to-queue':go('/workspace/queue');break;case 'to-docs':go('/workspace/knowledge/documents');break;case 'to-skills':go('/workspace/skills');break;case 'to-learning':go('/workspace/learning');break;
case 'skill-src-open':skillsOpen(el.dataset.id);break;
case 'skill-reload':{const sel=ops.skills.selected;skillsLoadList(true);if(sel)skillsOpen(sel);break}
case 'policy-src-open':ops.preview='preview';policyOpenSource(el.dataset.id);break;
case 'policy-chunk':{
  ops.policy.chunkSelected=ops.policy.chunkSelected===el.dataset.id?null:el.dataset.id;
  const list=$('.ops-editor-content'),inspector=$('.ops-editor-inspector');
  if(list&&inspector&&inspector.parentNode){
    list.querySelectorAll('[data-v10-action="policy-chunk"]').forEach(row=>row.classList.toggle('is-selected',row.dataset.id===ops.policy.chunkSelected));
    inspector.outerHTML=policyInspector();
  }else render();
  break}
case 'policy-chunk-more':policyLoadChunks(ops.policy.selected,false);break;
case 'policy-reload':{const sel=ops.policy.selected;policyLoadList(true);if(sel)policyOpenSource(sel);break}
case 'policy-add':{if(policyAdding)break;const input=document.createElement('input');input.type='file';input.accept='.md,text/markdown';input.onchange=()=>addPolicyFile(input.files?.[0]);input.click();break}
case 'policy-source-update':{
  const st=ops.policy;if(!st.selected||typeof st.content!=='string')break;
  ops.doc={title:st.doc?.title||st.selected,content:st.content,file:st.selected,sourceId:st.selected,version:'Bản nháp thử nghiệm',savedAt:null};
  st.selected=null;policyEditing=true;ops.preview='source';saveOpsDraft();render();toast('Đang sửa bản nháp thử nghiệm; Policy gốc không thay đổi.');break}
case 'policy-source-delete':{
  const st=ops.policy;if(!st.selected||!window.confirm('Bạn có chắc chắn muốn xóa không?\nThao tác thử nghiệm chỉ tạo bản nháp, không xóa Policy gốc.'))break;
  const previous=ops.doc;ops.doc={title:'Thử xóa — '+st.selected,content:'Yêu cầu xóa thử nghiệm cho '+st.selected+'. Policy gốc chưa bị xóa.',sourceId:st.selected,version:'Bản nháp thử nghiệm',savedAt:null};
  policyDraftAction('add');if(!ops.doc.id)ops.doc=previous;else{st.selected=null;ops.preview='preview';render()}break}
case 'policy-update':if(ops.doc.id){policyEditing=true;ops.preview='source';render()}break;
case 'policy-save':if(policyEditing)policyDraftAction(ops.doc.id?'update':'add');break;
case 'policy-delete':policyDraftAction('delete');break;
case 'policy-open':{const item=policyDrafts.find(x=>x.id===el.dataset.id);if(item){ops.policy.selected=null;ops.doc={...item,file:'',version:'Nháp cục bộ',savedAt:null};ops.preview='preview';policyEditing=false;saveOpsDraft();render()}break}
case 'skill-add':{if(skillAdding)break;const input=document.createElement('input');input.type='file';input.accept='.md,text/markdown';input.onchange=()=>addSkillFile(input.files?.[0]);input.click();break}
case 'skill-source-update':{
  const st=ops.skills;if(!st.selected||typeof st.content!=='string')break;
  const item={id:newClientId(),title:'Bản thử — '+st.selected,content:st.content},previous=skillDrafts.slice();skillDrafts.push(item);
  if(!saveSkillDrafts()){skillDrafts=previous;toast('Không thể lưu bản nháp trên trình duyệt.');break}
  st.selected=null;ops.skill={...item,file:'',version:'Nháp thử nghiệm',savedAt:null};skillEditing=true;ops.skillPreview='source';saveOpsDraft();render();toast('Đang chỉnh bản thử nghiệm; Skill gốc không thay đổi.');break}
case 'skill-open':{const item=skillDrafts.find(x=>x.id===el.dataset.id);if(item){ops.skills.selected=null;ops.skill={...item,file:item.title,version:'Nháp cục bộ',savedAt:null};skillEditing=false;ops.skillPreview='preview';saveOpsDraft();render()}break}
case 'skill-update':if(ops.skill.id){skillEditing=true;ops.skillPreview='source';render()}break;
case 'skill-save-changes':if(skillEditing)skillDraftAction('update');break;
case 'skill-delete':skillDraftAction('delete');break;
case 'rag-import':case 'skill-import':{let k=action.startsWith('rag')?'doc':'skill';let input=document.createElement('input');input.type='file';input.accept='.md,.txt,.markdown,text/plain,text/markdown';input.onchange=()=>opsImport(k,input.files?.[0]);input.click();break}
case 'rag-export':downloadMD('doc');break;case 'skill-export':downloadMD('skill');break;
case 'rag-save':case 'skill-save':{let k=action.startsWith('rag')?'doc':'skill';ops[k].savedAt=new Date().toLocaleTimeString('vi-VN',{hour:'2-digit',minute:'2-digit'});saveOpsDraft();render();toast('Đã lưu nháp trong phiên trình duyệt, chưa gửi lên backend.');break}
case 'c5-load':opsLoadC5();break;case 'c5-inspect':{let i=Number(el.dataset.proposalIndex),p=ops.c5.proposals?.[i];if(p){downloadJSON(p,'sudo-improvement-proposal.json');toast('Đã xuất đề xuất JSON để kiểm tra.')}break}
case 'noop':break}}

/* Mỗi lần render lại thay toàn bộ root.innerHTML, nên vùng cuộn và ô tìm kiếm bị dựng lại từ
   đầu. Hai hàm dưới chụp rồi khôi phục trạng thái đó; khi chỉ đổi hội thoại thì không đụng tới
   danh sách bên trái (xem renderConversation). */
const SCROLL_AREAS=['#conversation-list','#conversation-body','#context-body','#queue-body','.chat-messages','.ops-editor-files','.ops-editor-content'];
function uiSnapshot(){
  const snap={scroll:{},search:null};
  SCROLL_AREAS.forEach(sel=>{const el=$(sel);const top=el&&el.scrollTop;if(top)snap.scroll[sel]=top});
  const box=$('#ws-search');
  if(box&&box.value)snap.search={value:box.value,
    focused:typeof document!=='undefined'&&document.activeElement===box,
    start:box.selectionStart,end:box.selectionEnd};
  return snap;
}
function uiRestore(snap){
  if(!snap)return;
  Object.keys(snap.scroll).forEach(sel=>{const el=$(sel);if(el)el.scrollTop=snap.scroll[sel]});
  if(!snap.search)return;
  const box=$('#ws-search');
  if(!box)return;
  box.value=snap.search.value;
  applyInboxSearch(snap.search.value);
  if(snap.search.focused){box.focus&&box.focus();box.setSelectionRange&&box.setSelectionRange(snap.search.start,snap.search.end)}
}
function applyInboxSearch(term){
  const list=$('#conversation-list');
  if(!list||!list.querySelectorAll)return;
  const needle=String(term||'').toLowerCase();
  list.querySelectorAll('[data-conversation]').forEach(row=>{
    row.style.display=row.textContent.toLowerCase().includes(needle)?'':'none'});
}
/* Chọn hội thoại chỉ cập nhật hai panel bên phải và đánh dấu dòng đang chọn: danh sách bên trái
   không bị dựng lại nên giữ nguyên vị trí cuộn, bộ lọc và ô tìm kiếm. */
function renderConversationPanes(){
  if(route!=='/workspace')return false;
  if(!String(root.innerHTML||'').includes('id="conversation-card"'))return false;
  const list=$('#conversation-list'),card=$('#conversation-card'),ctx=$('#context-card');
  if(!list||!card||!ctx)return false;
  card.innerHTML=conversationCard();
  ctx.innerHTML=contextCard();
  if(list.querySelectorAll)list.querySelectorAll('[data-conversation]').forEach(row=>{
    if(row.classList&&row.classList.toggle){row.classList.toggle('is-selected',row.dataset.conversation===activeConversation);const c=source.conversations.find(c=>c.id===row.dataset.conversation);row.classList.toggle('is-unread',conversationUnread(c))}});
  return true;
}
function renderConversation(){if(!renderConversationPanes())render()}
function renderInboxList(){
  const list=$('#conversation-list');
  if(route!=='/workspace'||!list||!String(root.innerHTML||'').includes('id="conversation-list"'))return render();
  const top=list.scrollTop;
  list.innerHTML=conversationList();
  const box=$('#ws-search');
  if(box&&box.value)applyInboxSearch(box.value);
  list.scrollTop=top;
}
let lastCustomerChatId=null,customerScrollToEnd=false;
function render(){if(route==='/workspace/overview'||route==='/workspace/knowledge'){const destination=route==='/workspace/knowledge'?'/workspace/knowledge/documents':'/workspace';route=destination;if(isLocal()){if(location.hash!=='#'+destination)location.replace('#'+destination)}else{history.replaceState({},'',destination)}}applyPrefs();document.title=route.startsWith('/chat')?'Hỗ trợ khách hàng · SUDO CODE 2026':`${getActive().title} · SUDO CODE 2026`;if(vc.routeKey!==route)vcEnterRoute();if(route.startsWith('/chat/call/')){root.innerHTML=renderSoftphone();const t=root.querySelector('#vc-transcript');if(t)t.scrollTop=t.scrollHeight||0;return}if(route.startsWith('/chat')){if(cxRouteKey!==route&&!cx.loading)cxLoadRoute();const old=root.querySelector('.customer-card .chat-messages'),oldTop=old?.scrollTop||0,nearBottom=!old||old.scrollHeight-old.clientHeight-oldTop<80,same=lastCustomerChatId===(cx.data?.id||null);root.innerHTML=renderCustomer();const messages=root.querySelector('.customer-card .chat-messages');if(messages)messages.scrollTop=same&&!nearBottom&&!customerScrollToEnd?oldTop:messages.scrollHeight;customerScrollToEnd=false;lastCustomerChatId=cx.data?.id||null;return}maybeSync();let content=route==='/workspace/playground'?renderPlayground():route==='/workspace/queue'?renderQueue():route==='/workspace/calls'?renderV10Calls():route.startsWith('/workspace/calls/')?renderCallDetail():route==='/workspace/channels'?renderV11Channels():route==='/workspace/contacts'?renderV11Contacts():route==='/workspace/callbacks'?renderCallbacks():route==='/workspace/knowledge/documents'?renderV10Documents():route==='/workspace/skills'?renderV10Skills():route==='/workspace/learning'?renderV10Learning():route==='/workspace/recordings'?renderRecordings():route==='/workspace/settings'?renderSettings():renderWorkspace();const snap=uiSnapshot();root.innerHTML=shell(content)+(extra.command?v11RenderCommand():'');uiRestore(snap);if(extra.command){requestAnimationFrame(()=>$('#v11-command-query')?.focus())}if(route==='/workspace/playground'){$('#pg-message').setSelectionRange?.(pg.message.length,pg.message.length)} }
function syncPG(){let message=$('#pg-message');if(message)pg.message=message.value;let context=$('#pg-context');if(context)pg.context=context.value}
function downloadJSON(data,name){const blob=new Blob([JSON.stringify(data,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
function safeBase(){return apiBaseUrl()}
async function refreshData(silent,more){
  if(!demoMode&&!apiBaseUrl()){source.status='idle';source.lastError=null;render();if(!silent)toast('Vào Cài đặt để nhập địa chỉ API.');return}
  if(!demoMode&&!/^https?:\/\//i.test(apiBaseUrl())){if(!silent)toast('Địa chỉ API phải bắt đầu bằng http:// hoặc https://');return}
  if(more)source.loadingMore=true;else if(!silent){source.status='loading'}
  render();
  const q=['limit=50'].concat(serverFilter());
  if(more&&source.conversations.length)q.push('before_id='+encodeURIComponent(source.conversations[source.conversations.length-1].id));
  const [list,hand]=await Promise.all([api('/conversations?'+q.join('&')),api('/staff/handoffs?status='+source.queueStatus+'&limit=100')]);
  source.loadingMore=false;
  if(!list.ok){
    if(more){render();if(!silent)toast('Không tải thêm được: '+list.message);return}
    source.status='error';source.lastError=list.message;source.conversations=[];source.handoffs=[];
    render();if(!silent)toast('Không tải được dữ liệu: '+list.message);return;
  }
  const rows=(list.data&&list.data.conversations)||[];
  source.conversations=more?source.conversations.concat(rows):rows;
  source.hasMore=rows.length===50;
  source.handoffs=hand.ok?((hand.data&&hand.data.handoffs)||[]):[];
  source.queueError=hand.ok?null:hand.message;
  source.status='connected';source.lastError=null;source.lastChecked=new Date().toLocaleTimeString('vi-VN');
  render();
  if(!silent)toast(demoMode?'Đã tải '+source.conversations.length+' hội thoại mẫu.':'Đã tải '+source.conversations.length+' hội thoại từ máy chủ.');
}
/* Bộ lọc inbox được gửi lên máy chủ (owner_type / status / staff_id) thay vì lọc cục bộ. */
function serverFilter(){
  const q=[];
  if(currentFilter==='ai'){q.push('owner_type=agent','status=active')}
  else if(currentFilter==='queued'){q.push('owner_type=queue','status=active')}
  else if(currentFilter==='mine'){q.push('owner_type=staff','status=active');if(settings.staffId)q.push('staff_id='+encodeURIComponent(settings.staffId))}
  else if(currentFilter==='closed'){q.push('status=closed')}
  return q;
}
async function runPlayground(){
  syncPG();
  if(pg.mode==='live'){
    if(demoMode){toast('Chế độ dữ liệu mẫu chỉ hỗ trợ phân tích cục bộ.');return}
    const req=getPlaygroundRequest();
    if(req.error||pg.message.trim().length<5){toast(req.error||'Hãy nhập ít nhất 5 ký tự.');return}
    if(!pg.allowWrites){toast('Bật “Cho phép ghi vào máy chủ” trước khi chạy thật.');return}
    pg.busy=true;render();
    const ident=identifierPayload(pg.channel,pg.identifier);
    const created=await api('/conversations',{method:'POST',body:{channel:pg.channel,call_date:pg.callDate,identifiers:ident}});
    if(!created.ok){
      pg.busy=false;
      pgPush({runId:pg.history.length+1,timestamp:new Date().toLocaleTimeString('vi-VN'),kind:'live',valid:false,error:created.message,request:req});
      return;
    }
    const c=(created.data&&created.data.conversation)||created.data;
    const cid=newClientId();
    const sent=await api('/conversations/'+encodeURIComponent(c.id)+'/messages',{method:'POST',body:{client_message_id:cid,content:pg.message.trim()}});
    pg.busy=false;
    const receipt=sent.data&&sent.data.status?sent.data:null;
    pgPush({runId:pg.history.length+1,timestamp:new Date().toLocaleTimeString('vi-VN'),kind:'live',valid:!!receipt,
      conversation_id:c.id,client_message_id:cid,receipt,response:sent.data,request:req,
      error:receipt?null:(sent.message||'Không nhận được receipt từ máy chủ.')});
    refreshData(true);
    return;
  }
  pgPush(analyzeInput());
}
function onClick(ev){let nav=ev.target.closest('[data-nav]');if(nav){ev.preventDefault();go(nav.dataset.nav);return}let group=ev.target.closest('[data-inbox-group]');if(group){const key=group.dataset.inboxGroup;if(collapsedGroups.has(key))collapsedGroups.delete(key);else collapsedGroups.add(key);const panel=group.parentElement,list=$('#conversation-list'),sessions=panel?.querySelector('.inbox-group-sessions'),summary=panel?.querySelector('.inbox-group-collapsed');if(sessions&&summary){const open=!collapsedGroups.has(key),top=list.scrollTop;panel.classList.toggle('is-open',open);group.setAttribute('aria-expanded',String(open));sessions.hidden=!open;summary.hidden=open;list.scrollTop=top}else renderInboxList();return}let v10Act=ev.target.closest('[data-v10-action]');if(v10Act){handleV10Click(v10Act);return}let f=ev.target.closest('[data-filter]');if(f){currentFilter=f.dataset.filter;source.hasMore=false;refreshData(true);render();return}let convo=ev.target.closest('[data-conversation]');if(convo){openConversation(convo.dataset.conversation);return}let context=ev.target.closest('[data-context-tab]');if(context){ctxTab=context.dataset.contextTab;render();return}let sample=ev.target.closest('[data-template]');if(sample){syncPG();let t=templates.find(x=>x.id===sample.dataset.template);pg.message=t.message;pg.identity=t.identity;pg.goal=t.goal;render();toast('Đã điền mẫu trong Playground.');return}let toggle=ev.target.closest('[data-pg-toggle]');if(toggle){syncPG();pg[toggle.dataset.pgToggle]=!pg[toggle.dataset.pgToggle];toggle.classList.toggle('on');toggle.setAttribute('aria-checked',String(pg[toggle.dataset.pgToggle]));return}let pgT=ev.target.closest('[data-pg-tab]');if(pgT){syncPG();pg.tab=pgT.dataset.pgTab;$('.pg-panel:nth-of-type(1)')&&void(0);render();return}let insT=ev.target.closest('[data-inspector-tab]');if(insT){syncPG();pg.inspectorTab=insT.dataset.inspectorTab;render();return}let hist=ev.target.closest('[data-pg-history]');if(hist){syncPG();let found=pg.history.find(x=>x.runId===Number(hist.dataset.pgHistory));if(found){pg.last=found;pg.tab='result';render()}return}let act=ev.target.closest('[data-action]');if(!act)return;switch(act.dataset.action){case 'menu':sidebarOpen=true;render();break;case 'close-menu':sidebarOpen=false;render();break;case 'refresh':refreshData();break;case 'reset-prefs':Object.assign(settings,{theme:'light',density:'standard',corners:'medium'});saveSettings();render();toast('Đã khôi phục giao diện mặc định.');break;case 'save-api':{settings.apiBase=$('#api-url').value.trim();const sid=$('#staff-id');if(sid){const v=sid.value.trim();if(/\s/.test(v)){toast('Mã nhân viên không được chứa khoảng trắng.');break}settings.staffId=v}saveSettings();refreshData();break}case 'pg-run':runPlayground();break;case 'pg-clear':pg.last=null;pg.history=[];pg.tab='result';pg.inspectorTab='json';render();break;case 'pg-copy':{let val=JSON.stringify(pg.last||getPlaygroundRequest(),null,2);(navigator.clipboard?.writeText(val)||Promise.reject()).then(()=>toast('Đã sao chép JSON.')).catch(()=>toast('Trình duyệt không hỗ trợ sao chép tại địa chỉ này.'));break}case 'pg-download':downloadJSON(pg.last||getPlaygroundRequest(),'sudo-playground-inspection.json');break;}}
root.addEventListener('click',onClick);
root.addEventListener('input',ev=>{if(ev.target.id==='pg-message'){pg.message=ev.target.value;let n=ev.target.parentElement.querySelector('small');if(n)n.textContent=pg.message.length+' ký tự · Không nên nhập thông tin cá nhân thật.'}if(ev.target.id==='pg-context')pg.context=ev.target.value;if(ev.target.id==='ws-search'){applyInboxSearch(ev.target.value)}if(ev.target.id==='audio-upload'){let f=ev.target.files?.[0];let x=$('#audio-preview');if(x)x.textContent=f?`${f.name} · ${(f.size/1048576).toFixed(2)} MiB — Chưa gửi lên server.`:'Chưa chọn tệp.'}});
root.addEventListener('change',ev=>{let k=ev.target.dataset.pgField;if(k)pg[k]=ev.target.value;if(ev.target.dataset.setting){settings[ev.target.dataset.setting]=ev.target.value;saveSettings();applyPrefs()}});
window.addEventListener('keydown',ev=>{if((ev.ctrlKey||ev.metaKey)&&ev.key==='Enter'&&route==='/workspace/playground'){ev.preventDefault();runPlayground()}});
let drag=null;root.addEventListener('pointerdown',ev=>{let splitter=ev.target.closest('[data-split]');if(!splitter||innerWidth<760)return;let kind=splitter.dataset.split;let grid=splitter.parentElement;drag={kind,startX:ev.clientX,containerW:grid.getBoundingClientRect().width,left:parseFloat(getComputedStyle(document.documentElement).getPropertyValue(kind.startsWith('pg')?'--pg-input':'--list-col'))||350,right:parseFloat(getComputedStyle(document.documentElement).getPropertyValue(kind.startsWith('pg')?'--pg-inspector':'--context-col'))||320};splitter.classList.add('dragging');ev.preventDefault()});window.addEventListener('pointermove',ev=>{if(!drag)return;let dx=ev.clientX-drag.startX,style=document.documentElement.style;let isPg=drag.kind.startsWith('pg');if(drag.kind.endsWith('left')){style.setProperty(isPg?'--pg-input':'--list-col',Math.max(isPg?270:230,Math.min(drag.left+dx,Math.min(isPg?530:460,drag.containerW*.44)))+'px')}else{style.setProperty(isPg?'--pg-inspector':'--context-col',Math.max(240,Math.min(drag.right-dx,Math.min(500,drag.containerW*.42)))+'px')}});window.addEventListener('pointerup',()=>{if(drag){drag=null;document.querySelectorAll('.splitter.dragging').forEach(x=>x.classList.remove('dragging'))}});

root.addEventListener('click',ev=>{
  let c=ev.target.closest('[data-v10-learning]');if(c){ops.learningTab=c.dataset.v10Learning;render();return}
  let d=ev.target.closest('[data-v10-view]');if(d){let [k,v]=d.dataset.v10View.split(':');if(k==='doc')ops.preview=v;else ops.skillPreview=v;render();return}
});
root.addEventListener('input',ev=>{
  if(ev.target.id==='cb-search'){cb.search=ev.target.value;const first=cbFiltered()[0];if(first&&!cbFiltered().some(c=>c.id===cb.selected))cb.selected=first.id;cbPaint();return}
  const cbField={'cb-f-name':'name','cb-f-phone':'phone','cb-f-date':'date','cb-f-time':'time','cb-f-note':'note'}[ev.target.id];
  if(cbField&&cb.form){cb.form[cbField]=ev.target.value;cb.form.error=null;const box=document.querySelector('#cb-preview');if(box)box.innerHTML=cbPreviewHtml();return}
  for (let [id,k,key] of [['rag-title','doc','title'],['rag-content','doc','content'],['skill-title','skill','title'],['skill-content','skill','content']]) if(ev.target.id===id){if((k==='doc'&&!policyEditing)||(k==='skill'&&!skillEditing))return;ops[k][key]=ev.target.value;ops[k].savedAt=null;return}
});
window.addEventListener('keydown',ev=>{
});


root.addEventListener('click',ev=>{
 const el=ev.target.closest('[data-v11-action]');if(!el)return;
 const action=el.dataset.v11Action;
 if(action==='command'){extra.command=true;extra.commandQuery='';render();return}
 if(action==='command-close'){if(ev.target!==el&&ev.target.closest('.v11-command-dialog'))return;extra.command=false;render();return}
 if(action==='command-go'){extra.command=false;extra.commandQuery='';go(el.dataset.path);return}
 if(action==='draft-upload'){const f=document.createElement('input');f.type='file';f.multiple=true;f.accept='.md,.txt,.markdown';f.onchange=async()=>{let files=[...(f.files||[])].slice(0,12);let saved=0;for(let file of files){if(file.size>1024*1024||!/\.(md|markdown|txt)$/i.test(file.name))continue;const data=await file.text();if(data.includes('\u0000'))continue;extra.drafts.push({title:file.name,content:data});saved++}render();toast(`Đã nhập ${saved} bản nháp vào phiên trình duyệt; chưa lưu lên RAG.`)};f.click();return}
 if(action==='draft-open'){let i=Number(el.dataset.index),d=extra.drafts[i];if(!d)return;ops.doc.title=d.title;ops.doc.content=d.content;ops.doc.savedAt=null;saveOpsDraft();go('/workspace/knowledge/documents');return}
 if(action==='feedback-export'){if(!extra.feedbackText.trim()){toast('Hãy nhập nội dung phản hồi trước khi xuất.');return}downloadJSON({type:'staff_feedback_draft',category:extra.feedbackCategory,issue:extra.feedbackText.trim(),suggestion:extra.feedbackSuggestion.trim(),source:'browser_draft',submitted:false},'sudo-feedback-draft.json');toast('Đã xuất nháp phản hồi. Chưa gửi lên backend.');return}
});
root.addEventListener('input',ev=>{
 if(ev.target.id==='v11-command-query'){extra.commandQuery=ev.target.value;const list=$('.v11-command-results');if(list){list.innerHTML=ROUTES.filter(r=>`${r.title} ${r.label} ${r.sub}`.toLowerCase().includes(extra.commandQuery.toLowerCase())).map(r=>`<button data-v11-action="command-go" data-path="${r.path}">${ic(r.icon,18)}<span><b>${esc(r.label)}</b><small>${esc(r.sub)}</small></span>${ic('arrow',15)}</button>`).join('')||'<div class="v11-command-empty">Không tìm thấy chức năng phù hợp</div>'}return}
 if(ev.target.id==='v11-channel-search'){extra.channelSearch=ev.target.value;const q=extra.channelSearch.toLowerCase();$('.v11-table tbody')?.querySelectorAll('tr').forEach(r=>r.hidden=!r.textContent.toLowerCase().includes(q));return}
 if(ev.target.id==='v11-contact-search'){extra.contactSearch=ev.target.value;const q=extra.contactSearch.toLowerCase();$('.v11-table tbody')?.querySelectorAll('tr').forEach(r=>r.hidden=!r.textContent.toLowerCase().includes(q));return}
 if(ev.target.id==='v11-feedback-text'){extra.feedbackText=ev.target.value;return}
 if(ev.target.id==='v11-feedback-suggestion'){extra.feedbackSuggestion=ev.target.value;return}
});
root.addEventListener('change',ev=>{if(ev.target.id==='v11-feedback-category')extra.feedbackCategory=ev.target.value;if(ev.target.id==='v11-inbox-channel'){extra.inboxChannel=ev.target.value;const list=$('#conversation-list');if(list)list.innerHTML=conversationList()}});
window.addEventListener('keydown',ev=>{
 if((ev.ctrlKey||ev.metaKey)&&ev.key.toLowerCase()==='k'&&!route.startsWith('/chat')){ev.preventDefault();extra.command=true;extra.commandQuery='';render();return}
 if(ev.key==='Escape'&&extra.command){ev.preventDefault();extra.command=false;render()}
 if(ev.key==='Enter'&&extra.command){const first=$('.v11-command-results [data-v11-action="command-go"]');if(first){ev.preventDefault();extra.command=false;go(first.dataset.path)}}
});


/* ═══════════════ Thành phần hiển thị dùng chung ═══════════════ */
function msgRow(m,space){
  const self=space==='customer'?m.sender_type==='customer':(m.sender_type==='agent'||m.sender_type==='staff');
  const who=m.sender_type==='agent'?'Trợ lý AI':m.sender_type==='staff'?'Nhân viên':m.sender_type==='system'?'Hệ thống':'Khách hàng';
  return `<div class="msg-row ${self?'self':''}">
    <div class="bubble-label">${esc(who)} · ${esc(hhmm(m.created_at))}${m.pending?' · đang gửi':''}${m.streaming?' · đang trả lời':''}</div>
    <div class="bubble ${self?'user':''} ${m.sender_type==='system'?'system':''}">${esc(m.content)}</div></div>`;
}
function factLabel(key){
  const map={room_area_m2:'Diện tích phòng',budget_vnd:'Ngân sách',has_children:'Có trẻ nhỏ',has_pet:'Có thú cưng',
    preferred_channel:'Kênh ưa dùng',address:'Địa chỉ',need_scope:'Nhu cầu',product_advised:'Sản phẩm đã tư vấn',
    product_interest:'Sản phẩm khách quan tâm',honorific:'Cách xưng hô',
    price_quoted_vnd:'Giá đã báo',promo_applied:'Ưu đãi đã áp',order_intent:'Ý định mua',delivery_area:'Khu vực giao hàng'};
  return map[key]||String(key).replace(/_/g,' ');
}
function factValue(key,value){
  if(typeof value==='boolean')return value?'Có':'Không';
  if(/_vnd$/.test(key)&&Number.isFinite(Number(value)))return vvnd(Number(value));
  if(/_m2$/.test(key)&&Number.isFinite(Number(value)))return Number(value)+' m²';
  if(value==null||value==='')return '—';
  return typeof value==='object'?JSON.stringify(value):String(value);
}
const POLARITY={assert:'khách xác nhận',retract:'khách đã bỏ',inquire:'khách đang hỏi'};
function audioResult(res){
  const t=res.timing||{},asr=res.asr||{},per=res.perception||{},turns=res.turns||[];
  const sec=v=>Number.isFinite(v)?v.toFixed(1)+'s':'—';
  const speakers=new Set();
  (res.segments||[]).concat(turns).forEach(x=>{if(x.speaker_id&&x.speaker_id!=='unknown')speakers.add(x.speaker_id)});
  const tabs=[['transcript','Lời thoại'],['turns','Lượt nói'],['entities','Trích xuất'],['unsure','Điểm chưa rõ']];
  const body={
    transcript:`<div style="line-height:1.75;white-space:pre-wrap">${esc(res.text||'')}</div>
      ${res.normalized_text&&res.normalized_text!==res.text?`<div class="ops-subhead" style="margin-top:12px">SAU CHUẨN HOÁ</div><div style="line-height:1.75;white-space:pre-wrap">${esc(res.normalized_text)}</div>`:''}
      ${inlineNotice('Mã người nói không xác định ai là khách, ai là nhân viên.','warning')}`,
    turns:turns.length?turns.map(x=>`<div class="ops-status-row" style="align-items:flex-start"><span>${esc(x.speaker_id||'?')} · ${esc(x.role||'unknown')}</span>
      <b style="max-width:62%;text-align:right;font-weight:500">${esc(x.text||'')}</b></div>`).join('')+inlineNotice('Vai trò chưa xác minh giữ nguyên là unknown; không suy ra từ thứ tự nói.','warning')
      :inlineNotice('Không có lượt nói nào.'),
    entities:`${per.intent?`<div class="ops-status-row"><span>Ý định</span><b>${esc(per.intent)}</b></div>`:''}
      ${(per.entities||[]).length?per.entities.map(e=>`<div class="ops-status-row" style="align-items:flex-start"><span>${esc(e.name||e.type||'')}${e.polarity&&e.polarity!=='assert'?`<br><span class="tiny muted">${esc(POLARITY[e.polarity]||e.polarity)}</span>`:''}</span>
        <b style="max-width:62%;text-align:right">${esc(typeof e.value==='object'?JSON.stringify(e.value):e.value)}${e.source_text?`<br><span class="tiny muted" style="font-weight:400">“${esc(e.source_text)}”</span>`:''}</b></div>`).join('')
        :inlineNotice('Không trích xuất được thông tin nào.')}`,
    unsure:(per.uncertainties||[]).length?per.uncertainties.map(u=>`<div class="ops-status-row"><span>${ic('alert',14)}</span><b style="max-width:80%;text-align:right;font-weight:500">${esc(u)}</b></div>`).join('')
      :inlineNotice('Không có điểm nào cần làm rõ.')
  }[audio.tab];
  return `<div class="panel-body stack">
    <div class="ops-status-row"><span>Thời lượng</span><b>${sec(asr.duration_seconds)} · ${esc(asr.language||'')}</b></div>
    <div class="ops-status-row"><span>Nhận dạng</span><b>${sec(t.asr_seconds)} · ${esc(asr.model||'')}</b></div>
    <div class="ops-status-row"><span>Tách người nói</span><b>${sec(t.diarization_seconds)} · ${speakers.size||'?'} người · ${turns.length} lượt</b></div>
    <div class="ops-status-row"><span>Tổng thời gian</span><b>${sec(t.total_seconds)}</b></div>
    <div class="ops-tabs scroll-tabs">${tabs.map(x=>`<button class="ops-tab ${audio.tab===x[0]?'selected':''}" data-app-action="audio-tab" data-value="${x[0]}">${x[1]}</button>`).join('')}</div>
    <div>${body}</div></div>`;
}
/* ═══════════════ Bản đồ kiến trúc hệ thống ═══════════════ */
const PG_PIPELINE=[
  {key:'middleware',name:'SafetyMiddleware',where:'api/middleware.py',icon:'shield',note:'Giới hạn body 64 KiB (+20 MiB cho audio), gắn Cache-Control: no-store, tắt access log.'},
  {key:'chat',name:'ChatService · begin_message',where:'chat/service.py',icon:'inbox',note:'Ghi tin khách và phát receipt. UNIQUE(conversation_id, client_message_id) chặn tin trùng.'},
  {key:'input_guard',name:'Input Guard · PII vault',where:'guardrails/',icon:'shield',note:'Kiểm tra admission và thay số điện thoại / email bằng token trước khi vào mô hình.'},
  {key:'perception',name:'Perception',where:'perception/',icon:'search',note:'Rút ý định và thực thể từ lượt nói của khách.'},
  {key:'working',name:'working',where:'agent/nodes/working.py',icon:'panel',note:'Dựng slot và giỏ hàng cho lượt hiện tại.'},
  {key:'orchestrator',name:'orchestrator',where:'agent/nodes/orchestrator.py',icon:'route',note:'Mô hình chọn nhánh bằng native tool call, lặp tới recursion_limit.'},
  {key:'identity',name:'identity',where:'agent/nodes/identity.py',icon:'user',note:'crm_get_customer và recall hồ sơ. Khớp nhiều khách thì không công bố hồ sơ nào.'},
  {key:'memory',name:'Memory recall',where:'memory/',icon:'brain',note:'Chỉ đọc khi identity_status = resolved; trả hồ sơ, lịch sử và giá đã báo.'},
  {key:'retrieval',name:'retrieval → brief',where:'agent/nodes/retrieval.py · brief.py',icon:'file',note:'policy_search trên chỉ mục RAG rồi nén theo ngân sách token.'},
  {key:'tool',name:'tool · Action Guard',where:'agent/nodes/tool.py',icon:'code',note:'Chặn đặt đơn khi chưa báo giá, kiểm chủ sở hữu đơn, áp deadline.'},
  {key:'observe',name:'quote → observe · Result Guard',where:'agent/nodes/observe.py',icon:'eye',note:'Che dữ liệu CRM trong kết quả tool trước khi đưa lại cho mô hình.'},
  {key:'handoff',name:'handoff_transfer',where:'agent/handoff_rules.py · nodes/tool.py',icon:'queue',note:'Đủ 9 trường brief mới gửi; thành công thì phiên vào hàng chờ.'},
  {key:'respond',name:'respond · Output Guard',where:'agent/nodes/respond.py',icon:'message',note:'Kiểm chứng cứ rồi hoàn nguyên token PII về giá trị thật.'},
  {key:'remember',name:'_remember(turn)',where:'agent/memory.py',icon:'clock',note:'Ghi nhớ sau khi câu trả lời đã qua kiểm, chạy ngoài ngân sách 120 giây.'}
];
const PG_LAYERS=[
  ['Giao diện','Trang này · CLI · bộ đánh giá offline','layout'],
  ['HTTP','api/ · 4 router · SafetyMiddleware · 1 worker · không có lớp xác thực','shield'],
  ['Vận hành','chat/ — chỉ FastAPI dùng; coordinator giữ owner_type','inbox'],
  ['Agent','AgentRuntime + LangGraph 11 node + 4 guardrail','route'],
  ['Năng lực','memory · rag · tools · skills · catalog · llm · improvement','panel'],
  ['Ngoài tiến trình','commerce MCP (10 tool) · rag MCP · memory MCP (harness không dùng)','code'],
  ['Lưu trữ','chat.sqlite3 · memory.sqlite3 · improvement.sqlite3 · chỉ mục RAG','folder'],
  ['Bên ngoài','LiteLLM: OpenAI → Gemini · Mem0 (tuỳ chọn) · faster-whisper + sherpa-onnx','link']
];
function pgArchitecture(path){
  const inPath=path?new Set(path):null;
  return `<div class="stack">
    <div><div class="eyebrow" style="margin-bottom:8px">CÁC TẦNG CỦA HỆ THỐNG</div>
      ${PG_LAYERS.map(([name,desc,icon])=>`<div class="flow-step"><div class="flow-dot">${ic(icon,14)}</div><div><strong>${esc(name)}</strong><small>${esc(desc)}</small></div></div>`).join('')}</div>
    <div><div class="eyebrow" style="margin-bottom:8px">MỘT LƯỢT CHẠY QUA ĐÂU${inPath?' · tô đậm là lượt gần nhất':''}</div>
      <div class="samples">${PG_PIPELINE.map(s=>`<span class="sample" style="cursor:default;${inPath?(inPath.has(s.key)?'border-color:var(--accent);color:var(--accent)':'opacity:.45'):''}">${esc(s.name)}</span>`).join('')}</div></div>
    <div><div class="eyebrow" style="margin-bottom:8px">RANH GIỚI ĐƯỢC MÃ NGUỒN BẢO VỆ</div>
      <div class="mini-stat"><span>chat/ chỉ FastAPI dùng</span><strong>Agent và bộ đánh giá không import ngược</strong></div>
      <div class="mini-stat"><span>Phiên do chat quản lý</span><strong>POST /agent/message trả 409</strong></div>
      <div class="mini-stat"><span>commerce MCP</span><strong>Không kiểm chủ sở hữu phía máy chủ</strong></div>
      <div class="mini-stat"><span>memory MCP</span><strong>Không xác thực caller</strong></div>
      <div class="mini-stat"><span>Bộ nhớ nhân viên đọc</span><strong>Chỉ khi identity_status = resolved</strong></div>
      <div class="mini-stat"><span>Xác thực người dùng</span><strong>Chưa có — cần proxy bảo vệ</strong></div></div>
    <div><div class="eyebrow" style="margin-bottom:8px">RÀNG BUỘC KHI VẬN HÀNH</div>
      <div class="mini-stat"><span>Worker</span><strong>1</strong></div>
      <div class="mini-stat"><span>Ngân sách một lượt</span><strong>120 giây</strong></div>
      <div class="mini-stat"><span>Body JSON / upload</span><strong>64 KiB / 20 MiB</strong></div>
      <div class="mini-stat"><span>Nội dung tin</span><strong>1 – 16.000 ký tự</strong></div>
      <div class="mini-stat"><span>Checkpoint hội thoại</span><strong>Trong RAM, mất khi khởi động lại</strong></div>
      <div class="mini-stat"><span>Phương thức HTTP</span><strong>Chỉ GET và POST</strong></div></div></div>`;
}
function pgPush(run){
  pg.last=run;pg.history.push(run);pg.history=pg.history.slice(-15);
  if(!run.valid)pg.tab='result';
  pg.inspectorTab='json';render();
}
/* Tự làm mới danh sách khi mở lại các trang đọc dữ liệu (tối đa 15 giây một lần) */
let lastSync=0;
const DATA_ROUTES=['/workspace','/workspace/queue','/workspace/calls','/workspace/channels','/workspace/contacts'];
function maybeSync(){
  if(DATA_ROUTES.indexOf(route)<0)return;
  if(!apiBaseUrl()||source.status==='loading')return;
  const t=Date.now();
  if(t-lastSync<15000)return;
  lastSync=t;refreshData(true);
}
/* ═══════════════ Hành động bổ sung ═══════════════ */
root.addEventListener('click',ev=>{
  const el=ev.target.closest('[data-app-action]');
  if(!el)return;
  const act=el.dataset.appAction,val=el.dataset.value;
  if(act==='accept'){acceptHandoff(el.dataset.handoff,el.dataset.cid);return}
  if(act==='open-conv'){const id=el.dataset.cid;if(id){go('/workspace');openConversation(id)}return}
  if(act==='staff-send'){sendStaffMessage();return}
  if(act==='close-conv'){closeConversation();return}
  if(act==='audio-run'){runAudio();return}
  if(act==='audio-tab'){audio.tab=val;render();return}
  if(act==='load-more'){refreshData(true,true);return}
  if(act==='queue-status'){source.queueStatus=val;source.handoffDetail=null;refreshData(true);return}
  if(act==='handoff-detail'){loadHandoff(el.dataset.handoff);return}
  if(act==='c5-filter'){ops.c5.filter=val;ops.c5.selected=null;ops.c5.detail=null;opsLoadC5();return}
  if(act==='c5-select'){loadProposal(el.dataset.pid);return}
  if(act==='c5-export'){
    const sel=ops.c5.detail;
    if(sel){downloadJSON(sel,'improvement-proposal.json');toast('Đã xuất đề xuất ra tệp JSON.')}
    return;
  }
  if(act==='c5-review'){reviewProposal(val);return}
  if(act==='cx-open'){cxOpen();return}
  if(act==='cx-send'){cxSend();return}
  if(act==='cx-retry'){cxRetry();return}
  if(act==='cx-close'){cxClose();return}
  if(act.startsWith('cb-')){cbAct(act,el);return}
  if(act==='vc-call'){vcStart();return}
  if(act==='vc-say'){vcSay();return}
  if(act==='vc-hangup'){vcHangup();return}
  if(act==='vc-takeover'){vcsTakeover();return}
  if(act==='vc-staff-say'){vcsSay(false);return}
  if(act==='vc-staff-force'){vcsSay(true);return}
  if(act==='vc-staff-edit'){vcs.held=null;vcsPaint();return}
  if(act==='vc-staff-mic'){vcsMicToggle();return}
  if(act==='vc-mic'){vcaUseMic();return}
  if(act==='vc-mute'){vcaToggleMute();return}
  if(act==='vc-file'){const input=document.querySelector('#vc-file');if(input)input.click();return}
  if(act==='vc-back'){go('/chat');return}
  if(act==='cx-new'){stopStream();cx.data=null;cx.convId=null;cx.messages=[];cx.pending=null;cx.error=null;cxSave();go('/chat');return}
});
root.addEventListener('input',ev=>{
  const k=ev.target.dataset.appInput;
  if(k==='audio-date'){audio.date=ev.target.value;return}
  if(k==='audio-id'){audio.recId=ev.target.value.replace(/\s+/g,'');return}
  if(k==='pg-date'){pg.callDate=ev.target.value;return}
  if(k==='pg-ident'){pg.identifier=ev.target.value;return}
  if(k==='cx-ident'){cx.identifier=ev.target.value;return}
  if(k==='c5-reviewer'){ops.c5.reviewer=ev.target.value.slice(0,80);return}
  if(k==='c5-reason'){
    ops.c5.reason=ev.target.value.slice(0,1000);
    document.querySelectorAll('[data-app-action="c5-review"]').forEach(b=>{b.disabled=!ops.c5.reason.trim()});
    return;
  }
  if(ev.target.id==='staff-input'){conv.draft=ev.target.value;return}
  if(ev.target.id==='cx-input'){cx.draft=ev.target.value;return}
  if(ev.target.id==='vc-staff-input'){vcs.draft=ev.target.value;return}
  if(ev.target.id==='vc-file'){const f=ev.target.files&&ev.target.files[0];if(f)vcaPlayFile(f);ev.target.value='';return}
  if(ev.target.id==='audio-upload'){
    if(audio.running)return;
    const f=ev.target.files&&ev.target.files[0];
    audio.file=f||null;audio.result=null;audio.phase='idle';audio.fileName='';audio.progress=0;
    audio.error=f&&f.size>20*1048576?'Tệp vượt giới hạn 20 MiB — chặn tại trình duyệt, không gửi lên máy chủ.':null;
    render();return;
  }
});
root.addEventListener('change',ev=>{
  const k=ev.target.dataset.appChange;
  if(k==='audio-channel'){audio.channel=ev.target.value;return}
  if(k==='cb-type'){cb.type=ev.target.value;cb.selected=null;cb.form=null;const first=cbFiltered()[0];if(first)cb.selected=first.id;cbPaint();return}
  if(k==='cx-channel'){cx.channel=ev.target.value;render();return}
  if(k==='close-confirm'){conv.closeConfirm=ev.target.checked;render();return}
});
root.addEventListener('keydown',ev=>{
  if(ev.key!=='Enter'||ev.shiftKey)return;
  if(ev.target.id==='cx-input'){ev.preventDefault();cxSend()}
  if(ev.target.id==='vc-input'){ev.preventDefault();vcSay()}
  if(ev.target.id==='staff-input'&&(ev.ctrlKey||ev.metaKey)){ev.preventDefault();sendStaffMessage()}
});
function proposalDetail(sel){
  const d=sel.draft&&typeof sel.draft==='object'?sel.draft:{};
  const line=(label,value)=>value?`<div style="margin-bottom:10px"><div class="ops-subhead">${label}</div><p>${esc(value)}</p></div>`:'';
  const list=(label,items)=>(items&&items.length)?`<div style="margin-bottom:10px"><div class="ops-subhead">${label}</div>
    ${items.map(x=>`<div class="ops-md-li">• ${esc(typeof x==='object'?(x.text||x.content||JSON.stringify(x)):x)}</div>`).join('')}</div>`:'';
  const turns=(d.example_interaction||[]).map(x=>`<div class="ops-status-row" style="align-items:flex-start">
    <span>${esc(x.role||x.speaker||'')}</span><b style="max-width:70%;text-align:right;font-weight:500">${esc(x.text||x.content||'')}</b></div>`).join('');
  return `${line('Ý định',sel.intent)}${line('Tình huống',sel.situation)}${line('Lý do đề xuất',sel.rationale)}
    ${line('Mẫu lời khách',d.customer_utterance_pattern)}${line('Mẫu phản hồi của trợ lý',d.agent_response_pattern)}
    ${list('Chiến lược',d.strategy)}${list('Giới hạn an toàn',d.guardrails)}
    ${line('Vì sao hiệu quả',d.why_it_worked)}
    ${turns?`<div style="margin-bottom:10px"><div class="ops-subhead">Hội thoại ví dụ${d.interaction_is_paraphrase?' (đã diễn đạt lại)':''}</div>${turns}</div>`:''}
    ${(sel.feedback||[]).length?`<div style="margin-bottom:10px"><div class="ops-subhead">Phản hồi nguồn</div>
      ${sel.feedback.map(f=>`<div class="ops-status-row"><span>${esc(f.signal_name||'')} = ${esc(f.signal_value||'')}</span><b class="mono">${esc(f.run_id||'')}</b></div>`).join('')}</div>`:''}
    ${(sel.review_decisions||[]).length?`<div style="margin-bottom:10px"><div class="ops-subhead">Lịch sử duyệt</div>
      ${sel.review_decisions.map(r=>`<div class="ops-status-row" style="align-items:flex-start"><span>${esc(r.decision)} · ${esc(r.reviewer_id)}</span>
      <b style="max-width:62%;text-align:right;font-weight:500">${esc(r.reason||'')}</b></div>`).join('')}</div>`:''}
    <div class="ops-status-row"><span>Trạng thái</span><b>${esc(sel.status||'pending')}</b></div>
    <div class="ops-status-row"><span>Mã nội dung</span><b class="mono">${esc((sel.content_hash||'').slice(0,16)||'—')}</b></div>`;
}
async function loadProposal(id){
  if(ops.c5.selected===id&&ops.c5.detail){ops.c5.selected=null;ops.c5.detail=null;render();return}
  ops.c5.selected=id;ops.c5.detail=null;ops.c5.reason='';render();
  const res=await api('/improvement/proposals/'+encodeURIComponent(id));
  if(!res.ok){ops.c5.error=res.message;render();return}
  ops.c5.detail=(res.data&&res.data.proposal)||res.data;
  ops.c5.error=null;render();
}
async function loadHandoff(id){
  if(source.handoffDetail&&source.handoffDetail.id===id){source.handoffDetail=null;render();return}
  const res=await api('/staff/handoffs/'+encodeURIComponent(id));
  if(!res.ok){toast(res.message);return}
  source.handoffDetail=(res.data&&res.data.handoff)||res.data;render();
}
async function reviewProposal(decision){
  const id=ops.c5.selected;
  if(!id||!(ops.c5.reason||'').trim())return;
  const res=await api('/improvement/proposals/'+encodeURIComponent(id)+'/review',
    {method:'POST',body:{decision,reviewer_id:ops.c5.reviewer||'unknown',reason:ops.c5.reason.trim()}});
  if(!res.ok){toast(res.message);opsLoadC5();return}
  ops.c5.reason='';
  ops.c5.detail=(res.data&&res.data.proposal)||ops.c5.detail;
  toast(decision==='approve'?'Đã duyệt đề xuất.':'Đã từ chối đề xuất.');
  opsLoadC5();
}

route=getPath();render();
if(demoMode||apiBaseUrl())refreshData(true);
})();
