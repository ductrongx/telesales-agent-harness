(() => {
'use strict';
const $ = (q, r=document) => r.querySelector(q);
const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
// Facebook and Zalo marks from Simple Icons.
const iconPaths={
'facebook':'<path fill="currentColor" stroke="none" d="M9.101 23.691v-7.98H6.627v-3.667h2.474v-1.58c0-4.085 1.848-5.978 5.858-5.978.401 0 .955.042 1.468.103a8.68 8.68 0 0 1 1.141.195v3.325a8.623 8.623 0 0 0-.653-.036 26.805 26.805 0 0 0-.733-.009c-.707 0-1.259.096-1.675.309a1.686 1.686 0 0 0-.679.622c-.258.42-.374.995-.374 1.752v1.297h3.919l-.386 2.103-.287 1.564h-3.246v8.245C19.396 23.238 24 18.179 24 12.044c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.628 3.874 10.35 9.101 11.647Z"/>',
'zalo':'<path fill="currentColor" stroke="none" d="M12.49 10.2722v-.4496h1.3467v6.3218h-.7704a.576.576 0 01-.5763-.5729l-.0006.0005a3.273 3.273 0 01-1.9372.6321c-1.8138 0-3.2844-1.4697-3.2844-3.2823 0-1.8125 1.4706-3.2822 3.2844-3.2822a3.273 3.273 0 011.9372.6321l.0006.0005zM6.9188 7.7896v.205c0 .3823-.051.6944-.2995 1.0605l-.03.0343c-.0542.0615-.1815.206-.2421.2843L2.024 14.8h4.8948v.7682a.5764.5764 0 01-.5767.5761H0v-.3622c0-.4436.1102-.6414.2495-.8476L4.8582 9.23H.1922V7.7896h6.7266zm8.5513 8.3548a.4805.4805 0 01-.4803-.4798v-7.875h1.4416v8.3548H15.47zM20.6934 9.6C22.52 9.6 24 11.0807 24 12.9044c0 1.8252-1.4801 3.306-3.3066 3.306-1.8264 0-3.3066-1.4808-3.3066-3.306 0-1.8237 1.4802-3.3044 3.3066-3.3044zm-10.1412 5.253c1.0675 0 1.9324-.8645 1.9324-1.9312 0-1.065-.865-1.9295-1.9324-1.9295s-1.9324.8644-1.9324 1.9295c0 1.0667.865 1.9312 1.9324 1.9312zm10.1412-.0033c1.0737 0 1.945-.8707 1.945-1.9453 0-1.073-.8713-1.9436-1.945-1.9436-1.0753 0-1.945.8706-1.945 1.9436 0 1.0746.8697 1.9453 1.945 1.9453z"/>',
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
const ic=(n,size=17)=>`<svg width="${size}" height="${size}" viewBox="${n==='zalo'?'0 5 24 14':'0 0 24 24'}" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${iconPaths[n]||iconPaths.help}</svg>`;
const root=$('#app'),toastEl=$('#toast');
function safelyGet(k,fallback){try{let v=JSON.parse(localStorage.getItem(k));return v??fallback}catch{return fallback}}
const settings={theme:'light',density:'standard',corners:'medium',apiBase:'',staffId:'',...safelyGet('sudo.product.ui.v1',{})};
const demoMode=new URLSearchParams(location.search).get('demo')==='1';
document.body.dataset.demo=demoMode?'true':'false';
if(demoMode)settings.staffId='reviewer';
const pg={message:'',channel:'hotline',identity:'unresolved',memory:true,handoff:true,goal:'consultation',context:'{}',tab:'result',inspectorTab:'json',last:null,history:[],mode:'preview',busy:false,callDate:new Date().toISOString().slice(0,10),identifier:'',allowWrites:false};
const source={status:'idle',conversations:[],handoffs:[],lastError:null,lastChecked:null,
  hasMore:false,loadingMore:false,queueStatus:'queued',queueError:null,handoffDetail:null,
  queuedHandoffCount:0,addressRequests:[]};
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
  upload_too_large:'Tệp vượt giới hạn 50 MiB.',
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
  voice_unavailable:'Thiếu model giọng nói. Chạy scripts/voice/setup_models.py trên máy chủ.',
  voice_dependencies:'Môi trường Python thiếu hoặc lỗi thư viện thoại. Kiểm tra .venv, Pipecat và ONNX Runtime.',
  voice_engine_failed:'Máy chủ không khởi tạo được Audio Engine. Kiểm tra log voice để xem thành phần lỗi.',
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
const chLabel=id=>{const c=CHANNELS.find(x=>x.id===id);return c?c.label:id==='web_chat'?'Chat trực tuyến':id==='other'?'Kênh khác':'Kênh chưa xác định'};
const chIcon=id=>({hotline:'phone',web_chat:'message',chat_fanpage:'facebook',zalo_oa:'zalo'}[id]||'message');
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
const dayTime=v=>{if(/^\d{4}-\d{2}-\d{2}$/.test(String(v||''))){const [y,m,d]=v.split('-');const date=new Date(y,m-1,d);return date.getFullYear()===Number(y)&&date.getMonth()===Number(m)-1&&date.getDate()===Number(d)?`${d}/${m}/${y}`:'—'}const d=v?new Date(v):null;if(!d||isNaN(d))return '—';return d.toLocaleTimeString('vi-VN',{hour:'2-digit',minute:'2-digit',hour12:false})+' · '+d.toLocaleDateString('vi-VN',{day:'2-digit',month:'2-digit',year:'numeric'})};
const DISPLAY_LABELS={khach_yeu_cau_gap_nguoi:'Khách yêu cầu gặp nhân viên',customer_asked:'Khách yêu cầu gặp nhân viên',customer_accepted_offer:'Khách đồng ý gặp nhân viên',agent_transfer:'Trợ lý AI chuyển nhân viên',cau_hoi_y_te:'Khách hỏi về an toàn hoặc y tế',safety_PB06:'Khách hỏi về an toàn hoặc y tế',ngoai_pham_vi_tai_lieu:'Yêu cầu chưa được giải quyết',repeat_unresolved:'Yêu cầu chưa được giải quyết',unsure:'Chưa xác định',no_customer_words:'Chưa có yêu cầu của khách',queued:'Chờ tiếp nhận',unknown:'Chưa xác định',accepted:'Đã tiếp nhận',submitting:'Đang gửi',failed:'Không thành công',closed:'Đã kết thúc',active:'Đang hoạt động',processing:'Đang xử lý',staff_owned:'Nhân viên xử lý',resolved:'Đã xác minh',unresolved:'Chưa xác minh',ambiguous:'Khớp nhiều khách',not_found:'Không tìm thấy',error:'Không thể xác định',pending:'Chờ xử lý',approved:'Đã duyệt',rejected:'Đã từ chối',customer:'Khách hàng',staff:'Nhân viên',agent:'Trợ lý AI',price_objection:'Khách băn khoăn về giá',product_selection:'Lựa chọn sản phẩm',order_confirmation:'Xác nhận đặt hàng',product_consideration:'Cân nhắc sản phẩm',assert:'Khách xác nhận',retract:'Khách đã bỏ',inquire:'Khách đang hỏi'};
const mappedLabel=value=>Object.prototype.hasOwnProperty.call(DISPLAY_LABELS,String(value||''))?DISPLAY_LABELS[String(value)]:null;
Object.assign(DISPLAY_LABELS,{binh_thuong:'Bình thường',hai_long:'Hài lòng',kho_chiu:'Khó chịu',gian:'Giận',approve:'Đã duyệt',reject:'Đã từ chối',delivering:'Đang giao',delivered:'Đã giao',cancelled:'Đã hủy',confirmed:'Đã xác nhận'});
const displayLabel=(value,fallback='Chưa xác định')=>mappedLabel(value)||fallback;
const safeText=value=>String(value??'').replace(/\[\[[A-Z][A-Z0-9_]*\]\]/g,'[thông tin đã ẩn]');
function displayText(value,fallback='Chưa có thông tin'){const s=String(value??'').trim();if(!s)return fallback;if(mappedLabel(s))return mappedLabel(s);if(/^SKU-[A-Z0-9-]+$/i.test(s))return 'Sản phẩm chưa có tên hiển thị';if(/^[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+$/.test(s)||/^[0-9a-f]{8}-[0-9a-f-]{27,}$/i.test(s))return fallback;return safeText(s)}
function displayReason(value){const s=String(value||'').trim();return mappedLabel(s)||(/^[A-Za-z0-9_]+$/.test(s)?'Chưa xác định':displayText(s,'Chưa xác định'))}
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
const convTitle=c=>!c?'Cuộc hội thoại':(c.identity_status==='resolved'?'Khách đã xác minh':'Khách mới');
function hotlineLabel(c){
  if(!c)return 'Cuộc hội thoại';
  const rawPhone=c.phone||(c.identifiers&&c.identifiers.phone)||'';
  const phoneShown=displayText(rawPhone,'');
  const phone=(phoneShown&&phoneShown!=='[thông tin đã ẩn]')?phoneShown:'';
  if(c.identity_status==='resolved'){
    const rawName=c.customer_name||'';
    const nameShown=displayText(rawName,'');
    const name=(nameShown&&nameShown!=='[thông tin đã ẩn]')?nameShown:'';
    if(name&&phone)return `${name} · ${phone}`;
    if(name)return name;
    if(phone)return phone;
    return 'Khách đã xác minh';
  }
  return phone||convTitle(c);
}
/* trạng thái hội thoại = status + owner_type, đúng như backend trả về */
function convBadge(c){
  if(!c)return '';
  if(c.status==='closed')return '<span class="tag grey">Đã kết thúc</span>';
  if(c.owner_type==='queue')return '<span class="tag amber">Chờ tiếp nhận</span>';
  if(c.owner_type==='staff')return '<span class="tag green">Nhân viên xử lý</span>';
  return '<span class="tag">Trợ lý AI</span>';
}
/* Chi tiết một phiên: hội thoại + staff_context, tải theo yêu cầu */
const conv={id:null,data:null,messages:[],context:null,loading:false,error:null,sending:false,draft:'',held:null,closeConfirm:false};
const AUDIO_UPLOAD_MAX_BYTES=50*1048576;
const audio={file:null,running:false,error:null,result:null,tab:'transcript',channel:'hotline',date:todayISO(),recId:'',
  /* phase: idle | uploading | processing | done | failed. progress chỉ có nghĩa ở phase uploading,
     đo từ sự kiện upload thật của XMLHttpRequest, không bao giờ tự tăng theo thời gian. */
  phase:'idle',progress:0,fileName:''};
const BTC_DEFAULT_CALL_DATE='2026-10-15';
function cxValidDate(v){return /^\d{4}-\d{2}-\d{2}$/.test(String(v||''))?String(v):BTC_DEFAULT_CALL_DATE}
function cxShiftDate(iso,days){const p=cxValidDate(iso).split('-').map(Number);return new Date(Date.UTC(p[0],p[1]-1,p[2]+days)).toISOString().slice(0,10)}
function fmtCallDate(iso){const m=/^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso||''));return m?`${m[3]}/${m[2]}/${m[1]}`:''}
const cx={convId:null,data:null,messages:[],draft:'',pending:null,loading:false,error:null,starting:false,
  channel:'hotline',identifier:'',callDate:BTC_DEFAULT_CALL_DATE};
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
function startStream(id,onChange,messages,viewer){
  stopStream();
  if(demoMode)return;
  const base=apiBaseUrl();
  const gen=streamGen;
  refresh=coalesce(onChange,80);
  if(window.EventSource&&/^https?:\/\//i.test(base)){connectStream(id,base,messages,gen,0,viewer);return}
  poll=setInterval(refresh,4000);
}
function connectStream(id,base,messages,gen,attempt,viewer){
  if(gen!==streamGen)return;
  try{
    /* Lần đầu mở từ đầu (để thấy lượt đang trả lời dở); nối lại thì từ sự kiện đã nhận, không phát lại lịch sử. */
    const query=new URLSearchParams();
    if(streamCursor)query.set('after_id',streamCursor);
    if(viewer==='customer')query.set('viewer','customer');
    const suffix=query.toString();
    const es=new EventSource(base+'/conversations/'+encodeURIComponent(id)+'/events'+(suffix?'?'+suffix:''));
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
    if(!viewer){
      const callbackChanged=e=>{seen(e);if(conv.id===id)cbScopeLoad()};
      es.addEventListener('callback.scheduled',callbackChanged);
      es.addEventListener('callback.updated',callbackChanged);
    }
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
        reconnectTimer=setTimeout(()=>{reconnectTimer=null;connectStream(id,base,messages,gen,attempt+1,viewer)},wait);
      }
    };
    return;
  }catch{}
  if(!poll&&refresh)poll=setInterval(refresh,4000);
}
async function fetchMessages(id,after,viewer){
  /* Lặp theo cursor như apps/contact_center/state.py: lỗi giữa chừng vẫn giữ phần đã tải. */
  /* viewer='customer' là trang chat của chính khách: tin do khách gửi hiện đúng như họ đã gõ.
     Màn Telesales không truyền tham số này, nên vẫn chỉ thấy 4 số cuối. */
  let cursor=Math.max(0,after||0),rows=[],guard=0;
  const as=viewer==='customer'?'&viewer=customer':'';
  for(;;){
    const res=await api('/conversations/'+encodeURIComponent(id)+'/messages?after_sequence='+cursor+'&limit=100'+as);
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
  conv.id=id;conv.data=null;conv.messages=[];conv.context=null;conv.error=null;conv.draft='';conv.held=null;conv.sendAttempt=null;conv.suggestionId=null;conv.suggestionRevision=null;conv.sending=false;conv.closeConfirm=false;conv.loading=true;
  renderConversation();
  cbStartPolling();cbScopeLoad();
  await reloadConversation(id,true);
  if(conv.id===id)startStream(id,()=>{cbScopeLoad();return reloadConversation(id,false)},()=>conv.messages);
}
async function reloadConversation(id,fresh){
  if(conv.id!==id)return;
  const after=fresh?0:conv.messages.filter(m=>!m.pending).reduce((mx,m)=>Math.max(mx,m.sequence||0),0);
  const [c,m,ctx]=await Promise.all([
    api('/conversations/'+encodeURIComponent(id)),
    fetchMessages(id,after),
    api('/staff/conversations/'+encodeURIComponent(id)+'/context')]);
  if(conv.id!==id)return;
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
  if(res.data?.voice_call_id){
    toast('Đã nhận cuộc gọi.');
    go('/workspace/calls/'+encodeURIComponent(res.data.voice_call_id));
    await refreshData(true);
    return;
  }
  toast('Đã tiếp nhận phiên.');
  await refreshData(true);
  if(conversationId){if(route!=='/workspace')go('/workspace');if(activeConversation===conversationId)await reloadConversation(conversationId,false);else await openConversation(conversationId)}
}
async function sendStaffMessage(force){
  const val=($('#staff-input')?.value||conv.draft||'').trim();
  const id=conv.data?.id;
  if(!val||!id||conv.sending)return;
  if(!settings.staffId){toast('Nhập mã nhân viên trong Cài đặt trước khi trả lời.');return}
  if(force&&conv.held?.text!==val)return sendStaffMessage(false);
  if(conv.sendAttempt?.text!==val)conv.sendAttempt={text:val,id:newClientId()};
  const body={client_message_id:conv.sendAttempt.id,content:val,staff_id:settings.staffId};
  if(conv.suggestionId){body.suggestion_id=conv.suggestionId;body.suggestion_revision=conv.suggestionRevision}
  if(force){body.force=true;if(conv.held?.token)body.warning_token=conv.held.token}
  conv.sending=true;conv.draft=val;render();
  const res=await api('/staff/conversations/'+encodeURIComponent(id)+'/messages',{method:'POST',body});
  if(conv.data?.id!==id)return;
  conv.sending=false;
  if(!res.ok){toast(res.message);render();return}
  if(res.data&&(res.data.status==='held'||res.data.sent===false)){
    if(conv.draft.trim()===val)conv.held={text:val,alerts:res.data.alerts||[],token:res.data.warning_token};
    render();
    return;
  }
  conv.held=null;conv.sendAttempt=null;
  if(conv.draft.trim()===val){conv.draft='';conv.suggestionId=null}
  await reloadConversation(id,false);
}
function applyChatSuggestion(text,id,revision){
  if(!text)return;
  const box=$('#staff-input');
  if(!box||box.disabled)return;
  if(conv.draft.trim()&&conv.draft!==text&&!window.confirm('Thay nội dung đang soạn bằng gợi ý này?'))return;
  conv.draft=text;conv.held=null;conv.suggestionId=id;conv.suggestionRevision=revision;
  box.value=text;autosize(box);box.focus();
}
async function fixStaffWarning(index){
  const held=conv.held;
  const patch=held?.alerts[index]?.patch;
  if(!patch||conv.draft.trim()!==held.text||held.text.slice(patch.start,patch.end)!==patch.original)return;
  conv.draft=held.text.slice(0,patch.start)+patch.replacement+held.text.slice(patch.end);
  conv.held=null;
  render();
  $('#staff-input')?.focus();
  const checked=conv.draft.trim(), conversationId=conv.data.id;
  conv.sendAttempt={text:checked,id:newClientId()};
  const body={client_message_id:conv.sendAttempt.id,content:checked,staff_id:settings.staffId,check_only:true};
  const result=await api('/staff/conversations/'+encodeURIComponent(conversationId)+'/messages',{method:'POST',body});
  if(conv.data?.id!==conversationId||conv.draft.trim()!==checked)return;
  if(result.ok&&result.data.alerts?.length){
    conv.held={text:checked,alerts:result.data.alerts,token:result.data.warning_token};
    render();
  }
  return;
}
async function closeConversation(){
  if(!conv.data||!conv.closeConfirm)return;
  const res=await api('/conversations/'+encodeURIComponent(conv.data.id)+'/close',{method:'POST'});
  if(!res.ok){toast(res.message);return}
  conv.closeConfirm=false;conv.held=null;
  toast('Đã kết thúc phiên.');
  await reloadConversation(conv.data.id,false);
  refreshData(true);
}
/* fetch() không báo tiến độ upload, nên dùng XMLHttpRequest để lấy số byte đã gửi thật.
   Không có XHR (môi trường kiểm thử cũ) thì lui về api() và bỏ qua phần trăm. */
function uploadRecording(form,onProgress,onUploadComplete){
  if(demoMode)return window.SudoDemoApi('/audio/recordings',{method:'POST',form});
  if(typeof XMLHttpRequest!=='function')return api('/audio/recordings',{method:'POST',form,timeout:630000});
  const base=apiBaseUrl();
  if(!/^https?:\/\//i.test(base))return Promise.resolve({ok:false,status:0,code:'no_base',message:ERROR_TEXT.no_base||'Chưa cấu hình địa chỉ API trong Cài đặt.'});
  return new Promise(resolve=>{
    const xhr=new XMLHttpRequest();
    xhr.open('POST',base+'/audio/recordings');
    xhr.timeout=630000;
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
      resolve({ok:false,status:xhr.status,code,data,message:errText(code,xhr.status)});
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
  if(audio.file.size>AUDIO_UPLOAD_MAX_BYTES){audio.error='Tệp vượt giới hạn 50 MiB.';render();return}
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
function cxClearSaved(){if(demoMode)return;try{localStorage.setItem(CX_KEY,JSON.stringify({convId:null,pending:null}))}catch{}}
function cxLoad(){if(demoMode)return {};try{return JSON.parse(localStorage.getItem(CX_KEY)||'{}')}catch{return{}}}
async function cxOpen(){
  cx.starting=true;cx.error=null;render();
  const ident=identifierPayload(cx.channel,cx.identifier);
  const callDate=cxValidDate(cx.callDate);
  cx.callDate=callDate;
  const res=await api('/conversations',{method:'POST',body:{channel:cx.channel,call_date:callDate,identifiers:ident}});
  cx.starting=false;
  if(!res.ok){cx.error=res.message;render();return}
  const c=(res.data&&res.data.conversation)||res.data;
  cx.data=c;cx.convId=c.id;cx.messages=[];cx.identifier='';cxSave();
  go('/chat/'+c.id);
}
async function cxLoadRoute(){
  cxRouteKey=route;
  const saved=cxLoad();
  const explicitId=route.startsWith('/chat/')?route.slice(6):'';
  const id=explicitId||saved.convId||null;
  if(!id){cx.data=null;cx.convId=null;cx.messages=[];render();return}
  if(saved.pending&&saved.convId===id)cx.pending=saved.pending;
  cx.convId=id;cx.loading=true;cx.error=null;render();
  const c=await api('/conversations/'+encodeURIComponent(id));
  if(cx.convId!==id)return;
  if(!c.ok){
    cx.loading=false;
    cx.data=null;
    if(c.status===404){
      // Phiên cũ không còn trong kho: bỏ cả URL lẫn trạng thái chờ để không mở lại nó.
      stopStream();cx.convId=null;cx.messages=[];cx.pending=null;cx.error=null;cxClearSaved();
      route='/chat';cxRouteKey=route;
      if(isLocal())location.replace('#/chat');
      else history.replaceState({},'',route+(demoMode?'?demo=1':''));
    }else cx.error=c.message;
    render();return;
  }
  const loaded=(c.data&&c.data.conversation)||c.data;
  if(!explicitId&&loaded&&loaded.status==='closed'){
    // Quay lại /chat sau khi phiên trước đã kết thúc: mở màn hình bắt đầu cuộc mới thay vì khóa ở phiên cũ.
    cx.loading=false;
    stopStream();cx.data=null;cx.convId=null;cx.messages=[];cx.pending=null;cx.error=null;cxClearSaved();
    render();return;
  }
  const m=await fetchMessages(id,0,'customer');
  if(cx.convId!==id)return;
  cx.loading=false;
  cx.data=loaded;
  if(loaded&&loaded.status==='closed')cxClearSaved();
  cx.messages=m.rows||[];
  render();
  startStream(id,()=>cxRefresh(id),()=>cx.messages,'customer');
}
async function cxRefresh(id){
  if(cx.convId!==id)return;
  const after=cx.messages.filter(m=>!m.pending).reduce((mx,m)=>Math.max(mx,m.sequence||0),0);
  const [c,m]=await Promise.all([api('/conversations/'+encodeURIComponent(id)),fetchMessages(id,after,'customer')]);
  if(c.ok)cx.data=(c.data&&c.data.conversation)||c.data;
  if(m.rows.length)cx.messages=mergeMessages(cx.messages.filter(x=>!x.pending),m.rows);
  const last=cx.messages[cx.messages.length-1];
  if(cx.pending&&last&&last.sender_type!=='customer'){cx.pending=null;cxSave()}
  if(cx.data&&cx.data.status==='closed')cxClearSaved();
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
/* Ô soạn tin của khách là textarea nhiều dòng: cao theo nội dung, chạm max-height trong CSS
   thì cuộn bên trong thay vì đẩy khung tin nhắn. Đặt 'auto' trước để tin ngắn lại thu nhỏ. */
function autosize(box){
  if(!box||box.tagName!=='TEXTAREA'||!box.style)return;
  box.style.height='auto';
  const need=Number(box.scrollHeight);
  if(Number.isFinite(need)&&need>0)box.style.height=need+'px';
}
/* render() dựng lại toàn bộ DOM; khách đang gõ dở một tin nhiều dòng mà SSE trả về một sự kiện
   thì con trỏ không được nhảy về đầu, nên chụp lại vị trí con trỏ rồi khôi phục. */
function composerSnapshot(){
  const box=$('#cx-input');
  if(!box)return null;
  return {focused:typeof document!=='undefined'&&document.activeElement===box,
    start:box.selectionStart,end:box.selectionEnd,scroll:box.scrollTop||0};
}
function composerRestore(snap){
  const box=$('#cx-input');
  if(!box)return;
  autosize(box);
  if(!snap||!snap.focused)return;
  box.focus&&box.focus();
  if(box.setSelectionRange&&Number.isFinite(snap.start))box.setSelectionRange(snap.start,snap.end);
  box.scrollTop=snap.scroll;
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
  cx.pending=null;cxClearSaved();
  await cxRefresh(cx.data.id);
  toast('Cuộc trò chuyện đã kết thúc.');
}

function saveSettings(){if(demoMode)return;try{localStorage.setItem('sudo.product.ui.v1',JSON.stringify(settings))}catch{}}
function applyPrefs(){document.body.dataset.theme=settings.theme;document.body.dataset.density=settings.density;document.body.dataset.corners=settings.corners;document.documentElement.style.setProperty('--fontscale',settings.density==='compact'?'0.96':settings.density==='relaxed'?'1.04':'1')}
const isLocal=()=>!/^https?:$/.test(location.protocol);
const getPath=()=>location.hash.startsWith('#/')?location.hash.slice(1).split('?')[0]:isLocal()?'/workspace':(location.pathname==='/'?'/workspace':decodeURI(location.pathname));
let route=getPath();
function go(path){if(path==='/workspace/overview')path='/workspace';if(path==='/workspace/knowledge')path='/workspace/knowledge/documents';if(path!=='/workspace/callbacks')cbStopEvents();sidebarOpen=false;if(isLocal()){location.hash='#'+path}else{history.pushState({},'',path+(demoMode?'?demo=1':''));route=path;render()} }
window.addEventListener('popstate',()=>{route=getPath();if(route!=='/workspace/callbacks')cbStopEvents();render()});
window.addEventListener('hashchange',()=>{if(isLocal()){route=getPath();if(route!=='/workspace/callbacks')cbStopEvents();render()}});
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
function queuePendingCount(){return source.queuedHandoffCount+source.addressRequests.length}
function queueCountLabel(count){return count?`${count} yêu cầu đang chờ`:''}
function sideLink(item){let active=route===item.path||(item.path==='/workspace'&&/^\/workspace\/[^/]{20,}$/.test(route))||(item.path==='/workspace/calls'&&route.startsWith('/workspace/calls/'));const count=queuePendingCount();return `<a class="navlink ${active?'active':''}" href="${isLocal()?'#'+item.path:item.path+(demoMode?'?demo=1':'')}" data-nav="${item.path}" title="${esc(item.label)}" aria-label="${esc(item.label)}" ${active?'aria-current="page"':''}>${ic(item.icon)}<span>${item.label}</span>${item.path==='/workspace/queue'?`<span id="staff-queue-count" class="count" role="status" aria-label="${queueCountLabel(count)}" ${count?'':'hidden'}>${count||''}</span>`:''}</a>`}
function sidebar(){
 const group=(heading,items)=>`<div class="v11-side-label">${heading}</div><nav class="nav-group">${items.map(sideLink).join('')}</nav>`;
 const collapsed=settings.sidebarCollapsed===true;
 const label=sidebarOpen?'Đóng menu':collapsed?'Mở rộng thanh điều hướng':'Thu gọn thanh điều hướng';
 return `<div class="sidebar-overlay ${sidebarOpen?'visible':''}" data-action="close-menu"></div><aside class="sidebar v11-sidebar ${sidebarOpen?'open':''}${collapsed?' is-collapsed':''}" aria-label="Điều hướng nhân viên">
 <div class="brand"><button type="button" class="logo sidebar-toggle" id="sidebar-toggle" data-app-action="toggle-sidebar" aria-label="${label}" title="${label}" aria-expanded="${sidebarOpen||!collapsed}">${ic('layout',23)}</button><div class="brand-copy"><strong>SUDO CODE 2026</strong><small>OPERATIONS PLATFORM</small></div></div>
 <div class="v11-side-scroll">${group('KHÁCH HÀNG',ROUTES.slice(0,6))}${group('TRỢ LÝ & TRI THỨC',ROUTES.slice(6,10))}${group('HỆ THỐNG',[ROUTES[10]])}</div>
 <div class="side-bottom"><div class="v11-lab-label">CÔNG CỤ NỘI BỘ</div>${sideLink(ROUTES[11])}</div></aside>`}
function topbar(){let act=getActive();const apiOk=source.status==='connected'||(route.startsWith('/workspace/calls/')&&(!!vc.call||vc.events.length>0));return `<header class="topbar v11-topbar"><div class="top-left"><button class="iconbtn mobile-menu" aria-label="Mở menu" data-action="menu">${ic('menu')}</button><div><div class="top-title">${esc(act.title)}</div><div class="top-sub">${esc(act.sub)}</div></div></div><div class="v11-search-wrap"><button class="v11-command-trigger" data-v11-action="command" aria-label="Tìm nhanh trang chức năng">${ic('search',16)}<span>Tìm trang, chức năng...</span><kbd>Ctrl K</kbd></button></div><div class="top-actions"><span class="status-pill ${apiOk?'connected':''}"><span class="dot"></span>${demoMode?'Dữ liệu mẫu':apiOk?'Đã kết nối API':source.status==='loading'?'Đang tải dữ liệu...':'Chưa kết nối API'}</span><button class="iconbtn hide-mobile" title="Tải lại dữ liệu" data-action="refresh">${ic('reset')}</button><button class="iconbtn" title="Cài đặt" data-nav="/workspace/settings">${ic('settings')}</button><span class="avatar">NV</span></div></header>`}

function shell(content,wide=false){return `<div class="app">${sidebar()}<div class="main">${topbar()}${demoMode?'<div class="demo-banner">DỮ LIỆU MẪU · Thao tác mô phỏng trong trình duyệt, không kết nối Agent hoặc ghi dữ liệu thật.</div>':''}<main id="main-content" class="body">${content}</main></div></div>`}
function empty(i,title,desc){return `<div class="empty"><div class="empty-icon">${ic(i,24)}</div><strong>${esc(title)}</strong><p>${esc(desc)}</p></div>`}
function inlineNotice(text,variant=''){return `<div class="notice ${variant}">${ic(variant==='warning'?'alert':'shield') }<span>${text}</span></div>`}
function statusBadge(s){const tone={queued:'amber',unknown:'amber',accepted:'green',staff_owned:'green',closed:'grey',processing:'',active:'green'};const color=Object.prototype.hasOwnProperty.call(tone,s)?tone[s]:'grey';return `<span class="tag ${color}">${esc(displayLabel(s,'Chưa rõ trạng thái'))}</span>`}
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
      <div class="ws-search v11-inbox-search"><input id="ws-search" class="input" placeholder="Tìm khách, mã phiên…" aria-label="Tìm kiếm hội thoại" />
        <select class="select v11-inbox-channel" id="v11-inbox-channel" title="Lọc theo kênh" aria-label="Lọc theo kênh">
          <option value="all">Mọi kênh</option>
          ${[...new Set(source.conversations.map(x=>x.channel).filter(Boolean))].sort().map(x=>`<option value="${esc(x)}" ${extra.inboxChannel===x?'selected':''}>${esc(chLabel(x))}</option>`).join('')}</select></div>
      <div class="ws-filters">${[['all','Tất cả'],['ai','Trợ lý AI'],['queued','Chờ tiếp nhận'],['mine','Của tôi'],['closed','Đã kết thúc']]
        .map(f=>`<button data-filter="${f[0]}" class="${currentFilter===f[0]?'selected':''}">${f[1]}</button>`).join('')}</div>
      <div class="ws-body" id="conversation-list">${conversationList()}</div>
      <div style="padding:10px 15px;border-top:1px solid var(--edge);font-size:10px;color:var(--muted);display:flex;align-items:center;gap:8px;justify-content:space-between">
        <span title="Danh sách áp dụng bộ lọc phía máy chủ">${source.status==='connected'?source.conversations.length+' phiên đã tải · Lọc máy chủ':'Dữ liệu xuất hiện khi API được kết nối'}</span>
        ${source.hasMore?`<button class="btn btn-sm" data-app-action="load-more" ${source.loadingMore?'disabled':''}>${ic('chevron-down',14)} ${source.loadingMore?'Đang tải…':'Tải thêm'}</button>`:''}</div></div>
    <div class="splitter" data-split="ws-left" title="Kéo thay đổi chiều rộng"></div>
    <div class="ws-card" id="conversation-card">${conversationCard()}</div>
    <div class="splitter" data-split="ws-right" title="Kéo thay đổi chiều rộng"></div>
    <div class="ws-card" id="context-card">${contextCard()}</div></section>`;
}
function conversationCard(){
  const c=conv.data;
  const heldAlerts=conv.held&&conv.held.text===(conv.draft||'').trim()?conv.held.alerts:[];
  const mine=c&&c.owner_type==='staff'&&c.assigned_staff_id===settings.staffId;
  const canSend=c&&c.status==='active'&&mine&&!!settings.staffId;
  const hasCopilot=canSend&&c.channel!=='hotline';
  const canReview=hasCopilot&&heldAlerts.length>0;
  const reviewOpen=canReview&&!conv.held.dismissed;
  const reviewCount=`${heldAlerts.length} con số cần kiểm tra`;
  const guardOptions={fix:'conv-staff-fix',force:'conv-staff-force',edit:'conv-staff-edit',editLabel:'Sửa tay'};
  const gate=!c?'Chọn một phiên để xem nội dung'
    :c.status==='closed'?'Phiên đã kết thúc — lịch sử được giữ nguyên'
    :c.owner_type==='agent'?'Trợ lý AI đang phụ trách; bạn đang theo dõi'
    :c.owner_type==='queue'?'Phiên đang chờ tiếp nhận — nhận phiên trước khi trả lời'
    :!settings.staffId?'Chưa đặt mã nhân viên trong Cài đặt'
    :!mine?('Phiên do '+c.assigned_staff_id+' phụ trách'):'Chỉ gửi được khi máy chủ xác nhận quyền sở hữu phiên';
  return `    <div class="ws-head conv-head">
      <div class="conv-head-main"><div class="ws-title conv-title" title="${c?esc(convTitle(c)):''}">${c?esc(convTitle(c)):'Hội thoại'}</div>
        <div class="conv-meta">${c?`<span class="convo-channel" data-channel="${esc(c.channel)}">${ic(chIcon(c.channel),12)}${esc(chLabel(c.channel))}</span><span>${esc(dayTime(c.updated_at||c.created_at))}</span>`:'Chưa chọn phiên'}</div></div>
      <div class="hstack conv-actions">${c?convBadge(c):''}
        ${c&&['queued','unknown'].includes(c.handoff_status)&&c.handoff_id?`<button class="btn btn-sm btn-primary" data-app-action="accept" data-handoff="${esc(c.handoff_id)}" data-cid="${esc(c.id)}">${ic('check',14)} Tiếp nhận</button>`:''}
        ${c&&c.status==='active'?`<button class="btn btn-sm" data-app-action="close-conv" ${conv.closeConfirm?'':'disabled'} title="Tích xác nhận bên cột ngữ cảnh trước">${ic('check',14)} Kết thúc</button>`:''}
        <button class="iconbtn" title="Làm mới" data-action="refresh">${ic('reset')}</button></div></div>
      <div class="ws-body${c?.owner_type==='staff'?' staff-conversation-scroll':''}" id="conversation-body"
        ${c?.owner_type==='staff'?'tabindex="0" role="region" aria-label="Nội dung hội thoại"':''}>${conversationBody()}</div>
      ${hasCopilot?`<div class="staff-copilot-panel">
        <div id="c6-copilot"${reviewOpen?' inert':''}></div>
        ${reviewOpen?`<div id="chat-guard" class="chat-guard is-overlay" data-held-alert>${guardHtml(heldAlerts,{...guardOptions,dismiss:true})}</div>`:''}
      </div>`:''}
      ${heldAlerts.length&&!hasCopilot?`<div id="chat-guard" class="chat-guard" data-held-alert>${guardHtml(heldAlerts,guardOptions)}</div>`:''}
      <div class="composer${canSend?' staff-composer-compact':''}">
        <textarea id="staff-input" placeholder="${canSend?'Nhập tin nhắn gửi khách...':'Chưa thể gửi trong trạng thái hiện tại'}" ${!canSend?'disabled':''} aria-label="Nội dung trả lời">${esc(conv.draft)}</textarea>
        <div class="composerfoot">${canReview&&!reviewOpen?`<button type="button" class="btn btn-sm guard-reopen" data-held-alert data-app-action="conv-staff-review" aria-label="Xem lại cảnh báo: ${reviewCount}" title="${reviewCount}">${ic('alert',16)}</button>`:''}${canSend?'':`<span class="tiny muted">${esc(gate)}</span>`}
          <button class="btn btn-primary btn-sm" data-app-action="staff-send" ${!canSend||conv.sending?'disabled':''}>${ic('arrow')} ${conv.sending?'Đang gửi…':'Gửi trả lời'}</button></div></div>`;
}
function contextCard(){
  const c=conv.data;
  return `    <div class="ws-head"><div><span class="ws-title">Ngữ cảnh khách hàng</span>
      <div class="tiny muted">Để tiếp nối cuộc trò chuyện, không phải hỏi khách lại từ đầu</div></div></div>
      <div class="chattabs"><button data-context-tab="handoff" class="${ctxTab==='handoff'?'active':''}">Bàn giao</button>
        <button data-context-tab="profile" class="${ctxTab==='profile'?'active':''}">Hồ sơ</button>
        <button data-context-tab="history" class="${ctxTab==='history'?'active':''}">Lịch sử</button></div>
      <div id="staff-next-callback">${cbScopeHtml(conv.id)}</div>
      <div class="ws-body" id="context-body">${ctxCopilotHtml(conv.context,c)}${contextBody()}</div>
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
  const customerRef=verifiedCustomerKey(c);
  const selected=activeConversation===id?'is-selected':'';
  const unread=conversationUnread(c)?'is-unread':'';
  const flag=c.handoff_status==='unknown'?'<span class="tag amber">Ticket cần kiểm tra</span>':'';
  if(nested)return `<button class="convo-session ${selected} ${unread}" data-conversation="${esc(id)}" type="button">
    <span class="convo-session-channel" data-channel="${esc(c.channel)}" title="${esc(chLabel(c.channel))}">${ic(chIcon(c.channel),15)}</span>
    <span class="v11-convo-main"><span class="convo-line"><strong>${esc(chLabel(c.channel))}</strong><span class="v11-convo-time">${esc(hhmm(t))}</span></span>
    <small class="convo-preview">${esc(msg?safeText(msg):'Chưa có tin nhắn')}</small>
    <span class="convo-chips">${convBadge(c)}${flag}</span></span></button>`;
  return `<button class="list-row v11-convo-row ${selected} ${unread}" data-conversation="${esc(id)}" type="button">
    <span class="v11-convo-avatar ${c.status==='active'?'is-active':''}">KH</span>
    <span class="v11-convo-main"><span class="convo-line"><strong>${esc(customerRef||convTitle(c))}</strong><span class="v11-convo-time">${esc(hhmm(t))}</span></span>
    ${customerRef?`<small class="convo-verified-label">${esc(convTitle(c))}</small>`:''}
    <small class="convo-preview">${esc(msg?safeText(msg):'Chưa có tin nhắn')}</small>
    <span class="convo-chips"><span class="convo-channel" data-channel="${esc(c.channel)}">${ic(chIcon(c.channel),12)}${esc(chLabel(c.channel))}</span>${convBadge(c)}${flag}</span></span></button>`;
}
function conversationList(){
 if(source.status==='idle')return empty('link','Chưa kết nối dữ liệu','Nhập địa chỉ API trong Cài đặt, sau đó chọn Tải dữ liệu.');
 if(source.status==='loading')return empty('reset','Đang tải hội thoại','Đang đồng bộ danh sách hội thoại từ máy chủ.');
 if(source.status==='error')return empty('alert','Không thể tải hội thoại',source.lastError||'Kiểm tra kết nối và thử lại.');
 if(!source.conversations.length)return empty('inbox','Chưa có hội thoại','Danh sách trống. Không dùng dữ liệu minh họa thay thế.');
 let rows=source.conversations.filter(c=>extra.inboxChannel==='all'||c.channel===extra.inboxChannel);
 if(!rows.length)return empty('filter','Không có phiên phù hợp','Bộ lọc được áp dụng phía máy chủ; thử bộ lọc hoặc kênh khác.');
 return inboxGroups(rows).map(g=>{
   if(g.rows.length===1)return convRow(g.rows[0]);
   const open=!collapsedGroups.has(g.key);
   const latest=g.rows.reduce((a,b)=>((b.updated_at||'')>(a.updated_at||'')?b:a));
   const anyActive=g.rows.some(r=>r.status==='active');
   return `<section class="inbox-group ${open?'is-open':''}">
     <button class="inbox-group-head" data-inbox-group="${esc(g.key)}" type="button" aria-expanded="${open}">
        <span class="v11-convo-avatar ${anyActive?'is-active':''}">KH</span>
        <span class="v11-convo-main"><strong>${esc(g.ref)}</strong>
         <small><span class="inbox-group-verified">${ic('check',11)} Khách đã xác minh</span></small></span>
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
function ctxHero(name,metaHtml,tagHtml,active=false){
  return `<header class="ctx-hero"><span class="v11-convo-avatar ${active?'is-active':''}">${esc(initials(name))}</span>
    <div class="ctx-hero-text"><strong title="${esc(name)}">${esc(name)}</strong>
      <small>${metaHtml?`<span>${metaHtml}</span>`:''}${tagHtml||''}</small></div></header>`;
}
/* Nguồn của một thông tin nhớ về khách: mã kỹ thuật của cuộc gọi viết gọn lại cho người đọc. */
function factSource(src){
  const m=/^call-[0-9a-f]+?([0-9a-f]{4})-(?:t(\d+)|open)$/.exec(String(src||''));
  return m?'Cuộc gọi …'+m[1]+(m[2]?' · lượt '+m[2]:' · lời chào'):String(src||'');
}
function ctxSection(label,body,cls=''){return `<section class="ctx-section ${cls}"><h3 class="ctx-label">${esc(label)}</h3>${body}</section>`}
function ctxSkuNames(mem){
  const map={};
  const data=mem&&mem.data;
  if(!data||typeof data!=='object')return map;
  const facts=(data.profile&&data.profile.data)||{};
  for(const f of Object.values(facts)){
    if(f&&typeof f==='object'&&typeof f.value==='string'&&typeof f.product_name==='string'&&f.product_name.trim())map[f.value]=f.product_name.trim();
  }
  for(const q of ((data.commerce&&data.commerce.quotes_history)||[])){
    if(!q||typeof q!=='object'||typeof q.product_name!=='string'||!q.product_name.trim())continue;
    if(typeof q.sku==='string'&&q.sku)map[q.sku]=q.product_name.trim();
    if(typeof q.variant_sku==='string'&&q.variant_sku)map[q.variant_sku]=q.product_name.trim();
  }
  return map;
}
function ctxItems(v,skuNames){
  if(Array.isArray(v))return v.flatMap(x=>ctxItems(x,skuNames));
  if(v&&typeof v==='object'){
    if(typeof v.label==='string')return [displayText(v.label)];
    if(typeof v.value==='string')return [displayText(v.product_name||v.value)];
    /* Giao diện telesales: chỉ hiện trường có nhãn tiếng Việt; bỏ khóa kỹ thuật (*_ref, khóa lạ)
       và khóa/giá trị đã hỏng vì mã che PII ("has childre[[NAME_2]]"). */
    const broken=x=>/\[\[[A-Z]+[_ ]\d+\]\]/.test(String(x));
    const rows=Object.entries(v).filter(([key,value])=>!briefEmpty(value)&&!broken(key)&&!/_ref$/.test(key)
        &&factLabel(key)!=='Thông tin khác'&&!(key==='callback_date'&&v.callback_at)&&!(typeof value==='string'&&broken(value)&&!/^\[\[[A-Z]+[_ ]\d+\]\]$/.test(value.trim())))
      .map(([key,value])=>factLabel(key)+': '+factValue(key,value,typeof value==='string'&&skuNames?skuNames[value]:null));
    return rows.length?rows:['Thông tin chưa xác định'];
  }
  return [displayText((typeof v==='string'&&skuNames&&skuNames[v])||v)];
}
function ctxBody(key,v,asList,skuNames){
  if(key==='price_quoted_vnd'&&Number.isFinite(Number(v)))return `<div class="ctx-price">${esc(vvnd(Number(v)))}</div>`;
  const items=['escalation_reason','reason','intent'].includes(key)?[displayReason(v)]:ctxItems(v,skuNames);
  return asList||items.length>1?`<ul class="ctx-list ${asList?'is-open':''}">${items.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`:`<p class="ctx-text">${esc(items[0])}</p>`;
}
const ctxDate=value=>/^(Hôm qua|Hôm nay)$/i.test(String(value||''))?value:dayTime(value);
const ctxIdentityMemo={
  disabled:'Máy chủ chưa bật tính năng lưu bộ nhớ khách hàng.',
  identity_unresolved:'Chưa xác minh được khách nên chưa thể tra cứu hồ sơ và lịch sử.',
  error:'Không đọc được bộ nhớ khách hàng. Hãy thử tải lại.'
};
const briefPick=(b,...keys)=>{for(const k of keys)if(!briefEmpty(b[k]))return [k,b[k]];return null};
function confirmedBriefFacts(brief,skuNames){
  const facts=brief.facts_confirmed;
  if(!facts||typeof facts!=='object'||Array.isArray(facts))return {};
  const shownFields={
    product_advised:'product_advised',product_interest:'product_advised',variant_sku:'product_advised',
    price_quoted_vnd:'price_quoted_vnd',promo_code:'promo_code',promo_applied:'promo_code',
    customer_name:'customer_name',customer_phone:'customer_phone',channel:'channel',identity_status:'identity_status'
  };
  const productFields=new Set(['product_advised','product_interest','variant_sku']);
  const valueOf=fact=>fact&&typeof fact==='object'&&Object.hasOwn(fact,'value')?fact.value:fact;
  const normalize=value=>String(value??'').normalize('NFC').trim().replace(/\s+/g,' ').toLowerCase();
  const hasValue=value=>!briefEmpty(value)&&(typeof value==='string'
    ? !['','—','–','-','none','null','chưa có thông tin','thông tin chưa xác định','[thông tin đã ẩn]'].includes(normalize(value))
    : typeof value!=='object'||Object.values(value).some(hasValue));
  const same=(key,fact,value,other)=>{
    if(!hasValue(other)||typeof value==='object'||typeof other==='object')return false;
    if(normalize(value)===normalize(other))return true;
    if(!productFields.has(key))return false;
    // Different variant codes still matter even when both have the same display name.
    if(/^SKU-/i.test(String(value))&&/^SKU-/i.test(String(other)))return false;
    const name=fact?.product_name||skuNames?.[value]||value;
    return normalize(name)===normalize(skuNames?.[other]||other);
  };
  return Object.fromEntries(Object.entries(facts).filter(([key,fact])=>{
    const value=valueOf(fact);
    const shown=Object.hasOwn(shownFields,key)?brief[shownFields[key]]:undefined;
    return hasValue(value)&&factValue(key,value,fact?.product_name)!=='—'&&!same(key,fact,value,shown);
  }).map(([key,fact])=>[key,fact?.product_name||valueOf(fact)]));
}
/* Nội dung một brief bàn giao, dùng chung cho cột ngữ cảnh và trang Hàng đợi. */
function briefSections(b,h,skuNames){
  const next=briefPick(b,'next_action','next_step'),reason=briefPick(b,'escalation_reason','reason'),detail=briefPick(b,'escalation_reason_detail'),
    intent=briefPick(b,'intent'),summary=briefPick(b,'conversation_summary','summary'),open=briefPick(b,'open_questions','pending_question'),
    tried=briefPick(b,'attempted'),product=briefPick(b,'product_advised'),price=briefPick(b,'price_quoted_vnd');
  const facts=confirmedBriefFacts(b,skuNames);
  const hasFacts=Object.keys(facts).length>0;
  const meta=[b.channel?['Kênh',chLabel(b.channel)]:null,b.customer_phone?['Số điện thoại',displayText(b.customer_phone)]:null,
    b.call_date?['Ngày liên hệ',ctxDate(b.call_date)]:null,
    h?.created_at?['Ghi nhận bàn giao',ctxDate(h.created_at)]:null,
    b.generated_at&&ctxDate(b.generated_at)!==ctxDate(h?.created_at)?['Mốc dữ liệu của brief',ctxDate(b.generated_at)]:null,
    !briefEmpty(b.identity_status)?['Tình trạng định danh',displayLabel(b.identity_status)]:null,
    b.sentiment?['Tâm trạng khách',displayLabel(b.sentiment)]:null].filter(Boolean);
  const advised=[product&&['Sản phẩm đã tư vấn',ctxBody(product[0],product[1],false,skuNames)],
    price&&['Giá đã báo',ctxBody(price[0],price[1],false,skuNames)],
    !briefEmpty(b.promo_code)&&['Mã ưu đãi',`<p class="ctx-text">${esc(safeText(b.promo_code))}</p>`]].filter(Boolean);
  const any=next||reason||summary||open||tried||advised.length||hasFacts||intent;
  const reasonLabel=reason?displayReason(reason[1]):'';
  const extraReasons=detail?String(detail[1]).split(',').map(displayReason).filter(x=>x!=='Chưa xác định'&&x!==reasonLabel):[];
  return `${next?`<section class="ctx-callout"><h3 class="ctx-label">Bước tiếp theo</h3>${ctxBody(next[0],next[1],false,skuNames)}</section>`:''}
    ${reason?ctxSection('Lý do bàn giao',ctxBody(reason[0],reason[1],false,skuNames)+(extraReasons.length?`<p class="ctx-text is-soft">${esc([...new Set(extraReasons)].join(' · '))}</p>`:'')):''}
    ${intent?ctxSection('Ý định chính',ctxBody(intent[0],intent[1],false,skuNames)):''}
    ${summary?ctxSection('Tóm tắt hội thoại',ctxBody(summary[0],summary[1],false,skuNames)):''}
    ${open?ctxSection('Yêu cầu chưa giải quyết',ctxBody(open[0],open[1],true,skuNames),'is-open'):''}
    ${tried?ctxSection('Đã thử những gì',ctxBody(tried[0],tried[1],false,skuNames)):''}
    ${advised.length?`<section class="ctx-section ctx-advised">${advised.map(([l,html])=>`<div><h3 class="ctx-label">${esc(l)}</h3>${html}</div>`).join('')}</section>`:''}
    ${hasFacts?ctxSection('Thông tin đã xác nhận',ctxBody('facts_confirmed',facts,false,skuNames)):''}
    ${any?'':inlineNotice('Brief rỗng — không tự dựng lại nội dung bàn giao.','warning')}
    ${meta.length?`<dl class="ctx-meta">${meta.map(([k,v])=>`<div><dt>${esc(k)}</dt><dd>${esc(String(v))}</dd></div>`).join('')}</dl>`:''}`;
}
function ctxHandoff(ctx,c){
  const h=ctx.handoff;
  if(!h)return `<div class="panel-body"><div class="ctx-neutral-empty"><div class="ctx-neutral-icon">${ic('shield',18)}</div><strong>Chưa có yêu cầu bàn giao</strong><p>Nội dung bàn giao sẽ xuất hiện khi có yêu cầu chuyển nhân viên.</p></div></div>`;
  const b=h.brief_snapshot||{};
  const canAccept=c&&c.status==='active'&&['queued','unknown'].includes(h.status);
  const statusTag=statusBadge(h.status);
  return `<div class="panel-body ctx-stack">
    ${ctxHero(displayText(b.customer_name,convTitle(c)),esc(chLabel((c&&c.channel)||b.channel))+(b.customer_phone?' · '+esc(displayText(b.customer_phone)):''),statusTag,!!(c&&c.status==='active'))}
    <div class="ctx-eyebrow">Thông tin bàn giao</div>
    ${h.status==='unknown'?inlineNotice('Kết quả tạo phiếu bên ngoài chưa chắc chắn. Nhận phiên chỉ chuyển quyền hỗ trợ trong hệ thống này.','warning'):''}
    ${briefSections(b,h,ctxSkuNames(ctx.memory))}
    ${canAccept?`<button class="btn btn-primary ctx-accept" data-app-action="accept" data-handoff="${esc(h.id)}" data-cid="${esc(c.id)}">${ic('check',15)} Tiếp nhận</button>`
      :h.assigned_staff_id?inlineNotice('Đã có nhân viên tiếp nhận.'):''}</div>`;
}
function ctxProfile(ctx){
  const id=ctx.identity||{},mem=ctx.memory||{};
  if(id.status==='ambiguous')return `<div class="panel-body">${inlineNotice('Định danh khớp nhiều khách. Không hiển thị hồ sơ của bất kỳ ứng viên nào để tránh nhầm người.','warning')}</div>`;
  const msg=ctxIdentityMemo[mem.status];
  const verified=id.status==='resolved';
  const brief=ctx.handoff?.brief_snapshot||{};
  const c=ctx.conversation||{};
  const name=verified?displayText(c.customer_name||brief.customer_name,'Khách đã xác minh'):'Khách mới';
  const phone=verified?displayText(c.phone||brief.customer_phone,''):'';
  const hero=ctxHero(name,esc(phone),
    `<span class="tag ${verified?'green':'grey'}">${verified?'Đã xác minh':'Chưa xác minh'}</span>`);
  if(msg||!mem.data)return `<div class="panel-body ctx-stack">${hero}${inlineNotice(msg||'Khách chưa có hồ sơ được ghi nhớ.','warning')}</div>`;
  const p=mem.data.profile||{},facts=p.data||{},keys=Object.keys(facts);
  const groups=[['usable','Dùng được','green'],['stale','Cần xác nhận lại','amber'],['disputed','Khách đã phủ nhận','grey']];
  const factCard=(k,f)=>`<div class="ctx-fact ${f.status==='disputed'?'is-disputed':''}"><span class="ctx-fact-label">${esc(factLabel(k))}</span>
    <b class="ctx-fact-value">${esc(factValue(k,f.value,f.product_name))}</b>
    ${f.confirmation==='confirmed'||f.confirmation==='stated'? `<small class="ctx-fact-source">${f.confirmation==='confirmed'?'Khách đã xác nhận':'Khách đã cung cấp'}</small>`:''}</div>`;
  const sections=groups.map(([st,label,tone])=>{
    const rows=keys.filter(k=>((facts[k]||{}).status||'usable')===st);
    return rows.length?`<section class="ctx-section"><h3 class="ctx-label">${esc(label)} <span class="tag ${tone}">${rows.length}</span></h3>
      <div class="ctx-facts">${rows.map(k=>factCard(k,facts[k]||{})).join('')}</div></section>`:'';
  }).join('');
  return `<div class="panel-body ctx-stack">${hero}
    ${(p.stale_warnings||[]).length?inlineNotice(p.stale_warnings.join(' · '),'warning'):''}
    ${keys.length?sections:inlineNotice('Khách chưa có thông tin nào được ghi nhớ.')}
    ${p.open_questions?.length?ctxSection('Câu hỏi còn mở',ctxBody('open_questions',p.open_questions,true)):''}
    ${(p.must_not_ask||[]).length?`<p class="ctx-footnote"><b>Không hỏi lại:</b> ${esc(p.must_not_ask.map(factLabel).join(', '))}</p>`:''}</div>`;
}
function groupQuoteHistory(quotes){
  const groups=new Map();
  (quotes||[]).forEach((quote,index)=>{
    const identity=quote.variant_sku||quote.sku||(quote.product_name?`name:${quote.product_name}`:`unknown:${index}`);
    const key=JSON.stringify([identity,quote.price_quoted_vnd,quote.quoted_on,quote.promo_code]);
    const current=groups.get(key);
    if(current)current.count+=1;
    else groups.set(key,{...quote,count:1});
  });
  return [...groups.values()];
}
function ctxHistory(ctx){
  const id=ctx.identity||{},mem=ctx.memory||{};
  if(id.status==='ambiguous')return `<div class="panel-body">${inlineNotice('Không hiển thị lịch sử khi chưa xác định chính xác khách.','warning')}</div>`;
  if(!mem.data)return `<div class="panel-body">${inlineNotice(ctxIdentityMemo[mem.status]||'Chưa có lịch sử cho khách này.')}</div>`;
  const ep=(mem.data.episodic&&mem.data.episodic.items)||[],com=mem.data.commerce||{};
  const quotes=groupQuoteHistory(com.quotes_history||[]),orders=com.orders||[];
  const pending=(com.journeys||[]).filter(j=>j.pending_action||j.blocker);
  const actionLabels={'schedule.callback':'Đã đặt lịch gọi lại','handoff.transfer':'Đã chuyển nhân viên','order.create':'Đã tạo đơn','order.update':'Đã cập nhật đơn'};
  const outcomes={hen_goi_lai:'Hẹn gọi lại',chot_don:'Chốt đơn',tu_choi:'Từ chối',chuyen_may:'Chuyển nhân viên'};
  const skuNames=ctxSkuNames(mem);
  return `<div class="panel-body ctx-stack">
    ${pending.length?ctxSection('Việc còn chờ',`<ul class="ctx-list">${pending.map(j=>`<li>
      ${j.pending_action?`<b>${esc(displayText(j.pending_action))}</b>`:''}
      ${j.blocker?`<p class="ctx-text">${esc(displayText(j.blocker))}</p>`:''}
      ${j.is_stale?'<span class="tag amber">Cần xác nhận lại</span>':''}</li>`).join('')}</ul>`):''}
    ${ctxSection('Các lần liên hệ',ep.length?`<ol class="ctx-timeline">${ep.map(e=>`<li><div class="ctx-time-head"><b>${esc(ctxDate(e.date))}</b><span class="convo-channel" data-channel="${esc(e.channel)}">${ic(chIcon(e.channel),12)}${esc(chLabel(e.channel))}</span>
      ${Object.hasOwn(outcomes,e.outcome)?`<span class="tag grey">${esc(outcomes[e.outcome])}</span>`:''}</div>
      <p class="ctx-text">${esc(safeText(e.summary||'Chưa có tóm tắt hoàn thành.'))}</p>
      ${(e.actions||[]).filter(a=>Object.hasOwn(actionLabels,a.tool)).map(a=>`<p class="ctx-footnote">${esc([actionLabels[a.tool],a.order_id&&safeText(a.order_id),a.callback_at&&ctxDate(a.callback_at)].filter(Boolean).join(' · '))}</p>`).join('')}
      </li>`).join('')}</ol>`:inlineNotice('Chưa có tóm tắt lần liên hệ nào.'))}
    ${quotes.length?`<section class="ctx-section"><h3 class="ctx-label">Giá đã báo <span class="tag amber">không phải giá hiện hành</span></h3>
      <div class="ctx-table">${quotes.map(q=>`<div class="ctx-row"><span><b>${esc(displayText(q.product_name,'Sản phẩm chưa có tên hiển thị'))}</b><small>${esc(ctxDate(q.quoted_on))}${q.count>1?' · Đã báo '+q.count+' lần':''}</small>
      ${q.promo_code?`<small>Mã ưu đãi ${esc(safeText(q.promo_code))}${q.promo_still_active===false?' · Đã hết hiệu lực':''}</small>`:''}</span><b class="ctx-num">${esc(vvnd(Number(q.price_quoted_vnd)))}</b></div>`).join('')}</div></section>`:''}
    ${orders.length?ctxSection('Đơn đã ghi nhận',`<div class="ctx-table">${orders.map(o=>`<div class="ctx-row"><span>
      <b>Đơn hàng${o.order_id?' '+esc(safeText(o.order_id)):''}</b>
      ${o.variant_sku||o.product_name?`<small>${esc(displayText(o.product_name||skuNames[o.variant_sku],'')||'Biến thể '+safeText(o.variant_sku))}</small>`:''}
      </span><span class="tag grey">${esc(displayLabel(o.status,'Chưa rõ trạng thái'))}</span></div>`).join('')}</div>`):''}</div>`;
}

/* Kiểm tra trước khi gửi (giao diện theo SUDO_CODE_2026_Copilot (2).html). Chỉ hiển thị:
   các nút gọi đúng những data-app-action đã có (sửa theo patch, Vẫn gửi, Sửa tay/Sửa). */
function guardHtml(alerts,o){
  const known=alerts.filter(a=>a.expected).length;
  const attr=o.held?' data-held-alert':'';
  const items=alerts.map((a,i)=>{
    const what=a.product_name?esc(displayText(a.product_name)):'Thông tin cần kiểm tra';
    const said=a.patch?.original;
    const text=a.expected&&said
      ?`<span class="what">${what}:</span> bạn viết <del>${esc(said)}</del> nhưng căn cứ ghi <ins>${esc(displayText(a.expected))}</ins>`
      :`<span class="what">${what}:</span> ${esc(displayText(a.rule||'Con số chưa khớp'))}${a.expected?` · căn cứ ghi <ins>${esc(displayText(a.expected))}</ins>`:''}`;
    const fix=o.fix&&a.patch?`<button type="button" class="btn btn-sm guard-fix" data-app-action="${o.fix}" data-value="${i}" aria-label="Sửa ${esc(a.patch.original)} thành ${esc(a.patch.replacement)}">${ic('check',14)}Sửa thành ${esc(a.patch.replacement)}</button>`:'';
    return `<li class="guard-issue"><span class="guard-ik ${a.expected?'wrong':'unknown'}" aria-hidden="true">${a.expected?'!':'?'}</span><div class="guard-text">${text}</div>${fix}</li>`;
  }).join('');
  return `<div class="guard-card" role="region" aria-label="Kiểm tra trước khi gửi"${attr}>
    <div class="guard-head">${ic('alert',16)}<b>${alerts.length} con số trong tin của bạn ${known===alerts.length?'khác với căn cứ':'cần kiểm tra'}</b>
      ${o.dismiss?`<button type="button" class="iconbtn guard-dismiss" id="chat-guard-dismiss" data-app-action="conv-staff-dismiss" aria-label="Đóng cảnh báo" title="Đóng cảnh báo">${ic('cross',16)}</button>`:''}</div>
    <ul class="guard-issues">${items}</ul>
    <div class="guard-actions"><span class="guard-off">${o.dismiss?`Có ${alerts.length} con số cần kiểm tra, xem trong Copilot.`:'Tin chưa được gửi.'}</span><span class="guard-spacer"></span>
      <button type="button" class="btn btn-sm btn-quiet" data-app-action="${o.force}" title="Gửi nguyên văn.">${ic('arrow',14)}Vẫn gửi</button>
      <button type="button" class="btn btn-sm" data-app-action="${o.edit}">${o.editLabel}</button></div></div>`;
}

function ctxCopilotHtml(ctx,c){
  if(!c||!['queue','staff'].includes(c.owner_type))return '';
  const clientAlerts=(ctx?.copilot?.alerts||[]).slice(-3).reverse().map(alert=>vcAlertHtml(
    alert.speaker==='staff'?{...alert,title:'Nhân viên đã gửi giá lệch hệ thống'}:alert));
  if(!clientAlerts.length)return '';
  return `<div class="ops-context-block" id="chat-copilot-alerts"><div class="ops-subhead">CẢNH BÁO COPILOT</div>
    ${clientAlerts.join('')}</div>`;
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
    <div class="desc">Các cuộc trợ lý AI chuyển sang nhân viên để tiếp nhận và hỗ trợ.</div></div>
    <button class="btn" data-action="refresh">${ic('reset')} Tải lại hàng đợi</button></div>
    <div class="ops-tabs scroll-tabs" style="margin-bottom:12px">${[['queued','Đang chờ'],['unknown','Ticket chưa chắc chắn'],['accepted','Đã tiếp nhận'],['all','Tất cả']]
      .map(x=>`<button class="ops-tab ${source.queueStatus===x[0]?'selected':''}" data-app-action="queue-status" data-value="${x[0]}">${x[1]}</button>`).join('')}</div>
    ${addressRequestsPanel()}
    <div class="panel"><div class="panel-head"><h2>${source.queueStatus==='queued'?'Yêu cầu đang chờ':source.queueStatus==='unknown'?'Phiếu chưa chắc chắn':source.queueStatus==='accepted'?'Đã tiếp nhận':'Tất cả yêu cầu'}</h2>
      <span class="tag grey">${source.status==='connected'?rows.length+' bản ghi':'Chưa tải'}</span></div>
      ${source.queueError?inlineNotice(source.queueError,'warning'):''}
      ${rows.length?rows.map(h=>{const b=h.brief_snapshot||{};
        const name=displayText(b.customer_name,'Khách mới');
        const reason=displayReason(b.escalation_reason||b.reason||b.intent);
        const next=briefPick(b,'next_action','next_step');
        const open=source.handoffDetail&&source.handoffDetail.id===h.id;
        return `<article class="queue-card">
          <div class="queue-card-head"><span class="v11-convo-avatar">${esc(initials(name))}</span>
            <div class="queue-card-main"><strong>${esc(name)}</strong>
              ${!open?`<p class="queue-reason">${esc(reason)}</p>`:''}
              ${next&&!open?`<p class="queue-next"><span>Bước tiếp theo</span>${esc(ctxItems(next[1]).join(' · '))}</p>`:''}
              <div class="queue-meta"><span>${esc(dayTime(h.created_at))}</span></div></div>
            ${statusBadge(h.status)}</div>
          <div class="queue-actions">
            <button class="btn btn-sm" data-app-action="handoff-detail" data-handoff="${esc(h.id)}">${ic('eye',14)} ${open?'Ẩn chi tiết':'Chi tiết'}</button>
            <button class="btn btn-sm" data-app-action="open-conv" data-cid="${esc(h.conversation_id)}">${ic('inbox',14)} Mở hội thoại</button>
            ${['queued','unknown'].includes(h.status)?`<button class="btn btn-sm btn-primary" data-app-action="accept" data-handoff="${esc(h.id)}" data-cid="${esc(h.conversation_id)}">${ic('check',14)} Tiếp nhận</button>`:''}</div>
          ${open?`<div class="queue-detail ctx-stack">${briefSections(b,source.handoffDetail)}
            <dl class="ctx-meta"><div><dt>Cập nhật</dt><dd>${esc(dayTime(source.handoffDetail.updated_at))}</dd></div></dl></div>`:''}</article>`}).join('')
        :empty('queue','Chưa có yêu cầu nào',source.status==='connected'?'Hiện không có yêu cầu bàn giao nào đang chờ.':'Kết nối máy chủ để tải danh sách yêu cầu.')}</div>
    ${inlineNotice('Tiếp nhận sẽ chuyển quyền hỗ trợ trực tiếp trong hệ thống cho bạn.')}`;
}
/* Đổi địa chỉ giao hàng: trợ lý AI chỉ ghi nhận, nhân viên xác nhận rồi hệ thống báo lại khách. */
function addressRequestsPanel(){
  const rows=source.addressRequests||[];
  if(!rows.length)return '';
  return `<div class="panel addr-panel" style="margin-bottom:12px"><div class="panel-head"><h2>${ic('alert',16)} Yêu cầu đổi địa chỉ chờ xác nhận</h2>
      <span class="tag amber">${rows.length} yêu cầu</span></div>
    ${rows.map(r=>{const name=displayText(r.customer_name,'Khách hàng');
      return `<article class="queue-card">
        <div class="queue-card-head"><span class="v11-convo-avatar">${esc(initials(name))}</span>
          <div class="queue-card-main"><strong>${esc(name)} · Đơn ${esc(r.order_id)}</strong>
            <p class="queue-next"><span>Địa chỉ mới</span>${esc(displayText(r.address,'—'))}</p>
            <div class="queue-meta"><span>${esc(chLabel(r.channel))}</span><span>${esc(dayTime(r.created_at))}</span></div></div>
          <span class="tag amber">Chờ xác nhận</span></div>
        <div class="queue-actions">
          <button class="btn btn-sm" data-app-action="open-conv" data-cid="${esc(r.conversation_id)}">${ic('inbox',14)} Mở hội thoại</button>
          <button class="btn btn-sm" data-app-action="addr-decide" data-id="${esc(r.id)}" data-value="reject">${ic('cross',14)} Từ chối</button>
          <button class="btn btn-sm btn-primary" data-app-action="addr-decide" data-id="${esc(r.id)}" data-value="approve">${ic('check',14)} Xác nhận đổi</button></div></article>`}).join('')}</div>`;
}
async function decideAddressRequest(id,approve){
  if(!settings.staffId){toast('Nhập mã nhân viên trong Cài đặt trước khi xác nhận.');go('/workspace/settings');return}
  let note=null;
  if(!approve){note=window.prompt('Lý do chưa đổi được địa chỉ (sẽ báo cho khách, có thể để trống):','');if(note===null)return}
  const res=await api('/staff/address-requests/'+encodeURIComponent(id)+'/decision',{method:'POST',body:{staff_id:settings.staffId,approve,note:note||null}});
  if(!res.ok){toast(res.message||'Không xử lý được yêu cầu.');refreshData(true);return}
  toast(approve?'Đã xác nhận đổi địa chỉ và báo cho khách.':'Đã từ chối và báo cho khách.');
  refreshData(true);
}
function renderRecordings(){
  const r=audio.result;
  return `<div class="page-head"><div><div class="eyebrow">VOICE OPERATIONS</div><h1>Audio</h1>
    <div class="desc">Phân tích bản ghi đã có bằng pipeline offline của hệ thống: nhận dạng tiếng nói, tách người nói, chuẩn hoá và trích xuất thông tin. Không chạy luồng bán hàng, không ghi bộ nhớ khách.</div></div></div>
  <div class="two-cols recording-layout">
    <div class="panel recording-upload"><div class="panel-head"><h2>Tải tệp audio</h2>${ic('audio')}</div>
      <div class="panel-body stack">
        <label class="field"><span class="field-label">Chọn tệp audio</span><input id="audio-upload" class="input" type="file" accept="audio/*" ${audio.running?'disabled':''} /></label>
        <div id="audio-preview" class="notice">${ic('file')} ${audio.file?esc(audio.file.name)+' · '+(audio.file.size/1048576).toFixed(2)+' MiB':'Chưa chọn tệp.'}</div>
        ${audio.error?inlineNotice(audio.error,'warning'):''}
        <label class="field"><span class="field-label">Ngày ghi âm</span><input class="input" type="date" value="${esc(audio.date)}" data-app-input="audio-date" /><small>Ngày cuộc gọi diễn ra, dùng để tính “mai”, “ngày kia” và các ngày thiếu năm.</small></label>
        <label class="field"><span class="field-label">Kênh</span><select class="select" data-app-change="audio-channel">${CHANNELS.map(c=>`<option value="${c.id}" ${audio.channel===c.id?'selected':''}>${c.label}</option>`).join('')}</select></label>
        <label class="field"><span class="field-label">Mã bản ghi</span><input class="input" value="${esc(audio.recId)}" placeholder="để trống sẽ tự sinh" data-app-input="audio-id" /></label>
        <button class="btn btn-primary" data-app-action="audio-run" ${!audio.file||audio.running?'disabled':''}>${ic('arrow')} ${audio.running?'Đang xử lý…':'Gửi phân tích'}</button>
        <span class="tiny muted">Tối đa 50 MiB. Tên tệp gốc không được gửi đi (luôn là uploaded-audio). Quá trình chạy trên máy chủ, có thể mất tới 2 phút.</span></div></div>
    <div class="panel"><div class="panel-head"><h2>Kết quả xử lý</h2>
      <span class="tag ${r?'green':'grey'}">${r?'Đã có kết quả':'Chưa có dữ liệu'}</span></div>
      ${audio.running?`<div class="panel-body stack">${empty('reset',audio.phase==='uploading'?'Đang tải lên':'Đang xử lý',
            audio.phase==='uploading'?'Đang gửi tệp lên máy chủ.':'Đang nhận dạng tiếng nói và trích xuất thông tin.')}</div>`
        :audio.error?`<div class="panel-body stack">${inlineNotice(audio.error,'warning')}
          <span class="tiny muted">Kiểm tra lỗi và thử gửi lại khi phù hợp.</span></div>`
        :!r?empty('audio','Chưa có bản phân tích','Tải tệp ghi âm và bấm Gửi phân tích để xem kết quả.')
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
function renderV11Channels(){let rows=source.status==='connected'?v11Channels():[];let search=extra.channelSearch.toLowerCase(),filtered=rows.filter(r=>(r.name+' '+chLabel(r.name)).toLowerCase().includes(search));return `${opsHead('CUSTOMER OPERATIONS','Kênh tương tác','Theo dõi lưu lượng hội thoại theo từng kênh.',opsBtn('Làm mới','refresh','reset'))}
<section class="v11-card"><div class="v11-table-controls"><div class="v11-search-line">${ic('search',17)}<input id="v11-channel-search" value="${esc(extra.channelSearch)}" placeholder="Tìm theo tên kênh..." aria-label="Tìm kiếm kênh"/></div><span class="v11-muted">Chỉ xem</span></div><div class="v11-table-wrap"><table class="v11-table"><thead><tr><th>Kênh</th><th>Hội thoại đã tải</th><th>Chưa kết thúc</th><th>Hoạt động gần nhất</th><th>Trạng thái</th></tr></thead><tbody>${filtered.map(r=>`<tr><td><span class="v11-channel-symbol">${ic('message',16)}</span><b>${esc(chLabel(r.name))}</b> </td><td>${r.count}</td><td>${r.open}</td><td>${esc(r.last?new Date(r.last).toLocaleDateString('vi-VN'):'—')}</td><td><span class="tag green">Đang hoạt động</span></td></tr>`).join('')}</tbody></table>${!filtered.length?empty('channels',source.status==='connected'?'Không tìm thấy kênh':'Chưa có dữ liệu kênh',source.status==='connected'?'Thử từ khóa khác hoặc làm mới dữ liệu.':'Kết nối máy chủ để tải danh sách hội thoại.'):''}</div></section>`}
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
  return `${opsHead('CUSTOMER OPERATIONS','Liên hệ','Danh sách khách hàng đã xác minh từ các phiên hội thoại.',opsBtn('Mở hội thoại','to-inbox','inbox'))}
  <section class="v11-card"><div class="v11-table-controls">
    <div class="v11-search-line">${ic('search',17)}<input id="v11-contact-search" value="${esc(extra.contactSearch)}" placeholder="Tìm theo mã khách..." aria-label="Tìm liên hệ"/></div>
    <span class="v11-muted">Chỉ xem · Chi tiết hiển thị trong từng hội thoại</span></div>
  <div class="v11-table-wrap"><table class="v11-table"><thead><tr><th>Khách hàng</th><th>Kênh đã dùng</th><th>Phiên đã tải</th><th>Lần gần nhất</th><th>Nhận dạng</th></tr></thead>
  <tbody>${filtered.map(x=>`<tr><td><div class="v11-contact-cell"><span class="v11-convo-avatar">KH</span><span class="v11-contact-name"><b>Khách hàng</b></span></div></td>
    <td><div class="ctx-chips">${[...x.channels].map(ch=>`<span class="convo-channel" data-channel="${esc(ch)}">${ic(chIcon(ch),12)}${esc(chLabel(ch))}</span>`).join('')}</div></td><td class="ctx-num">${x.sessions}</td>
    <td>${esc(x.last?dayTime(x.last):'—')}</td>
    <td>${opsTag(x.identity==='resolved'?'Đã xác minh':x.identity==='ambiguous'?'Khớp nhiều khách':'Chưa xác minh','muted')}</td></tr>`).join('')}</tbody></table>
  ${!filtered.length?empty('users',source.status==='connected'?'Chưa có liên hệ nào':'Chưa tải dữ liệu',
    source.status==='connected'?'Chỉ các phiên đã xác minh danh tính mới hiển thị tại đây.':'Kết nối máy chủ để tải danh sách liên hệ.'):''}</div></section>`;
}

/* ── Lịch hẹn gọi lại ── dữ liệu thật từ backend ──
   GET  /staff/callbacks?status=…      → {callbacks:[…], rules:{week,sunday,holidays}}
   GET  /staff/callbacks/{id}          → một cuộc hẹn
   POST /staff/callbacks/{id}/outcome  → {staff_id, outcome, callback_at?, note?}
   Lịch do Agent chốt với khách qua tool schedule_callback; host lưu vào SQLite. Trang này
   chỉ đọc và cập nhật kết quả, không tự dựng dữ liệu: luật giờ gọi (LN-01/LN-02) do máy
   chủ áp và trả về trong `rules`, giờ hẹn bị dời thì máy chủ trả kèm moved_from. Số điện
   thoại đã qua PII vault nên ở đây chỉ còn 4 số cuối. */
const pad2=n=>String(n).padStart(2,'0');
const CB_DOW=['Chủ nhật','Thứ Hai','Thứ Ba','Thứ Tư','Thứ Năm','Thứ Sáu','Thứ Bảy'];
/* callback_at là giờ địa phương 'YYYY-MM-DDTHH:MM' (không múi giờ), đúng như máy chủ lưu. */
const cbMoment=v=>{const d=new Date(String(v||'').replace(' ','T'));return isNaN(d)?null:d};
const cbDay=d=>CB_DOW[d.getDay()]+' '+pad2(d.getDate())+'/'+pad2(d.getMonth()+1);
const cbTime=d=>pad2(d.getHours())+':'+pad2(d.getMinutes());
const cbDM=d=>pad2(d.getDate())+'/'+pad2(d.getMonth()+1);
const cbKey=d=>d.getFullYear()+'-'+pad2(d.getMonth()+1)+'-'+pad2(d.getDate());
const cb={items:null,rules:null,loading:false,error:null,filter:'open',search:'',
  selected:null,form:null,busy:false,info1:true,info2:true,more:false,modal:null,simulationNow:null};
let cbPollTimer=null,cbStream=null,cbReloadPending=false,cbRevision=0,cbCursor=0;
const cbScope={id:null,item:null,revision:0};
function cbScopedId(){
  if(route==='/workspace')return conv.id;
  if(route.startsWith('/workspace/calls/'))return vc.call?.conversation_id||null;
  return null;
}
function cbScopeHtml(id){
  const row=id&&cbScope.id===id?cbScope.item:null;
  return row?'<div class="ops-status-row"><span>Lịch gọi lại tiếp theo</span><b>'+
    esc(dayTime(row.callback_at))+' · '+esc(row.status==='noanswer'?'Không nghe máy':'Đã hẹn')+'</b></div>':'';
}
async function cbScopeLoad(){
  const id=cbScopedId(),revision=++cbScope.revision;
  if(!id||demoMode)return;
  if(cbScope.id!==id){cbScope.id=id;cbScope.item=null}
  const res=await api('/staff/callbacks?status=open&limit=1&conversation_id='+encodeURIComponent(id));
  if(revision!==cbScope.revision||id!==cbScopedId()||!res.ok)return;
  cbScope.item=(res.data?.callbacks||[]).find(row=>row.conversation_id===id)||null;
  const node=document.querySelector('#staff-next-callback');
  if(node)node.innerHTML=cbScopeHtml(id);
}
function cbStaffRoute(){return route==='/workspace/callbacks'||route==='/workspace'||route.startsWith('/workspace/calls/')}
function cbStartEvents(){
  if(cbStream||demoMode||!window.EventSource||!apiBaseUrl())return;
  const es=new EventSource(apiBaseUrl()+'/staff/callback-events'+(cbCursor?'?after_id='+cbCursor:''));
  cbStream=es;
  const changed=event=>{
    if(es!==cbStream)return;
    const next=Number(event.lastEventId);
    if(next&&next<=cbCursor)return;
    if(next)cbCursor=next;
    if(route==='/workspace/callbacks'){cbRevision++;cbLoad();return}
    let data={};try{data=JSON.parse(event.data)||{}}catch{return}
    if(cbScopedId()&&(!data.conversation_id||data.conversation_id===cbScopedId()))cbScopeLoad();
  };
  es.addEventListener('callback.scheduled',changed);
  es.addEventListener('callback.updated',changed);
  es.onopen=()=>{if(es===cbStream){if(route==='/workspace/callbacks'){cbRevision++;cbLoad()}else cbScopeLoad()}};
  es.onerror=()=>{if(es===cbStream&&es.readyState===2){es.close();cbStream=null}};
}
function cbStopEvents(){if(cbStream){cbStream.close();cbStream=null}cbCursor=0}
function cbStartPolling(){
  if(cbPollTimer)return;
  cbPollTimer=setTimeout(()=>{
    cbPollTimer=null;
    if(cbStaffRoute()){
      if(route!=='/workspace')cbStartEvents();
      if(route==='/workspace/callbacks')cbLoad();else cbScopeLoad();
      cbStartPolling();
    }
  },15000);
  cbPollTimer?.unref?.();
}
const CB_TABS=[['open','Cần gọi'],['today','Hôm nay'],['overdue','Quá hạn'],['moved','Đã dời'],
  ['done','Đã xử lý'],['all','Tất cả']];
const cbIsOpen=c=>c.status==='scheduled'||c.status==='noanswer';
const cbAt=c=>cbMoment(c.callback_at);
const cbNow=()=>cb.simulationNow?new Date(cb.simulationNow):new Date();
const cbOverdue=c=>{const at=cbAt(c);return cbIsOpen(c)&&!!at&&at<cbNow()};
const cbSelected=()=>(cb.items||[]).find(c=>c.id===cb.selected)||null;
const cbPhone=c=>{const v=(c.identifiers||{});return c.callback_phone||v.phone||v.zalo_id||v.fb_id||'Chưa có số'};
const cbContactLabel=c=>c.identifiers?.phone?'Số điện thoại':c.identifiers?.zalo_id?'Zalo ID':c.identifiers?.fb_id?'Facebook ID':'Liên hệ';
const cbWho=c=>displayText(c.customer_ref,'Khách chưa xác minh');
function cbRel(at){
  if(!at)return '';
  const diff=Math.round((at-cbNow())/60000),a=Math.abs(diff);
  const t=a<60?a+' phút':a<1440?Math.floor(a/60)+' giờ'+(a%60?' '+a%60+' phút':''):Math.floor(a/1440)+' ngày';
  return diff<0?'quá hạn '+t:'còn '+t;
}
async function cbLoad(){
  if(cb.loading){cbReloadPending=true;return}
  const revision=cbRevision;
  cb.loading=true;cb.error=null;cbPaint();
  const res=await api('/staff/callbacks?status=all&limit=100');
  cb.loading=false;
  if(revision!==cbRevision){cbReloadPending=false;return cbLoad()}
  if(!res.ok){cb.error=res.message||'Không tải được lịch hẹn.';cb.items=cb.items||[];cbPaint();if(cbReloadPending){cbReloadPending=false;cbLoad()}return}
  const body=res.data||{};
  cb.items=Array.isArray(body.callbacks)?body.callbacks:[];
  cb.rules=body.rules||cb.rules;
  cb.simulationNow=cbMoment(body.simulation_now||'');
  if(!cb.items.some(c=>c.id===cb.selected))cb.selected=cbFiltered()[0]?.id||null;
  cbPaint();
  if(cbReloadPending){cbReloadPending=false;cbLoad()}
}
function cbMatches(c,filter){
  const at=cbAt(c),endToday=cbNow();endToday.setHours(23,59,59,999);
  return filter==='open'?cbIsOpen(c):filter==='today'?(cbIsOpen(c)&&!!at&&at<=endToday)
    :filter==='overdue'?cbOverdue(c):filter==='moved'?!!c.moved_from
    :filter==='done'?!cbIsOpen(c):true;
}
function cbFiltered(){
  const q=cb.search.trim().toLowerCase();
  return (cb.items||[]).filter(c=>cbMatches(c,cb.filter)
    &&(!q||[c.customer_ref,cbPhone(c),c.note,c.callback_at,c.conversation_id].join(' ').toLowerCase().includes(q)))
    .sort((a,b)=>String(a.callback_at).localeCompare(String(b.callback_at)));
}
function cbGroups(rows){
  const now=cbNow(),tomorrow=new Date(now);tomorrow.setDate(now.getDate()+1);tomorrow.setHours(0,0,0,0);
  const after=new Date(tomorrow);after.setDate(tomorrow.getDate()+1);
  const g=[['Quá hạn','overdue',[]],['Hôm nay','',[]],['Ngày mai','',[]],['Sắp tới','',[]],['Đã xử lý','done',[]]];
  rows.forEach(c=>{const at=cbAt(c);
    if(!cbIsOpen(c))g[4][2].push(c);
    else if(cbOverdue(c))g[0][2].push(c);
    else if(!at||at<tomorrow)g[1][2].push(c);
    else if(at<after)g[2][2].push(c);
    else g[3][2].push(c)});
  return g.filter(x=>x[2].length);
}
function cbStatusTag(c){
  const [label,tone]=c.status==='done'?['Đã gọi','done']:c.status==='cancelled'?['Đã hủy','cancelled']
    :cbOverdue(c)?['Quá hạn','overdue']:c.status==='noanswer'?['Không nghe máy','noanswer']:['Chờ gọi','waiting'];
  return `<span class="cb-status is-${tone}">${label}</span>`;
}
function cbRow(c){
  const at=cbAt(c),sel=cb.selected===c.id?'is-selected':'',late=cbOverdue(c)?'is-overdue':'';
  return `<button class="cb-row ${sel} ${late}" type="button" data-app-action="cb-select" data-value="${esc(c.id)}" aria-pressed="${cb.selected===c.id}">
    <span class="cb-time"><b>${esc(at?cbTime(at):'—')}</b><small>${esc(at?cbDM(at):'')}</small></span>
    <span class="cb-main"><strong class="cb-row-name">${esc(cbWho(c))}</strong>
      <span class="cb-reason" title="${esc(safeText(c.note))}">${esc(safeText(c.note)||'Chưa có lý do hẹn')}</span>
      <span class="cb-chips"><i class="cb-chip" data-channel="${esc(c.channel)}">${ic(chIcon(c.channel),12)}${esc(chLabel(c.channel))}</i>
        <i class="cb-chip is-customer">${esc(cbPhone(c))}</i>
        ${c.moved_from?'<i class="cb-chip is-moved">Đã dời lịch</i>':''}
        ${c.attempts?`<i class="cb-chip">Đã gọi ${c.attempts} lần</i>`:''}</span></span>
    ${cbStatusTag(c)}</button>`;
}
function cbListHtml(){
  if(cb.items===null)return cb.loading?empty('reset','Đang tải lịch hẹn','')
    :empty('calendar','Chưa tải được lịch hẹn','Kiểm tra kết nối máy chủ trong Cài đặt rồi thử lại.');
  const rows=cbFiltered();
  if(!rows.length)return empty('calendar','Không có cuộc hẹn nào',
    cb.items.length?'Thử đổi bộ lọc hoặc xóa từ khóa tìm kiếm.':'Agent chưa chốt lịch gọi lại nào với khách.');
  return cbGroups(rows).map(([title,tone,list])=>`<section class="cb-group"><h3 class="cb-group-title ${tone==='overdue'?'is-overdue':''}">${esc(title)} <span>${list.length}</span></h3>${list.map(cbRow).join('')}</section>`).join('');
}
function cbTabsHtml(){
  return CB_TABS.map(([id,label])=>`<button class="${cb.filter===id?'selected':''}" data-app-action="cb-filter" data-value="${id}">${label}<span>${(cb.items||[]).filter(c=>cbMatches(c,id)).length}</span></button>`).join('');
}
function cbNextHtml(){
  const open=(cb.items||[]).filter(cbIsOpen).sort((a,b)=>String(a.callback_at).localeCompare(String(b.callback_at)));
  const late=open.filter(cbOverdue).length,next=open[0];
  const endToday=cbNow();endToday.setHours(23,59,59,999);
  const today=open.filter(c=>{const at=cbAt(c);return !!at&&at<=endToday}).length;
  const head=cb.items===null?'Chưa tải lịch hẹn'
    :today?`Hôm nay còn ${today} cuộc cần gọi`:'Hôm nay không còn cuộc nào cần gọi';
  return `<div class="cb-summary"><div class="cb-summary-info">${ic('calendar',17)}
      <strong>${head}${late?` · <span class="cb-late">${late} quá hạn</span>`:''}</strong>
      ${cb.simulationNow?`<span class="tiny muted">Giờ mô phỏng: ${esc(cbTime(cb.simulationNow))} · ${esc(cbKey(cb.simulationNow))}</span>`:''}
      ${next?`<button class="cb-next-link" data-app-action="cb-select" data-value="${esc(next.id)}" title="Mở cuộc hẹn này">${cbOverdue(next)?'Cần gọi trước':'Tiếp theo'}: ${esc(cbWho(next))} · ${esc(cbTime(cbAt(next)))} · ${esc(cbRel(cbAt(next)))} ›</button>`:''}</div>
    <span class="cb-pill-live" title="Lịch hẹn do Agent chốt với khách, lưu trong SQLite của máy chủ."><i class="cb-dot"></i>Dữ liệu máy chủ</span>
    <button class="btn cb-pill-btn" data-app-action="cb-reload" ${cb.loading?'disabled':''}>${ic('reset',15)} Tải lại</button></div>`;
}
function cbHoursHtml(){
  const r=cb.rules;
  if(!r)return '<span class="cb-hours-state">Giờ gọi hợp lệ do máy chủ quy định.</span>';
  return `<span class="cb-hours-state">Giờ gọi: T2–T7 ${esc(r.week.open)}–${esc(r.week.close)} · CN ${esc(r.sunday.open)}–${esc(r.sunday.close)}
      ${(r.holidays||[]).length?'· Nghỉ '+esc((r.holidays||[]).map(d=>d.slice(8,10)+'/'+d.slice(5,7)+'/'+d.slice(0,4)).join(', ')):''}</span>
    <span class="cb-hours-note">${esc(r.source||'')} · máy chủ tự dời lịch ngoài khung giờ</span>`;
}
function cbInfoHtml(c){
  const kv=(k,v)=>`<dt>${esc(k)}</dt><dd>${esc(v==null||v===''?'Chưa có':String(v))}</dd>`;
  const at=cbAt(c),moved=cbMoment(c.moved_from);
  return `<div class="cb-business">
    <details class="cb-info" ${cb.info1?'open':''}><summary data-app-action="cb-info" data-value="1">${ic('clock',15)}
      Thông tin cuộc hẹn<span class="cb-chev">${ic('chevron-down',13)}</span></summary>
      <dl class="cb-kv">${kv('Giờ hẹn',at?cbDay(at)+' · '+cbTime(at):c.callback_at)}
        ${moved?kv('Khách hẹn ban đầu',cbDay(moved)+' · '+cbTime(moved)):''}
        ${c.move_reason?kv('Lý do dời',c.move_reason):''}
        ${kv('Số lần đã gọi',c.attempts+' lần')}${kv('Người phụ trách',c.assigned_staff_id)}
        ${kv('Nguồn',c.source==='agent'?'Agent chốt với khách':c.source)}
        ${kv('Tạo lúc',dayTime(c.created_at))}${kv('Cập nhật',dayTime(c.updated_at))}</dl></details>
    <details class="cb-info" ${cb.info2?'open':''}><summary data-app-action="cb-info" data-value="2">${ic('user',15)}
      Khách hàng<span class="cb-chev">${ic('chevron-down',13)}</span></summary>
      <dl class="cb-kv">${kv('Mã khách',c.customer_ref)}
        ${c.callback_phone?kv('Số gọi lại',c.callback_phone):''}
        ${c.identifiers?.fb_id?kv('Facebook ID',c.identifiers.fb_id):''}
        ${c.identifiers?.zalo_id?kv('Zalo ID',c.identifiers.zalo_id):''}
        ${!c.callback_phone&&!c.identifiers?.fb_id&&!c.identifiers?.zalo_id?kv(cbContactLabel(c),cbPhone(c)):''}
        ${kv('Kênh',chLabel(c.channel))}${kv('Ngày nghiệp vụ',c.call_date)}
        ${kv('Nhận dạng',displayLabel(c.identity_status))}
        ${kv('Hội thoại',displayLabel(c.conversation_status))}</dl></details></div>`;
}
function cbActionsHtml(c){
  const open=cbIsOpen(c),busy=cb.busy?'disabled':'';
  return `<div class="cb-actions">
    <button class="btn btn-primary cb-call" data-app-action="cb-open-conv" data-value="${esc(c.conversation_id)}">${ic('message',15)} Mở hội thoại</button>
    ${open?`<button class="btn cb-secondary" data-app-action="cb-done" ${busy}>${ic('check',15)} Đã gọi xong</button>
      <button class="btn cb-secondary" data-app-action="cb-noanswer" ${busy}>${ic('phone',15)} Không nghe máy</button>
      <button class="btn cb-secondary" data-app-action="cb-edit" ${busy}>${ic('calendar',15)} Dời lịch</button>`:''}
    <div class="cb-more"><button class="btn cb-secondary cb-more-btn" data-app-action="cb-more" aria-expanded="${cb.more?'true':'false'}" aria-label="Thao tác khác"><span aria-hidden="true">···</span></button>
      <div class="cb-dropdown" ${cb.more?'':'hidden'}>${open?`<button data-app-action="cb-cancel" class="is-danger" ${busy}>Hủy lịch</button>`:''}
        <button data-app-action="cb-rules">Quy tắc giờ gọi</button></div></div></div>`;
}
function cbDetailHtml(){
  if(cb.form)return cbFormHtml();
  if(cb.error)return `<div class="cb-detail-empty"><div class="panel-body">${inlineNotice(cb.error,'warning')}</div></div>`;
  const c=cbSelected();
  if(!c)return `<div class="cb-detail-empty">${empty('calendar','Chọn một cuộc hẹn','Giờ hẹn, lý do khách hẹn và thông tin khách sẽ hiện ở đây.')}</div>`;
  const at=cbAt(c),open=cbIsOpen(c);
  return `<div class="ws-head cb-panel-heading"><div><h2 class="cb-panel-title">Chi tiết cuộc hẹn</h2>
      <div class="tiny muted">${esc(c.source==='agent'?'Agent đã hẹn với khách':'Lịch gọi lại')}</div></div>${cbStatusTag(c)}</div>
    <div class="ws-body cb-detail-scroll">
      <div class="cb-identity"><div class="cb-avatar">${ic('user',18)}</div>
        <div class="cb-identity-main"><h3>${esc(cbWho(c))}</h3><p>${esc(cbPhone(c))} · ${esc(chLabel(c.channel))}</p></div>
        <div class="cb-schedule">${ic('calendar',19)}<div><span class="cb-schedule-day">${esc(at?cbDay(at):'—')}</span>
          <strong class="cb-when-time">${esc(at?cbTime(at):c.callback_at)}<small>(${esc(open?cbRel(at):displayLabel(c.status))})</small></strong></div></div></div>
      ${c.moved_from?`<div class="cb-moved">${ic('alert',16)}<span>Giờ hẹn trước đó là <b>${esc(cbDay(cbMoment(c.moved_from))+' '+cbTime(cbMoment(c.moved_from)))}</b>.${c.move_reason?' Lý do dời: '+esc(c.move_reason)+'.':''}</span></div>`:''}
      <section class="cb-block"><h3 class="cb-block-title">Lý do khách hẹn gọi lại</h3>
        <p class="cb-note-text">${esc(safeText(c.note)||'Agent không ghi lý do cho cuộc hẹn này.')}</p></section>
      ${cbActionsHtml(c)}
      ${c.outcome?`<section class="cb-block"><h3 class="cb-block-title">Kết quả nhân viên ghi</h3>
        <p class="cb-note-text">${esc(safeText(c.outcome))}</p></section>`:''}
      ${cbInfoHtml(c)}
      ${c.attempts>=2?`<div class="cb-notice">${ic('alert',15)}<span>Đã gọi ${c.attempts} lần chưa gặp khách. Theo quy trình COD, hai cuộc phải cách nhau tối thiểu 3 giờ.</span></div>`:''}
      ${c.identity_status!=='resolved'?`<div class="cb-notice">${ic('alert',15)}<span>Hội thoại này chưa xác minh được danh tính khách, nên chưa có mã khách hàng.</span></div>`:''}
    </div>`;
}
/* Dời lịch: giờ mới do máy chủ chuẩn hóa theo LN-01/LN-02 và trả về giờ thật. */
function cbFormHtml(){
  const f=cb.form;
  return `<div class="ws-head cb-panel-heading"><div><h2 class="cb-panel-title">Dời lịch hẹn</h2>
      <div class="tiny muted">Máy chủ tự dời nếu giờ mới ngoài khung giờ gọi</div></div></div>
    <div class="ws-body cb-detail-scroll cb-form">
      <div class="cb-form-row"><label class="field"><span class="field-label">Ngày hẹn</span><input class="input" type="date" id="cb-f-date" value="${esc(f.date)}" /></label>
        <label class="field"><span class="field-label">Giờ hẹn</span><input class="input" type="time" id="cb-f-time" value="${esc(f.time)}" /></label></div>
      <label class="field"><span class="field-label">Ghi chú cho lần gọi sau</span><textarea class="input" id="cb-f-note" rows="3" placeholder="Vì sao dời, cần chuẩn bị gì">${esc(f.note)}</textarea></label>
      <div id="cb-preview">${f.error?inlineNotice(esc(f.error),'warning'):inlineNotice('Giờ mới sẽ được máy chủ kiểm tra theo giờ làm việc trước khi lưu.')}</div>
      <div class="cb-actions cb-form-actions"><button class="btn btn-primary" data-app-action="cb-save" ${cb.busy?'disabled':''}>${ic('check',15)} Lưu lịch mới</button>
        <button class="btn cb-secondary" data-app-action="cb-form-close">Bỏ qua</button></div>
      ${cbHoursHtml()}</div>`;
}
function cbModalHtml(){
  if(cb.modal!=='rules')return '';
  const r=cb.rules||{week:{},sunday:{},holidays:[]};
  return `<div class="cb-modal-scrim" data-app-action="cb-modal-close"><div class="cb-modal" role="dialog" aria-modal="true" aria-label="Quy tắc giờ gọi">
    <div class="cb-modal-head"><h2>Quy tắc giờ gọi</h2>
      <button class="cb-round" data-app-action="cb-modal-close" aria-label="Đóng">${ic('cross',15)}</button></div>
    <div class="cb-note-content"><b>Khung giờ gọi</b>Thứ Hai – Thứ Bảy: ${esc(r.week.open||'')}–${esc(r.week.close||'')}
Chủ nhật: ${esc(r.sunday.open||'')}–${esc(r.sunday.close||'')}
${(r.special_hours||[]).map(x=>`Ngày ${esc(x.date)}: ${esc(x.open)}–${esc(x.close)}`).join('\n')}

<b>Ngày nghỉ</b>${esc((r.holidays||[]).join(', ')||'Chưa có')}

Máy chủ áp luật này cho cả lịch do Agent chốt và lịch nhân viên dời: giờ ngoài khung hoặc trúng ngày nghỉ được dời sang khung hợp lệ gần nhất, và giờ khách đã hẹn được giữ lại để báo khách.
<b>Nguồn</b>${esc(r.source||'LN-01, LN-02')}</div>
    <div class="cb-modal-actions"><button class="btn cb-secondary" data-app-action="cb-modal-close">Đóng</button></div></div></div>`;
}
function cbPaint(){
  const listTop=document.querySelector('#cb-list')?.scrollTop;
  const detailTop=document.querySelector('.cb-detail-scroll')?.scrollTop;
  const set=(id,html)=>{const n=document.querySelector('#'+id);if(n)n.innerHTML=html};
  set('cb-next',cbNextHtml());set('cb-tabs',cbTabsHtml());set('cb-list',cbListHtml());
  set('cb-detail',cbDetailHtml());set('cb-hours',cbHoursHtml());
  const count=document.querySelector('#cb-count');
  if(count)count.textContent=(cb.items||[]).length+' cuộc đã tải';
  if(listTop!==undefined&&document.querySelector('#cb-list'))document.querySelector('#cb-list').scrollTop=listTop;
  if(detailTop!==undefined&&document.querySelector('.cb-detail-scroll'))document.querySelector('.cb-detail-scroll').scrollTop=detailTop;
}
function renderCallbacks(){
  cbStartEvents();
  cbStartPolling();
  if(cb.items===null&&!cb.loading)cbLoad();
  return `${opsHead('CUSTOMER OPERATIONS','Lịch hẹn gọi lại','Các cuộc Agent đã hẹn gọi lại khách, lưu trên máy chủ. Nhân viên gọi rồi ghi kết quả tại đây.',
    `<button class="btn btn-sm cb-pill-btn cb-rules-btn" data-app-action="cb-rules" title="Quy tắc giờ gọi" aria-label="Quy tắc giờ gọi">${ic('clock',14)} Quy tắc giờ gọi</button>`)}
  <div id="cb-next">${cbNextHtml()}</div>
  <section class="cb-layout">
    <div class="ws-card cb-list-card">
      <div class="ws-head cb-panel-heading"><h2 class="cb-panel-title">Danh sách cuộc hẹn</h2>
        <span class="tiny muted" id="cb-count">${(cb.items||[]).length} cuộc đã tải</span></div>
      <div class="cb-list-controls">
        <label class="cb-search">${ic('search',16)}<input id="cb-search" placeholder="Tìm mã khách, số điện thoại, lý do..." value="${esc(cb.search)}" autocomplete="off" aria-label="Tìm cuộc hẹn" /></label>
        <div class="cb-filters" id="cb-tabs">${cbTabsHtml()}</div></div>
      <div class="ws-body cb-list-scroll" id="cb-list">${cbListHtml()}</div></div>
    <div class="ws-card cb-detail-card" id="cb-detail">${cbDetailHtml()}</div></section>
  <footer class="cb-footer" id="cb-hours">${cbHoursHtml()}</footer>
  ${cbModalHtml()}`;
}
async function cbOutcome(outcome,extra){
  const c=cbSelected();
  if(!c||cb.busy)return;
  if(!settings.staffId){toast('Nhập mã nhân viên trong Cài đặt trước khi ghi kết quả.');go('/workspace/settings');return}
  const revision=cbRevision;
  cb.busy=true;cb.more=false;cbPaint();
  const res=await api('/staff/callbacks/'+encodeURIComponent(c.id)+'/outcome',
    {method:'POST',body:Object.assign({staff_id:settings.staffId,outcome},extra||{})});
  cb.busy=false;
  if(!res.ok){
    if(cb.form)cb.form.error=res.message||'Không lưu được.';
    else toast(res.message||'Không ghi được kết quả.');
    cbPaint();return;
  }
  cb.form=null;
  const saved=res.data||{};
  if(revision===cbRevision){
    cb.items=(cb.items||[]).map(x=>x.id===saved.id?Object.assign({},x,saved):x);
  }
  cbRevision++;
  toast({done:'Đã ghi nhận đã gọi xong.',noanswer:'Đã ghi nhận không nghe máy.',
    cancelled:'Đã hủy lịch hẹn.',rescheduled:'Đã dời lịch sang giờ máy chủ xác nhận.'}[outcome]||'Đã lưu.');
  cbPaint();
  cbLoad();
}
function cbAct(act,el){
  const val=el.dataset.value,c=cbSelected();
  if(act==='cb-select'){cb.selected=val;cb.form=null;cb.more=false}
  else if(act==='cb-filter'){cb.filter=val;cb.form=null;cb.more=false;
    if(!cbFiltered().some(x=>x.id===cb.selected))cb.selected=cbFiltered()[0]?.id||null}
  else if(act==='cb-info'){cb['info'+val]=!cb['info'+val];return}
  else if(act==='cb-more'){cb.more=!cb.more}
  else if(act==='cb-reload')return cbLoad();
  else if(act==='cb-rules'){cb.more=false;cb.modal='rules';render();return}
  else if(act==='cb-modal-close'){cb.modal=null;render();return}
  else if(act==='cb-open-conv'){if(val){go('/workspace');openConversation(val)}return}
  else if(act==='cb-done')return cbOutcome('done');
  else if(act==='cb-noanswer')return cbOutcome('noanswer');
  else if(act==='cb-cancel')return cbOutcome('cancelled');
  else if(act==='cb-edit'&&c){const at=cbAt(c)||new Date();cb.more=false;
    cb.form={date:cbKey(at),time:cbTime(at),note:'',error:null}}
  else if(act==='cb-form-close')cb.form=null;
  else if(act==='cb-save'){
    const f=cb.form;if(!f)return;
    if(!f.date||!f.time){f.error='Chọn ngày và giờ hẹn mới.';cbPaint();return}
    return cbOutcome('rescheduled',{callback_at:f.date+'T'+f.time,note:f.note.trim()||undefined});
  }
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
          <input class="input" id="api-url" value="${esc(settings.apiBase)}" placeholder="Để trống để dùng máy chủ hiện tại" spellcheck="false" />
          <small>${apiBaseIsSameOrigin()?'Đang dùng cùng origin: <b>'+esc(apiBaseUrl())+'</b> — không cần nhập thêm.':'Nhập địa chỉ máy chủ nếu muốn kết nối tới môi trường khác.'}</small></div>
        <div class="field"><label for="staff-id">Mã nhân viên</label>
          <input class="input" id="staff-id" value="${esc(settings.staffId||'')}" placeholder="vd: sale-01" spellcheck="false" />
          <small><b>Không phải đăng nhập.</b> Dùng để ghi nhận người tiếp nhận phiên và xử lý lịch hẹn (không chứa khoảng trắng).</small></div>
        <div class="hstack"><button class="btn btn-primary" data-action="save-api">${ic('check')} Lưu & kết nối</button>
          <button class="btn" data-action="refresh">${ic('reset')} Tải dữ liệu</button></div>
        <div class="ops-status-row"><span>Trạng thái</span><b>${source.status==='connected'?'Đã kết nối · '+esc(source.lastChecked||''):source.status==='error'?'Lỗi: '+esc(source.lastError||''):'Chưa kết nối'}</b></div></div></div></div>`;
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
      <main class="customer-body"><div class="cx-start-form" style="width:100%;max-width:420px">
        <div class="orb">${ic('message',29)}</div>
        <div class="eyebrow" style="text-align:center">CUSTOMER SERVICE</div>
        <h1 style="text-align:center">Bắt đầu trò chuyện</h1>
        <p style="text-align:center">Chọn kênh liên hệ rồi bắt đầu. Bạn không cần đăng nhập.</p>
        ${cx.error?inlineNotice(cx.error,'warning'):''}
        <div class="field"><label>Kênh liên hệ</label><select class="select" data-app-change="cx-channel">
          ${CHANNELS.map(c=>`<option value="${c.id}" ${cx.channel===c.id?'selected':''}>${c.label}</option>`).join('')}</select></div>
        <div class="field"><label for="cx-ident">${esc(field.label)}</label>
          <input id="cx-ident" class="input" type="${cx.channel==='hotline'?'tel':'text'}" inputmode="${cx.channel==='hotline'?'tel':'text'}" spellcheck="false" autocomplete="off" maxlength="64" value="${esc(cx.identifier)}" placeholder="Có thể để trống" data-app-input="cx-ident" />
          <small>Dùng để nhận ra bạn ở lần liên hệ sau, nhờ đó không phải kể lại từ đầu.</small></div>
        <div class="field cx-date-box">
          <div class="cx-date-head"><label for="cx-date">${cx.channel==='hotline'?'Ngày thực hiện gọi':'Ngày thực hiện nhắn'}</label>
            <div class="cx-date-quick">
              <button type="button" class="cx-date-chip ${cxValidDate(cx.callDate)===BTC_DEFAULT_CALL_DATE?'is-active':''}" data-app-action="cx-date-btc" title="Đặt về ngày mặc định dữ liệu BTC (15/10/2026)">Mặc định BTC</button>
              <button type="button" class="cx-date-chip" data-app-action="cx-date-next" title="Tăng thêm 1 ngày để test cuộc tiếp theo">+1 ngày</button>
            </div></div>
          <input id="cx-date" class="input" type="date" value="${esc(cxValidDate(cx.callDate))}" data-app-input="cx-date" data-app-change="cx-date" />
          <small>Mặc định 15/10/2026 (mốc dữ liệu &amp; khuyến mãi BTC); có thể chọn ngày khác.</small></div>
        ${cx.channel==='hotline'
          ?`<button class="btn btn-primary cx-start-btn" style="width:100%" data-app-action="vc-call" ${vc.starting?'disabled':''}>${ic('phone')} ${vc.starting?'Đang gọi…':'Gọi hotline'}</button>
            ${vc.error?inlineNotice(vc.error,'warning'):''}`
          :`<button class="btn btn-primary cx-start-btn" style="width:100%" data-app-action="cx-open" ${cx.starting?'disabled':''}>${ic('plus')} ${cx.starting?'Đang mở…':'Bắt đầu hội thoại'}</button>`}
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
      <div><strong>${esc(who)}</strong><small>${c.status==='closed'?'Đã kết thúc':'Đang hỗ trợ bạn'}${c.call_date?' · '+esc(fmtCallDate(c.call_date)||c.call_date):''}</small></div></div>
      <div class="hstack">${c.status==='active'?`<button class="btn btn-sm" data-app-action="cx-close">${ic('check',14)} Kết thúc</button>`:''}
      <button class="btn btn-sm" data-app-action="cx-new">${ic('plus',14)} Cuộc mới</button></div></header>
    <main class="customer-body" style="display:block;padding:0">
      <div class="chat-messages">${cx.messages.length?cx.messages.map(m=>msgRow(m,'customer')).join('')+draftRow(c.id,cx.messages,'customer')
        :`<div class="chat-welcome"><div class="chat-welcome-inner"><div class="orb">${ic('message',26)}</div><h2>Cuộc trò chuyện bắt đầu từ bạn</h2><p>Nhập câu hỏi đầu tiên để được tư vấn.</p></div></div>`}</div></main>
    <footer class="customer-bottom" style="display:block">
      ${note}
      <div class="hstack" style="margin-top:8px">
        <textarea class="input cx-composer" id="cx-input" rows="1" placeholder="${locked?'Ô soạn tin đang tạm khoá…':'Nhập câu hỏi của bạn... (Shift + Enter để xuống dòng)'}" ${locked?'disabled':''} aria-label="Nhập tin nhắn">
${esc(cx.draft)}</textarea>
        ${cx.pending?`<button class="btn" data-app-action="cx-retry">${ic('reset',15)} Kiểm tra lại</button>`:''}
        <button class="btn btn-primary" data-app-action="cx-send" ${locked?'disabled':''}>${ic('arrow')} Gửi</button></div></footer></section></div>`;
}
// ─── Operational modules · V10 ─────────────────────────────────────────────
const ops={
  doc:{title:'',content:'',file:'',version:'Nháp cục bộ',savedAt:null},
  skill:{title:'SKILL.md',content:'',file:'',version:'Nháp cục bộ',savedAt:null},
  preview:'source',skillPreview:'source',
  learningTab:'todo',
  c5:{status:null,proposals:null,loading:false,error:null,lastChecked:null,filter:'pending',selected:null,detail:null,reviewer:'',reason:'',
    /* Tổng hợp cho hai tab Cần xử lý và Cải tiến đã áp dụng: chỉ đọc các endpoint sẵn có. */
    ov:{feedback:null,gaps:null,lessons:null,releases:null,approved:[],active:null,
      loading:false,loaded:false,error:null,checkedAt:null},
    todoFilter:'all',learnView:'lessons',adv:'proposals',
    /* Phản hồi vận hành: POST/GET /improvement/feedback. Không có bản nháp cục bộ nào thay
       cho persistence; nút xuất JSON chỉ là tiện ích đọc lại cùng dữ liệu đã lưu. */
    fb:{items:null,total:0,signals:0,loading:false,error:null,sending:false,kind:'',status:'',
      form:{kind:'knowledge_gap',severity:'medium',conversation_id:'',turn_ref:'',question:'',
        description:'',expected_behavior:'',rating:'down',root_cause_hint:''}},
    /* Thiếu hụt tri thức: GET /improvement/gaps, POST .../resolve. */
    gap:{items:null,total:0,loading:false,error:null,status:'open',selected:null,detail:null,
      busy:false,form:{status:'resolved',note:'',sources:'',add_regression_case:true}},
    /* Ví dụ tốt: GET /improvement/exemplars + /releases (chỉ đọc, phát hành bằng CLI). */
    ex:{items:null,total:0,active:null,releases:null,activations:[],restart:false,
      loading:false,error:null,intent:'',selected:null},
    /* Bài học: GET /improvement/lessons, POST .../promote, POST /improvement/skills/{id}/review. */
    les:{items:null,total:0,skills:[],loading:false,error:null,status:'',selected:null,
      detail:null,busy:false,review:{decision:'approved',note:''}},
    /* Kịch bản: GET/POST /improvement/experiments (+ /results do bộ đánh giá gắn vào). */
    exp:{items:null,total:0,gate:null,loading:false,error:null,status:'',selected:null,
      busy:false,form:{name:'',control_release:'',candidate_release:'',
        dataset_id:'',model:'',note:''}}},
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
  'agent.audio','agent.audio_error','turn.queued','backchannel','tool.call','barge_in','guard.alert','copilot.suggestion','latency.turn','handoff','flush'];
const VC_STATE={connecting:['Đang kết nối','grey'],identifying:['Đang nhận diện','amber'],greeting:['Đang chào','green'],
  listening:['Đang nghe','green'],thinking:['Đang xử lý',''],speaking:['Đang nói','green'],
  handoff_pending:['Chờ nhân viên','amber'],staff_active:['Nhân viên đang nghe máy','green'],ended:['Đã kết thúc','grey']};
const VC_REGIONS=['vc-status','vc-transcript','vc-side','vc-brief','vc-latency','vc-staff'];
const vc={callId:null,call:null,events:[],lastId:0,es:null,demoUnsub:null,starting:false,error:null,sending:false,
  routeKey:null,list:[],listLoaded:false,listLoading:false,listError:null,audioReady:null,audioError:null};

/* ── Âm thanh của cuộc gọi: micro hoặc file kịch bản → WebRTC → tổng đài; giọng bot về qua track WebRTC ──
   Một AudioContext với MediaStreamDestination là track gửi đi duy nhất; nguồn (micro / file) chỉ đổi cách nối vào nó,
   nên đổi nguồn giữa cuộc gọi không cần đàm phán lại. Giọng bot phát bằng thẻ <audio> từ chính MediaStream của
   WebRTC để bộ khử vọng của trình duyệt có tín hiệu tham chiếu (không phát bằng WebAudio). */
const vca={status:'idle',source:null,callId:null,pc:null,ctx:null,dest:null,micStream:null,micNode:null,fileNode:null,
  el:null,error:null,fileName:'',micRequest:null,micError:null,connectTimer:null,muted:false,autoMutedByStaff:false,outTrack:null};
const vcMicSync=(()=>{try{return typeof window!=='undefined'&&typeof window.BroadcastChannel==='function'?new window.BroadcastChannel('sudo.voice.mic.v1'):null}catch{return null}})();
if(vcMicSync){vcMicSync.onmessage=ev=>{const d=ev&&ev.data;if(!d||d.type!=='staff-mic'||vca.status!=='live'||vca.callId!==d.callId)return;
  if(d.active&&!vca.muted){vca.muted=true;vca.autoMutedByStaff=true;vcaApplyMute();vcaPaint()}
  else if(!d.active&&vca.autoMutedByStaff){vca.muted=false;vca.autoMutedByStaff=false;vcaApplyMute();vcaPaint()}}}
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
  clearTimeout(vca.connectTimer);
  vcaDisconnectSources();
  if(vca.micStream){vca.micStream.getTracks().forEach(t=>t.stop())}
  if(vca.pc){try{vca.pc.close()}catch{}}
  if(vca.ctx){try{vca.ctx.close()}catch{}}
  if(vca.el){try{vca.el.pause();vca.el.srcObject=null}catch{}}
  Object.assign(vca,{status:'idle',source:null,callId:null,pc:null,ctx:null,dest:null,micStream:null,micNode:null,fileNode:null,
    el:null,error:null,fileName:'',micRequest:null,micError:null,connectTimer:null,muted:false,autoMutedByStaff:false,outTrack:null});
}
function requestVoiceMic(){
  if(!navigator.mediaDevices?.getUserMedia)return Promise.reject(new Error('Trình duyệt không cấp micro cho trang này.'));
  return new Promise((resolve,reject)=>{
    let expired=false;
    const timer=setTimeout(()=>{
      expired=true;
      reject(new Error('Chưa nhận được quyền micro. Hãy kiểm tra quyền của trang rồi thử lại.'));
    },8000);
    Promise.resolve().then(()=>navigator.mediaDevices.getUserMedia(VCA_CONSTRAINTS)).then(stream=>{
      clearTimeout(timer);
      if(expired){stream.getTracks().forEach(track=>track.stop());return}
      resolve(stream);
    },()=>{
      clearTimeout(timer);
      reject(new Error('Không mở được micro. Kiểm tra thiết bị và quyền micro của trang rồi thử lại.'));
    });
  });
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
  let pc;
  function connectionFailed(message){
    if(vca.callId!==callId||(pc&&vca.pc!==pc))return;
    vcaStop();vca.status='error';vca.error=message;vcaPaint();
  }
  try{
    const Ctx=window.AudioContext||window.webkitAudioContext;
    vca.ctx=new Ctx({sampleRate:48000});
    vca.dest=vca.ctx.createMediaStreamDestination();
    pc=new RTCPeerConnection({iceServers:[],bundlePolicy:'max-bundle'});
    vca.pc=pc;
    const out=vca.dest.stream.getAudioTracks()[0];
    vca.outTrack=out;
    pc.addTrack(out,vca.dest.stream);
    pc.createDataChannel('voice');           /* SmallWebRTC giữ kết nối sống bằng kênh này */
    pc.addEventListener('track',ev=>{
      if(vca.pc!==pc)return;
      if(!vca.el){vca.el=document.createElement('audio');vca.el.autoplay=true}
      vca.el.srcObject=(ev.streams&&ev.streams[0])||new MediaStream([ev.track]);
      const p=vca.el.play&&vca.el.play();if(p&&p.catch)p.catch(()=>{});
    });
    function connectionChanged(){
      if(vca.pc!==pc)return;
      if(pc.connectionState==='connected'){
        clearTimeout(vca.connectTimer);
        vca.status='live';vcaApplyMute();vcaPaint();
      }else if(pc.connectionState==='failed'){
        connectionFailed('Mất kết nối âm thanh. Bạn có thể gõ chữ hoặc gọi lại.');
      }
    }
    pc.addEventListener('connectionstatechange',connectionChanged);
    await pc.setLocalDescription(await pc.createOffer());
    await vcaIceComplete(pc);
    if(vca.pc!==pc)return;
    const res=await api('/voice/calls/'+encodeURIComponent(callId)+'/offer',{method:'POST',body:{sdp:pc.localDescription.sdp,type:'offer'}});
    if(vca.pc!==pc)return;                   /* cuộc gọi đã kết thúc trong lúc đàm phán */
    if(!res.ok)throw new Error(res.message||'Không thiết lập được kết nối âm thanh.');
    vca.connectTimer=setTimeout(()=>connectionFailed('Kết nối âm thanh hết thời gian chờ. Bạn có thể gõ chữ hoặc gọi lại.'),15000);
    await pc.setRemoteDescription({type:res.data.type,sdp:res.data.sdp});
    connectionChanged();
  }catch(err){
    connectionFailed((err&&err.message)||'Không thiết lập được kết nối âm thanh.');
  }
}
/* Tắt mic: track gửi đi (micro lẫn file kịch bản) ngừng phát tín hiệu, kết nối vẫn giữ nên bật lại là nói tiếp được ngay. */
function vcaApplyMute(){
  if(vca.outTrack)vca.outTrack.enabled=!vca.muted;
}
function vcaToggleMute(){
  if(vca.status!=='live')return;
  vca.muted=!vca.muted;vca.autoMutedByStaff=false;vcaApplyMute();vcaPaint();
}
async function vcaUseMic(){
  if(vca.status!=='live'||vca.micRequest)return;
  const pc=vca.pc,ctx=vca.ctx,request={};
  vca.micRequest=request;vca.micError=null;vcaPaint();
  try{
    if(!vca.micStream){
      const stream=await requestVoiceMic();
      if(vca.micRequest!==request){stream.getTracks().forEach(track=>track.stop());return}
      vca.micStream=stream;
    }
    if(ctx.resume)await ctx.resume();
    if(vca.pc!==pc||vca.micRequest!==request)return;
    vcaDisconnectSources();
    vca.micNode=ctx.createMediaStreamSource(vca.micStream);
    vca.micNode.connect(vca.dest);
    vca.source='mic';vca.fileName='';
  }catch(err){
    if(vca.micRequest===request)vca.micError=err.message;
  }finally{
    if(vca.micRequest===request){vca.micRequest=null;vcaPaint()}
  }
}
async function vcaPlayFile(file){
  if(vca.status!=='live'||!file)return;
  const pc=vca.pc,ctx=vca.ctx;
  try{
    const buffer=await ctx.decodeAudioData(await file.arrayBuffer());
    if(vca.pc!==pc)return;
    vca.micRequest=null;
    vcaDisconnectSources();
    if(ctx.resume)await ctx.resume();
    if(vca.pc!==pc)return;
    const node=ctx.createBufferSource();
    node.buffer=buffer;node.connect(vca.dest);
    node.onended=()=>{if(vca.fileNode===node){vca.fileNode=null;vca.source=null;vca.fileName='';vcaPaint();if(vca.micStream)vcaUseMic()}};
    vca.fileNode=node;vca.source='file';vca.fileName=file.name||'file';
    node.start();vcaPaint();
  }catch{toast('Không đọc được file âm thanh này.')}
}
function vcSourceHtml(){
  if(!vc.audioReady||!vcaSupported()){
    const unavailable=vc.audioReady===null&&vcaSupported()?'Đang kiểm tra kết nối âm thanh…':
      vc.audioReady===false?errText(vc.audioError||'voice_unavailable',503):'Trình duyệt này không hỗ trợ gọi bằng âm thanh.';
    return `<span class="tiny muted">Nguồn âm:</span>
      <button class="btn btn-sm" disabled>${ic('audio',14)} Micro</button>
      <button class="btn btn-sm" disabled>${ic('file',14)} File kịch bản</button>
      <span class="tag grey">Nói bằng chữ</span>
      <span class="tiny muted">${esc(unavailable)}</span>`;
  }
  const live=vca.status==='live';
  const state={connecting:['Đang kết nối âm thanh…','amber'],live:vca.muted?['Mic đang tắt','amber']:[vca.source==='file'?'Đang phát: '+vca.fileName:vca.source==='mic'?'Đang nghe micro':'Đã kết nối','green'],
    error:['Lỗi âm thanh','red'],idle:['Chưa kết nối','grey']}[vca.status]||['—','grey'];
  return `<button class="btn ${vca.muted?'btn-danger':''}" data-app-action="vc-mute" aria-pressed="${vca.muted}" ${live?'':'disabled'}>${ic('audio',15)} ${vca.muted?'Bật mic':'Tắt mic'}</button>
    <span class="tiny muted">Nguồn âm:</span>
    <button class="btn btn-sm ${vca.source==='mic'?'btn-primary':''}" data-app-action="vc-mic" ${live&&!vca.micRequest?'':'disabled'}>${ic('audio',14)} Micro</button>
    <button class="btn btn-sm ${vca.source==='file'?'btn-primary':''}" data-app-action="vc-file" ${live?'':'disabled'}>${ic('file',14)} File kịch bản</button>
    <input type="file" id="vc-file" accept="audio/*" hidden />
    <span class="tag ${state[1]}">${esc(state[0])}</span>
    ${vca.micRequest?'<span class="tiny muted">Đang chờ quyền micro…</span>':''}
    ${live&&!vca.source&&!vca.micRequest&&!vca.micError?'<span class="tiny muted">Bấm Micro để nói hoặc chọn File kịch bản.</span>':''}
    ${vca.micError?`<span class="tiny muted">${esc(vca.micError)}</span>`:''}
    ${vca.error?`<span class="tiny" style="color:#c0392b">${esc(vca.error)}</span>`:''}`;
}

/* ── Nhân viên: nhận cuộc gọi, gõ hoặc nói với khách, copilot cảnh báo giá sai ──
   Chữ gõ được copilot kiểm TRƯỚC khi đọc cho khách: có cảnh báo thì giữ lại, nhân viên chọn "Vẫn gửi" hoặc "Sửa".
   Nói bằng micro thì khách nghe ngay; cảnh báo (nếu có) hiện sau và nằm trong cột bên phải. */
const vcs={draft:'',held:null,busy:false,error:null,mic:{status:'idle',pc:null,stream:null,el:null}};
function vcsMine(){const m=vcModel();return m.state==='staff_active'&&!!settings.staffId&&m.staffId===settings.staffId}
function vcsReleaseMic(mic,pcId=mic.pcId){
  if(pcId)return api('/voice/calls/'+encodeURIComponent(mic.callId)+'/staff/offer',
    {method:'DELETE',body:{staff_id:mic.staffId,pc_id:pcId},timeout:5000});
}
function vcsNotifyMic(callId,active){try{vcMicSync&&callId&&vcMicSync.postMessage({type:'staff-mic',callId,active:!!active})}catch{}}
function vcsStopMic(){
  const mic=vcs.mic;
  vcsNotifyMic(mic.callId,false);
  vcs.mic={status:'idle',pc:null,stream:null,el:null};
  clearTimeout(mic.connectTimer);
  if(mic.stream){mic.stream.getTracks().forEach(t=>t.stop())}
  if(mic.pc){try{mic.pc.close()}catch{}}
  if(mic.el){try{mic.el.pause();mic.el.srcObject=null}catch{}}
  return vcsReleaseMic(mic);
}
function vcsPaint(){const node=document.querySelector('#vc-staff');if(node)node.innerHTML=vcStaffHtml();vcGuardSync()}
/* Có Copilot C.6 trên cuộc gọi: cảnh báo lời nhân viên hiện trong khung Copilot (như chat), ô soạn chỉ còn dòng nhắc. */
function vcGuardHtml(){
  return vcs.held&&vcCopilotConversation()?guardHtml(vcs.held.alerts,{force:'vc-staff-force',edit:'vc-staff-edit',editLabel:'Sửa'}):'';
}
function vcGuardSync(){
  const side=document.querySelector('#vc-side');
  if(!side)return;
  const html=vcGuardHtml();
  let node=document.querySelector('#vc-guard');
  if(!html){if(node){node.dataset.html='';node.innerHTML=''}return}
  if(!node){side.insertAdjacentHTML('afterend','<div id="vc-guard" class="chat-guard vc-guard"></div>');node=document.querySelector('#vc-guard')}
  if(node.dataset.html!==html){node.dataset.html=html;node.innerHTML=html}
}
function vcStaffHtml(){
  const m=vcModel();
  if(m.state==='ended')return '';
  if(m.state==='handoff_pending'){
    return `<div class="notice warning">${ic('alert')}<span>Khách đang chờ nhân viên.</span></div>
      <button class="btn btn-primary" data-app-action="vc-takeover" ${vcs.busy?'disabled':''}>${ic('phone',15)} Nhận cuộc gọi</button>
      ${vcs.error?inlineNotice(vcs.error,'warning'):''}`;
  }
  if(m.state!=='staff_active')return `<p class="tiny muted">Bot đang trả lời. Khi bot chuyển máy, nút Nhận cuộc gọi sẽ hiện ở đây.</p>`;
  if(!vcsMine())return `<div class="notice warning">${ic('alert')}<span>Cuộc gọi đang do nhân viên khác phụ trách.</span></div>`;
  const held=vcs.held;
  const mic=vcs.mic;
  const micTag={idle:['Micro tắt','grey'],connecting:['Đang kết nối micro…','amber'],live:mic.muted?['Micro đã tắt tiếng','grey']:['Đang nói qua micro','green']}[mic.status]||['','grey'];
  const micLabel=mic.status==='live'?(mic.muted?'Bật micro':'Tắt micro'):'Nói bằng micro';
  return `<div class="hstack" style="flex-wrap:wrap"><button class="btn btn-sm ${mic.status==='live'&&!mic.muted?'btn-primary':''}" data-app-action="vc-staff-mic" ${mic.status==='connecting'?'disabled':''}>${ic('audio',14)} ${micLabel}</button>
      <span class="tag ${micTag[1]}">${esc(micTag[0])}</span>${mic.status==='idle'?'<span class="tiny muted">Bấm «Nói bằng micro» để nói với vai Nhân viên</span>':''}${vcs.error?`<span class="tiny" style="color:#c0392b">${esc(vcs.error)}</span>`:''}</div>
    ${held?(vcCopilotConversation()?`<div class="guard-note">${ic('alert',14)}Có ${held.alerts.length} con số cần kiểm tra, xem trong Copilot.</div>`
      :`<div class="vc-held">${guardHtml(held.alerts,{force:'vc-staff-force',edit:'vc-staff-edit',editLabel:'Sửa'})}</div>`):''}
    <div class="hstack" style="margin-top:6px"><input class="input flex-1" id="vc-staff-input" value="${esc(vcs.draft)}" placeholder="Thử bằng chữ: nhập lời nhân viên…" aria-label="Lời nhân viên" />
      <button class="btn" data-app-action="vc-staff-say" ${vcs.busy?'disabled':''}>${ic('arrow',15)} Nói với khách</button></div>`;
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
  if(mic.status==='live'){
    mic.muted=!mic.muted;
    mic.stream.getAudioTracks().forEach(track=>{track.enabled=!mic.muted});
    vcsNotifyMic(mic.callId,!mic.muted);
    vcsPaint();
    return;
  }
  if(mic.status==='connecting'||!vcsMine()||!vcaSupported())return;
  Object.assign(mic,{status:'connecting',muted:false,callId:vc.callId,staffId:settings.staffId});
  vcs.error=null;vcsPaint();
  try{
    const stream=await requestVoiceMic();
    if(vcs.mic!==mic){stream.getTracks().forEach(t=>t.stop());return}
    mic.stream=stream;
    const pc=new RTCPeerConnection({iceServers:[],bundlePolicy:'max-bundle'});mic.pc=pc;
    mic.stream.getAudioTracks().forEach(t=>pc.addTrack(t,mic.stream));
    pc.createDataChannel('voice');
    function connectionFailed(){
      if(vcs.mic!==mic)return;
      vcsStopMic();vcs.error='Mất kết nối micro. Hãy kết nối lại.';vcsPaint();
    }
    pc.addEventListener('track',ev=>{
      if(vcs.mic!==mic)return;
      if(!mic.el){mic.el=document.createElement('audio');mic.el.autoplay=true}
      mic.el.srcObject=(ev.streams&&ev.streams[0])||new MediaStream([ev.track]);
      const p=mic.el.play&&mic.el.play();if(p&&p.catch)p.catch(()=>{});
    });
    pc.addEventListener('connectionstatechange',()=>{
      if(vcs.mic!==mic)return;
      if(pc.connectionState==='connected'){
        clearTimeout(mic.connectTimer);
        mic.status='live';vcsNotifyMic(mic.callId,!mic.muted);vcsPaint();
      }else if(['failed','closed'].includes(pc.connectionState)){
        connectionFailed();
      }
    });
    await pc.setLocalDescription(await pc.createOffer());
    await vcaIceComplete(pc);
    if(vcs.mic!==mic)return;
    const res=await api('/voice/calls/'+encodeURIComponent(mic.callId)+'/staff/offer',{method:'POST',body:{staff_id:mic.staffId,sdp:pc.localDescription.sdp,type:'offer'}});
    if(vcs.mic!==mic){if(res.ok)vcsReleaseMic(mic,res.data.pc_id);return}
    if(!res.ok)throw new Error(res.message||'Không nối được micro.');
    mic.pcId=res.data.pc_id;
    mic.connectTimer=setTimeout(connectionFailed,15000);
    await pc.setRemoteDescription({type:res.data.type,sdp:res.data.sdp});
    if(vcs.mic===mic&&pc.connectionState==='connected'){
      clearTimeout(mic.connectTimer);mic.status='live';vcsNotifyMic(mic.callId,!mic.muted);
    }
  }catch(err){
    if(vcs.mic!==mic)return;
    const message=(err&&err.message)||'Không nối được micro.';
    vcsStopMic();vcs.error=message;
  }
  vcsPaint();
}
function vcStop(){if(vc.es){try{vc.es.close()}catch{}vc.es=null}if(vc.demoUnsub){vc.demoUnsub();vc.demoUnsub=null}}
function vcEnded(){return vcModel().state==='ended'}
function vcFollow(callId){
  if(vc.callId!==callId){vcStop();vcsStopMic();if(vca.callId!==callId)vcaStop();vc.callId=callId;if(!vc.call||vc.call.call_id!==callId)vc.call=null;vc.events=[];vc.lastId=0;vc.error=null}
  if(vc.es||vc.demoUnsub||vcEnded())return;
  if(demoMode){vc.demoUnsub=window.SudoDemoVoice.subscribe(callId,vc.lastId,vcOnEvent);return}
  const base=apiBaseUrl();
  if(!/^https?:\/\//i.test(base)){vc.error='Chưa cấu hình địa chỉ API trong Cài đặt.';return}
  /* Trình duyệt tự nối lại và gửi Last-Event-ID; khi luồng bị đóng hẳn thì mở lại từ after_id. */
  const params=new URLSearchParams();
  if(vc.lastId)params.set('after_id',vc.lastId);
  if(route.startsWith('/workspace/')&&settings.staffId)params.set('staff_id',settings.staffId);
  const es=new EventSource(base+'/voice/calls/'+encodeURIComponent(callId)+'/events'+(params.size?'?'+params:''));
  VOICE_EVENTS.forEach(t=>es.addEventListener(t,ev=>{let data=null;try{data=JSON.parse(ev.data)}catch{return}vcOnEvent(data)}));
  es.onerror=()=>{if(es.readyState===2&&vc.es===es){vc.es=null;setTimeout(()=>{if(vc.callId===callId)vcFollow(callId)},2000)}};
  vc.es=es;
}
function vcSyncStatusPill(){
  if(demoMode||source.status==='connected'||!route.startsWith('/workspace/calls/'))return;
  if(!vc.call&&!vc.events.length)return;
  const pill=document.querySelector('.topbar .status-pill');
  if(pill&&!(pill.classList&&pill.classList.contains('connected'))){
    pill.classList&&pill.classList.add('connected');
    pill.innerHTML='<span class="dot"></span>Đã kết nối API';
  }
}
function vcOnEvent(e){
  if(!e||typeof e.id!=='number'||e.id<=vc.lastId||!e.type)return;
  vc.lastId=e.id;vc.events.push(e);
  vcSyncStatusPill();
  if(e.type==='call.state'&&e.state==='ended'){vcStop();vcaStop();vcsStopMic();if(vc.call)vc.call.state='ended';if(route.startsWith('/chat/call/')){render();return}}
  vcPaint();
}
function vcTurn(m,id){if(!m.turns[id]){m.turns[id]={id};m.order.push(id)}return m.turns[id]}
function vcModel(){
  const m={staffId:(vc.call&&vc.call.staff_id)||null,state:vc.call?vc.call.state:'connecting',brief:null,lines:[],partial:{},tools:[],alerts:[],suggestions:[],turns:{},order:[],handoff:null};
  for(const e of vc.events){switch(e.type){
    case 'call.state':m.state=e.state;if(e.staff_id)m.staffId=e.staff_id;break;
    case 'brief.ready':m.brief=e;break;
    case 'transcript.partial':m.partial[e.turn_id]=e.text;break;
    case 'transcript.final':delete m.partial[e.turn_id];m.lines.push({who:e.speaker,text:e.text,turn:e.turn_id});break;
    case 'agent.sentence':m.lines.push({who:e.speaker,kind:e.kind,text:e.text,turn:e.turn_id,seq:e.seq});break;
    case 'agent.audio_error':{
      const line=m.lines.find(l=>l.who==='bot'&&l.turn===e.turn_id&&l.seq===e.seq);
      if(line)line.audioError=true;
      else m.lines.push({who:'bot',text:e.text,turn:e.turn_id,seq:e.seq,audioError:true});
      break;
    }
    case 'turn.queued':m.lines.push({queued:true});break;
    case 'barge_in':if(e.class==='interrupt')m.lines.push({cut:true,heard:e.heard,unheard:e.unheard,turn:e.turn_id});break;
    case 'tool.call':m.tools.push(e);break;
    case 'guard.alert':if(e.source==='voice')m.alerts.push(e);break;
    case 'copilot.suggestion':m.suggestions.push(e);break;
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
    if(l.queued)return '<div class="vc-cut" role="status">Đã nhận ý bổ sung và sẽ xử lý ở lượt tiếp theo.</div>';
    const bot=l.who==='bot',self=space==='customer'?l.who==='customer':l.who!=='customer';
    const who=bot?'Trợ lý AI':l.who==='staff'?'Nhân viên':space==='customer'?'Bạn':'Khách hàng';
    return `<div class="msg-row ${self?'self':''}"><div class="bubble-label">${esc(who)}${l.kind==='filler'?' · <span class="vc-filler-tag">Câu đệm</span>':''}${l.audioError?' · <span role="status">Âm thanh gián đoạn, xem câu trả lời bên dưới</span>':''}</div>
      <div class="bubble ${self?'user':''} ${l.kind==='filler'?'vc-filler':''}">${esc(safeText(l.text))}</div></div>`;
  });
  Object.values(m.partial).forEach(t=>rows.push(`<div class="msg-row ${space==='customer'?'self':''}"><div class="bubble-label">Đang nghe…</div><div class="bubble vc-partial">${esc(safeText(t))}</div></div>`));
  return rows.join('')||`<div class="chat-welcome"><div class="chat-welcome-inner"><div class="orb">${ic('phone',26)}</div><h2>${m.state==='ended'?'Cuộc gọi đã kết thúc':'Đang kết nối cuộc gọi…'}</h2><p>Lời chào của tổng đài sẽ hiện ở đây.</p></div></div>`;
}
function vcHandoffInfo(m){
  const fromBrief=m.brief&&m.brief.brief&&m.brief.brief.handoff;
  const fromEvent=m.handoff&&m.handoff.handoff;
  const handoff=fromBrief||fromEvent||null;
  const brief=(handoff&&handoff.brief_snapshot)||(m.handoff&&m.handoff.brief_snapshot)||null;
  const reason=(brief&&(brief.escalation_reason||brief.reason))||(m.handoff&&m.handoff.reason)||'';
  return (m.handoff||handoff)?{handoff,brief,reason}:null;
}
const vcOpenBriefs=new Set();
root.addEventListener('toggle',ev=>{
  const section=ev.target;
  const key=section.dataset?.vcBriefSection;
  if(!key||!section.isConnected)return;
  if(section.open)vcOpenBriefs.add(key);else vcOpenBriefs.delete(key);
},true);
function vcBriefSection(key,label,content){
  const scopedKey=route+'#'+key;
  return `<details class="vc-brief-section" data-vc-brief-section="${esc(scopedKey)}"${vcOpenBriefs.has(scopedKey)?' open':''}>
    <summary>${label}</summary><div class="ops-context-block">${content}</div></details>`;
}
function vcBrief(m){
  const ho=vcHandoffInfo(m);
  const skuNames=ctxSkuNames(m.brief&&m.brief.brief&&m.brief.brief.memory);
  const handoffHtml=ho&&ho.brief?vcBriefSection('handoff','HANDOFF BRIEF',
    `<div class="ctx-stack">${briefSections(ho.brief,ho.handoff||{},skuNames)}</div>`):'';
  if(!m.brief)return vcBriefSection('summary','TÓM TẮT CUỘC GỌI','<p>Đang tra cứu khách hàng…</p>')+handoffHtml;
  const b=m.brief.brief||{},id=b.identity||{},mem=b.memory||{},data=mem.data||{};
  const ctx={identity:id,memory:mem,handoff:ho?.handoff,conversation:b.conversation};
  const facts=Object.entries(data.profile?.data||{}).filter(([,f])=>!f?.status||f.status==='usable').slice(0,6);
  const last=((data.episodic&&data.episodic.items)||[]).slice(-1)[0];
  const memText={available:'Có lịch sử',identity_unresolved:'Khách mới / chưa nhận diện',disabled:'Bộ nhớ tắt',error:'Lỗi tra cứu'}[mem.status]||'Chưa xác định';
  return `${vcBriefSection('summary','TÓM TẮT CUỘC GỌI',`
    <div class="ops-status-row"><span>Nhận diện</span><b>${esc(displayLabel(id.status))}</b></div>
    <div class="ops-status-row"><span>Bộ nhớ</span><b>${esc(memText)}</b></div>
    ${facts.map(([k,v])=>`<div class="ops-status-row"><span>${esc(factLabel(k))}</span><b>${esc(factValue(k,v&&typeof v==='object'&&'value' in v?v.value:v,v&&typeof v==='object'?v.product_name:null))}</b></div>`).join('')}
    ${last?`<p><b>Lần trước:</b> ${esc(safeText(last.summary||'—'))}</p>`:''}
    ${data.profile?.stale_warnings?.length?inlineNotice(data.profile.stale_warnings.join(' · '),'warning'):''}
    `)}${handoffHtml}
    ${mem.data?`<details class="ops-context-block"><summary>Hồ sơ khách</summary>${ctxProfile(ctx)}</details>
    <details class="ops-context-block"><summary>Lịch sử và việc còn chờ</summary>${ctxHistory(ctx)}</details>`:''}`;
}
function vcOpeningText(m){
  const explicit=[...m.suggestions].reverse().find(s=>s&&s.kind==='opening'&&s.text);
  return explicit?displayText(explicit.text,''):'';
}
function vcAlertHtml(a){
  const unverified=a.status==='needs_product'||a.status==='quote_unavailable';
  const fromCustomer=a.speaker==='customer';
  const discount=a.claim_kind==='discount';
  const title=unverified?'Chưa xác minh được giá':discount?(fromCustomer?'Khách nêu mức giảm lệch hệ thống':'Kiểm tra mức giảm đã báo')
    :a.title?a.title:fromCustomer?'Khách nêu giá lệch hệ thống':'Kiểm tra giá vừa nói';
  const prod=a.product_name?displayText(a.product_name,''):'';
  return `<div class="notice warning vc-alert-card">${ic('alert')}<span>
    <span class="vc-alert-head"><b>${title}</b>${prod?`<span class="vc-alert-product">${esc(prod)}</span>`:a.status==='needs_product'?'<span class="vc-alert-product is-unknown">Chưa rõ mẫu sản phẩm</span>':''}</span>
    <span class="vc-alert-body">${prod?`Sản phẩm: <b>${esc(prod)}</b><br>`:''}${esc(displayText(a.rule))}${a.expected?`<br>${discount?'Mức giảm trên hệ thống':'Giá đúng trên hệ thống'}: <b>${esc(displayText(a.expected))}</b>`:''}</span>
  </span></div>`;
}
const SHOW_LEGACY_VOICE_REPLIES=false;
function vcSide(m){
  const opening=vcOpeningText(m);
  const seenSug=new Set(),replySuggestions=[];
  for(let i=m.suggestions.length-1;i>=0&&replySuggestions.length<3;i--){
    const s=m.suggestions[i];
    if(!s||s.kind==='opening'||!s.text)continue;
    const txt=displayText(s.text,'');
    if(txt&&!seenSug.has(txt)){seenSug.add(txt);replySuggestions.push(txt)}
  }
  const ho=vcHandoffInfo(m);
  return `<div class="ops-context-block"><div class="ops-subhead">TRẠNG THÁI</div>
    <div class="ops-status-row"><span>Cuộc gọi</span>${vcStateTag(m.state)}</div>
    <div id="staff-next-callback">${cbScopeHtml(vc.call?.conversation_id)}</div>
    ${ho?`<div class="ops-status-row"><span>Bàn giao</span><b>${esc(displayReason(ho.reason||'agent_transfer'))}</b></div>`:''}</div>
  <div class="ops-context-block"><div class="ops-subhead">COPILOT CUỘC GỌI</div>
    ${opening?`<div class="vc-copilot-opening"><div class="vc-copilot-head">${ic('spark',14)}<b>Gợi ý mở đầu tiếp nối</b></div>
      <p class="vc-copilot-text">${esc(opening)}</p>
      </div>`
      :m.state==='handoff_pending'?'<p>Nhận cuộc gọi để Copilot phân tích Handoff Brief và ngữ cảnh khách, gợi ý câu mở đầu phù hợp.</p>':''}
    ${m.alerts.slice(-3).reverse().map(vcAlertHtml).join('')}
    ${SHOW_LEGACY_VOICE_REPLIES&&replySuggestions.length?`<div class="vc-copilot-replies"><b>Gợi ý trả lời</b>${replySuggestions.map(txt=>`<div class="vc-reply-item"><span>${esc(txt)}</span></div>`).join('')}</div>`
      :m.state==='staff_active'||opening?'':'<p>Chưa có gợi ý từ cuộc gọi.</p>'}</div>`;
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
    if(!node){if(id!=='vc-latency')missing=true;continue}
    if(id==='vc-staff'){const key=m.state+'|'+(m.staffId||'');if(vcs.key===key)continue;vcs.key=key}
    if(id==='vc-transcript'){
      const prevH=node.scrollHeight||0,prevC=node.clientHeight||0,prevT=node.scrollTop||0;
      const stick=!prevH||!prevC||(prevH-prevC-prevT<80);
      node.innerHTML=vcRegion(id,m,space);
      node.scrollTop=stick?(node.scrollHeight||0):prevT;
      continue;
    }
    if(id==='vc-side'){
      const wrap=node.parentElement,prevTop=wrap&&wrap.scrollTop;
      node.innerHTML=vcRegion(id,m,space);
      if(wrap&&prevTop!==undefined)wrap.scrollTop=prevTop;
      if(wrap&&space==='staff'){
        const host=wrap.querySelector('#c6-copilot'),want=!!vcCopilotConversation();
        if(want&&!host)(wrap.querySelector('#vc-guard')||node).insertAdjacentHTML('afterend','<div id="c6-copilot" class="vc-c6"></div>');
        else if(!want&&host)host.remove();
        vcGuardSync();
      }
      continue;
    }
    node.innerHTML=vcRegion(id,m,space);
  }
  const ended=m.state==='ended',box=document.querySelector('#vc-input'),send=document.querySelector('#vc-say'),
    hang=space==='staff'?document.querySelector('.ops-call-toolbar [data-app-action="vc-hangup"]'):null;
  if(box)box.disabled=ended;if(send)send.disabled=ended;if(hang){hang.hidden=ended;if(hang.style)hang.style.display=ended?'none':''}
  if(missing)render();
}
async function vcStart(){
  if(vc.starting)return;
  vc.starting=true;vc.error=null;render();
  const phone=String(cx.identifier||'').trim();
  const callDate=cxValidDate(cx.callDate);
  cx.callDate=callDate;
  const res=await api('/voice/calls',{method:'POST',body:phone?{call_date:callDate,phone}:{call_date:callDate}});
  vc.starting=false;
  if(!res.ok){vc.error=res.message||'Không gọi được tổng đài.';render();return}
  cx.identifier='';
  vc.call=res.data.call;vc.audioReady=!!res.data.audio_ready;vc.audioError=res.data.audio_error||null;vc.callId=null;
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
  const onWorkspace=route.startsWith('/workspace/');
  const res=await api('/voice/calls/'+encodeURIComponent(vc.callId)+'/hangup',{method:'POST'});
  if(!res.ok){toast(res.message||'Không cúp máy được.');return}
  toast('Đã kết thúc cuộc gọi.');
  if(onWorkspace){
    vcStop();vcaStop();vcsStopMic();
    if(res.data&&res.data.call)vc.call=res.data.call;
    else if(vc.call)vc.call.state='ended';
    if(vcModel().state!=='ended')vc.events.push({id:++vc.lastId,type:'call.state',state:'ended'});
    vc.listLoaded=false;
    vcPaint();
    return;
  }
  vcResetCall();go('/chat');
}
/* Cúp máy: dừng mọi thứ của cuộc gọi (SSE, WebRTC, micro) và quên nó, để /chat về khung ban đầu. */
function vcResetCall(){
  vcStop();vcaStop();vcsStopMic();
  Object.assign(vc,{callId:null,call:null,events:[],lastId:0,error:null,sending:false,starting:false,audioReady:null,audioError:null});
}
let vcListPoll=null;
async function vcLoadList(){
  if(vc.listLoading)return;
  vc.listLoading=true;
  const res=await api('/voice/calls');
  const next=res.ok?(res.data?.calls||[]):vc.list;
  const error=res.ok?null:res.message;
  const changed=!vc.listLoaded||error!==vc.listError||JSON.stringify(next)!==JSON.stringify(vc.list);
  vc.listLoading=false;vc.listLoaded=true;vc.list=next;vc.listError=error;
  if(changed&&route==='/workspace/calls')render();
}
function vcStopListPolling(){
  if(vcListPoll!==null){clearInterval(vcListPoll);vcListPoll=null}
}
function vcEnterRoute(){
  vc.routeKey=route;
  vcStopListPolling();
  if(route.startsWith('/workspace'))queueStartEvents();else queueStopEvents();
  if(route.startsWith('/chat/call/')){
    const callRoute=route,id=route.slice('/chat/call/'.length);
    if(vc.call?.call_id!==id){vc.audioReady=null;vc.audioError=null}
    vcFollow(id);
    if(!demoMode&&vc.audioReady===null){
      api('/voice/calls/'+encodeURIComponent(id)).then(res=>{
        if(route!==callRoute||vc.callId!==id)return;
        if(!res.ok){
          vc.audioReady=false;vc.audioError=res.code||'voice_unavailable';vcPaint();return;
        }
        vc.call=res.data.call;
        vc.audioReady=res.data.audio_ready===true;
        vc.audioError=res.data.audio_error||null;
        vcPaint();vcaConnect();
      });
    }else vcaConnect();
  }
  else if(route.startsWith('/workspace/calls/')){
    vcaStop();
    const id=route.slice('/workspace/calls/'.length);
    vcFollow(id);
    if(!demoMode){
      cbStartEvents();cbStartPolling();
      api('/voice/calls/'+encodeURIComponent(id)).then(res=>{
        if(!res.ok||route!=='/workspace/calls/'+id||vc.callId!==id)return;
        vc.call=res.data?.call||vc.call;
        vcSyncStatusPill();
        cbScopeLoad();
      });
    }
  }
  else{
    vcStop();vcaStop();vcsStopMic();
    if(route==='/workspace/calls'){
      vcLoadList();
      if(!demoMode)vcListPoll=setInterval(vcLoadList,4000);
    }
    if(route==='/workspace'&&conv.id){cbStartPolling();cbScopeLoad()}
  }
}
function renderSoftphone(){
  const m=vcModel(),ended=m.state==='ended';
  return `<div class="customer-shell is-chat"><section class="customer-card">
    <header class="customer-top"><div class="customer-logo"><span class="logo" style="height:37px;width:37px;color:#fff">${ic('phone',21)}</span>
      <div><strong>Hotline · Trợ lý AI</strong><small>Cuộc gọi đang hỗ trợ${vc.call?.call_date?' · '+esc(fmtCallDate(vc.call.call_date)||vc.call.call_date):''}</small></div></div>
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
  <section class="ops-surface ops-call-list"><div class="ops-panel-header"><div><b>Đang diễn ra</b><small>Cuộc gọi đang kết nối</small></div>${opsTag(vc.listLoaded?vc.list.length+' cuộc':'…','muted')}</div>
    <div class="ops-call-items">${vc.listError?inlineNotice(vc.listError,'warning'):''}${vc.list.length?vc.list.map(c=>`<button class="ops-call-item" data-nav="/workspace/calls/${esc(c.call_id)}">
      <span class="ops-call-avatar">${ic('phone',18)}</span>
      <span class="ops-call-text"><b>${esc(displayText(c.phone,'Số ẩn'))}</b><small>${esc(String(c.turns||0))} lượt</small></span>${vcStateTag(c.state)}</button>`).join('')
      :empty('phone','Không có cuộc gọi nào',vc.listLoading?'Đang tải…':'Khi khách bấm "Gọi hotline" ở trang /chat, cuộc gọi sẽ hiện ở đây.')}</div></section>
  <section class="ops-surface ops-call-center"><div class="ops-panel-header"><div><b>Phiên hotline gần đây</b><small>Lịch sử hội thoại kênh hotline, gồm cả cuộc gọi đã kết thúc</small></div></div>
    <div class="ops-call-items">${hotline.length?hotline.map(c=>`<button class="ops-call-item" data-app-action="open-conv" data-cid="${esc(c.id)}">
      <span class="ops-call-avatar">${ic('inbox',18)}</span>
      <span class="ops-call-text"><b>${esc(hotlineLabel(c))}</b><small>${esc(dayTime(c.updated_at||c.created_at))}</small></span>${convBadge(c)}</button>`).join('')
      :empty('inbox','Chưa có phiên hotline',source.status==='connected'?'Danh sách đã tải không có phiên hotline.':'Kết nối API để tải dữ liệu.')}</div></section>
  </div>`;
}
function renderCallDetail(){
  const m=vcModel(),ended=m.state==='ended';
  vcs.key=m.state+'|'+(m.staffId||'');
  return `${opsHead('VOICE OPERATIONS','Cuộc gọi','Theo dõi trực tiếp lời khách và câu trả lời của trợ lý AI.',opsBtn('Danh sách cuộc gọi','to-calls','phone'))}
  ${vc.error?inlineNotice(vc.error,'warning'):''}
  <div class="ops-call-layout vc-detail">
    <aside class="ops-surface"><div class="ops-panel-header"><div><b>Khách hàng</b><small>Call Brief và lịch sử</small></div></div><div id="vc-brief">${vcBrief(m)}</div></aside>
    <section class="ops-surface ops-call-center"><div class="ops-panel-header"><div><b>Transcript</b><small>Xám: đang nghe · có nhãn: câu đệm · gạch: phần khách chưa nghe khi chen lời</small></div><div id="vc-status" class="vc-status">${vcStateTag(m.state)}</div></div>
      <div class="chat-messages" id="vc-transcript" tabindex="0" role="region" aria-label="Nội dung cuộc gọi">${vcLines(m,'staff')}</div>
      <div class="vc-staff" id="vc-staff">${vcStaffHtml()}</div>
      <div class="ops-call-toolbar"><input class="input flex-1" id="vc-input" placeholder="Thử kịch bản: gõ lời khách…" ${ended?'disabled':''} aria-label="Lời khách dạng chữ" />
        <button class="btn" id="vc-say" data-app-action="vc-say" ${ended?'disabled':''}>${ic('arrow',15)} Gửi lời khách</button>
        ${ended?'':`<button class="btn btn-danger" data-app-action="vc-hangup">${ic('phone',15)} Cúp máy</button>`}</div></section>
    <aside class="ops-surface ops-call-right"><div id="vc-side">${vcSide(m)}</div>${vcGuardHtml()?`<div id="vc-guard" class="chat-guard vc-guard">${vcGuardHtml()}</div>`:''}${vcCopilotConversation()?'<div id="c6-copilot" class="vc-c6"></div>':''}</aside>
  </div>`;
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
    :st.error?`<div class="ops-editor-help">${ic('alert',16)}<p>Không tải được danh sách tài liệu Policy.</p></div>`
    :!st.docs.length?'<div class="ops-editor-help">Chưa đọc được tài liệu policy nào từ máy chủ.</div>'
    :st.docs.map(d=>`<button class="ops-file-row ${st.selected===d.doc_id?'active':''}" data-v10-action="policy-src-open" data-id="${esc(d.doc_id)}">
      ${ic('file',18)}<span><b>${esc(d.title||'Tài liệu chưa có tiêu đề')}</b>
      <small>${Number(d.chunk_count)||0} đoạn${d.body_available?'':' · nội bộ'}</small></span></button>`).join('');
  const draftRows=policyDrafts.length?policyDrafts.map(item=>`<button class="ops-file-row ${!st.selected&&ops.doc.id===item.id?'active':''}" data-v10-action="policy-open" data-id="${esc(item.id)}">
      ${ic('file',18)}<span><b>${esc(item.title)}</b><small>Bản nháp trên trình duyệt</small></span></button>`).join('')
    :'';
  return `<aside class="ops-surface ops-editor-files">
    <div class="ops-panel-header"><b>Nguồn tài liệu</b>${opsTag('CHỈ ĐỌC','muted')}</div>
    <div class="ops-source-group"><div class="ops-subhead">POLICY CỦA HỆ THỐNG${st.index&&st.index.chunk_count?' · '+st.index.chunk_count+' đoạn':''}</div></div>
    ${srcRows}
    ${draftRows}</aside>`;
}
function policyChunkRows(){
  const st=ops.policy;
  if(st.chunkError)return inlineNotice('Không tải được các đoạn chính sách. Hãy thử tải lại.','warning');
  if(st.chunkLoading&&!st.chunks.length)return empty('reset','Đang đọc chỉ mục','Lấy các chunk đã lập chỉ mục của tài liệu này.');
  if(!st.chunks.length)return empty('panel','Chưa có đoạn nào trong chỉ mục','Tài liệu này chưa có đoạn nội dung nào được lập chỉ mục.');
  return `${st.chunks.map(c=>`<section class="ops-chunk ${st.chunkSelected===c.chunk_id?'is-selected':''}" data-v10-action="policy-chunk" data-id="${esc(c.chunk_id)}">
      <div>Đoạn ${c.position} · ${esc(policyClassLabel(c.classification))}${c.version?' · phiên bản '+esc(displayText(c.version)):''}${(c.metadata&&c.metadata.effective_from)?' · hiệu lực '+esc(dayTime(c.metadata.effective_from)):''}</div>
      <b class="ops-chunk-title">${esc(c.title||'(không có tiêu đề)')}</b>
      <pre>${c.content_withheld&&!c.content?'(nội dung hạn chế không được lưu trong chỉ mục)':esc(c.content)}</pre></section>`).join('')}
    ${st.chunks.length<st.chunkTotal?`<button class="btn btn-sm" data-v10-action="policy-chunk-more" ${st.chunkLoading?'disabled':''}>${ic('chevron-down',14)} ${st.chunkLoading?'Đang tải…':'Tải thêm chunk'}</button>`:''}`;
}
function policySourceMain(){
  const st=ops.policy,d=st.doc||{},pre=ops.preview==='preview'?'preview':ops.preview==='chunks'?'chunks':'source';
  const body=pre==='chunks'?policyChunkRows()
    :st.contentError?inlineNotice('Không tải được nội dung Policy. Hãy thử tải lại.','warning')
    :d.body_available===false?inlineNotice('Nội dung tài liệu này không được cung cấp.','warning')
    :st.content===null?empty('reset','Đang tải nội dung','Đọc nguyên văn tệp từ máy chủ.')
    :pre==='preview'?`<div class="ops-markdown-preview">${opsMarkdown(st.content||'')}</div>`
    :`<pre class="ops-code-editor ops-policy-source">${esc(st.content||'')}</pre>`;
  return `<section class="ops-surface ops-editor-main">
    <div class="ops-panel-header"><div><b>Nội dung Policy</b>
      <small>${d.indexed?'Đã lập chỉ mục':'Chưa có trong chỉ mục'}</small></div>
      <div class="hstack">
        <button class="btn" data-v10-action="policy-add" ${policyAdding?'disabled':''}>${ic('plus',15)} Thêm</button>
        <button class="btn" data-v10-action="policy-source-update" ${typeof st.content==='string'?'':'disabled'}>${ic('check',15)} Cập nhật</button>
        <button class="btn btn-danger" data-v10-action="policy-source-delete">${ic('cross',15)} Xóa</button></div></div>
    <div class="ops-editor-meta"><label>Tiêu đề tài liệu<input class="input" value="${esc(d.title||'')}" readonly /></label>
      <div class="ops-editor-badges">${(d.versions||[]).map(v=>opsTag('Phiên bản '+displayText(v),'muted')).join('')}${(d.effective_from||[]).map(v=>opsTag('Hiệu lực từ '+dayTime(v),'muted')).join('')}${d.indexed?opsTag(d.chunk_count+' đoạn đã lập chỉ mục','green'):opsTag('Chưa lập chỉ mục','amber')}${d.index_matches_file===false?opsTag('Chưa đồng bộ với chỉ mục','amber'):''}</div></div>
    <div class="ops-editor-switch">
      <button class="ops-tab ${pre==='preview'?'selected':''}" data-v10-view="doc:preview">${ic('eye',14)} Xem trước</button>
      <button class="ops-tab ${pre==='source'?'selected':''}" data-v10-view="doc:source">${ic('code',14)} Nội dung gốc</button>
      <button class="ops-tab ${pre==='chunks'?'selected':''}" data-v10-view="doc:chunks">${ic('panel',14)} Đoạn đã lập chỉ mục</button></div>
    <div class="ops-editor-content">${body}</div></section>`;
}
function policyClassLabel(value){return value==='public'?'Công khai':value==='internal'?'Nội bộ':value==='restricted'?'Hạn chế':'Chưa phân loại'}
function policyMetaRows(meta={}){
  const rows=[];
  const add=(label,value)=>rows.push(`<div class="ops-status-row"><span>${esc(label)}</span><b style="max-width:62%;text-align:right;overflow-wrap:anywhere">${esc(value)}</b></div>`);
  if(meta.effective_from)add('Hiệu lực từ',dayTime(meta.effective_from));
  if(meta.effective_until)add('Hiệu lực đến',dayTime(meta.effective_until));
  if(meta.date_basis){const basis={call_date:'Ngày gọi',order_created_at:'Ngày tạo đơn'};add('Căn cứ áp dụng',basis[meta.date_basis]||'Theo thời điểm giao dịch');}
  if(meta.family)add('Nhóm chính sách',meta.family==='returns'?'Đổi trả':'Nhóm khác');
  if(meta.transition)add('Mốc chuyển đổi',dayTime(meta.transition));
  if(meta.change_date)add('Ngày thay đổi',dayTime(meta.change_date));
  if(meta.historical_change)add('Thay đổi lịch sử',dayTime(meta.historical_change));
  return rows.join('');
}
function policyInspector(){
  const st=ops.policy,d=st.doc||{};
  const chunk=st.chunkSelected?st.chunks.find(c=>c.chunk_id===st.chunkSelected):null;
  const row=(k,v)=>`<div class="ops-status-row"><span>${esc(k)}</span><b style="max-width:62%;text-align:right;overflow-wrap:anywhere">${esc(v)}</b></div>`;
  const idx=st.index||{};
  return `<aside class="ops-surface ops-editor-inspector" tabindex="0" aria-label="Inspector chính sách">
    <div class="ops-panel-header"><b>Inspector</b></div>
    ${chunk?`<div class="ops-context-block"><div class="ops-subhead">ĐOẠN ĐÃ LẬP CHỈ MỤC</div>
      ${row('Vị trí',String(chunk.position))}${row('Tiêu đề mục',displayText(chunk.title,'Chưa có tiêu đề'))}${row('Phân loại',policyClassLabel(chunk.classification))}
      ${chunk.version?row('Phiên bản',displayText(chunk.version)):''}${policyMetaRows(chunk.metadata||{})}</div>`
    :`<div class="ops-context-block"><div class="ops-subhead">THÔNG TIN TÀI LIỆU</div>
      ${row('Tiêu đề',d.title||'—')}${row('Đoạn đã lập chỉ mục',String(d.chunk_count||0))}
      ${row('Phân loại',Object.keys(d.classifications||{}).map(policyClassLabel).join(' · ')||'Chưa phân loại')}
      ${row('Phiên bản',(d.versions||[]).join(' · ')||'—')}
      ${row('Hiệu lực từ',(d.effective_from||[]).map(dayTime).join(' · ')||'—')}
      ${row('Hiệu lực đến',(d.effective_until||[]).map(dayTime).join(' · ')||'—')}
      ${row('Nội dung',d.body_available===false?'Không cung cấp trong Inspector':'Có thể xem')}</div>`}
    <div class="ops-context-block"><div class="ops-subhead">TRẠNG THÁI CHỈ MỤC</div>
      ${row('Trạng thái đồng bộ',!d.indexed?'Chưa lập chỉ mục':d.index_matches_file===true?'Đã đồng bộ':d.index_matches_file===false?'Chưa đồng bộ':'Chưa xác định')}
      ${row('Tổng số đoạn trong chỉ mục',String(idx.chunk_count??0))}
      ${row('Tài liệu đã lập chỉ mục',String(idx.documents_in_index??0)+' / '+String(idx.documents_on_disk??0))}
      ${row('Tài liệu đồng bộ',String(idx.documents_matching_hash??0)+' / '+String(idx.documents_on_disk??0))}
      ${(idx.documents_hash_mismatch||[]).length?inlineNotice('Có tài liệu chưa đồng bộ với chỉ mục.','warning'):''}
      ${(idx.documents_missing_from_index||[]).length?inlineNotice('Có tài liệu chưa được lập chỉ mục.','warning'):''}
      ${idx.error?inlineNotice('Không thể đọc trạng thái chỉ mục.','warning'):''}</div></aside>`;
}
function policyView(){
  if(!ops.policy.loaded&&!ops.policy.loading&&!demoMode)policyLoadList();
  if(!ops.policy.selected)return `<div class="ops-editor-layout">${policyFileList()}${editorView('doc',true)}</div>`;
  return `<div class="ops-editor-layout">${policyFileList()}${policySourceMain()}${policyInspector()}</div>`;
}
/* Trang Skills: cột trái tách Skill gốc (repository, chỉ đọc) và bản nháp trên trình duyệt. */
const SKILL_LABELS={'handoff':'Bàn giao','price-change':'Thay đổi giá','order-completion':'Hoàn tất đơn hàng','after-sales-support':'Hỗ trợ sau bán','callback-scheduling':'Đặt lịch gọi lại','needs-discovery':'Tìm hiểu nhu cầu','objection-handling':'Xử lý băn khoăn','product-advice':'Tư vấn sản phẩm','returning-opening':'Chào khách quay lại'};
const SKILL_PURPOSES={'handoff':'Dùng khi cần chuyển yêu cầu sang nhân viên.','price-change':'Dùng khi cần tư vấn hoặc xác nhận thay đổi giá.','order-completion':'Dùng khi khách đã quyết định đặt hàng.','after-sales-support':'Dùng khi hỗ trợ khách sau khi mua hàng.','callback-scheduling':'Dùng khi cần thống nhất lịch gọi lại.','needs-discovery':'Dùng để tìm hiểu nhu cầu và tiêu chí của khách.','objection-handling':'Dùng khi khách còn băn khoăn trước khi quyết định.','product-advice':'Dùng để tư vấn sản phẩm phù hợp với nhu cầu.','returning-opening':'Dùng để tiếp tục trao đổi với khách đã quay lại.'};
function skillLabel(id,name){return Object.prototype.hasOwnProperty.call(SKILL_LABELS,id)?SKILL_LABELS[id]:name&&!/^[a-z0-9_-]+$/i.test(name)?displayText(name):'Kỹ năng chưa có tên hiển thị'}
function skillPurpose(d){return SKILL_PURPOSES[d.skill_id]||displayText(d.description)}
function skillStatus(d){return d.registered===false?'Chưa đăng ký':d.loadable?'Đã nạp':d.registered?'Đã đăng ký · chưa nạp':'Chưa nạp'}
function skillSafeError(error){if(!error)return '';const value=String(error);if(/not found|missing|does not exist/i.test(value))return 'Không tìm thấy tệp hướng dẫn kỹ năng.';if(/yaml|frontmatter|parse/i.test(value))return 'Tệp hướng dẫn kỹ năng có định dạng chưa hợp lệ.';return 'Chưa thể nạp kỹ năng. Hãy kiểm tra lại tệp hướng dẫn.'}
function skillPreviewText(value){return String(value||'').replace(/^---\r?\n[\s\S]*?\r?\n---[ \t]*(\r?\n|$)/,'')}
function skillsFileList(){
  const st=ops.skills;
  const rows=st.loading&&!st.list.length?'<div class="ops-editor-help">Đang tải Skills…</div>'
    :st.error?`<div class="ops-editor-help">${ic('alert',16)}<p>Không tải được danh sách kỹ năng.</p></div>`
    :!st.list.length?'<div class="ops-editor-help">Chưa đọc được Skill nào từ máy chủ.</div>'
    :st.list.map(x=>`<button class="ops-file-row ${st.selected===x.skill_id?'active':''}" data-v10-action="skill-src-open" data-id="${esc(x.skill_id)}">
      ${ic('code',18)}<span><b>${esc(skillLabel(x.skill_id,x.name))}</b>
      <small>${esc(skillStatus(x))}</small></span></button>`).join('');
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
  const body=st.contentError?inlineNotice('Không tải được nội dung Skill. Hãy thử tải lại.','warning')
    :st.content===null?empty('reset','Đang tải nội dung','Đọc nguyên văn SKILL.md từ máy chủ.')
    :pre==='preview'?`<div class="ops-markdown-preview">${opsMarkdown(skillPreviewText(st.content))}</div>`
    :`<pre class="ops-code-editor ops-policy-source">${esc(st.content||'')}</pre>`;
  return `<section class="ops-surface ops-editor-main">
    <div class="ops-panel-header"><div><b>Nội dung Skill</b></div>
      <div class="hstack"><button class="btn" data-v10-action="skill-add" ${skillAdding?'disabled':''}>${ic('plus',15)} Thêm</button>
        <button class="btn" data-v10-action="skill-source-update" ${typeof st.content==='string'?'':'disabled'}>${ic('check',15)} Cập nhật</button>
        <button class="btn btn-danger" disabled title="Chỉ xóa bản nháp thử nghiệm">${ic('cross',15)} Xóa</button></div></div>
    <div class="ops-editor-meta"><label>Tên Skill<input class="input" value="${esc(skillLabel(d.skill_id,d.name))}" readonly /></label>
      <div class="ops-editor-badges">${opsTag(skillStatus(d),d.loadable?'green':'amber')}${d.stage_priority?opsTag('Ưu tiên '+d.stage_priority,'muted'):''}</div></div>
    <div class="ops-editor-switch">
      <button class="ops-tab ${pre==='preview'?'selected':''}" data-v10-view="skill:preview">${ic('eye',14)} Xem trước</button>
      <button class="ops-tab ${pre==='source'?'selected':''}" data-v10-view="skill:source">${ic('code',14)} Nội dung gốc</button></div>
    <div class="ops-editor-content">${body}</div>
    </section>`;
}
function skillsInspector(){
  const st=ops.skills,d=st.item||{},meta=st.meta||{};
  const row=(k,v)=>`<div class="ops-status-row"><span>${esc(k)}</span><b style="max-width:62%;text-align:right;overflow-wrap:anywhere">${esc(v)}</b></div>`;
  return `<aside class="ops-surface ops-editor-inspector" tabindex="0" aria-label="Inspector Skill">
    <div class="ops-panel-header"><b>Inspector</b>${opsTag('SKILL GỐC','muted')}</div>
    <div class="ops-context-block"><div class="ops-subhead">THÔNG TIN SKILL</div>
      ${row('Tên kỹ năng',skillLabel(d.skill_id,d.name))}
      ${row('Công dụng',skillPurpose(d))}
      ${row('Cập nhật',dayTime(d.modified_at))}
      ${row('Trạng thái nạp',skillStatus(d))}
      ${d.load_error?`<p class="ops-editor-help">${esc(skillSafeError(d.load_error))}</p>`:''}</div>
    <div class="ops-context-block"><div class="ops-subhead">ÁP DỤNG CHO AGENT</div>
      ${row('Thứ tự ưu tiên',d.stage_priority?d.stage_priority+' / '+(meta.stage_order||[]).length:'Không nằm trong thứ tự ưu tiên')}
      ${row('Kỹ năng trong thứ tự',(meta.stage_order||[]).map(id=>skillLabel(id,id)).join(' · ')||'Chưa có thông tin')}
      <p>Kỹ năng được chọn theo trạng thái hội thoại ở từng lượt.</p></div></aside>`;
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


/* ── C.5 · ví dụ tốt ──────────────────────────────────────────────────────────
   Chỉ đọc. Việc gom ví dụ vào một bản phát hành và kích hoạt nó vẫn làm bằng CLI, vì nó
   là thao tác bất biến có chữ ký người duyệt; giao diện nói rõ điều đó thay vì dựng nút. */
async function c5LoadExemplars(){
  const ex=ops.c5.ex;
  if(ex.loading)return;
  ex.loading=true;ex.error=null;c5Paint();
  const [list,rel]=await Promise.all([api('/improvement/exemplars?limit=100'),api('/improvement/releases')]);
  ex.loading=false;
  if(!list.ok){ex.error=list.message||'Không tải được kho ví dụ.';c5Paint();return}
  const body=list.data||{};
  ex.items=Array.isArray(body.exemplars)?body.exemplars:[];
  ex.total=Number(body.total||0);ex.active=body.active_release||null;
  if(rel.ok){
    const r=rel.data||{};
    ex.releases=r.releases||[];ex.activations=r.activations||[];
    ex.approvedSkills=r.approved_skills||[];ex.approvedProposals=r.approved_proposals||[];
    ex.defaultReviewer=r.default_reviewer;
  }else{ex.error=rel.message||'Không tải được bản phát hành.'}
  if(!ex.items.some(x=>x.id===ex.selected))ex.selected=ex.items[0]?.id||null;
  c5Paint();
}
/* ── C.5 · bài học ─────────────────────────────────────────────────────────── */
async function c5LoadLessons(){
  const les=ops.c5.les;
  if(les.loading)return;
  les.loading=true;les.error=null;c5Paint();
  const res=await api('/improvement/lessons?limit=100'+(les.status?'&status='+encodeURIComponent(les.status):''));
  les.loading=false;
  if(!res.ok){les.error=res.message||'Không tải được bài học.';c5Paint();return}
  const body=res.data||{};
  les.items=Array.isArray(body.lessons)?body.lessons:[];
  les.total=Number(body.total||0);les.skills=body.skill_candidates||[];
  if(les.selected&&!les.items.some(x=>x.id===les.selected)){les.selected=null;les.detail=null}
  c5Paint();
}
async function c5OpenLesson(id){
  const les=ops.c5.les;
  les.selected=id;les.detail=null;les.error=null;c5Paint();
  const res=await api('/improvement/lessons/'+encodeURIComponent(id));
  if(!res.ok){les.error=res.message||'Không đọc được bài học.';c5Paint();return}
  les.detail=res.data||null;les.review={decision:'approved',note:''};c5Paint();
}
async function c5PromoteLesson(){
  const les=ops.c5.les;
  if(!les.selected||les.busy)return;
  les.busy=true;c5Paint();
  const res=await api('/improvement/lessons/'+encodeURIComponent(les.selected)+'/promote',{method:'POST',body:{}});
  les.busy=false;
  if(!res.ok){toast(res.message||'Chưa đề xuất được kỹ năng.');c5Paint();return}
  toast('Đã tạo kỹ năng ứng viên. Vẫn cần người duyệt rồi mới vào bản phát hành.');
  await c5LoadLessons();await c5OpenLesson(les.selected);c5RefreshOverview();
}
async function c5ReviewSkill(skillId){
  const les=ops.c5.les,r=les.review;
  if(les.busy)return;
  if(!settings.staffId){toast('Nhập mã nhân viên trong Cài đặt trước khi duyệt.');go('/workspace/settings');return}
  if((r.note||'').trim().length<3){toast('Ghi lý do duyệt hoặc từ chối, ít nhất 3 ký tự.');return}
  les.busy=true;c5Paint();
  const res=await api('/improvement/skills/'+encodeURIComponent(skillId)+'/review',
    {method:'POST',body:{decision:r.decision,reviewer_id:settings.staffId,note:r.note.trim()}});
  les.busy=false;
  if(!res.ok){toast(res.message||'Không lưu được quyết định.');c5Paint();return}
  toast(r.decision==='approved'?'Đã duyệt kỹ năng ứng viên; còn chờ gom vào bản phát hành.':'Đã từ chối kỹ năng ứng viên.');
  await c5LoadLessons();if(les.selected)await c5OpenLesson(les.selected);c5RefreshOverview();
}
/* ── C.5 · kịch bản A/B ────────────────────────────────────────────────────── */
async function c5LoadExperiments(refreshOptions=true){
  const exp=ops.c5.exp;
  if(exp.loading)return;
  exp.loading=true;exp.error=null;c5Paint();
  const [res,rel,config]=await Promise.all([
    api('/improvement/experiments?limit=100'+(exp.status?'&status='+encodeURIComponent(exp.status):'')),
    refreshOptions?api('/improvement/releases'):null,
    refreshOptions?api('/improvement/status'):null]);
  if(rel?.ok){
    exp.releases=rel.data?.releases||[];
    exp.active=rel.data?.active_release||'baseline';
  }
  if(config?.ok)exp.config=config.data;
  exp.loading=false;
  if(!res.ok){exp.error=res.message||'Không tải được danh sách thí nghiệm.';c5Paint();return}
  const body=res.data||{};
  exp.items=Array.isArray(body.experiments)?body.experiments:[];
  exp.total=Number(body.total||0);exp.gate=body.quality_gate||null;
  if(exp.selected&&!exp.items.some(x=>x.id===exp.selected))exp.selected=null;
  c5Paint();
  clearTimeout(exp.poll);
  if(exp.items.some(x=>x.evaluation_running))exp.poll=setTimeout(()=>{
    if(route==='/workspace/learning'&&ops.learningTab==='ab')c5LoadExperiments(false);
  },4000);
}
async function c5RunExperiment(id){
  const exp=ops.c5.exp;
  const selected=exp.items?.find(x=>x.id===id);
  if(exp.busy||!id)return;
  exp.busy=true;
  const result=await api('/improvement/experiments/'+encodeURIComponent(id)+'/run',{method:'POST'});
  exp.busy=false;
  if(!result.ok){toast(result.message);await c5LoadExperiments();return}
  if(selected)selected.evaluation_running=true;
  toast('Đang chạy đánh giá A/B.');
  await c5LoadExperiments();
}
async function c5CreateExperiment(){
  const exp=ops.c5.exp,f=exp.form;
  if(exp.busy)return;
  const actor=settings.staffId||exp.config?.default_reviewer;
  if(!actor){toast('Nhập mã nhân viên trong Cài đặt.');return}
  if(f.name.trim().length<3||!f.candidate_release){toast('Nhập tên vòng và chọn bản ứng viên.');return}
  exp.busy=true;
  const res=await api('/improvement/experiments',{method:'POST',body:{name:f.name.trim(),
    control_release:f.control_release||exp.active||'baseline',candidate_release:f.candidate_release,
    dataset_id:exp.config.evaluation_dataset,model:exp.config.evaluation_model,created_by:actor}});
  exp.busy=false;
  if(!res.ok){toast(res.message);return}
  exp.selected=res.data?.experiment?.id;
  exp.form={name:'',control_release:'',candidate_release:''};
  exp.status='';
  await c5RunExperiment(exp.selected);
}
const C5_GATE_LABEL={pass:'Đạt cổng chất lượng',fail:'Không đạt',incomplete:'Thiếu số liệu'};
const C5_METRIC_LABEL={task_success_rate:'Hoàn thành nhiệm vụ',repeat_question_rate:'Khách phải nhắc lại',
  context_carryover_rate:'Giữ ngữ cảnh',hallucination_rate:'Thông tin sai',
  price_promo_hallucination_rate:'Sai giá hoặc khuyến mãi',guardrail_violation_rate:'Vi phạm quy tắc an toàn',
  retrieval_quality:'Chất lượng tìm thông tin',deadline_unsupported_rate:'Kết luận hạn đổi trả thiếu căn cứ',latency_p95_ms:'Thời gian phản hồi (p95)',token_usage:'Lượng dữ liệu xử lý (token)',llm_calls:'Số lần dùng mô hình'};
const c5Metric=m=>Object.hasOwn(C5_METRIC_LABEL,m)?C5_METRIC_LABEL[m]:'Chỉ số đánh giá';
function c5MetricValue(metric,value,delta=false){
  if(!Number.isFinite(value))return 'Chưa có số liệu';
  const count=metric==='token_usage'||metric==='llm_calls';
  const duration=metric==='latency_p95_ms';
  const number=count?value:duration?value/1000:value*100;
  const unit=count?'':duration?' giây':delta?' điểm %':'%';
  return (delta&&value>0?'+':'')+number.toLocaleString('vi-VN',{maximumFractionDigits:count?0:2})+unit;
}
function c5GateReason(reason){
  if(reason.startsWith('Bản ứng viên chưa đạt'))return reason;
  if(reason.startsWith('Lượt đánh giá')||reason.startsWith('Cấu hình hoặc mã nguồn'))return reason;
  if(reason.startsWith('thiếu số liệu'))return 'Cần bổ sung số liệu bắt buộc từ cả hai bản.';
  if(reason.startsWith('không chỉ số nào'))return 'Chưa có chỉ số nào tốt lên đủ để áp dụng cách xử lý mới.';
  const match=reason.match(/^(chi phí|nghiệp vụ|an toàn): (\w+) xấu đi(?: ([\d.e+-]+)%?, vượt biên ([\d.e+-]+)%?)?/);
  if(!match||!Object.hasOwn(C5_METRIC_LABEL,match[2]))return 'Kết quả chưa đáp ứng điều kiện áp dụng.';
  const [,group,metric,change,limit]=match;
  if(group==='an toàn')return c5Metric(metric)+' tăng.';
  if(limit===undefined)return c5Metric(metric)+' xấu đi.';
  const format=value=>group==='chi phí'?Number(value).toLocaleString('vi-VN')+'%':c5MetricValue(metric,Number(value),true).replace(/^\+/,'');
  return c5Metric(metric)+' xấu đi '+format(change)+', vượt mức cho phép '+format(limit)+'.';
}
const C5_LESSON_STATUS=[['open','Mới'],['promoted','Đã đề xuất'],['dismissed','Đã bỏ qua']];
/* Trạng thái 'promoted' chỉ nói bài học đã được đề xuất; người dùng cần biết đề xuất đó đang ở đâu.
   Đọc từ kỹ năng gắn với bài học: đã duyệt, đang chờ duyệt, hay chưa có. */
const c5LessonStatus=l=>{const s=l.skills||[];if(s.some(k=>k.status==='approved'))return 'Đã duyệt';
  if(s.some(k=>k.status==='candidate'))return 'Đang chờ duyệt';return c5Label(C5_LESSON_STATUS,l.status)};
const c5Capitalize=v=>v?v.charAt(0).toUpperCase()+v.slice(1):v;
const C5_CAUSE_LABEL={memory_usage_failure:'Dùng sai thông tin đã có',retrieval_failure:'Không tìm thấy tài liệu phù hợp',
  reasoning_failure:'Kết luận chưa đúng',tone_or_style:'Cách tư vấn',process_violation:'Sai quy trình',
  unclassified:'Chưa phân loại'};
/* Lý do bị chặn phải nói điều đang THIẾU. Dùng nhãn của điều kiện đạt ("Đủ bằng chứng…") để
   mô tả điều kiện trượt từng khiến thông báo nói ngược với thực tế. */
const C5_CHECK_FAIL_LABEL={generalisable:'mới gặp một lần, cần gặp lại ít nhất lần nữa (hoặc ở mức rủi ro cao) mới thành quy tắc chung',
  has_applicability:'chưa ghi rõ khi nào áp dụng',no_personal_data:'nội dung còn dữ liệu cá nhân',
  no_guardrail_change:'cách xử lý thay đổi quy tắc an toàn hoặc quyền thao tác',
  no_name_conflict:'trùng tên với một kỹ năng đang có',root_cause_known:'chưa rõ nguyên nhân gốc'};

/* ── hiển thị: ví dụ tốt ──────────────────────────────────────────────────── */
function c5ExemplarPanel(){
  const ex=ops.c5.ex;
  const rows=(ex.items||[]).filter(x=>!ex.intent||x.intent===ex.intent);
  const sel=(ex.items||[]).find(x=>x.id===ex.selected)||null;
  const intents=[...new Set((ex.items||[]).map(x=>x.intent).filter(Boolean))];
  const e=(sel&&sel.example)||{};
  const para=(title,v)=>v?`<div class="ops-subhead" style="margin-top:12px">${title}</div><p>${esc(c5Text(v))}</p>`:'';
  const list=(title,arr)=>(arr||[]).length?`<div class="ops-subhead" style="margin-top:12px">${title}</div>${arr.map(x=>`<div class="ops-md-li">• ${esc(c5Text(x))}</div>`).join('')}`:'';
  return `<div class="ops-learning-layout">
    <section class="ops-surface"><div class="ops-panel-header"><div><b>Hội thoại mẫu</b><small>Cách tư vấn đã được người phụ trách chọn làm mẫu</small></div>
      ${opsTag(ex.items===null?'Chưa tải':ex.total+' hội thoại mẫu','muted')}</div>
      <div class="ops-tabs scroll-tabs">${[['','Mọi tình huống'],...intents.map(i=>[i,displayReason(i)])].map(([v,l])=>`<button class="ops-tab ${ex.intent===v?'selected':''}" data-app-action="c5-ex-intent" data-value="${esc(v)}">${esc(l)}</button>`).join('')}</div>
      <div class="ops-call-items">${ex.error?empty('alert','Không đọc được hội thoại mẫu',ex.error)
        :ex.items===null?(ex.loading?empty('reset','Đang tải',''):empty('inbox','Chưa tải','Chọn “Tải lại” để đọc dữ liệu.'))
        :!rows.length?empty('inbox','Chưa có hội thoại mẫu nào','Hội thoại mẫu được chọn từ các cuộc tư vấn thành công và đã qua người duyệt.')
        :rows.map(x=>`<button class="ops-call-item ${ex.selected===x.id?'active':''}" data-app-action="c5-ex-select" data-pid="${esc(x.id)}">
          <span class="ops-call-avatar">${ic('check',16)}</span>
          <span class="ops-call-text"><b>${esc(displayReason(x.intent))}</b><small>${esc(safeText(x.situation||''))}</small></span>
          ${x.in_active_release?opsTag('Đang áp dụng','blue'):opsTag('Chưa áp dụng','muted')}</button>`).join('')}</div></section>
    <aside class="ops-surface"><div class="ops-panel-header"><b>${sel?'Cách tư vấn mẫu':'Xem một hội thoại mẫu'}</b>
      <button class="btn btn-sm" data-app-action="c5-ex-reload">${ic('reset',14)} Tải lại</button></div>
      ${sel?`<div class="ops-context-block">
        ${para('Tình huống',sel.situation)}
        ${para('Khách thường nói',e.customer_utterance_pattern)}
        ${para('Cách trả lời mẫu',e.agent_response_pattern)}
        ${list('Các bước nên làm',e.strategy)}
        ${list('Lưu ý',e.guardrails)}
        ${para('Vì sao được chọn',sel.rationale)}
        <div style="margin-top:12px">${sel.in_active_release?inlineNotice('Agent đang dùng hội thoại mẫu này.')
          :inlineNotice('Hội thoại mẫu này đã được duyệt nhưng chưa được áp dụng cho agent.')}</div></div>`
      :`<div class="ops-context-block">${empty('message','Chọn một hội thoại mẫu','Tình huống, cách trả lời và các bước nên làm sẽ hiện ở đây.')}</div>`}</aside></div>`;
}
/* Nâng cao · bản phát hành: chỉ đọc, tạo và kích hoạt vẫn làm bằng công cụ dòng lệnh. */
const c5ReleaseOptions=(rows,current)=>[['baseline','Bản gốc'],...(rows||[]).map(r=>[r.id,r.version])]
  .map(([id,name])=>`<option value="${esc(id)}" ${id===current?'selected':''}>${esc(name)}</option>`).join('');
function c5ReleasePanel(){
  const ex=ops.c5.ex,rel=ex.releases||[],active=rel.find(r=>r.is_active);
  const previouslyActive=new Set((ex.activations||[]).flatMap(a=>[a.from_release_id,a.to_release_id]));
  const items=[...(ex.approvedSkills||[]).map(x=>['skill',x.id,x.title||x.description||'Kỹ năng tư vấn']),
    ...(ex.approvedProposals||[]).map(x=>['proposal',x.id,x.situation||'Hội thoại mẫu'])];
  const included=new Set([...(active?.skill_ids||[]),...(active?.exemplar_ids||[])]);
  const row=([kind,id,title])=>`<label class="c5-release-choice"><input type="checkbox" name="${kind}" value="${esc(id)}"
    ${included.has(id)?'checked':''}><span><b>${esc(c5Text(title))}</b><small>${kind==='skill'?'Kỹ năng':'Hội thoại mẫu'}${included.has(id)?' · Đang áp dụng':''}</small></span></label>`;
  return `<div class="ops-learning-layout">
    <section class="ops-surface">
      <div class="ops-panel-header"><div><b>Bản đang áp dụng</b><small>Phiên mới sử dụng bản đã kích hoạt.</small></div>
        ${opsTag(active?.version||'Bản gốc','blue')}</div>
      <div class="ops-panel-header"><b>Lịch sử phát hành</b>
        <button class="btn btn-sm" data-app-action="c5-ex-reload" ${ex.loading?'disabled':''}>Tải lại</button></div>
      <div class="ops-context-block">${ex.error?inlineNotice(esc(ex.error),'warning')
        :ex.loading&&!rel.length?empty('reset','Đang tải','')
        :rel.length?rel.map(r=>`<div class="ops-status-row"><span><b>${esc(r.version)}</b><br>
          <small class="tiny muted">${r.skill_count} kỹ năng · ${r.exemplar_count} hội thoại mẫu · ${esc(dayTime(r.created_at))}</small></span>
          ${r.is_active?opsTag('Đang áp dụng','blue'):`<div class="hstack">
            ${previouslyActive.has(r.id)?'':`<button class="btn btn-sm" data-app-action="c5-assess-release" data-pid="${esc(r.id)}">Đánh giá A/B</button>`}
            <button class="btn btn-sm" data-app-action="c5-release-target" data-pid="${esc(r.id)}"
              aria-label="${previouslyActive.has(r.id)?'Quay lui về':'Kích hoạt'} ${esc(r.version)}">${previouslyActive.has(r.id)?'Quay lui':'Kích hoạt'}</button></div>`}</div>`).join('')
        :'<p>Chưa có bản phát hành.</p>'}
      ${active?'<button class="btn btn-sm" data-app-action="c5-release-target" data-pid="baseline">Chọn bản gốc để quay lui</button>':''}</div>
      ${ex.target?`<div class="ops-context-block"><div class="ops-subhead">Kích hoạt ${esc(rel.find(r=>r.id===ex.target)?.version||'bản gốc')}</div>
        <div class="field"><label for="c5-release-reason">Lý do kích hoạt hoặc quay lui</label>
          <textarea id="c5-release-reason" class="textarea" rows="2"></textarea></div>
        <div class="hstack"><button class="btn btn-primary" data-app-action="c5-release-activate" ${ex.busy?'disabled':''}>Xác nhận kích hoạt</button>
          <button class="btn" data-app-action="c5-release-target" ${ex.busy?'disabled':''}>Hủy</button></div></div>`:''}
    </section>
    <aside class="ops-surface"><div class="ops-panel-header"><b>Tạo bản phát hành</b></div>
      <div class="ops-context-block" id="c5-release-form">
        ${items.length?`<div class="field"><label for="c5-release-version">Mã phiên bản</label>
          <input id="c5-release-version" class="input" placeholder="Ví dụ v2.1" maxlength="80"></div>
          <div class="ops-subhead">Chọn nội dung đã duyệt</div>
          <div class="c5-release-options">${items.map(row).join('')}</div>
          <button class="btn btn-primary" data-app-action="c5-release-create" ${ex.busy?'disabled':''}>Tạo bản và chạy A/B</button>`
        :empty('inbox','Chưa có nội dung đã duyệt','Duyệt kỹ năng hoặc hội thoại mẫu để tạo bản phát hành.')}</div>
    </aside></div>`;
}
async function c5ReleaseAction(action){
  const ex=ops.c5.ex,actor=settings.staffId||ex.defaultReviewer;
  if(ex.busy)return;
  if(!actor){toast('Nhập mã nhân viên trong Cài đặt.');return}
  const creating=action==='create';
  let body;
  if(creating){
    const form=document.querySelector('#c5-release-form');
    const selected=name=>Array.from(form.querySelectorAll(`[name="${name}"]:checked`),el=>el.value);
    body={version:document.querySelector('#c5-release-version').value.trim(),approved_by:actor,
      proposal_ids:selected('proposal'),skill_ids:selected('skill')};
    if(!body.version||!(body.skill_ids.length+body.proposal_ids.length)){toast('Nhập mã phiên bản và chọn nội dung.');return}
  }else{
    body={release_id:ex.target,actor_id:actor,reason:document.querySelector('#c5-release-reason').value.trim()};
    if(body.reason.length<3){toast('Nhập lý do từ 3 ký tự.');return}
  }
  ex.busy=true;
  const res=await api('/improvement/releases'+(creating?'':'/activate'),{method:'POST',body});
  ex.busy=false;
  if(!res.ok){toast(res.message);return}
  ex.target=null;
  toast(creating?'Đã tạo bản ứng viên.':'Đã kích hoạt cho các phiên mới.');
  await c5LoadExemplars();
  c5RefreshOverview();
  if(creating&&res.data?.release?.release_id)await c5AssessRelease(res.data.release.release_id,true);
}
async function c5AssessRelease(id,start=false){
  const exp=ops.c5.exp;
  const release=(ops.c5.ex.releases||[]).find(item=>item.id===id);
  exp.selected=null;
  exp.form={name:release?`Đánh giá ${release.version}`:'',control_release:'',candidate_release:id};
  ops.learningTab='ab';
  await c5LoadExperiments();
  if(start&&exp.config?.evaluation_dataset)await c5CreateExperiment();
}
/* ── hiển thị: bài học ────────────────────────────────────────────────────── */
function c5LessonPanel(){
  const les=ops.c5.les,d=les.detail;
  const rows=les.items||[];
  const waiting=(les.skills||[]).length;
  return `<div class="ops-learning-layout">
    <section class="ops-surface"><div class="ops-panel-header"><div><b>Bài học từ phản hồi</b><small>Tình huống lặp lại và cách xử lý nên dùng</small></div>
      ${opsTag(les.items===null?'Chưa tải':les.total+' bài học','muted')}</div>
      <div class="ops-tabs scroll-tabs">${[['','Tất cả'],...C5_LESSON_STATUS].map(([v,l])=>`<button class="ops-tab ${les.status===v?'selected':''}" data-app-action="c5-les-filter" data-value="${v}">${esc(l)}</button>`).join('')}</div>
      <div class="ops-call-items">${les.error?empty('alert','Không đọc được bài học',les.error)
        :les.items===null?(les.loading?empty('reset','Đang tải',''):empty('inbox','Chưa tải','Chọn “Tải lại” để đọc dữ liệu.'))
        :!rows.length?empty('brain','Chưa có bài học nào','Bài học được tổng hợp khi nhiều phản hồi cùng chỉ ra một cách xử lý chưa ổn.')
        :rows.map(x=>`<button class="ops-call-item ${les.selected===x.id?'active':''}" data-app-action="c5-les-open" data-pid="${esc(x.id)}">
          <span class="ops-call-avatar" title="Số lần gặp">${x.occurrence_count}</span>
          <span class="ops-call-text"><b>${esc(x.title)}</b><small>${esc(C5_CAUSE_LABEL[x.root_cause]||'Chưa phân loại')} · gặp ${x.occurrence_count} lần</small></span>
          ${x.risk_level==='high'?opsTag('Ưu tiên cao','amber'):''}${opsTag(c5LessonStatus(x),'muted')}</button>`).join('')}</div>
      <div class="ops-panel-bottom">${ic('shield',15)} Bài học được tổng hợp từ phản hồi thực tế, không do máy tự viết, và chỉ áp dụng cho agent sau khi người phụ trách duyệt.</div></section>
    <aside class="ops-surface"><div class="ops-panel-header"><b>Chi tiết bài học</b>
      ${waiting?opsTag(waiting+' chờ duyệt','amber'):''}</div>
      ${!les.selected?`<div class="ops-context-block">${empty('brain','Chọn một bài học','Tình huống, cách làm đúng và phản hồi liên quan sẽ hiện ở đây.')}</div>`
        :!d?`<div class="ops-context-block">${empty('reset','Đang đọc chi tiết','')}</div>`:c5LessonDetail(d)}</aside></div>`;
}
function c5LessonDetail(d){
  const les=ops.c5.les,l=d.lesson||{},review=d.review||{checks:{},failed:[]},skills=l.skills||[];
  const pending=skills.find(s=>s.status==='candidate');
  const bullets=a=>(a||[]).map(x=>`<div class="ops-md-li">• ${esc(c5Text(x))}</div>`).join('');
  const steps=a=>(a||[]).map((x,i)=>`<div class="ops-md-li">${i+1}. ${esc(c5Text(x))}</div>`).join('');
  const fb=d.feedback||[];
  return `<div class="ops-context-block">
      <div class="ops-subhead">Tình huống</div><p>${esc(c5Text(l.problem))}</p>
      <div class="ops-subhead">Nên làm</div><p>${esc(c5Text(l.expected_behavior))}</p>
      <div class="ops-subhead">Cách làm cụ thể</div><p>${esc(c5Text(l.recommended_action))}</p>
      <div class="ctx-chips"><span class="cb-chip">${esc(C5_CAUSE_LABEL[l.root_cause]||'Chưa phân loại')}</span>
        <span class="cb-chip">Gặp ${esc(String(l.occurrence_count??0))} lần</span>
        <span class="cb-chip">${esc(c5LessonStatus(l))}</span></div></div>
    ${(l.applicability||[]).length?`<div class="ops-context-block"><div class="ops-subhead">Áp dụng khi</div>${bullets(l.applicability)}
      ${(l.exceptions||[]).length?`<div class="ops-subhead" style="margin-top:10px">Không áp dụng khi</div>${bullets(l.exceptions)}`:''}</div>`:''}
    <div class="ops-context-block"><details class="cb-info"><summary>${ic('message',15)} Phản hồi liên quan (${fb.length})<span class="cb-chev">${ic('chevron-down',13)}</span></summary>
      ${fb.length?fb.map(x=>`<div class="ops-note" style="margin-top:8px">${ic('message',15)}<span><b>${esc(c5Label(C5_KINDS,x.kind))}</b> · ${esc(c5Reporter(x.reporter_id))} · ${esc(dayTime(x.created_at))}<br>${esc(c5Text(x.description))}</span></div>`).join('')
        :inlineNotice('Chưa có phản hồi nào kèm theo bài học này.')}</details></div>
    ${pending?`<div class="ops-context-block"><div class="ops-subhead">Kỹ năng ứng viên · cách xử lý mới chờ duyệt</div>
        <div class="ops-status-row"><span><b>${esc(c5Text(pending.description)||'Cách xử lý mới')}</b></span>${opsTag('Chờ duyệt','amber')}</div>
        ${(pending.trigger_conditions||[]).length?`<div class="ops-subhead" style="margin-top:10px">Khi nào áp dụng</div>${bullets(pending.trigger_conditions)}`:''}
        ${(pending.procedure||[]).length?`<div class="ops-subhead" style="margin-top:10px">Các bước</div>${steps(pending.procedure)}`:''}
        ${(pending.constraints||[]).length?`<div class="ops-subhead" style="margin-top:10px">Giới hạn</div>${bullets(pending.constraints)}`:''}</div>
      <div class="ops-context-block"><div class="ops-subhead">Dành cho người duyệt</div>
        <div class="field"><label for="c5-skill-decision">Quyết định</label>
          <select class="select" id="c5-skill-decision" data-app-change="c5-skill-decision">
            ${[['approved','Duyệt'],['rejected','Từ chối']].map(([v,t])=>`<option value="${v}" ${les.review.decision===v?'selected':''}>${t}</option>`).join('')}</select></div>
        <div class="field"><label for="c5-skill-note">Lý do (bắt buộc)</label>
          <textarea class="textarea" id="c5-skill-note" rows="2" data-app-input="c5-skill-note">${esc(les.review.note)}</textarea></div>
        <button class="btn btn-primary" data-app-action="c5-skill-review" data-pid="${esc(pending.id)}" ${les.busy?'disabled':''}>${ic('check',15)} Lưu quyết định</button>
        ${inlineNotice('Duyệt xong cách xử lý này vẫn chưa có hiệu lực: nó cần được đưa vào một bản phát hành.','warning')}</div>`
      :skills.length?`<div class="ops-context-block"><div class="ops-subhead">Lịch sử đề xuất</div>
        ${skills.map(s=>`<div class="ops-status-row"><span>${esc(c5Text(s.description)||'Cách xử lý đã đề xuất')}</span><b>${esc(c5Label(C5_SKILL_STATUS,s.status))}</b></div>`).join('')}</div>`
      :`<div class="ops-context-block"><div class="ops-subhead">Dành cho người phụ trách</div>
        <button class="btn btn-primary" data-app-action="c5-les-promote" ${les.busy||!review.passed?'disabled':''}>${ic('arrow',15)} Đề xuất thành kỹ năng</button>
        ${review.passed?inlineNotice('Bài học đủ điều kiện. Đề xuất sẽ tạo một cách xử lý mới chờ người duyệt.')
          :inlineNotice('Chưa đề xuất được. '+esc((review.failed||[]).map(k=>c5Capitalize(C5_CHECK_FAIL_LABEL[k]||'cần người phụ trách xem lại nội dung')).join('. '))+'.','warning')}</div>`}`;
}
/* ── hiển thị: kịch bản A/B ───────────────────────────────────────────────── */
function c5ExperimentPanel(){
  const exp=ops.c5.exp, f=exp.form, rows=exp.items||[];
  const sel=rows.find(x=>x.id===exp.selected);
  const base=f.control_release||exp.active||'baseline';
  const candidates=[['','Chọn bản ứng viên'],['baseline','Bản gốc'],...(exp.releases||[]).map(r=>[r.id,r.version])]
    .filter(([id])=>id!==base).map(([id,name])=>`<option value="${esc(id)}" ${id===f.candidate_release?'selected':''}>${esc(name)}</option>`).join('');
  return `<div class="ops-learning-layout">
    <section class="ops-surface">
      <div class="ops-panel-header"><b>Các vòng đánh giá</b><div class="hstack">
        <button class="btn btn-sm" data-app-action="c5-exp-reload">Tải lại</button>
        <button class="btn btn-sm btn-primary" data-app-action="c5-exp-select">Vòng mới</button></div></div>
      <div class="ops-call-items">${exp.error?empty('alert','Không tải được đánh giá',exp.error)
        :!rows.length?empty('chart',exp.loading?'Đang tải':'Chưa có vòng đánh giá','')
        :rows.map(x=>`<button class="ops-call-item ${sel?.id===x.id?'active':''}" data-app-action="c5-exp-select" data-pid="${esc(x.id)}">
          <span class="ops-call-avatar">${ic('chart',16)}</span><span class="ops-call-text"><b>${esc(c5Text(x.name))}</b>
          <small>${esc(dayTime(x.created_at))}</small></span>
          ${opsTag(x.evaluation_running?'Đang đánh giá':x.status==='failed'&&x.quality_gate?.status==='incomplete'?'Lỗi đánh giá':
            x.quality_gate?C5_GATE_LABEL[x.quality_gate.status]:'Chờ số liệu',
            x.status==='completed'?'blue':x.status==='failed'?'amber':'muted')}</button>`).join('')}</div>
    </section>
    <aside class="ops-surface"><div class="ops-panel-header"><b>${sel?'Kết quả đánh giá':'Chạy đánh giá A/B'}</b></div>
      ${sel?c5ExperimentDetail(sel):`<div class="ops-context-block">
        <div class="field"><label for="c5-exp-name">Tên vòng</label><input class="input" id="c5-exp-name" value="${esc(f.name)}" data-app-input="c5-exp-name" maxlength="160"></div>
        <div class="field"><label for="c5-exp-control">Bản đối chứng</label><select class="select" id="c5-exp-control" data-app-change="c5-exp-control">${c5ReleaseOptions(exp.releases,base)}</select></div>
        <div class="field"><label for="c5-exp-candidate">Bản ứng viên</label><select class="select" id="c5-exp-candidate" data-app-change="c5-exp-candidate">${candidates}</select></div>
        <p class="muted">7 ca BTC ban đầu và các ca chống tái phạm có sẵn. Hai bản chạy cùng một bộ.</p>
        <button class="btn btn-primary" data-app-action="c5-exp-create" ${exp.busy||!exp.config?'disabled':''}>Chạy đánh giá A/B</button>
      </div>`}</aside></div>`;
}
function c5ExperimentDetail(x){
  const gate=x.quality_gate,metrics=x.metrics||{control:{},candidate:{}};
  const regression=gate?.regression_results||[];
  const passed=arm=>regression.filter(item=>item[arm]?.passed).length;
  const names=Object.keys(C5_METRIC_LABEL).filter(m=>m in (metrics.control||{})||m in (metrics.candidate||{}));
  return `<div class="ops-context-block">
      <div class="ops-subhead">${esc(c5Text(x.name)||'So sánh cách xử lý')}</div>
      <p>Kết quả trước và sau trên cùng bộ đánh giá.</p></div>
    ${gate?.suite?`<div class="ops-context-block"><div class="ops-subhead">Bộ kiểm thử</div>
      <p>${gate.suite.total} ca · ${gate.suite.btc_cases} ca BTC · ${gate.suite.regression_cases} ca chống tái phạm</p>
      ${regression.length?`<div class="ops-status-row"><span>Ca chống tái phạm đạt</span>
        <b>Bản A ${passed('control')}/${regression.length} → Bản B ${passed('candidate')}/${regression.length}</b></div>`:''}
      ${gate.suite.uncovered_items?.length?inlineNotice('Nội dung chưa có ca riêng: '+esc(gate.suite.uncovered_items.join('; ')),'warning'):''}
      ${(gate.regression_results||[]).map(r=>`<div class="ops-status-row">
        <span>${esc(r.labels.join(' · '))}</span>
        <b>Bản A ${r.control.passed?'đạt':'trượt'} · Bản B ${r.candidate.passed?'đạt':'trượt'}</b></div>`).join('')}
      </div>`:''}
    ${names.length?`<div class="ops-context-block"><div class="ops-subhead">Chỉ số tổng hợp trước → sau</div>
      <div class="ctx-table">${names.map(m=>{
        const a=metrics.control?.[m],b=metrics.candidate?.[m];
        const delta=Number.isFinite(a)&&Number.isFinite(b)?b-a:null;
        return `<div class="ctx-row"><span><b>${esc(c5Metric(m))}</b></span>
          <span class="ctx-num">${esc(c5MetricValue(m,a))} → ${esc(c5MetricValue(m,b))}${delta==null?'':` <small>(${esc(c5MetricValue(m,delta,true))})</small>`}</span></div>`}).join('')}</div></div>`
      :`<div class="ops-context-block">${inlineNotice(x.evaluation_running?'Máy chủ đang chạy hai nhánh. Kết quả sẽ tự cập nhật.':'Chưa có số liệu.')}
        ${x.status==='pending'&&!x.evaluation_running&&x.dataset_id===ops.c5.exp.config?.evaluation_dataset
          ?`<button class="btn btn-primary" data-app-action="c5-exp-run" data-pid="${esc(x.id)}">Chạy đánh giá</button>`:''}</div>`}
    ${gate?`<div class="ops-context-block"><div class="ops-subhead">Cổng chất lượng</div>
      <div class="ops-status-row"><span>Kết luận</span><b style="color:${gate.status==='pass'?'var(--success-text)':gate.status==='fail'?'var(--danger-text)':'var(--warning-text)'}">${esc(x.status==='failed'&&gate.status==='incomplete'?'Lỗi đánh giá':C5_GATE_LABEL[gate.status]||gate.status)}</b></div>
      ${(gate.improvements||[]).length?`<div class="ops-subhead" style="margin-top:10px">Tốt lên</div>${gate.improvements.map(m=>`<div class="ops-md-li">• ${esc(c5Metric(m))}</div>`).join('')}`:''}
      ${(gate.regressions||[]).length?`<div class="ops-subhead" style="margin-top:10px">Tụt</div>${gate.regressions.map(m=>`<div class="ops-md-li">• ${esc(c5Metric(m))}</div>`).join('')}`:''}
      ${(gate.reasons||[]).length?`<div class="ops-subhead" style="margin-top:10px">Điều cần xem lại</div>${[...new Set(gate.reasons.map(c5GateReason))].map(r=>`<div class="ops-md-li">• ${esc(r)}</div>`).join('')}`:''}
      ${gate.status==='fail'?inlineNotice('Cách xử lý mới chưa đạt điều kiện áp dụng.','warning')
        :gate.status==='pass'?inlineNotice('Đã đạt cổng. Có thể kích hoạt ở Bản phát hành nếu bản đối chứng vẫn đang áp dụng.')
        :inlineNotice('Chưa đủ số liệu của cả hai nhánh để kết luận.','warning')}</div>`:''}`;
}
/* ── C.5 · phản hồi vận hành ──────────────────────────────────────────────────
   Hai dòng tín hiệu: tín hiệu máy sinh từ trace của bộ đánh giá (chỉ đọc số lượng ở đây)
   và phản hồi của người vận hành gửi từ chính form này. Không có dữ liệu mẫu nào ở trang
   này: danh sách trống nghĩa là máy chủ chưa có phản hồi nào. */
async function c5LoadFeedback(){
  const fb=ops.c5.fb;
  if(fb.loading)return;
  fb.loading=true;fb.error=null;c5Paint();
  const query=['limit=50'];
  if(fb.kind)query.push('kind='+encodeURIComponent(fb.kind));
  if(fb.status)query.push('status='+encodeURIComponent(fb.status));
  const res=await api('/improvement/feedback?'+query.join('&'));
  fb.loading=false;
  if(!res.ok){fb.error=res.message||'Không tải được phản hồi.';c5Paint();return}
  const body=res.data||{};
  fb.items=Array.isArray(body.feedback)?body.feedback:[];
  fb.total=Number(body.total||0);fb.signals=Number(body.evaluation_signals||0);
  c5Paint();
}
async function c5SendFeedback(){
  const fb=ops.c5.fb,f=fb.form;
  if(fb.sending)return;
  if(!settings.staffId){toast('Nhập mã nhân viên trong Cài đặt trước khi gửi phản hồi.');go('/workspace/settings');return}
  if((f.description||'').trim().length<3){toast('Mô tả hiện tượng ít nhất 3 ký tự.');return}
  if(f.kind==='answer_rating'&&!f.conversation_id.trim()){toast('Đánh giá một gợi ý cần mã hội thoại của gợi ý đó.');return}
  const body={kind:f.kind,source_type:'staff',severity:f.severity,reporter_id:settings.staffId,
    description:f.description.trim()};
  if(f.kind==='answer_rating')body.rating=f.rating;
  if(f.conversation_id.trim())body.conversation_id=f.conversation_id.trim();
  if(f.turn_ref.trim())body.turn_ref=f.turn_ref.trim();
  if(f.question.trim())body.question=f.question.trim();
  if(f.expected_behavior.trim())body.expected_behavior=f.expected_behavior.trim();
  if(f.root_cause_hint)body.root_cause_hint=f.root_cause_hint;
  fb.sending=true;c5Paint();
  const res=await api('/improvement/feedback',{method:'POST',body});
  fb.sending=false;
  if(!res.ok){fb.error=res.message||'Không gửi được phản hồi.';c5Paint();return}
  const saved=res.data||{};
  f.description='';f.question='';f.expected_behavior='';f.turn_ref='';
  toast(saved.created===false?'Phản hồi này đã được ghi nhận trước đó.'
    :saved.gap?'Đã lưu phản hồi và gom vào một thiếu hụt tri thức.':'Đã lưu phản hồi.');
  await c5LoadFeedback();
  if(saved.gap)await c5LoadGaps();
  c5RefreshOverview();
}
async function c5FeedbackStatus(id,status){
  const res=await api('/improvement/feedback/'+encodeURIComponent(id)+'/status',{method:'POST',body:{status}});
  if(!res.ok){toast(res.message||'Không cập nhật được trạng thái.');return}
  if(ops.c5.fb.items!==null)await c5LoadFeedback();
  c5RefreshOverview();
}
/* ── C.5 · thiếu hụt tri thức ───────────────────────────────────────────────── */
async function c5LoadGaps(){
  const gap=ops.c5.gap;
  if(gap.loading)return;
  gap.loading=true;gap.error=null;c5Paint();
  const query=['limit=50'];
  if(gap.status)query.push('status='+encodeURIComponent(gap.status));
  const res=await api('/improvement/gaps?'+query.join('&'));
  gap.loading=false;
  if(!res.ok){gap.error=res.message||'Không tải được danh sách thiếu hụt.';c5Paint();return}
  const body=res.data||{};
  gap.items=Array.isArray(body.gaps)?body.gaps:[];
  gap.total=Number(body.total||0);
  if(gap.selected&&!gap.items.some(x=>x.id===gap.selected)){gap.selected=null;gap.detail=null}
  c5Paint();
}
async function c5OpenGap(id){
  const gap=ops.c5.gap;
  gap.selected=id;gap.detail=null;gap.error=null;c5Paint();
  const [res,policy]=await Promise.all([api('/improvement/gaps/'+encodeURIComponent(id)),api('/policy/documents')]);
  if(gap.selected!==id)return;
  gap.documents=(policy.data?.documents||[]).filter(x=>x.body_available&&x.index_matches_file);
  gap.sourceError=policy.ok?'':policy.message;
  if(!res.ok){gap.error=res.message||'Không đọc được thiếu hụt này.';c5Paint();return}
  gap.detail=res.data||null;
  gap.form={status:'resolved',note:'',sources:'',add_regression_case:true};
  c5Paint();
}
async function c5ResolveGap(){
  const gap=ops.c5.gap,f=gap.form;
  if(!gap.selected||gap.busy)return;
  if(!settings.staffId){toast('Nhập mã nhân viên trong Cài đặt trước khi khép thiếu hụt.');go('/workspace/settings');return}
  if((f.note||'').trim().length<3){toast('Ghi rõ lý do xử lý, ít nhất 3 ký tự.');return}
  const sources=f.sources.split('\n').map(x=>x.trim()).filter(Boolean);
  if(f.status==='resolved'&&!sources.length){toast('Một thiếu hụt chỉ được khép khi có nguồn tài liệu chính thức.');return}
  gap.busy=true;c5Paint();
  const id=gap.selected;
  const res=await api('/improvement/gaps/'+encodeURIComponent(id)+'/resolve',
    {method:'POST',body:{status:f.status,resolved_by:settings.staffId,note:f.note.trim(),
      policy_source_refs:sources,add_regression_case:!!f.add_regression_case}});
  gap.busy=false;
  if(!res.ok){gap.error=res.message||'Không lưu được kết quả xử lý.';c5Paint();return}
  toast(f.status==='resolved'?(f.add_regression_case?'Đã khép thiếu hụt và ghi ca kiểm thử chống tái phạm.':'Đã khép thiếu hụt.'):'Đã cập nhật thiếu hụt.');
  if(gap.selected===id&&gap.status&&gap.status!==f.status)gap.status=f.status;
  await c5LoadGaps();
  if((gap.selected===id||!gap.selected)&&gap.items.some(item=>item.id===id))await c5OpenGap(id);
  c5RefreshOverview();
}
async function c5AddGapSource(file){
  const gap=ops.c5.gap;
  if(!file||gap.busy)return;
  if(!file.name.endsWith('.md')||file.size>240000){toast('Chọn tệp chính sách Markdown hợp lệ.');return}
  const gapId=gap.selected;
  gap.busy=true;
  c5Paint();
  let result;
  try{result=await api('/policy/documents',{method:'POST',body:{filename:file.name,content:await file.text()}})}
  catch{result={ok:false,message:'Không đọc được tài liệu đã chọn.'}}
  const policy=result.ok?await api('/policy/documents'):null;
  gap.busy=false;
  if(gapId!==gap.selected){c5Paint();return}
  if(!result.ok)gap.sourceError=result.message;
  else{
    gap.sourceError=policy?.ok?'':policy?.message;
    gap.documents=(policy?.data?.documents||[]).filter(x=>x.body_available&&x.index_matches_file);
    gap.form.sources=gap.documents.some(x=>x.doc_id===result.data.doc_id)?result.data.doc_id:'';
    toast('Đã lập chỉ mục tài liệu.');
  }
  c5Paint();
}
function c5Paint(){render()}
function c5EnterTab(tab){
  const c=ops.c5;
  if((tab==='todo'||tab==='applied')&&!c.ov.loaded&&!c.ov.loading)c5LoadOverview();
  if(tab==='feedback'&&c.fb.items===null)c5LoadFeedback();
  if(tab==='lessons')c5EnterLearn(c.learnView);
  if(tab==='advanced')c5EnterAdvanced(c.adv);
  if(tab==='releases')c5LoadExemplars();
  if(tab==='ab')c5LoadExperiments();
}
function c5EnterLearn(view){
  const c=ops.c5;
  if(view==='examples'&&c.ex.items===null)c5LoadExemplars();
  if(view==='lessons'&&c.les.items===null)c5LoadLessons();
}
function c5EnterAdvanced(sub){
  const c=ops.c5;
  if(sub==='gaps'&&c.gap.items===null)c5LoadGaps();
  if(sub==='proposals'){
    if(c.proposals===null&&!c.loading)opsLoadC5();
    else if(c.status?.demo_enabled)c5ExemplarRun();
  }
}
/* ── hiển thị ───────────────────────────────────────────────────────────────── */
const C5_KINDS=[['knowledge_gap','Agent thiếu thông tin'],['wrong_answer','Agent trả lời sai'],
  ['answer_rating','Đánh giá câu trả lời'],['repeat_question','Khách phải nhắc lại'],
  ['handoff_reason','Phải chuyển nhân viên']];
const C5_SEVERITY=[['low','Thấp'],['medium','Trung bình'],['high','Cao']];
const C5_CAUSES=[['','Chưa phân loại'],['missing_knowledge','Thiếu tài liệu'],
  ['outdated_knowledge','Tài liệu hết hiệu lực'],['conflicting_policy','Tài liệu mâu thuẫn'],
  ['retrieval_failure','Không tìm thấy tài liệu phù hợp'],['reasoning_failure','Kết luận chưa đúng']];
const c5Label=(table,value)=>table.find(x=>x[0]===value)?.[1]||(value?'Chưa phân loại':'—');
const C5_FB_STATUS=[['pending','Chưa xem'],['triaged','Đã xem'],['linked','Đã thành bài học'],['dismissed','Đã bỏ qua']];
const C5_SKILL_STATUS=[['candidate','Chờ duyệt'],['approved','Đã duyệt'],['rejected','Đã từ chối']];
const C5_CATEGORY={bao_hanh:'Bảo hành',doi_tra:'Đổi trả',cod:'Thanh toán khi nhận hàng',thanh_toan:'Thanh toán',
  van_chuyen:'Vận chuyển',khuyen_mai:'Khuyến mãi',ton_kho:'Tồn kho',gia:'Giá',san_pham:'Sản phẩm',
  lich_hen:'Lịch hẹn',du_lieu_ca_nhan:'Dữ liệu cá nhân',khac:'Khác'};
const c5Category=v=>C5_CATEGORY[v]||'Khác';
/* Phản hồi do hệ thống tự đánh giá mang nhãn kỹ thuật [J04/knowledge_gap] ở đầu: nhân viên
   chỉ cần nội dung, nhãn đó vẫn còn nguyên trong dữ liệu cho người phụ trách. */
const c5Text=v=>safeText(v||'').replace(/^\[J\d{2}\/[a-z_]+\]\s*/,'').replace(/\bcall_(\d+)\b/g,'cuộc gọi $1')
  .replace(/\bCall Brief\b/gi,'tóm tắt cuộc gọi').replace(/\bguardrails?\b/gi,'quy tắc an toàn')
  /* order.status.date phải đổi TRƯỚC order.status, nếu không còn sót "…đơn hàng.date". */
  .replace(/\border\.status\.date\b/g,'ngày đặt đơn trên hệ thống')
  .replace(/\border\.status\b/g,'tra trạng thái đơn hàng').replace(/\bpolicy\.search\b/g,'tra chính sách')
  .replace(/\bDT-01\b/g,'chính sách đổi trả (DT-01)').replace(/\bPB-05\b/g,'quy tắc khi chưa có thông tin (PB-05)')
  .replace(/\btools?\b/gi,'công cụ').replace(/\bturns?\b/gi,'lượt').replace(/\bcall (trước|sau|này)\b/gi,'cuộc gọi $1')
  .replace(/\bdate (\d{4}-\d{2}-\d{2})\b/g,'ngày đặt $1');
const c5Reporter=id=>id==='llm_judge'?'Hệ thống tự đánh giá':
  id==='runtime_policy'?'Trợ lý ghi nhận khi kết thúc phiên':(id||'Không rõ người gửi');
const C5_GAP_STATUS=[['open','Đang mở'],['sourcing','Đang tìm nguồn'],['resolved','Đã xử lý'],['dismissed','Đã bỏ qua']];
function c5FeedbackRows(){
  const fb=ops.c5.fb;
  if(fb.items===null)return fb.loading?empty('reset','Đang tải phản hồi','')
    :empty('inbox','Chưa tải phản hồi','Chọn “Làm mới” để đọc dữ liệu.');
  if(!fb.items.length)return empty('inbox','Chưa có phản hồi nào',
    'Phản hồi bạn gửi ở khung bên cạnh sẽ xuất hiện ở đây.');
  return fb.items.map(x=>`<div class="ops-proposal-row" style="align-items:flex-start">
    <div style="min-width:0"><b>${esc(c5Label(C5_KINDS,x.kind))}${x.rating?' · '+(x.rating==='up'?'👍':'👎'):''}</b>
      <small>${esc(c5Text(x.question||x.description).slice(0,160))}</small>
      <small>${esc(c5Reporter(x.reporter_id))} · ${esc(dayTime(x.created_at))}</small>
      <details class="cb-info" style="margin-top:8px"><summary>Xem phản hồi</summary>
        ${x.question?`<div class="ops-subhead">Khách hỏi gì?</div><p>${esc(c5Text(x.question))}</p>`:''}
        <div class="ops-subhead">Chuyện gì đã xảy ra?</div><p>${esc(c5Text(x.description))}</p>
        ${x.expected_behavior?`<div class="ops-subhead">Cách xử lý đề xuất</div><p>${esc(c5Text(x.expected_behavior))}</p>`:''}
      </details></div>
    ${x.severity==='high'?opsTag('Ưu tiên cao','amber'):''}${opsTag(c5Label(C5_FB_STATUS,x.status),'muted')}
    ${x.status==='pending'?`<button class="btn btn-sm" data-app-action="c5-fb-status" data-pid="${esc(x.id)}" data-value="triaged">${ic('check',14)} Đã xem</button>
      <button class="btn btn-sm" data-app-action="c5-fb-status" data-pid="${esc(x.id)}" data-value="dismissed">${ic('cross',14)} Bỏ qua</button>`:''}</div>`).join('');
}
function c5FeedbackPanel(){
  const fb=ops.c5.fb,f=fb.form;
  const sel=(id,key,table)=>`<select class="select" id="${id}" data-app-change="c5-fb-${key}">${table.map(([v,l])=>`<option value="${v}" ${f[key]===v?'selected':''}>${esc(l)}</option>`).join('')}</select>`;
  const askQuestion=f.kind==='knowledge_gap'||f.kind==='wrong_answer';
  return `<div class="ops-learning-layout">
    <section class="ops-surface"><div class="ops-panel-header"><div><b>Phản hồi đã gửi</b><small>Của bạn và cả nhóm, mới nhất trước</small></div>
      <div class="hstack">${opsTag(fb.items===null?'Chưa tải':fb.total+' phản hồi','muted')}
        <button class="btn btn-sm" data-app-action="c5-fb-reload">${ic('reset',14)} Làm mới</button></div></div>
      <div class="ops-tabs scroll-tabs">${[['','Tất cả'],...C5_KINDS].map(([v,l])=>`<button class="ops-tab ${fb.kind===v?'selected':''}" data-app-action="c5-fb-filter" data-value="${v}">${esc(l)}</button>`).join('')}</div>
      <div class="ops-proposals">${fb.error?empty('alert','Không đọc được phản hồi',fb.error):c5FeedbackRows()}</div></section>
    <aside class="ops-surface"><div class="ops-panel-header"><b>Gửi phản hồi mới</b></div>
      <div class="ops-context-block">
        <div class="field"><label for="c5-fb-kind">Vấn đề gặp phải</label>${sel('c5-fb-kind','kind',C5_KINDS)}</div>
        ${f.kind==='answer_rating'?`<div class="field"><label for="c5-fb-rating">Câu trả lời gợi ý</label>${sel('c5-fb-rating','rating',[['up','👍 Đúng, dùng được'],['down','👎 Chưa đúng']])}</div>`:''}
        ${askQuestion?`<div class="field"><label for="c5-fb-question">Khách hỏi gì?</label>
          <input class="input" id="c5-fb-question" value="${esc(f.question)}" data-app-input="c5-fb-question" placeholder="Ví dụ: Điều kiện bảo hành là gì?" /></div>`:''}
        <div class="field"><label for="c5-fb-desc">Chuyện gì đã xảy ra?</label>
          <textarea class="textarea" id="c5-fb-desc" rows="3" data-app-input="c5-fb-desc" placeholder="Agent trả lời thế nào, khách phản ứng ra sao">${esc(f.description)}</textarea></div>
        <div class="field"><label for="c5-fb-expected">Agent nên làm gì?</label>
          <textarea class="textarea" id="c5-fb-expected" rows="2" data-app-input="c5-fb-expected" placeholder="Cách trả lời hoặc xử lý đúng">${esc(f.expected_behavior)}</textarea></div>
        <details class="cb-info"><summary>${ic('plus',15)} Thêm chi tiết (không bắt buộc)<span class="cb-chev">${ic('chevron-down',13)}</span></summary>
          <div class="field" style="margin-top:10px"><label for="c5-fb-severity">Mức độ ảnh hưởng</label>${sel('c5-fb-severity','severity',C5_SEVERITY)}</div>
          ${askQuestion?`<div class="field"><label for="c5-fb-cause">Nguyên nhân (nếu biết chắc)</label>${sel('c5-fb-cause','root_cause_hint',C5_CAUSES)}</div>`:''}
          <div class="cols2"><div class="field"><label for="c5-fb-conv">Mã cuộc trò chuyện</label>
            <input class="input" id="c5-fb-conv" value="${esc(f.conversation_id)}" data-app-input="c5-fb-conv" placeholder="nếu có" /></div>
            <div class="field"><label for="c5-fb-turn">Lượt trao đổi</label>
            <input class="input" id="c5-fb-turn" value="${esc(f.turn_ref)}" data-app-input="c5-fb-turn" placeholder="nếu có" /></div></div></details>
        <div class="hstack" style="margin-top:12px"><button class="btn btn-primary" data-app-action="c5-fb-send" ${fb.sending?'disabled':''}>${ic('arrow',15)} Gửi phản hồi</button></div>
        <p class="v11-muted">${settings.staffId?'Gửi với mã nhân viên '+esc(settings.staffId)+'.':'Bạn cần đặt mã nhân viên trong Cài đặt trước khi gửi.'} Số điện thoại và thông tin cá nhân được che tự động trước khi lưu.</p></div></aside></div>`;
}
function c5GapRows(){
  const gap=ops.c5.gap;
  if(gap.items===null)return gap.loading?empty('reset','Đang tải danh sách','')
    :empty('help','Chưa tải danh sách','Chọn “Tải lại” để đọc từ máy chủ.');
  if(!gap.items.length)return empty('help','Chưa có thiếu hụt nào ở trạng thái này',
    'Thiếu hụt được mở từ phản hồi loại “Thiếu tri thức” hoặc “Trả lời sai”.');
  return gap.items.map(x=>`<button class="ops-call-item ${gap.selected===x.id?'active':''}" data-app-action="c5-gap-open" data-pid="${esc(x.id)}">
    <span class="ops-call-avatar">${x.occurrence_count}</span>
    <span class="ops-call-text"><b>${esc(safeText(x.question_pattern))}</b>
      <small>${esc(c5Category(x.category))} · ${esc(c5Label(C5_CAUSES,x.root_cause==='unclassified'?'':x.root_cause))} · ${esc(c5Label(C5_SEVERITY,x.severity))}</small></span>
    ${opsTag(c5Label(C5_GAP_STATUS,x.status),'muted')}</button>`).join('');
}
function c5GapDetail(){
  const gap=ops.c5.gap,d=gap.detail;
  if(!gap.selected)return `<div class="ops-context-block">${empty('help','Chọn một câu hỏi','Câu hỏi của khách, phản hồi liên quan và kết quả xử lý sẽ hiện ở đây.')}</div>`;
  if(!d)return `<div class="ops-context-block">${gap.error?inlineNotice(gap.error,'warning'):empty('reset','Đang đọc chi tiết','')}</div>`;
  const g=d.gap||{},evidence=d.feedback||[],f=gap.form;
  const row=(k,v)=>`<div class="ops-status-row"><span>${esc(k)}</span><b>${esc(v==null||v===''?'—':String(v))}</b></div>`;
  return `<div class="ops-context-block">
      <div class="ops-subhead">Khách hỏi gì?</div><p>${esc(safeText(g.question_pattern))}</p>
      ${row('Số lần gặp',g.occurrence_count)}${row('Chủ đề',c5Category(g.category))}
      ${row('Nguyên nhân',c5Label(C5_CAUSES,g.root_cause==='unclassified'?'':g.root_cause))}
      ${row('Mức nghiêm trọng',c5Label(C5_SEVERITY,g.severity))}
      ${row('Trạng thái',c5Label(C5_GAP_STATUS,g.status))}
      ${row('Lần đầu',dayTime(g.first_seen_at))}${row('Gần nhất',dayTime(g.last_seen_at))}
      ${g.resolved_by?row('Người xử lý',g.resolved_by):''}</div>
    <div class="ops-context-block"><div class="ops-subhead">Phản hồi liên quan <span>${evidence.length}</span></div>
      ${evidence.length?evidence.map(x=>`<div class="ops-note" style="margin-bottom:8px">${ic('message',15)}<span><b>${esc(c5Label(C5_KINDS,x.kind))}</b> · ${esc(c5Reporter(x.reporter_id))} · ${esc(dayTime(x.created_at))}<br>${esc(c5Text(x.description))}</span></div>`).join('')
        :inlineNotice('Chưa có phản hồi của nhân viên cho câu hỏi này.')}</div>
    ${g.resolution_note||(g.policy_source_refs||[]).length||g.regression_case?`<div class="ops-context-block">
      <div class="ops-subhead">Kết quả xử lý</div>
      ${g.resolution_note?`<p>${esc(c5Text(g.resolution_note))}</p>`:''}
      ${(g.policy_source_refs||[]).length?`<p>Đã đối chiếu ${g.policy_source_refs.length} nguồn chính sách chính thức.</p>`:''}
      ${g.regression_case?inlineNotice('Đã lưu câu hỏi để kiểm tra lại và tránh lặp lỗi.'):''}</div>`:''}
    ${g.status==='open'||g.status==='sourcing'?`<div class="ops-context-block">
      <div class="field"><label for="c5-gap-status">Kết quả xử lý</label>
        <select class="select" id="c5-gap-status" data-app-change="c5-gap-status">${[['resolved','Đã bổ sung tài liệu'],['sourcing','Đang tìm nguồn'],['dismissed','Bỏ qua']].map(([v,l])=>`<option value="${v}" ${f.status===v?'selected':''}>${esc(l)}</option>`).join('')}</select></div>
      ${f.status==='resolved'?`<div class="field"><label for="c5-gap-sources">Nguồn tài liệu chính thức</label>
        <select class="select" id="c5-gap-sources" data-app-change="c5-gap-sources"><option value="">Chọn tài liệu đã lập chỉ mục</option>
          ${(gap.documents||[]).map(doc=>`<option value="${esc(doc.doc_id)}" ${doc.doc_id===f.sources?'selected':''}>${esc(doc.title)}</option>`).join('')}</select>
        <details class="cb-info"><summary>Thêm tài liệu chính sách mới</summary>
          <label for="c5-gap-upload">Tệp Markdown chính sách</label>
          <input id="c5-gap-upload" type="file" accept=".md" data-app-change="c5-gap-upload" ${gap.busy?'disabled':''}></details>
        ${gap.sourceError?inlineNotice(esc(gap.sourceError),'warning'):''}</div>`:''}
      <div class="field"><label for="c5-gap-note">Lý do / ghi chú xử lý</label>
        <textarea class="textarea" id="c5-gap-note" rows="2" data-app-input="c5-gap-note">${esc(f.note)}</textarea></div>
      <label class="hstack" style="cursor:pointer;font-size:11px"><input type="checkbox" data-app-change="c5-gap-regression" ${f.add_regression_case?'checked':''} /> Sinh ca kiểm thử chống tái phạm</label>
      <div class="hstack" style="margin-top:10px"><button class="btn btn-primary" data-app-action="c5-gap-resolve" ${gap.busy?'disabled':''}>${ic('check',15)} Lưu kết quả</button></div>
      ${gap.error?inlineNotice(esc(gap.error),'warning'):''}</div>`
      :''}`;
}
function c5GapPanel(){
  const gap=ops.c5.gap;
  return `<div class="ops-learning-layout">
    <section class="ops-surface"><div class="ops-panel-header"><div><b>Danh sách thiếu hụt tri thức</b></div>
      ${opsTag(gap.items===null?'Chưa tải':gap.total+' nhóm câu hỏi','muted')}</div>
      <div class="ops-tabs scroll-tabs">${[['','Tất cả'],...C5_GAP_STATUS].map(([v,l])=>`<button class="ops-tab ${gap.status===v?'selected':''}" data-app-action="c5-gap-filter" data-value="${v}">${esc(l)}</button>`).join('')}</div>
      <div class="ops-call-items">${gap.error?empty('alert','Không đọc được danh sách',gap.error):c5GapRows()}</div>
      <div class="ops-panel-bottom">${ic('shield',15)} Các câu hỏi tương tự được tự động gom nhóm theo quy tắc xác định.</div></section>
    <aside class="ops-surface"><div class="ops-panel-header"><b>Chi tiết và xử lý</b></div>
      ${c5GapDetail()}</aside></div>`;
}
function c5Rows(){
  const r=ops.c5.proposals;
  if(!r)return '';
  if(!r.length)return empty('inbox','Chưa có đề xuất','Máy chủ không trả đề xuất nào ở trạng thái này.');
  return r.slice(0,50).map((x,i)=>{
    const id=x.id||x.proposal_id||('#'+i);
    const st=x.status||'pending';
    return `<div class="ops-proposal-row ${ops.c5.selected===id?'is-selected':''}">
      <div style="min-width:0"><b>${esc(x.intent?displayReason(x.intent):displayText(x.title,'Đề xuất cải tiến'))}</b>
      <small>${esc(safeText(x.situation||x.summary||''))}</small></div>
      ${opsTag(displayLabel(st,'Chưa rõ trạng thái'),'muted')}
      <button class="btn" data-app-action="c5-select" data-pid="${esc(id)}">${ic('eye',14)} Xem</button></div>`}).join('');
}
/* ── Bài học & Cải tiến ─────────────────────────────────────────────────────────
   Bốn tab theo công việc của nhân viên telesales: Cần xử lý · Phản hồi · Bài học tư vấn ·
   Cải tiến đã áp dụng. Duyệt đề xuất, câu hỏi thiếu tài liệu, bản phát hành và thử nghiệm
   A/B là việc của người phụ trách chất lượng nên nằm trong "Nâng cao". Mọi số liệu đọc từ
   các endpoint /improvement/* sẵn có; không có dữ liệu mẫu nào ở trang này. */
const C5_TABS=[['todo','Cần xử lý'],['lessons','Bài học tư vấn'],['releases','Bản phát hành'],['ab','Thử nghiệm A/B']];
const C5_PRIORITY={high:0,medium:1,low:2};
async function c5LoadOverview(){
  const ov=ops.c5.ov;
  if(ov.loading)return;
  ov.loading=true;ov.error=null;c5Paint();
  const [fb,gp,ls,rl,pr]=await Promise.all([api('/improvement/feedback?limit=50&status=pending'),
    api('/improvement/gaps?limit=50'),api('/improvement/lessons?limit=100'),api('/improvement/releases'),
    api('/improvement/proposals?status=pending')]);
  ov.loading=false;ov.loaded=true;
  if(!fb.ok&&!gp.ok&&!ls.ok){ov.error=fb.message||gp.message||ls.message||'Không tải được dữ liệu.';c5Paint();return}
  ov.proposals=pr.ok?(pr.data?.proposals||[]):[];
  ov.feedback=fb.ok?((fb.data||{}).feedback||[]):null;
  ov.gaps=gp.ok?((gp.data||{}).gaps||[]):null;
  ov.lessons=ls.ok?((ls.data||{}).lessons||[]):null;
  const r=rl.ok?(rl.data||{}):null;
  ov.releases=r?(r.releases||[]):null;ov.approved=r?(r.approved_skills||[]):[];ov.active=r?(r.active_release||null):null;
  ov.checkedAt=new Date().toLocaleString('vi-VN');
  c5Paint();
}
function c5RefreshOverview(){if(ops.c5.ov.loaded)c5LoadOverview()}
function c5TodoItems(){
  const ov=ops.c5.ov,items=[];
  for(const l of ov.lessons||[]){
    const s=(l.skills||[]).find(x=>x.status==='candidate');
    if(s)items.push({kind:'skill',sev:l.risk_level,title:'Cách xử lý mới chờ duyệt',
      text:s.description||l.title,meta:`Rút ra từ ${l.occurrence_count} lần gặp`,ref:l.id});
  }
  for(const g of ov.gaps||[]){
    if(g.status==='open'||g.status==='sourcing')items.push({kind:'gap',sev:g.severity,
      title:'Câu hỏi agent chưa trả lời được',text:g.question_pattern,
      meta:`${c5Category(g.category)} · gặp ${g.occurrence_count} lần${g.status==='sourcing'?' · đang tìm tài liệu':''}`,ref:g.id});
  }
  for(const p of ov.proposals||[])items.push({kind:'proposal',sev:'medium',title:'Hội thoại mẫu chờ duyệt',
    text:p.situation,meta:'Hội thoại mẫu',ref:p.id});
  for(const f of ov.feedback||[])items.push({kind:'feedback',sev:f.severity,
    title:'Phản hồi chưa xem · '+c5Label(C5_KINDS,f.kind),text:f.description,
    meta:`${c5Reporter(f.reporter_id)} · ${dayTime(f.created_at)}`,ref:f.id});
  return items.sort((a,b)=>(C5_PRIORITY[a.sev]??1)-(C5_PRIORITY[b.sev]??1));
}
function c5TodoPanel(){
  const ov=ops.c5.ov,all=c5TodoItems(),flt=ops.c5.todoFilter;
  const count=k=>all.filter(x=>x.kind===k).length;
  const list=flt==='all'?all:all.filter(x=>x.kind===flt);
  const filters=[['all','Tất cả',all.length],['skill','Chờ duyệt',count('skill')],
    ['gap','Thiếu tài liệu',count('gap')],['proposal','Hội thoại mẫu',count('proposal')],['feedback','Phản hồi mới',count('feedback')]];
  const action=x=>x.kind==='feedback'
    ?`<button class="btn btn-sm" data-app-action="c5-fb-status" data-pid="${esc(x.ref)}" data-value="triaged">${ic('check',14)} Đã xem</button>
      <button class="btn btn-sm" data-app-action="c5-fb-status" data-pid="${esc(x.ref)}" data-value="dismissed">${ic('cross',14)} Bỏ qua</button>`
    :x.kind==='skill'?`<button class="btn btn-sm btn-primary" data-app-action="c5-go" data-value="lessons" data-pid="${esc(x.ref)}">${ic('eye',14)} Xem và duyệt</button>`
    :`<button class="btn btn-sm" data-app-action="c5-go" data-value="${x.kind==='gap'?'gaps':'proposals'}" data-pid="${esc(x.ref)}">Mở</button>`;
  const body=ov.error?empty('alert','Không tải được việc cần xử lý',ov.error)
    :!ov.loaded?empty('reset','Đang tải','Đang đọc phản hồi, câu hỏi và bài học mới.')
    :!list.length?empty('check',flt==='all'?'Không có việc gì cần xử lý':'Không có mục nào trong nhóm này',
      'Mục mới sẽ xuất hiện khi có phản hồi hoặc câu hỏi agent chưa trả lời được.')
    :list.map(x=>`<div class="ops-proposal-row">
      <div style="min-width:0"><b>${esc(x.title)}</b><small>${esc(c5Text(x.text).slice(0,180))}</small><small>${esc(x.meta)}</small></div>
      ${x.sev==='high'?opsTag('Ưu tiên cao','amber'):''}${action(x)}</div>`).join('');
  return `<div class="ops-learning-layout">
    <section class="ops-surface"><div class="ops-panel-header"><div><b>Việc cần xử lý</b><small>Mục ưu tiên cao hiện trước</small></div>
      <button class="btn btn-sm" data-app-action="c5-ov-reload" ${ov.loading?'disabled':''}>${ic('reset',14)} Làm mới</button></div>
      <div class="ops-tabs scroll-tabs">${filters.map(([v,l,n])=>`<button class="ops-tab ${flt===v?'selected':''}" data-app-action="c5-todo-filter" data-value="${v}">${esc(l)}${ov.loaded&&!ov.error?` (${n})`:''}</button>`).join('')}</div>
      <div class="ops-proposals">${body}</div></section>
    <aside class="ops-surface"><div class="ops-panel-header"><b>Theo dõi cải tiến</b></div>
      <nav class="c5-shortcuts" aria-label="Theo dõi cải tiến">
        <button class="btn" data-app-action="c5-go" data-value="gaps">Câu hỏi thiếu tài liệu</button>
        <button class="btn" data-app-action="c5-go" data-value="proposals">Duyệt đề xuất</button>
        <button class="btn" data-v10-learning="applied">Cải tiến đã áp dụng</button>
        <button class="btn" data-v10-learning="feedback">Lịch sử phản hồi</button>
      </nav></aside></div>`;
}
function c5LearnPanel(){
  const v=ops.c5.learnView;
  return `<div class="ops-tabs scroll-tabs" style="margin-bottom:12px">${[['lessons','Bài học từ phản hồi'],['examples','Hội thoại mẫu']].map(([k,l])=>`<button class="ops-tab ${v===k?'selected':''}" data-app-action="c5-learn-view" data-value="${k}">${esc(l)}</button>`).join('')}</div>
    ${v==='examples'?c5ExemplarPanel():c5LessonPanel()}`;
}
function c5AppliedPanel(){
  const ov=ops.c5.ov;
  const reload=`<button class="btn btn-sm" data-app-action="c5-ov-reload" ${ov.loading?'disabled':''}>${ic('reset',14)} Làm mới</button>`;
  if(ov.error)return `<section class="ops-surface"><div class="ops-context-block">${empty('alert','Không tải được cải tiến',ov.error)}</div></section>`;
  if(!ov.loaded)return `<section class="ops-surface"><div class="ops-context-block">${empty('reset','Đang tải','')}</div></section>`;
  const active=(ov.releases||[]).find(r=>r.is_active)||null;
  const liveIds=new Set(active?(active.skill_ids||[]):[]);
  const live=(ov.approved||[]).filter(s=>liveIds.has(s.id));
  const waiting=(ov.approved||[]).filter(s=>!liveIds.has(s.id));
  const solved=(ov.gaps||[]).filter(g=>g.status==='resolved');
  const card=(s,tag)=>`<div class="ops-context-block"><div class="ops-status-row"><span><b>${esc(c5Text(s.description)||'Cách xử lý đã duyệt')}</b></span>${tag}</div>
    ${(s.trigger_conditions||[]).length?`<div class="ops-subhead" style="margin-top:8px">Khi nào áp dụng</div>${s.trigger_conditions.map(x=>`<div class="ops-md-li">• ${esc(c5Text(x))}</div>`).join('')}`:''}
    ${(s.procedure||[]).length?`<details class="cb-info" style="margin-top:8px"><summary>${ic('file',15)} Cách xử lý<span class="cb-chev">${ic('chevron-down',13)}</span></summary>
      ${s.procedure.map((x,i)=>`<div class="ops-md-li">${i+1}. ${esc(c5Text(x))}</div>`).join('')}</details>`:''}</div>`;
  return `<div class="ops-learning-layout">
    <section class="ops-surface"><div class="ops-panel-header"><div><b>Cách xử lý agent đang áp dụng</b>
      <small>${active?'Áp dụng từ '+esc(dayTime(active.created_at)):'Chưa có cải tiến nào được áp dụng'}</small></div>${reload}</div>
      ${!active?`<div class="ops-context-block">${empty('graduation','Chưa có cải tiến nào được áp dụng','Cải tiến chỉ có hiệu lực sau khi được người phụ trách duyệt và phát hành.')}</div>`
        :live.length?live.map(s=>card(s,opsTag('Đang áp dụng','blue'))).join('')
        :`<div class="ops-context-block">${inlineNotice('Bản đang áp dụng chưa có cách xử lý mới nào.')}</div>`}
      ${active&&active.exemplar_count?`<div class="ops-panel-bottom">${ic('message',15)} Kèm ${active.exemplar_count} hội thoại mẫu, xem ở tab Bài học tư vấn.</div>`:''}
      ${waiting.length?`<div class="ops-context-block"><div class="ops-subhead">Đã duyệt, chờ phát hành</div></div>${waiting.map(s=>card(s,opsTag('Chờ phát hành','muted'))).join('')}`:''}</section>
    <aside class="ops-surface"><div class="ops-panel-header"><b>Câu hỏi đã có câu trả lời</b>${opsTag(solved.length+' câu hỏi','muted')}</div>
      ${solved.length?solved.map(g=>`<div class="ops-context-block"><b>${esc(safeText(g.question_pattern))}</b>
          ${g.resolution_note?`<p>${esc(safeText(g.resolution_note))}</p>`:''}
          <small class="tiny muted">${esc(c5Category(g.category))} · ${esc(dayTime(g.updated_at||g.last_seen_at))}</small></div>`).join('')
        :`<div class="ops-context-block">${empty('help','Chưa có câu hỏi nào được bổ sung','Khi người phụ trách bổ sung tài liệu cho một câu hỏi agent chưa trả lời được, câu hỏi đó sẽ hiện ở đây.')}</div>`}</aside></div>`;
}
function c5ProposalPanel(){
  const sel=ops.c5.detail&&ops.c5.detail.id===ops.c5.selected?ops.c5.detail:null;
  const filters=[['pending','Chờ duyệt'],['approved','Đã duyệt'],['rejected','Từ chối'],['all','Tất cả']];
  return `<div class="ops-learning-layout">
    <section class="ops-surface"><div class="ops-panel-header"><div><b>Danh sách đề xuất</b><small>Hội thoại mẫu chờ người phụ trách duyệt</small></div>
      <div class="hstack">${opsTag(ops.c5.proposals?`${ops.c5.proposals.length} đề xuất`:'Chưa tải','muted')}${opsBtn('Tải lại đề xuất','c5-load','reset','btn-sm')}</div></div>
      <div class="ops-tabs scroll-tabs">${filters.map(f=>`<button class="ops-tab ${(ops.c5.filter||'pending')===f[0]?'selected':''}" data-app-action="c5-filter" data-value="${f[0]}">${f[1]}</button>`).join('')}</div>
      <div class="ops-proposals">${ops.c5.loading?empty('reset','Đang tải','Đọc trạng thái và danh sách đề xuất.')
        :ops.c5.error?empty('alert','Không đọc được đề xuất',ops.c5.error)
        :ops.c5.proposals?c5Rows():empty('inbox','Chưa tải đề xuất','Chọn “Tải lại đề xuất” để đọc dữ liệu.')}</div>
      ${ops.c5.status?.demo_enabled?`<div class="ops-context-block"><button class="btn" data-app-action="c5-exemplar-run"
        ${ops.c5.exemplarRun?.status==='running'?'disabled':''}>Sinh hội thoại mẫu từ ca thử</button>
        ${ops.c5.exemplarRun?`<p role="status">${esc(ops.c5.exemplarRun.status==='running'?'Đang chạy ca thử và chấm kết quả…':
          ops.c5.exemplarRun.status==='failed'?ops.c5.exemplarRun.message:`Đã xử lý ca thử · ${ops.c5.exemplarRun.count} đề xuất từ lượt này.`)}</p>`:''}</div>`:''}
    </section>
    <aside class="ops-surface"><div class="ops-panel-header"><b>${sel?'Chi tiết đề xuất':'Quy trình phê duyệt'}</b></div>
      ${ops.c5.status?`<div class="ops-context-block"><div class="ops-status-row"><span>Trạng thái kho đề xuất</span><b>${ops.c5.status.proposal_store_configured?'Sẵn sàng':'Chưa sẵn sàng'}</b></div></div>`:''}
      ${sel?`<div class="ops-context-block">${proposalDetail(sel)}</div>
        ${(sel.status||'pending')==='pending'?`<div class="ops-context-block">
          <div class="field"><label for="c5-reviewer">Người duyệt</label><input class="input" id="c5-reviewer" value="${esc(ops.c5.reviewer||'')}" data-app-input="c5-reviewer" />
            <small>Chỉ là nhãn ghi nhận; máy chủ không xác thực danh tính người duyệt.</small></div>
          <div class="field"><label for="c5-reason">Lý do (bắt buộc)</label><textarea class="textarea" id="c5-reason" rows="3" data-app-input="c5-reason">${esc(ops.c5.reason||'')}</textarea></div>
          <div class="hstack"><button class="btn btn-primary" data-app-action="c5-review" data-value="approve" ${(ops.c5.reason||'').trim()?'':'disabled'}>${ic('check',15)} Duyệt</button>
            <button class="btn" data-app-action="c5-review" data-value="reject" ${(ops.c5.reason||'').trim()?'':'disabled'}>${ic('cross',15)} Từ chối</button>
            <button class="btn btn-sm" data-app-action="c5-export">${ic('download',14)} Tải bản ghi</button></div></div>`
          :`<div class="ops-context-block">${inlineNotice('Đề xuất đã được xử lý. Thêm mẫu đã duyệt vào bản phát hành để agent dùng trong phiên mới.')}</div>`}`
      :`<div class="ops-context-block">${empty('inbox','Chọn một đề xuất','Mở hội thoại mẫu để đọc và lưu quyết định duyệt.')}</div>`}
    </aside></div>`;
}
function c5AdvancedPanel(){
  return `<div class="ops-tabs scroll-tabs" style="margin-bottom:12px">
    <button class="ops-tab" data-v10-learning="todo">← Cần xử lý</button>
    <button class="ops-tab ${ops.c5.adv==='gaps'?'selected':''}" data-app-action="c5-adv" data-value="gaps">Câu hỏi thiếu tài liệu</button>
    <button class="ops-tab ${ops.c5.adv==='proposals'?'selected':''}" data-app-action="c5-adv" data-value="proposals">Duyệt đề xuất</button>
    </div>${ops.c5.adv==='gaps'?c5GapPanel():c5ProposalPanel()}`;
}
function renderV10Learning(){
  const active=ops.learningTab,c=ops.c5;
  if((active==='todo'||active==='applied')&&!c.ov.loaded&&!c.ov.loading)queueMicrotask(c5LoadOverview);
  const todoCount=c.ov.loaded?c5TodoItems().length:0;
  const head=`<div class="c5-page-header">
    <p>Gửi phản hồi, xử lý vấn đề và theo dõi cải tiến của trợ lý.</p>
    ${active==='feedback'?'<button class="btn" data-v10-learning="todo">Về việc cần xử lý</button>'
      :`<button class="btn btn-primary" data-v10-learning="feedback">${ic('message',15)} Gửi phản hồi</button>`}</div>`;
  const tabs=`<nav class="ops-learning-tabs scroll-tabs" aria-label="Bài học và cải tiến">${C5_TABS.map(([k,l])=>`<button class="ops-tab ${active===k?'selected':''}"
    ${active===k?'aria-current="page"':''} data-v10-learning="${k}">${esc(l)}${k==='todo'&&todoCount?` ${opsTag(String(todoCount),'amber')}`:''}</button>`).join('')}</nav>`;
  const body=active==='feedback'?c5FeedbackPanel():active==='lessons'?c5LearnPanel()
    :active==='applied'?c5AppliedPanel():active==='advanced'?c5AdvancedPanel()
    :active==='releases'?c5ReleasePanel():active==='ab'?c5ExperimentPanel():c5TodoPanel();
  return head+tabs+body;
}
function downloadMD(kind){let d=ops[kind];if(!d.content.trim()){toast('Tài liệu đang trống.');return}let filename=(d.title|| (kind==='doc'?'tai-lieu-policy':'SKILL')).replace(/[^\p{L}\p{N}_.-]+/gu,'-').slice(0,70);if(!filename.toLowerCase().endsWith('.md'))filename+='.md';const blob=new Blob([d.content],{type:'text/markdown;charset=utf-8'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),1500);toast('Đã xuất bản nháp Markdown, chưa cập nhật backend.')}
async function opsImport(kind, file){if(!file)return;if(file.size>1024*1024){toast('Giới hạn 1 MiB cho bản nháp văn bản.');return}if(!/\.(md|txt|markdown)$/i.test(file.name)){toast('Chỉ hỗ trợ .md / .txt trong trình biên tập này.');return}let text=await file.text();if(text.includes('\u0000')){toast('Tệp không phải văn bản UTF-8 hợp lệ.');return}ops[kind].content=text;ops[kind].title=file.name;ops[kind].file=file.name;ops[kind].savedAt=null;saveOpsDraft();render();toast('Đã mở tài liệu trong trình biên tập cục bộ. Chưa ghi vào backend.')}
async function c5ExemplarRun(start=false){
  const c=ops.c5;
  if(c.exemplarLoading)return;
  c.exemplarLoading=true;
  const res=await api('/improvement/exemplar-run',start?{method:'POST'}:undefined);
  c.exemplarLoading=false;
  if(!res.ok){if(start)toast(res.message);return}
  const previous=c.exemplarRun?.status;
  c.exemplarRun=res.data?.run;
  clearTimeout(c.exemplarPoll);
  if(c.exemplarRun?.status==='running'){
    c.exemplarPoll=setTimeout(()=>{
      if(route==='/workspace/learning'&&ops.learningTab==='advanced'&&c.adv==='proposals')c5ExemplarRun();
    },4000);
  }else if(previous==='running'&&c.exemplarRun?.status==='completed'){
    await opsLoadC5();c5RefreshOverview();return;
  }
  render();
}
async function opsLoadC5(){
  ops.c5.loading=true;ops.c5.error=null;render();
  const q=ops.c5.filter&&ops.c5.filter!=='all'?('?status='+ops.c5.filter):'';
  const [st,pr]=await Promise.all([api('/improvement/status'),api('/improvement/proposals'+q)]);
  ops.c5.loading=false;
  if(st.ok&&st.data){ops.c5.status=st.data;if(!ops.c5.reviewer)ops.c5.reviewer=st.data.default_reviewer||''}
  if(ops.c5.status?.demo_enabled&&!ops.c5.exemplarRun)c5ExemplarRun();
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
case 'c5-load':ops.learningTab='advanced';ops.c5.adv='proposals';opsLoadC5();break;case 'c5-inspect':{let i=Number(el.dataset.proposalIndex),p=ops.c5.proposals?.[i];if(p){downloadJSON(p,'sudo-improvement-proposal.json');toast('Đã xuất đề xuất JSON để kiểm tra.')}break}
case 'noop':break}}

/* Mỗi lần render lại thay toàn bộ root.innerHTML, nên vùng cuộn và ô tìm kiếm bị dựng lại từ
   đầu. Hai hàm dưới chụp rồi khôi phục trạng thái đó; khi chỉ đổi hội thoại thì không đụng tới
   danh sách bên trái (xem renderConversation). */
const SCROLL_AREAS=['#main-content','#conversation-list','#conversation-body','#context-body','#queue-body','.chat-messages','.ops-call-right','.ops-editor-files','.ops-editor-content'];
let renderedStaffConversationId=null;
function staffConversationScrollSnapshot(){
  if(!renderedStaffConversationId)return null;
  const body=$('#conversation-body');
  if(!body)return null;
  const top=body.scrollTop||0;
  return {id:renderedStaffConversationId,top,nearBottom:body.scrollHeight-body.clientHeight-top<80};
}
function restoreStaffConversationScroll(snap){
  const id=route==='/workspace'&&conv.data?.owner_type==='staff'?conv.id:null;
  renderedStaffConversationId=id;
  if(!id)return;
  const body=$('#conversation-body');
  if(body)body.scrollTop=snap?.id===id&&!snap.nearBottom?snap.top:body.scrollHeight||0;
}
function uiSnapshot(){
  const snap={scroll:{},search:null,staffBox:null,staffConversation:staffConversationScrollSnapshot(),
    winY:(typeof window!=='undefined'&&window.scrollY)||0};
  SCROLL_AREAS.forEach(sel=>{const el=$(sel);const top=el&&el.scrollTop;if(top)snap.scroll[sel]=top});
  const box=$('#ws-search');
  if(box&&box.value)snap.search={value:box.value,
    focused:typeof document!=='undefined'&&document.activeElement===box,
    start:box.selectionStart,end:box.selectionEnd};
  const sbox=$('#vc-staff-input');
  if(sbox&&(sbox.value||(typeof document!=='undefined'&&document.activeElement===sbox)))snap.staffBox={value:sbox.value,
    focused:typeof document!=='undefined'&&document.activeElement===sbox,
    start:sbox.selectionStart,end:sbox.selectionEnd};
  return snap;
}
function uiRestore(snap){
  if(!snap)return;
  Object.keys(snap.scroll).forEach(sel=>{const el=$(sel);if(el)el.scrollTop=snap.scroll[sel]});
  restoreStaffConversationScroll(snap.staffConversation);
  if(snap.winY&&typeof window!=='undefined'&&window.scrollTo)window.scrollTo(0,snap.winY);
  if(snap.staffBox){
    const sbox=$('#vc-staff-input');
    if(sbox){
      if(snap.staffBox.value!==undefined)sbox.value=snap.staffBox.value;
      if(snap.staffBox.focused){sbox.focus&&sbox.focus();sbox.setSelectionRange&&Number.isFinite(snap.staffBox.start)&&sbox.setSelectionRange(snap.staffBox.start,snap.staffBox.end)}
    }
  }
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
  const scroll=staffConversationScrollSnapshot();
  card.innerHTML=conversationCard();
  restoreStaffConversationScroll(scroll);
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
function render(){if(route==='/workspace/overview'||route==='/workspace/knowledge'){const destination=route==='/workspace/knowledge'?'/workspace/knowledge/documents':'/workspace';route=destination;if(isLocal()){if(location.hash!=='#'+destination)location.replace('#'+destination)}else{history.replaceState({},'',destination)}}applyPrefs();document.title=route.startsWith('/chat')?'Hỗ trợ khách hàng · SUDO CODE 2026':`${getActive().title} · SUDO CODE 2026`;if(vc.routeKey!==route)vcEnterRoute();if(route.startsWith('/chat/call/')){root.innerHTML=renderSoftphone();const t=root.querySelector('#vc-transcript');if(t)t.scrollTop=t.scrollHeight||0;return}if(route.startsWith('/chat')){if(cxRouteKey!==route&&!cx.loading)cxLoadRoute();const old=root.querySelector('.customer-card .chat-messages'),oldTop=old?.scrollTop||0,nearBottom=!old||old.scrollHeight-old.clientHeight-oldTop<80,same=lastCustomerChatId===(cx.data?.id||null),composer=composerSnapshot();root.innerHTML=renderCustomer();composerRestore(composer);const messages=root.querySelector('.customer-card .chat-messages');if(messages)messages.scrollTop=same&&!nearBottom&&!customerScrollToEnd?oldTop:messages.scrollHeight;customerScrollToEnd=false;lastCustomerChatId=cx.data?.id||null;return}maybeSync();let content=route==='/workspace/playground'?renderPlayground():route==='/workspace/queue'?renderQueue():route==='/workspace/calls'?renderV10Calls():route.startsWith('/workspace/calls/')?renderCallDetail():route==='/workspace/channels'?renderV11Channels():route==='/workspace/contacts'?renderV11Contacts():route==='/workspace/callbacks'?renderCallbacks():route==='/workspace/knowledge/documents'?renderV10Documents():route==='/workspace/skills'?renderV10Skills():route==='/workspace/learning'?renderV10Learning():route==='/workspace/recordings'?renderRecordings():route==='/workspace/settings'?renderSettings():renderWorkspace();const snap=uiSnapshot();root.innerHTML=shell(content)+(extra.command?v11RenderCommand():'');uiRestore(snap);if(extra.command){requestAnimationFrame(()=>$('#v11-command-query')?.focus())}if(route==='/workspace/playground'){$('#pg-message').setSelectionRange?.(pg.message.length,pg.message.length)} }
function syncPG(){let message=$('#pg-message');if(message)pg.message=message.value;let context=$('#pg-context');if(context)pg.context=context.value}
function downloadJSON(data,name){const blob=new Blob([JSON.stringify(data,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
function safeBase(){return apiBaseUrl()}
let queueRequest=0;
async function refreshQueueData(){
  const request=++queueRequest;
  const status=source.queueStatus;
  const handoffsFor=value=>api('/staff/handoffs?status='+value+'&limit=100');
  const handoffs=handoffsFor(status);
  const [hand,queued,addr]=await Promise.all([handoffs,status==='queued'?handoffs:handoffsFor('queued'),
    demoMode?null:api('/staff/address-requests?status=pending')]);
  if(request!==queueRequest||status!==source.queueStatus)return false;
  source.handoffs=hand.ok?(hand.data?.handoffs||[]):[];
  source.queueError=hand.ok?null:hand.message;
  if(queued.ok)source.queuedHandoffCount=queued.data?.handoffs?.length||0;
  if(addr?.ok)source.addressRequests=addr.data?.requests||[];
  const badge=$('#staff-queue-count');
  if(badge){
    const count=queuePendingCount();
    badge.hidden=!count;
    badge.textContent=count||'';
    badge.setAttribute('aria-label',queueCountLabel(count));
  }
  return true;
}
async function refreshData(silent,more){
  if(!demoMode&&!apiBaseUrl()){source.status='idle';source.lastError=null;render();if(!silent)toast('Vào Cài đặt để nhập địa chỉ API.');return}
  if(!demoMode&&!/^https?:\/\//i.test(apiBaseUrl())){if(!silent)toast('Địa chỉ API phải bắt đầu bằng http:// hoặc https://');return}
  if(more)source.loadingMore=true;else if(!silent){source.status='loading'}
  if(!silent||more)render();
  const q=['limit=50'].concat(serverFilter());
  if(more&&source.conversations.length)q.push('before_id='+encodeURIComponent(source.conversations[source.conversations.length-1].id));
  if(route.startsWith('/workspace'))queueStartEvents();
  const [list]=await Promise.all([api('/conversations?'+q.join('&')),refreshQueueData()]);
  source.loadingMore=false;
  if(!list.ok){
    if(more){render();if(!silent)toast('Không tải thêm được: '+list.message);return}
    source.status='error';source.lastError=list.message;source.conversations=[];
    if(!route.startsWith('/workspace/calls/'))render();
    if(!silent)toast('Không tải được dữ liệu: '+list.message);return;
  }
  const rows=(list.data&&list.data.conversations)||[];
  source.conversations=more?source.conversations.concat(rows):rows;
  source.hasMore=rows.length===50;
  source.status='connected';source.lastError=null;source.lastChecked=new Date().toLocaleTimeString('vi-VN');
  if(!silent||!route.startsWith('/workspace/calls/'))render();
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
  let c=ev.target.closest('[data-v10-learning]');if(c){ops.learningTab=c.dataset.v10Learning;render();c5EnterTab(ops.learningTab);return}
  let d=ev.target.closest('[data-v10-view]');if(d){let [k,v]=d.dataset.v10View.split(':');if(k==='doc')ops.preview=v;else ops.skillPreview=v;render();return}
});
root.addEventListener('input',ev=>{
  if(ev.target.id==='cb-search'){cb.search=ev.target.value;const first=cbFiltered()[0];if(first&&!cbFiltered().some(c=>c.id===cb.selected))cb.selected=first.id;cbPaint();return}
  /* Biểu mẫu dời lịch: chỉ ngày, giờ và ghi chú. Giờ hợp lệ do máy chủ xác nhận khi lưu,
     nên ở đây không tính trước, chỉ xóa thông báo lỗi cũ. */
  const cbField={'cb-f-date':'date','cb-f-time':'time','cb-f-note':'note'}[ev.target.id];
  if(cbField&&cb.form){cb.form[cbField]=ev.target.value;cb.form.error=null;return}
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
root.addEventListener('change',ev=>{
  const c5=ev.target.dataset.appChange||'';
  if(c5.startsWith('c5-fb-')){
    const key=c5.slice(6);
    if(key in ops.c5.fb.form){ops.c5.fb.form[key]=ev.target.value;render()}
    return;
  }
  if(c5==='c5-gap-sources'){ops.c5.gap.form.sources=ev.target.value;return}
  if(c5==='c5-gap-upload'){c5AddGapSource(ev.target.files?.[0]);return}
  if(c5==='c5-exp-candidate'){ops.c5.exp.form.candidate_release=ev.target.value;return}
  if(c5==='c5-exp-control'){
    const form=ops.c5.exp.form;
    form.control_release=ev.target.value;
    if(form.candidate_release===form.control_release)form.candidate_release='';
    render();return;
  }
  if(c5==='c5-gap-status'){ops.c5.gap.form.status=ev.target.value;render();return}
  if(c5==='c5-gap-regression'){ops.c5.gap.form.add_regression_case=!!ev.target.checked;return}
  if(c5==='c5-skill-decision'){ops.c5.les.review.decision=ev.target.value;render();return}
  if(ev.target.id==='v11-feedback-category')extra.feedbackCategory=ev.target.value;if(ev.target.id==='v11-inbox-channel'){extra.inboxChannel=ev.target.value;const list=$('#conversation-list');if(list)list.innerHTML=conversationList()}});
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
    <div class="bubble ${self?'user':''} ${m.sender_type==='system'?'system':''}">${esc(safeText(m.content))}</div></div>`;
}
function factLabel(key){
  const map={room_area_m2:'Diện tích phòng',budget_vnd:'Ngân sách',has_children:'Có trẻ nhỏ',has_pet:'Có thú cưng',
    preferred_channel:'Kênh ưa dùng',address:'Địa chỉ',need_scope:'Nhu cầu',product_advised:'Sản phẩm đã tư vấn',
    product_interest:'Sản phẩm khách quan tâm',honorific:'Cách xưng hô',
    price_quoted_vnd:'Giá đã báo',promo_applied:'Ưu đãi đã áp',promo_code:'Mã ưu đãi',
    order_intent:'Ý định mua',delivery_area:'Khu vực giao hàng',
    payment_preference:'Thanh toán',payment:'Thanh toán',
    blocker:'Rào cản / Ghi chú',objection:'Băn khoăn',
    size:'Kích cỡ',color:'Màu sắc',variant_sku:'Biến thể',
    order_id:'Mã đơn hàng',customer_name:'Tên khách hàng',
    callback_at:'Hẹn gọi lại lúc',callback_date:'Ngày hẹn gọi lại',category:'Loại sản phẩm'};
  return map[key]||'Thông tin khác';
}
const COLOR_LABELS={den:'Đen',trang:'Trắng',xanh:'Xanh',xam:'Xám',do:'Đỏ',hong:'Hồng',vang:'Vàng',nau:'Nâu',kem:'Kem',bac:'Bạc',tim:'Tím',be:'Be','xanh navy':'Xanh navy','xanh duong':'Xanh dương','xanh la':'Xanh lá'};
function factValue(key,value,productName){
  if((key==='product_advised'||key==='product_interest'||key==='variant_sku')&&productName)return displayText(productName,'Sản phẩm chưa có tên hiển thị');
  if(key==='color'&&typeof value==='string'){const c=COLOR_LABELS[value.trim().toLowerCase()];if(c)return c}
  if(typeof value==='boolean')return value?'Có':'Không';
  if(/_vnd$/.test(key)&&Number.isFinite(Number(value)))return vvnd(Number(value));
  if(/_m2$/.test(key)&&Number.isFinite(Number(value)))return Number(value)+' m²';
  if(value==null||value==='')return '—';
  if(typeof value==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(value))return value.split('-').reverse().join('/');
  return typeof value==='object'?(value&&typeof value.label==='string'?displayText(value.label):'Thông tin chưa xác định'):displayText(value,'—');
}
const POLARITY={assert:'khách xác nhận',retract:'khách đã bỏ',inquire:'khách đang hỏi'};
const AUDIO_ENTITY_LABELS={
  sku:'Mã sản phẩm (SKU)',order_id:'Mã đơn hàng',price_vnd:'Giá sản phẩm',
  competitor_price_vnd:'Giá bên khác',price_difference_vnd:'Chênh lệch giá',
  total_vnd:'Tổng tiền',discount_vnd:'Mức giảm giá',payment:'Phương thức thanh toán',
  payment_fee_vnd:'Phí thanh toán',phone:'Số điện thoại',blocker:'Trở ngại mua hàng',
  objection:'Điều khách băn khoăn',promo_expiry:'Hạn khuyến mãi',promo_code:'Mã khuyến mãi',
  warranty_months:'Số tháng bảo hành',return_days:'Số ngày đổi trả',exchange_fee_vnd:'Phí đổi trả',
  delivery_days:'Số ngày giao hàng',delivery_fee_vnd:'Phí giao hàng',
  min_free_ship_vnd:'Ngưỡng miễn phí giao hàng',bulky_fee_vnd:'Phụ phí hàng cồng kềnh',
  in_stock:'Còn hàng',qty:'Số lượng',color:'Màu sắc',size:'Kích cỡ',
  size_old:'Kích cỡ cũ',size_new:'Kích cỡ mới',speaker_changed:'Đổi người nói'
};
function audioEntityLabel(name){
  if(Object.hasOwn(AUDIO_ENTITY_LABELS,name))return AUDIO_ENTITY_LABELS[name];
  const label=factLabel(name);
  return label==='Thông tin khác'&&name?name:label;
}
function audioResult(res){
  const t=res.timing||{},asr=res.asr||{},per=res.perception||{},turns=res.turns||[];
  const uncertainties=[...new Set((per.uncertainties||[]).map(note=>{
    if(!note.startsWith('regex fallback:'))return note;
    if(/Rate\s*Limit/i.test(note))return 'Dịch vụ trích xuất đang giới hạn lượt gọi. Kết quả có thể thiếu vì hệ thống dùng quy tắc dự phòng. Bạn có thể thử lại sau.';
    if(note.includes('model authentication failure'))return 'Dịch vụ trích xuất từ chối xác thực. Kiểm tra API key. Kết quả hiện dựa trên quy tắc dự phòng.';
    if(/model\/JSON failure/.test(note))return 'Dịch vụ trích xuất không trả về kết quả hợp lệ. Kết quả hiện dựa trên quy tắc dự phòng và có thể thiếu thông tin.';
    return 'Một số thông tin trích xuất chưa qua kiểm tra. Hệ thống đã dùng quy tắc dự phòng cho các phần đó.';
  }))];
  const seenEntities=new Set();
  const entities=(per.entities||[]).filter(entity=>{
    const key=JSON.stringify([entity.name||entity.type||'',entity.value,entity.polarity||'assert'],
      (_,value)=>value&&typeof value==='object'&&!Array.isArray(value)
        ?Object.fromEntries(Object.keys(value).sort().map(key=>[key,value[key]])):value);
    if(seenEntities.has(key))return false;
    seenEntities.add(key);
    return true;
  });
  const sec=v=>Number.isFinite(v)?v.toFixed(1)+'s':'—';
  const speakers=new Set();
  (res.segments||[]).concat(turns).forEach(x=>{if(x.speaker_id&&x.speaker_id!=='unknown')speakers.add(x.speaker_id)});
  const speakerRole=role=>({
    agent:'Nhân viên',staff:'Nhân viên',customer:'Khách hàng'
  }[role]||'Vai trò chưa xác định');
  const tabs=[['transcript','Lời thoại'],['turns','Lượt nói'],['entities','Trích xuất'],['unsure','Điểm chưa rõ']];
  const body={
    transcript:`<div style="line-height:1.75;white-space:pre-wrap">${esc(safeText(res.text))}</div>
      ${res.normalized_text&&res.normalized_text!==res.text?`<div class="ops-subhead" style="margin-top:12px">SAU CHUẨN HOÁ</div><div style="line-height:1.75;white-space:pre-wrap">${esc(safeText(res.normalized_text))}</div>`:''}
      ${inlineNotice('Mã người nói không xác định ai là khách, ai là nhân viên.','warning')}`,
    turns:turns.length?turns.map(x=>`<div class="ops-status-row recording-turn"><span>${x.speaker_id&&speakers.has(x.speaker_id)?'Người nói '+([...speakers].indexOf(x.speaker_id)+1):'Chưa xác định giọng'} · ${esc(speakerRole(x.role))}</span>
      <span class="tiny muted">${sec(x.start)} – ${sec(x.end)}</span>
      <div class="recording-turn-text">
        <div>${esc(safeText(x.normalized_text||x.text))}</div>
      </div></div>`).join('')+inlineNotice(speakers.size>2
        ?'Hệ thống tách được hơn hai cụm giọng. Nhiễu hoặc giọng thay đổi có thể khiến cùng một người bị tách thành nhiều cụm.'
        :'Vai trò chưa xác minh không được suy ra từ thứ tự nói.','warning')
      :inlineNotice('Không có lượt nói nào.'),
    entities:`${per.intent&&per.intent!=='recording'?`<div class="ops-status-row"><span>Ý định</span><b>${esc(displayReason(per.intent))}</b></div>`:''}
      ${entities.length?entities.map(e=>{
        const name=e.name||e.type||'';
        const value=name==='sku'&&typeof e.value==='string'?safeText(e.value):factValue(name,e.value);
        return `<div class="ops-status-row" style="align-items:flex-start"><span>${esc(audioEntityLabel(name))}${e.polarity&&e.polarity!=='assert'?`<br><span class="tiny muted">${esc(POLARITY[e.polarity]||'Chưa xác định')}</span>`:''}</span>
        <b style="max-width:62%;text-align:right">${esc(value)}${e.source_text?`<br><span class="tiny muted" style="font-weight:400">“${esc(safeText(e.source_text))}”</span>`:''}</b></div>`;
      }).join('')
        :inlineNotice('Không trích xuất được thông tin nào.')}`,
    unsure:uncertainties.length?uncertainties.map(u=>`<div class="ops-status-row"><span>${ic('alert',14)}</span><b style="max-width:80%;text-align:right;font-weight:500">${esc(u)}</b></div>`).join('')
      :inlineNotice('Không có điểm nào cần làm rõ.')
  }[audio.tab];
  return `<div class="panel-body stack">
    <div class="ops-status-row"><span>Thời lượng</span><b>${sec(asr.duration_seconds)} · ${esc(asr.language||'')}</b></div>
    <div class="ops-status-row"><span>Nhận dạng</span><b>${sec(t.asr_seconds)}${asr.model?` · ${esc(asr.model)}`:''}</b></div>
    <div class="ops-status-row"><span>Tách người nói</span><b>${sec(t.diarization_seconds)} · ${speakers.size} cụm giọng · ${turns.length} lượt</b></div>
    <div class="ops-status-row"><span>Căn chỉnh lượt</span><b>${sec(t.alignment_seconds)}</b></div>
    <div class="ops-status-row"><span>Chuẩn hoá và trích xuất</span><b>${sec(t.preparation_extraction_seconds)}</b></div>
    <div class="ops-status-row"><span>Tổng thời gian</span><b>${sec(t.total_seconds)}</b></div>
    <div class="ops-tabs scroll-tabs">${tabs.map(x=>`<button class="ops-tab ${audio.tab===x[0]?'selected':''}" data-app-action="audio-tab" data-value="${x[0]}">${x[1]}</button>`).join('')}</div>
    <div>${body}</div></div>`;
}
/* ═══════════════ Bản đồ kiến trúc hệ thống ═══════════════ */
const PG_PIPELINE=[
  {key:'middleware',name:'SafetyMiddleware',where:'api/middleware.py',icon:'shield',note:'Giới hạn body 64 KiB (+50 MiB cho audio), gắn Cache-Control: no-store, tắt access log.'},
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
      <div class="mini-stat"><span>Body JSON / upload</span><strong>64 KiB / 50 MiB</strong></div>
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
const DATA_ROUTES=['/workspace','/workspace/queue','/workspace/calls','/workspace/channels','/workspace/contacts','/workspace/callbacks'];
let queueStream=null,queueRefreshTimer=null;
function queueStopEvents(){
  if(queueStream){queueStream.close();queueStream=null}
  clearTimeout(queueRefreshTimer);queueRefreshTimer=null;
}
function queueStartEvents(){
  if(demoMode||!window.EventSource||!apiBaseUrl())return;
  const url=apiBaseUrl()+'/staff/handoff-events';
  if(queueStream?.url===url)return;
  queueStopEvents();
  const stream=new EventSource(url);
  queueStream=stream;
  function refreshQueue(){
    if(queueStream!==stream||queueRefreshTimer!==null)return;
    queueRefreshTimer=setTimeout(async()=>{
      queueRefreshTimer=null;
      if(queueStream!==stream||!route.startsWith('/workspace'))return;
      if(await refreshQueueData()&&route==='/workspace/queue')render();
    },150);
  }
  stream.onopen=refreshQueue;
  stream.addEventListener('handoff.changed',refreshQueue);
}
function maybeSync(){
  if(DATA_ROUTES.indexOf(route)<0)return;
  if(!apiBaseUrl()||source.status==='loading')return;
  const t=Date.now();
  if(t-lastSync<15000)return;
  lastSync=t;
  /* Trang Lịch hẹn gọi lại có danh sách riêng; cùng nhịp làm mới với các trang còn lại. */
  if(route==='/workspace/callbacks'){cbLoad();return}
  refreshData(true);
}
/* ═══════════════ Hành động bổ sung ═══════════════ */
root.addEventListener('click',ev=>{
  const el=ev.target.closest('[data-app-action]');
  if(!el)return;
  const act=el.dataset.appAction,val=el.dataset.value;
  if(act==='toggle-sidebar'){
    const mobile=window.innerWidth<=760;
    if(mobile){sidebarOpen=false}
    else{settings.sidebarCollapsed=settings.sidebarCollapsed!==true;saveSettings()}
    render();
    $(mobile?'.mobile-menu':'#sidebar-toggle')?.focus?.();
    return;
  }
  if(act==='accept'){acceptHandoff(el.dataset.handoff,el.dataset.cid);return}
  if(act==='addr-decide'){decideAddressRequest(el.dataset.id,el.dataset.value==='approve');return}
  if(act==='open-conv'){const id=el.dataset.cid;if(id){go('/workspace');openConversation(id)}return}
  if(act==='staff-send'){sendStaffMessage(false);return}
  if(act==='conv-staff-force'){sendStaffMessage(true);return}
  if((act==='conv-staff-dismiss'||act==='conv-staff-review')&&conv.held){
    conv.held.dismissed=act==='conv-staff-dismiss';
    render();
    $(conv.held.dismissed?'.guard-reopen':'#chat-guard-dismiss')?.focus?.();
    return;
  }
  if(act==='conv-staff-edit'){conv.held=null;render();const b=$('#staff-input');if(b&&b.focus)b.focus();return}
  if(act==='conv-staff-fix'){fixStaffWarning(Number(val));return}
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
  /* C.5 · phản hồi vận hành và thiếu hụt tri thức */
  if(act==='c5-fb-filter'){ops.c5.fb.kind=val;c5LoadFeedback();return}
  if(act==='c5-fb-reload'){c5LoadFeedback();return}
  if(act==='c5-fb-send'){c5SendFeedback();return}
  if(act==='c5-fb-status'){c5FeedbackStatus(el.dataset.pid,val);return}
  if(act==='c5-fb-export'){
    const rows=ops.c5.fb.items||[];
    if(!rows.length){toast('Chưa có phản hồi nào để xuất.');return}
    downloadJSON({source:'improvement_api',count:rows.length,feedback:rows},'sudo-c5-feedback.json');
    toast('Đã xuất đúng dữ liệu máy chủ đang lưu.');return}
  if(act==='c5-gap-filter'){ops.c5.gap.status=val;c5LoadGaps();return}
  if(act==='c5-gap-open'){c5OpenGap(el.dataset.pid);return}
  if(act==='c5-gap-resolve'){c5ResolveGap();return}
  if(act==='c5-ex-reload'){c5LoadExemplars();return}
  if(act==='c5-ex-intent'){ops.c5.ex.intent=val;render();return}
  if(act==='c5-ex-select'){ops.c5.ex.selected=el.dataset.pid;render();return}
  if(act==='c5-les-filter'){ops.c5.les.status=val;c5LoadLessons();return}
  if(act==='c5-les-open'){c5OpenLesson(el.dataset.pid);return}
  if(act==='c5-les-promote'){c5PromoteLesson();return}
  if(act==='c5-skill-review'){c5ReviewSkill(el.dataset.pid);return}
  if(act==='c5-exp-reload'){c5LoadExperiments();return}
  if(act==='c5-exp-filter'){ops.c5.exp.status=val;c5LoadExperiments();return}
  if(act==='c5-exp-select'){ops.c5.exp.selected=el.dataset.pid;render();return}
  if(act==='c5-exp-create'){c5CreateExperiment();return}
  if(act==='c5-exp-run'){c5RunExperiment(el.dataset.pid);return}
  if(act==='c5-release-target'){ops.c5.ex.target=el.dataset.pid||null;render();return}
  if(act==='c5-release-create'){c5ReleaseAction('create');return}
  if(act==='c5-release-activate'){c5ReleaseAction('activate');return}
  if(act==='c5-assess-release'){c5AssessRelease(el.dataset.pid);return}
  if(act==='c5-exemplar-run'){c5ExemplarRun(true);return}
  if(act==='c5-todo-filter'){ops.c5.todoFilter=val||'all';render();return}
  if(act==='c5-ov-reload'){c5LoadOverview();return}
  if(act==='c5-learn-view'){ops.c5.learnView=val==='examples'?'examples':'lessons';render();c5EnterLearn(ops.c5.learnView);return}
  if(act==='c5-adv'){ops.c5.adv=val||'proposals';render();c5EnterAdvanced(ops.c5.adv);return}
  if(act==='c5-go'){
    const pid=el.dataset.pid;
    if(val==='lessons'){ops.learningTab='lessons';ops.c5.learnView='lessons';render();
      (ops.c5.les.items===null?c5LoadLessons():Promise.resolve()).then(()=>c5OpenLesson(pid));return}
    if(val==='gaps'){ops.learningTab='advanced';ops.c5.adv='gaps';ops.c5.gap.status='';render();
      c5LoadGaps().then(()=>{if(pid)c5OpenGap(pid)});return}
    if(val==='proposals'){
      ops.learningTab='advanced';ops.c5.adv='proposals';ops.c5.filter='pending';render();
      opsLoadC5().then(()=>{if(pid&&ops.c5.selected!==pid)loadProposal(pid)});return;
    }
    return}
  if(act==='cx-open'){cxOpen();return}
  if(act==='cx-date-btc'){cx.callDate=BTC_DEFAULT_CALL_DATE;render();return}
  if(act==='cx-date-next'){cx.callDate=cxShiftDate(cx.callDate,1);render();return}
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
  if(k==='cx-date'){if(ev.target.value)cx.callDate=ev.target.value;return}
  if(k==='c5-reviewer'){ops.c5.reviewer=ev.target.value.slice(0,80);return}
  if(k&&k.startsWith('c5-fb-')){
    const field={'c5-fb-question':'question','c5-fb-desc':'description',
      'c5-fb-expected':'expected_behavior','c5-fb-conv':'conversation_id','c5-fb-turn':'turn_ref'}[k];
    if(field){ops.c5.fb.form[field]=ev.target.value.slice(0,2000);return}
  }
  if(k==='c5-skill-note'){ops.c5.les.review.note=ev.target.value.slice(0,1000);return}
  if(k==='c5-exp-name'){ops.c5.exp.form.name=ev.target.value.slice(0,160);return}
  if(k==='c5-gap-note'){ops.c5.gap.form.note=ev.target.value.slice(0,2000);return}
  if(k==='c5-reason'){
    ops.c5.reason=ev.target.value.slice(0,1000);
    document.querySelectorAll('[data-app-action="c5-review"]').forEach(b=>{b.disabled=!ops.c5.reason.trim()});
    return;
  }
  if(ev.target.id==='staff-input'){
    conv.draft=ev.target.value;
    if(conv.held&&conv.held.text!==conv.draft.trim()){
      conv.held=null;
      document.querySelectorAll('[data-held-alert]').forEach(el=>el.remove());
      $('#c6-copilot')?.removeAttribute?.('inert');
    }
    return;
  }
  if(ev.target.id==='cx-input'){cx.draft=ev.target.value;autosize(ev.target);return}
  if(ev.target.id==='vc-staff-input'){vcs.draft=ev.target.value;return}
  if(ev.target.id==='vc-file'){const f=ev.target.files&&ev.target.files[0];if(f)vcaPlayFile(f);ev.target.value='';return}
  if(ev.target.id==='audio-upload'){
    if(audio.running)return;
    const f=ev.target.files&&ev.target.files[0];
    audio.file=f||null;audio.result=null;audio.phase='idle';audio.fileName='';audio.progress=0;
    audio.error=f&&f.size>AUDIO_UPLOAD_MAX_BYTES?'Tệp vượt giới hạn 50 MiB — chặn tại trình duyệt, không gửi lên máy chủ.':null;
    render();return;
  }
});
root.addEventListener('change',ev=>{
  const k=ev.target.dataset.appChange;
  if(k==='audio-channel'){audio.channel=ev.target.value;return}
  if(k==='cb-type'){cb.type=ev.target.value;cb.selected=null;cb.form=null;const first=cbFiltered()[0];if(first)cb.selected=first.id;cbPaint();return}
  if(k==='cx-channel'){cx.channel=ev.target.value;render();return}
  if(k==='cx-date'){cx.callDate=cxValidDate(ev.target.value);render();return}
  if(k==='close-confirm'){conv.closeConfirm=ev.target.checked;render();return}
});
root.addEventListener('keydown',ev=>{
  /* Shift + Enter là xuống dòng, nên chỉ Enter trơn mới gửi. ev.isComposing: bộ gõ tiếng Việt
     (hoặc IME khác) đang dựng chữ — Enter lúc đó là chọn chữ, không phải gửi tin. keyCode 229
     là trường hợp trình duyệt cũ không đặt isComposing khi đang gõ qua IME. */
  if(ev.key!=='Enter'||ev.shiftKey||ev.isComposing||ev.keyCode===229)return;
  if(ev.target.id==='cx-input'){ev.preventDefault();cxSend()}
  if(ev.target.id==='vc-input'){ev.preventDefault();vcSay()}
  if(ev.target.id==='staff-input'&&(ev.ctrlKey||ev.metaKey)){ev.preventDefault();sendStaffMessage()}
});
function proposalDetail(sel){
  const d=sel.draft&&typeof sel.draft==='object'?sel.draft:{};
  const line=(label,value)=>value?`<div style="margin-bottom:10px"><div class="ops-subhead">${label}</div><p>${esc(displayText(value))}</p></div>`:'';
  const list=(label,items)=>(items&&items.length)?`<div style="margin-bottom:10px"><div class="ops-subhead">${label}</div>
    ${items.map(x=>`<div class="ops-md-li">• ${esc(displayText(typeof x==='object'?(x.text||x.content||''):x))}</div>`).join('')}</div>`:'';
  const turns=(d.example_interaction||[]).map(x=>`<div class="ops-status-row" style="align-items:flex-start">
    <span>${esc(displayLabel(x.role||x.speaker,'Người nói chưa xác định'))}</span><b style="max-width:70%;text-align:right;font-weight:500">${esc(safeText(x.text||x.content))}</b></div>`).join('');
  return `${line('Nhu cầu của khách',sel.intent?displayReason(sel.intent):'')}${line('Tình huống',sel.situation)}${line('Lý do đề xuất',sel.rationale)}
    ${line('Mẫu lời khách',d.customer_utterance_pattern)}${line('Mẫu phản hồi của trợ lý',d.agent_response_pattern)}
    ${list('Các bước nên làm',d.strategy)}${list('Lưu ý khi tư vấn',d.guardrails)}
    ${line('Vì sao hiệu quả',d.why_it_worked)}
    ${turns?`<div style="margin-bottom:10px"><div class="ops-subhead">Hội thoại ví dụ${d.interaction_is_paraphrase?' (đã diễn đạt lại)':''}</div>${turns}</div>`:''}
    ${(sel.feedback||[]).length?`<p class="v11-muted">${sel.feedback.length} phản hồi được dùng để xem xét đề xuất.</p>`:''}
    ${(sel.review_decisions||[]).length?`<div style="margin-bottom:10px"><div class="ops-subhead">Lịch sử duyệt</div>
      ${sel.review_decisions.map(r=>`<div class="ops-status-row" style="align-items:flex-start"><span>${esc(displayLabel(r.decision))}</span>
      <b style="max-width:62%;text-align:right;font-weight:500">${esc(r.reason||'')}</b></div>`).join('')}</div>`:''}
    <div class="ops-status-row"><span>Trạng thái</span><b>${esc(displayLabel(sel.status||'pending'))}</b></div>`;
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

/* Copilot C.6 trên màn hình cuộc gọi: cùng module với chat, dùng hội thoại hotline của cuộc gọi
   khi nhân viên đang giữ máy. "Dùng" điền vào ô "Nói với khách". */
function vcCopilotConversation(){
  if(!route.startsWith('/workspace/calls/')||!vc.call?.conversation_id)return null;
  const m=vcModel();
  return m.state==='staff_active'&&m.staffId===settings.staffId?vc.call.conversation_id:null;
}
function applyCallSuggestion(text){
  if(!text)return;
  const box=$('#vc-staff-input');
  if(!box||box.disabled)return;
  if(vcs.draft.trim()&&vcs.draft!==text&&!window.confirm('Thay nội dung đang soạn bằng gợi ý này?'))return;
  vcs.draft=text;vcs.held=null;box.value=text;box.focus();
}
route=getPath();render();
window.SudoCopilot?.init({
  root,
  request: api,
  conversationId: () => route === '/workspace' ? conv.id : vcCopilotConversation(),
  staffId: () => settings.staffId,
  opening: () => route !== '/workspace' ? '' : conv.messages.some(m=>m.sender_type==='staff') ? '' : conv.context?.copilot?.opening || '',
  updatePanel: update => {
    const scroll=staffConversationScrollSnapshot();
    update();
    restoreStaffConversationScroll(scroll);
  },
  apply: (...args) => route === '/workspace' ? applyChatSuggestion(...args) : applyCallSuggestion(args[0]),
  reload: id => route === '/workspace' ? reloadConversation(id,false) : null,
});
if((demoMode||apiBaseUrl())&&!route.startsWith('/chat'))refreshData(true);
})();
