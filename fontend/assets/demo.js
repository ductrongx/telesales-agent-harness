// Dữ liệu minh họa chỉ tồn tại trong bộ nhớ trình duyệt.
(() => {
const reviewTime=new Date().toISOString();
const reviewBrief={customer_name:'Nguyễn An',reason:'Khách muốn gặp nhân viên',intent:'Tư vấn máy lọc không khí',summary:'Khách cần sản phẩm cho phòng 25 m², ngân sách khoảng 5 triệu.',attempted:'Đã hỏi nhu cầu và giới thiệu lựa chọn phù hợp.',pending_question:'Xác nhận điều kiện bảo hành.',next_step:'Nhân viên xác nhận thông tin và tiếp tục tư vấn.'};
const reviewConversations=[
 {id:'demo-001',channel:'zalo_oa',customer_ref:'Nguyễn An',status:'active',owner_type:'queue',handoff_id:'handoff-001',handoff_status:'queued',created_at:reviewTime,updated_at:reviewTime},
 {id:'demo-002',channel:'web_chat',customer_ref:'Minh Anh',status:'active',owner_type:'agent',created_at:reviewTime,updated_at:reviewTime},
 {id:'demo-003',channel:'chat_fanpage',customer_ref:'Hoàng Nam',status:'active',owner_type:'staff',assigned_staff_id:'reviewer',created_at:reviewTime,updated_at:reviewTime},
 {id:'demo-004',channel:'hotline',customer_ref:'Phương Linh',status:'closed',owner_type:'staff',assigned_staff_id:'reviewer',created_at:reviewTime,updated_at:reviewTime}
];
const reviewMessages={
 'demo-001':[{id:'m1',sequence:1,sender_type:'customer',content:'Tôi cần tư vấn máy lọc cho phòng 25 m².',created_at:reviewTime},{id:'m2',sequence:2,sender_type:'agent',content:'Dạ, anh/chị cho em biết ngân sách dự kiến nhé.',created_at:reviewTime},{id:'m3',sequence:3,sender_type:'customer',content:'Khoảng 5 triệu. Cho tôi gặp nhân viên nhé.',created_at:reviewTime}],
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
async function demoApi(path,opts={}){
 const method=opts.method||'GET',body=opts.body||{},url=new URL(path,'http://review.invalid'),parts=url.pathname.split('/').filter(Boolean);
 const ok=data=>({ok:true,status:200,data}),fail=message=>({ok:false,status:400,message}),find=id=>reviewConversations.find(c=>c.id===id);
 if(method==='GET'&&url.pathname==='/conversations')return ok({conversations:reviewConversations.filter(c=>(!url.searchParams.get('owner_type')||c.owner_type===url.searchParams.get('owner_type'))&&(!url.searchParams.get('status')||c.status===url.searchParams.get('status'))&&(!url.searchParams.get('staff_id')||c.assigned_staff_id===url.searchParams.get('staff_id')))});
 if(method==='POST'&&url.pathname==='/conversations'){const c={id:'demo-new-'+Date.now(),channel:body.channel||'web_chat',customer_ref:'Khách mẫu',status:'active',owner_type:'agent',created_at:new Date().toISOString()};reviewConversations.unshift(c);reviewMessages[c.id]=[];return ok(c)}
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
