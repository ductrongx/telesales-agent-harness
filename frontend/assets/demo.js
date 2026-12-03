// Dữ liệu minh họa chỉ tồn tại trong bộ nhớ trình duyệt.
(() => {
const reviewTime=new Date().toISOString();
const reviewBrief={
 customer_name:'Nguyễn An',
 channel:'zalo_oa',
 call_date:'2026-10-15',
 generated_at:reviewTime,
 identity_status:'resolved',
 escalation_reason:'khach_yeu_cau_gap_nguoi',
 escalation_reason_detail:'Khách đã chờ tư vấn bảo hành và muốn gặp nhân viên để xác nhận.',
 intent:'Tư vấn máy lọc không khí',
 conversation_summary:'Khách cần máy lọc cho phòng 25 m², ngân sách 5 triệu đồng. Đã báo giá AirPure X và ưu đãi tặng màng lọc. Khách đang chờ xác nhận thời hạn bảo hành.',
 attempted:'Đã xác nhận diện tích, ngân sách và báo giá mẫu AirPure X.',
 product_advised:'Máy lọc không khí AirPure X',
 price_quoted_vnd:4890000,
 promo_code:'GIFT-FILTER',
 facts_confirmed:{room_area_m2:25,budget_vnd:5000000},
 sentiment:'kho_chiu',
 open_questions:['Máy lọc không khí AirPure X được bảo hành bao lâu?'],
 next_action:'Xác nhận thời hạn bảo hành AirPure X và nhắc lại ưu đãi tặng màng lọc theo ngày báo giá.',
 history_refs:['demo-previous-001']
};
const reviewConversations=[
 {id:'demo-001',channel:'zalo_oa',customer_ref:'Nguyễn An',status:'active',owner_type:'queue',handoff_id:'handoff-001',handoff_status:'queued',created_at:reviewTime,updated_at:reviewTime},
 {id:'demo-002',channel:'hotline',customer_ref:'Minh Anh',status:'active',owner_type:'agent',created_at:reviewTime,updated_at:reviewTime},
 {id:'demo-003',channel:'chat_fanpage',customer_ref:'Hoàng Nam',status:'active',owner_type:'staff',assigned_staff_id:'reviewer',created_at:reviewTime,updated_at:reviewTime},
 {id:'demo-004',channel:'hotline',customer_ref:'Phương Linh',status:'closed',owner_type:'staff',assigned_staff_id:'reviewer',created_at:reviewTime,updated_at:reviewTime}
];
const reviewMessages={
 'demo-001':[{id:'m1',sequence:1,sender_type:'customer',content:'Tôi cần tư vấn máy lọc cho phòng 25 m².',created_at:reviewTime},{id:'m2',sequence:2,sender_type:'agent',content:'Dạ, anh/chị cho em biết ngân sách dự kiến nhé.',created_at:reviewTime},{id:'m3',sequence:3,sender_type:'customer',content:'Khoảng 5 triệu.',created_at:reviewTime},{id:'m8',sequence:4,sender_type:'agent',content:'Dạ, AirPure X giá 4.890.000đ và có ưu đãi tặng một màng lọc.',created_at:reviewTime},{id:'m9',sequence:5,sender_type:'customer',content:'Tôi đợi khá lâu rồi. Cho tôi gặp nhân viên để xác nhận máy được bảo hành bao lâu nhé.',created_at:reviewTime}],
 'demo-002':[{id:'m4',sequence:1,sender_type:'customer',content:'Shop có tư vấn sản phẩm phù hợp cho gia đình không?',created_at:reviewTime}],
 'demo-003':[{id:'m5',sequence:1,sender_type:'customer',content:'Tôi muốn hỏi thêm về bảo hành.',created_at:reviewTime},{id:'m6',sequence:2,sender_type:'staff',content:'Dạ, em sẽ kiểm tra thông tin cho mình.',created_at:reviewTime}],
 'demo-004':[{id:'m7',sequence:1,sender_type:'agent',content:'Cảm ơn anh/chị đã liên hệ.',created_at:reviewTime}]
};
const reviewHandoffs=[{id:'handoff-001',conversation_id:'demo-001',status:'queued',brief_snapshot:reviewBrief,created_at:reviewTime}];
for(const c of reviewConversations){const msgs=reviewMessages[c.id]||[];c.last_message=msgs[msgs.length-1]||null}
function reviewContext(c){
 const handoff=reviewHandoffs.find(h=>h.conversation_id===c.id)||null;
 return {conversation:c,handoff,identity:{status:'resolved',customer_ref:c.customer_ref},memory:{status:'available',data:{profile:{data:{room_area_m2:{value:25,status:'usable',source:'Hội thoại mẫu'},budget_vnd:{value:5000000,status:'usable',source:'Hội thoại mẫu'}}},episodic:{items:[{date:'Hôm qua',channel:c.channel,summary:'Khách hỏi tư vấn sản phẩm cho gia đình.'}]},commerce:{quotes_history:[],orders:[]}}}};
}
/* Cuộc gọi mẫu: phát chuỗi sự kiện giống GET /voice/calls/{id}/events, theo nhịp thời gian thật. */
const demoCalls={};
function demoEmit(call,type,fields,delay){setTimeout(()=>{if(call.state==='ended'&&type!=='call.state')return;
 const e={id:++call.seq,type,ts:Date.now(),...fields};if(type==='call.state')call.state=fields.state;
 call.events.push(e);call.listeners.forEach(fn=>fn(e))},delay||0)}
function demoReply(call,text){
 const t=call.call_id+'-t'+(++call.turns);
 demoEmit(call,'transcript.final',{turn_id:t,speaker:'customer',text},0);
 demoEmit(call,'turn.commit',{turn_id:t,endpoint_ms:310},10);
 demoEmit(call,'call.state',{state:'thinking'},20);
 const price=/giá|bao nhiêu/i.test(text);
 if(price){demoEmit(call,'tool.call',{turn_id:t,name:'pricing.get_quote',status:'planned'},300);
  demoEmit(call,'agent.sentence',{turn_id:t,seq:1,speaker:'bot',kind:'filler',text:'Dạ chị chờ em một chút, em kiểm tra giá mới nhất cho chị nhé.'},320)}
 demoEmit(call,'call.state',{state:'speaking'},900);
 demoEmit(call,'agent.sentence',{turn_id:t,seq:price?2:1,speaker:'bot',kind:'content',text:price?'Dạ máy lọc AirPure X hôm nay giá bốn triệu tám trăm chín mươi nghìn đồng ạ.':'Dạ em ghi nhận rồi ạ. Chị cần em hỗ trợ thêm gì không ạ?'},1300);
 demoEmit(call,'latency.turn',{turn_id:t,ttfa_ms:price?740:1180,ttfa_content_ms:price?1620:1180,voice:{harness_first_sentence_ms:price?330:930,first_sentence_kind:price?'filler':'content',tts_first_chunk_ms:price?520:1110,first_audio_sent_ms:price?740:1180}},1500);
 demoEmit(call,'call.state',{state:'listening'},1600);
}
window.SudoDemoVoice={subscribe(callId,after,fn){const call=demoCalls[callId];if(!call)return ()=>{};
 call.events.filter(e=>e.id>after).forEach(e=>setTimeout(()=>fn(e),0));call.listeners.push(fn);
 return ()=>{call.listeners=call.listeners.filter(x=>x!==fn)}}};
function demoVoice(method,parts,body){
 const ok=(data,status=200)=>({ok:true,status,data});
 if(method==='GET'&&parts.length===2)return ok({calls:Object.values(demoCalls).filter(c=>c.state!=='ended').map(c=>c.summary())});
 if(method==='POST'&&parts.length===2){
  const call={call_id:'call-'+Math.random().toString(16).slice(2,14).padEnd(12,'0'),state:'connecting',seq:0,turns:0,events:[],listeners:[],phone:body.phone?'*******'+String(body.phone).slice(-3):null};
  call.summary=()=>({call_id:call.call_id,conversation_id:'demo-'+call.call_id,phone:call.phone,call_date:body.call_date,state:call.state,turns:call.turns});
  demoCalls[call.call_id]=call;
  demoEmit(call,'call.state',{state:'greeting'},50);
  demoEmit(call,'brief.ready',{latency_ms:820,brief:{identity:{status:body.phone?'resolved':'unresolved',customer_ref:body.phone?'Minh Anh':null},memory:body.phone?{status:'available',data:{profile:{data:{room_area_m2:{value:25},budget_vnd:{value:5000000}}},episodic:{items:[{summary:'Hôm qua hỏi máy lọc AirPure X cho phòng 25 m², hẹn gọi lại báo giá.'}]}}}:{status:'identity_unresolved',data:null},handoff:null}},400);
  demoEmit(call,'agent.sentence',{turn_id:call.call_id+'-open',seq:1,speaker:'bot',kind:'content',text:body.phone?'Dạ em chào chị Minh Anh, hôm qua chị hỏi máy lọc AirPure X cho phòng 25 mét vuông, em báo giá tiếp cho chị nhé.':'Dạ em chào anh chị, em là trợ lý ảo của cửa hàng. Anh chị cần em hỗ trợ gì ạ?'},700);
  demoEmit(call,'call.state',{state:'listening'},900);
  return ok({call:call.summary(),audio_ready:false},201);
 }
 const call=demoCalls[parts[2]];if(!call)return {ok:false,status:404,message:'Không tìm thấy cuộc gọi mẫu.'};
 if(method==='POST'&&parts[3]==='utterance'){if(call.state==='ended')return {ok:false,status:409,message:'Cuộc gọi đã kết thúc.'};demoReply(call,body.text||'');return ok({call_id:call.call_id,state:call.state},202)}
 if(method==='POST'&&parts[3]==='hangup'){demoEmit(call,'call.state',{state:'ended'},0);call.state='ended';return ok({call:call.summary()})}
 return {ok:false,status:501,message:'Chức năng này chưa có trong bản demo.'};
}
async function demoApi(path,opts={}){
 const method=opts.method||'GET',body=opts.body||{},url=new URL(path,'http://review.invalid'),parts=url.pathname.split('/').filter(Boolean);
 const ok=data=>({ok:true,status:200,data}),fail=message=>({ok:false,status:400,message}),find=id=>reviewConversations.find(c=>c.id===id);
 if(parts[0]==='voice'&&parts[1]==='calls')return demoVoice(method,parts,body);
 if(method==='GET'&&url.pathname==='/conversations')return ok({conversations:reviewConversations.filter(c=>(!url.searchParams.get('owner_type')||c.owner_type===url.searchParams.get('owner_type'))&&(!url.searchParams.get('status')||c.status===url.searchParams.get('status'))&&(!url.searchParams.get('staff_id')||c.assigned_staff_id===url.searchParams.get('staff_id')))});
 if(method==='POST'&&url.pathname==='/conversations'){const c={id:'demo-new-'+Date.now(),channel:body.channel||'hotline',customer_ref:'Khách mẫu',status:'active',owner_type:'agent',created_at:new Date().toISOString()};reviewConversations.unshift(c);reviewMessages[c.id]=[];return ok(c)}
 if(method==='GET'&&url.pathname==='/staff/handoffs')return ok({handoffs:reviewHandoffs.filter(h=>!url.searchParams.get('status')||url.searchParams.get('status')==='all'||h.status===url.searchParams.get('status'))});
 if(method==='POST'&&parts[0]==='staff'&&parts[1]==='handoffs'&&parts[3]==='accept'){const h=reviewHandoffs.find(x=>x.id===parts[2]);if(!h)return fail('Không tìm thấy phiên mẫu.');const c=find(h.conversation_id);h.status='accepted';h.assigned_staff_id='reviewer';c.owner_type='staff';c.assigned_staff_id='reviewer';c.handoff_status='accepted';return ok(h)}
 const staff=parts[0]==='staff'&&parts[1]==='conversations',base=staff?2:parts[0]==='conversations'?1:-1;
 if(base>=0&&parts[base]){
  const c=find(parts[base]);if(!c)return {ok:false,status:404,message:'Không tìm thấy phiên mẫu.'};const action=parts[base+1];
  if(method==='GET'&&!action)return ok(c);
  if(method==='GET'&&action==='context')return ok(reviewContext(c));
  if(method==='GET'&&action==='messages')return ok({messages:(reviewMessages[c.id]||[]).filter(m=>m.sequence>Number(url.searchParams.get('after_sequence')||0))});
  if(method==='POST'&&action==='close'){c.status='closed';return ok(c)}
  if(method==='POST'&&action==='messages'){
   const messages=reviewMessages[c.id]||(reviewMessages[c.id]=[]),at=new Date().toISOString();
   messages.push({id:'m-'+Date.now(),sequence:messages.length+1,sender_type:staff?'staff':'customer',content:body.content,created_at:at,client_message_id:body.client_message_id});
   if(!staff)messages.push({id:'a-'+Date.now(),sequence:messages.length+1,sender_type:'agent',content:'Đây là phản hồi minh họa để review giao diện.',created_at:at});
   c.last_message=messages[messages.length-1];return ok({status:'completed'});
  }
 }
 if(method==='POST'&&url.pathname==='/perception/audio')return ok({recording_id:'demo',text:'Khách: Tôi muốn hỏi thông tin sản phẩm.\nNhân viên: Tôi sẽ kiểm tra và hỗ trợ.',asr:{duration_seconds:24,language:'vi'},timing:{total_seconds:2},turns:[],perception:{intent:'Tư vấn sản phẩm',entities:[],uncertainties:[]}});
 if(url.pathname.startsWith('/improvement/'))return ok({proposals:[],default_reviewer:'reviewer'});
 return fail('Chức năng này chưa được mô phỏng trong bản demo.');
}
window.SudoDemoApi=demoApi;
})();
