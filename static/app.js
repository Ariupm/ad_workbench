'use strict';
const $=q=>document.querySelector(q), main=$('#main'), dlg=$('#dialog');
const paths={
book:'M12 6c-3-2-6-2-10-1v14c4-1 7-1 10 1 3-2 6-2 10-1V5c-4-1-7-1-10 1v14',
grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
clock:'M3 10a9 9 0 1 1 1 7M3 4v6h6M12 7v5l3 2',
block:'M5 5a9.9 9.9 0 1 0 .1-.1M5 5l14 14',
shield:'M12 2 4 5v6c0 5 4 9 8 11 4-2 8-6 8-11V5zM9 12l2 2 4-4',
calendar:'M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zM7 3v4m10-4v4M3 10h18',
reload:'M3 10a9 9 0 0 1 16-4l2 3m0-6v6h-6M21 14a9 9 0 0 1-16 4l-2-3m0 6v-6h6',
search:'M17 10a7 7 0 1 0 0 .1M15.5 15.5 21 21',
wallet:'M20 8V5a2 2 0 0 0-2-2H6a3 3 0 0 0 0 6h15v11H6a3 3 0 0 1-3-3V6m18 7h-6v4h6',
bag:'M4 7h16l1 14H3zM8 9V6a4 4 0 0 1 8 0v3',
aim:'M21 12a9 9 0 1 1-9-9M17 12a5 5 0 1 1-5-5M12 12l9-9m-4 0v4h4',
chart:'M3 3v18h18M8 16v-4m5 4V6m5 10V9',
click:'M9 9l12 4-5 3-3 5zM3 9H1m5-3L3 3M9 3V1m4 5 3-3M6 13l-3 3',
folder:'M3 7V6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10h18',
right:'m9 6 6 6-6 6',left:'m15 6-6 6 6 6',down:'m6 9 6 6 6-6',back:'M21 12H3m7-7-7 7 7 7',
download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
copy:'M9 9h12v12H9zM5 16H3V3h13v2',
close:'M6 6l12 12M18 6 6 18',info:'M21 12a9 9 0 1 0 0 .1M12 11v5m0-9v.5',
spark:'M10 3l2.4 6.6L19 12l-6.6 2.4L10 21l-2.4-6.6L1 12l6.6-2.4zM19 2v5m-2.5-2.5h5',
check:'M4 12l5 5 11-11',sort:'M8 20V4L4 8m12-4v16l4-4'
};
function ico(k,s=17){return `<svg aria-hidden="true" width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[k]}"/></svg>`}
const esc=x=>String(x??'').replace(/[&<>"']/g,s=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[s]);
const n=x=>x==null?'—':Number(x).toLocaleString('en-US'), pct=x=>x==null?'—':(100*x).toFixed(2)+'%', div=(x,y)=>y&&x!=null?x/y:null;
const money=(x,c='USD')=>x==null?'—':(c==='USD'?'$':c==='CAD'?'CA$':esc(c)+' ')+Number(x).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
const when=t=>t?t.slice(0,16).replace('T',' '):'';
const markets={US:'美国',CA:'加拿大'}, statusNames={enabled:'已启用',paused:'已暂停',archived:'已归档',deleted:'已删除',success:'已生效',unknown:'待核实',sending:'提交中',pending:'待确认',error:'失败',blocked:'已拦截'};
const badge=s=>`<span class="badge ${['success','enabled'].includes(s)?'ok':['pending','unknown','sending'].includes(s)?'warn':''}">${esc(statusNames[s]||s)}</span>`;
const btn=(a,label,i='',cl='',val='',disabled=false)=>`<button class="${cl}" data-do="${a}" data-v="${esc(val)}" ${disabled?'disabled':''}>${i?ico(i):''}${label}</button>`;
const search=(id,txt,value)=>`<label class="search">${ico('search')}<input id="${id}" type="search" autocomplete="off" aria-label="${txt}" placeholder="${txt}" value="${esc(value)}"></label>`;
const select=(id,opts,value,label)=>`<label class="select"><select id="${id}" aria-label="${label}">${opts.map(([v,k])=>`<option value="${esc(v)}" ${v===value?'selected':''}>${esc(k)}</option>`).join('')}</select>${ico('down',15)}</label>`;
const note=(msg,warn=false)=>`<div class="notice ${warn?'yellow':''}">${ico('info')}<div>${msg}</div></div>`;
const loading=t=>`<div class="loading"><i class="spin"></i>${t}</div>`;
const empty=(text,action='')=>`<div class="empty">${ico('folder',29)}<span>${esc(text)}</span>${action}</div>`;
const matches=(q,...cols)=>q.trim().toLowerCase().split(/\s+/).every(w=>cols.join(' ').toLowerCase().includes(w));
const key=p=>p.profile_id+'-'+p.portfolio_id;
const bySpend=(a,b)=>(b.spend??-1)-(a.spend??-1)||a.name.localeCompare(b.name,'zh');
const navs=[['home','广告组合','grid'],['history','分析记录','clock'],['events','否定记录','block'],['rules','分析规则','book']];
let cfg,ports,active='',range={},route='',seq=0,report,preview,toastId,recent=[],running=[],eventRows=[],lastJob,sub='base',busy=false;
const guidePolicy='dialogue-codex-v10';
const v9Report=r=>r.policy==='dialogue-codex-v9';
const v8Report=r=>r.policy==='dialogue-codex-v8';
const v7Report=r=>r.policy==='dialogue-codex-v7';
const v6Report=r=>r.policy==='dialogue-codex-v6';
const v5Report=r=>r.policy==='dialogue-codex-v5';
const isCurrent=r=>r.policy===guidePolicy;
const pairsFirst=r=>(r.combinationMode||r.plan?.review?.combinationMode)==='pairs-first';
const statisticsOnly=r=>r.statisticsOnly===true||r.plan?.review?.mode==='statistics_only';
const statisticsBadge='<span class="badge warn">仅统计</span>';
const archivedCombinations=r=>!statisticsOnly(r)&&isCurrent(r)&&!pairsFirst(r);
// Reports saved before rule versioning keep the original R1 thresholds.
function ruleNumber(r){
 const value=r.plan?.ruleRevision??r.ruleRevision??1;
 return Number.isSafeInteger(value)&&value>0?value:null
}
const ruleLabel=r=>ruleNumber(r)?'R'+ruleNumber(r):'版本待核对';
const oldRules=r=>r.policy!==cfg.policy||archivedCombinations(r)||(isCurrent(r)&&(!ruleNumber(r)||ruleNumber(r)!==ruleNumber(cfg)));
const hasV9Review=r=>isCurrent(r)||v9Report(r);
const hasFourBatches=r=>hasV9Review(r)||v8Report(r);
const hasFocusReview=r=>hasFourBatches(r)||v7Report(r);
const reportEdition=r=>/^dialogue-codex-v\d+$/.test(r.policy)?r.policy.split('-').at(-1).toUpperCase()+(isCurrent(r)?' · '+ruleLabel(r):'')+(isCurrent(r)&&!statisticsOnly(r)?(pairsFirst(r)?' · 双属性优先':' · 旧版组词'):''):'';
const hasConflictReview=r=>hasFocusReview(r)||v6Report(r);
const codexMode=r=>hasConflictReview(r)||v5Report(r)||['dialogue-codex-v3','dialogue-codex-v4'].includes(r.policy);
let lastJobId='';
let subQ='',historyQ='',rowFilter='',histPage=1,rPage=1;
let testBatch='';
let filters={q:'',market:'',shop:'',sort:'spend',desc:true};
let children=new Map(),childState=new Map();
function toast(msg){$('#toast').textContent=msg;$('#toast').classList.add('show');clearTimeout(toastId);toastId=setTimeout(()=>$('#toast').classList.remove('show'),3900)}
async function api(url,data,blob=false){
 const res=await fetch('/api/'+url,data===undefined?{}:{method:'POST',headers:{'X-Console-Key':cfg.token,'Content-Type':'application/json'},body:JSON.stringify(data)});
 if(res.status===401&&cfg?.remote&&url!=='personal/login'){location.reload();throw new Error('请重新登录。')}
 if(!res.ok){const err=await res.json().catch(()=>({}));throw Object.assign(new Error(typeof err.detail==='string'?err.detail:'服务暂时不可用，请刷新重试。'),{status:res.status})}
 return blob?res:res.json()
}

let dbStatus=null,syncAfter=0,automatic=false,checkingDb=false;
function dbLabel(){
 const state=dbStatus?.state||'checking';
 const label={online:'数据库已连接',offline:'数据库未连接',unconfigured:'数据库未配置',checking:'检查连接中'}[state];
 return btn('dbinfo',`<i></i>${label}`,'','dbpill '+state)
}
async function checkDb(){
 if(checkingDb||document.hidden)return;
 checkingDb=true;
 try{dbStatus=await api('connection')}catch{dbStatus={state:'offline'}}
 finally{checkingDb=false}
 const label=$('#secure .dbpill');if(label)label.outerHTML=dbLabel()
}
function dbDetails(){
 const p=ports,st=dbStatus||{},ok=st.state==='online';
 const entries=[
 ['PostgreSQL 会话',ok?'已连接 · 只读':st.state==='unconfigured'?'未配置，使用领星':'暂未连接'],
 ['检查时间',when(st.checked)||'—'],
 ['连接加密',ok?(st.encrypted?'SSL':'未加密'):'—'],
 ['主页查询时间',when(p?.updated)||'—'],
 ['SP 活动最近响应',when(p?.db_time)||'—'],
 ['领星组合读取时间',when(p?.labels_time||p?.updated)||'—']
 ];
 modal('数据同步状态',`<div class="pad">${entries.map(([k,v])=>`<div class="dbrow"><span>${k}</span><b>${esc(v)}</b></div>`).join('')}
 <p class="dbnote">首页打开且可见时，每 ${Math.round(cfg.interval/60)} 分钟刷新组合和当前展开的活动。点击刷新可立即查询。数据库上游同步有延迟，最近响应时间取所列组合下最新的一条活动记录。</p>
 ${note('已入库 SP 活动的状态、归属和日报来自 PostgreSQL。组合名称与状态、非 SP 活动由领星提供。领星刚新增的 SP 会显示「待入库」。')}</div><div class="modalfoot">${btn('dbcheck','重查连接','reload')}${btn('close','知道了','','primary')}</div>`)
}
function nextRead(delay){
 syncAfter=Date.now()+(delay||cfg.interval*1000)
}
function campaignURL(p,refresh=false){
 return 'campaigns/'+p.profile_id+'/'+p.portfolio_id+'?'+new URLSearchParams({...range,refresh,enabled:onlyEnabled})
}
async function autoSync(){
 if(automatic||document.hidden||busy||dlg.open||route!=='home'||!ports||!$('#portList')||Date.now()<syncAfter)return;
 if(document.activeElement?.matches('select,input:focus')&&Date.now()-lastTyping<15000)return;
 const k=active,v=seq;
 automatic=true;
 try{
   const fresh=await api('portfolios?'+new URLSearchParams({...range,enabled:onlyEnabled}));
   if(v!==seq||active!==k||dlg.open)return;
   const p=fresh.items.find(x=>key(x)===k);
   const child=p?await api(campaignURL(p)):null;
   if(v!==seq||active!==k||dlg.open||document.hidden||busy)return;
   const old=$('tr.open')?.getBoundingClientRect().top;
   const el=document.activeElement,focus=el.id,start=el.selectionStart,end=el.selectionEnd;
   if(el.matches('select:focus')&&Date.now()-lastTyping<15000)return;
   children.clear();
   if(child)children.set(k,child);else active='';
   ports=fresh;nextRead();
   await home();
   if(old!==undefined&&$('tr.open'))window.scrollBy(0,$('tr.open').getBoundingClientRect().top-old);
   if(['portQ','campQ'].includes(focus)){
      const input=document.getElementById(focus);input?.focus({preventScroll:true});input?.setSelectionRange(start,end)
   }
 }catch{
   nextRead(60000);
   if(v===seq&&$('#readError'))$('#readError').innerHTML=note('本轮自动刷新失败，保留上次数据。将在一分钟后重试。',true);
   checkDb()
 }finally{automatic=false}
}
let lastTyping=0;
document.addEventListener('input',()=>{lastTyping=Date.now()});

function controls(){
 const access=cfg.remote?(cfg.canAnalyze?'可分析 · 广告只读':'广告只读'):(cfg.write?'领星 · 写入已开启':'领星 · 只读模式');
 $('#secure').innerHTML=dbLabel()+`<span class="cap ${cfg.write?'can':''}">${ico('shield',16)}${access}</span>`;
 if(!cfg.remote&&cfg.canManageRules)$('#secure').innerHTML+=btn('personalOut','退出管理员','','lanbutton');
 else if(!cfg.canManageRules&&cfg.personalLogin)$('#secure').innerHTML+=btn('personal',cfg.remote?'切换访问码':'访问码登录','','lanbutton');
 if(cfg.remote)$('#secure').innerHTML+=btn('lanLogout',cfg.canManageRules?'退出管理员':'退出登录','','lanbutton');
 else if(cfg.lanUrl)$('#secure').innerHTML+=btn('lanPanel','局域网','','lanbutton');
 $('nav').innerHTML=navs.map(([id,name,s])=>`<a href="#${id}" class="${(route==='report'||route==='job'?'history':route)===id?'on':''}">${ico(s)}${name}</a>`).join('')
}
function heading(title,subtitle,actions=''){
 return `<div class="heading"><div><h1>${title}</h1><div class="muted">${subtitle}</div></div><div class="actions">${actions}</div></div>`
}
function metrics(cards){
 return `<div class="metrics">${cards.map(([i,title,val,more])=>`<div class="metric"><div class="label"><i class="mi">${ico(i,18)}</i>${title}</div><div class="big">${val}</div>${more?`<div class="small">${more}</div>`:''}</div>`).join('')}</div>`
}
function table(cols,body,cl=''){
 return `<div class="scroll"><table class="${cl}"><thead><tr>${cols.map(c=>`<th>${c}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>`
}
function pages(list,cur,size,act,render){
 const max=Math.max(1,Math.ceil(list.length/size));cur=Math.min(cur,max);
 return render(list.slice((cur-1)*size,cur*size))+`<div class="pages"><span>共 ${n(list.length)} 条</span>${max>1?btn(act,'上一页','left','sm',cur-1,cur<=1)+`<b>${cur} / ${max}</b>`+btn(act,'下一页','','sm',cur+1,cur>=max):''}</div>`
}
function switcher(opts,v,action,cl='segment'){
 return `<div class="${cl}">${opts.map(([id,txt,count])=>btn(action,esc(txt)+(count!=null?`<small>${count}</small>`:''),'',id===v?'chosen':'',id)).join('')}</div>`
}
function modal(title,content){
 $('#dialog').innerHTML=`<div class="modalhead"><h2 id="dt">${esc(title)}</h2>${btn('close','关闭','close','icon')}</div>${content}`;
 if(!dlg.open)dlg.showModal()
}
async function lanPanel(action='view'){
 if(action==='rotate'&&!confirm('更换后，所有局域网用户都需要用新码重新登录。远程分析权限保持不变。继续吗？'))return;
 const data=await api('lan/access',{action});
 modal('局域网访问',`<div class="pad lanShare">
  <label>同一网段的访问地址<input id="lanAddress" readonly value="${esc(data.url)}"></label>
  <label>固定访问码<input id="lanKey" readonly value="${esc(data.code)}" autocomplete="off"></label>
  <div class="actions">${btn('copyInvite','复制地址和访问码','copy','primary')}${btn('rotateCode','更换访问码','','sm')}</div>
  <p class="dbnote">仅向可信同事提供访问码。登录后可以查看广告数据、导出报告和预览否定范围，无法更改广告。访问码长期有效，仅在本机手动更换时改变。每次登录有效 8 小时，超时或服务重启后用原码重新登录。</p>
  <div class="dbrow"><b>允许局域网发起分析</b>${btn('lanPolicy',data.allowAnalysis?'关闭远程分析':'开启远程分析','','sm',data.allowAnalysis?'disable':'enable')}</div>
  <p class="dbnote">当前${data.allowAnalysis?'已开启':'已关闭'}。开启后，所有已登录用户都能发起分析。分析会将相关搜索词和指标发送到评审服务，使用本机 Codex 额度。重启或换码后保留设置。更改后请让同事刷新页面。</p>
  <div class="lanFoot">${data.url.startsWith('https:')?'已启用 HTTPS。':'HTTP 不加密，仅限可信办公网络使用。'}只向同事分享普通访问码，请勿将地址转发到公网。</div>
 </div>`);
 for(const field of dlg.querySelectorAll('input[readonly]'))field.addEventListener('click',()=>field.select());
}
async function copyWords(text,notice){
 try{
  if(navigator.clipboard?.writeText){await navigator.clipboard.writeText(text);toast(notice);return}
 }catch{}
 const field=document.createElement('textarea');
 field.value=text;field.className='copyFallback';field.readOnly=true;
 (dlg.open?dlg:document.body).append(field);field.select();
 let ok=false;
 try{ok=document.execCommand('copy')}catch{}finally{field.remove()}
 if(ok){toast(notice);return}
 modal('手动复制','<div class="pad lanShare">已选中内容，请按 Ctrl+C 或长按复制。<textarea class="copyFallback" readonly rows="7"></textarea></div>');
 const box=dlg.querySelector('textarea');box.value=text;box.select()
}
function dateModal(){
 modal('选择分析周期',`<div class="pad"><div class="actions">${[7,14,30,60,90].map(d=>btn('quick','近 '+d+' 天','','sm',d)).join('')}</div>
 <div class="dates"><label>开始日期<input id="from" type="date" max="${cfg.end}" value="${range.start}"></label><label>结束日期<input id="to" type="date" max="${cfg.end}" value="${range.end}"></label></div>${note('组合、广告活动和搜索词共用此周期。最长 90 天，截止到昨天。')}</div><div class="modalfoot">${btn('close','取消')}${btn('apply','应用日期','','primary')}</div>`)
}
async function home(refresh=false){
 const version=seq;
 main.innerHTML=`<div id="homeHead"></div><div id="homeBody">${loading('正在同步领星广告组合…')}</div>`;
 const top=()=>$('#homeHead').innerHTML=heading('广告组合',ports?`以「${esc(cfg.portfolioPrefix)}」开头的 ${ports.items.length} 个组合 <span class="dot">·</span> ${new Set(ports.items.map(x=>x.profile_id)).size} 家店铺 <span class="dot">·</span> ${esc(ports.source)} · ${when(ports.updated)} 查询 · 每 ${Math.round(cfg.interval/60)} 分钟刷新`:'正在同步指定前缀的广告组合',
 btn('dates',range.start+' <span class="lite">至</span> '+range.end+ico('down',14),'calendar')+btn('sync','刷新数据','reload','primary'));
 top();
 if(!ports||refresh){
   $('#homeHead [data-do="sync"]').disabled=true;
   const result=await api('portfolios?'+new URLSearchParams({...range,refresh,enabled:onlyEnabled}));
   if(version!==seq)return;
   ports=result;children.clear();if(!refresh)childState.clear();nextRead();top();checkDb()
 }
 const shops=new Map(ports.items.map(p=>[p.profile_id,p.store?.replace(/^亚马逊-/,'').replace(/-[A-Z]{2}$/,'')+' · '+(markets[p.country]||p.country)]));
 if(!shops.has(filters.shop))filters.shop='';
 const countries=[...new Set(ports.items.map(p=>p.country))].sort().reverse();
 $('#homeBody').innerHTML='<div id="readError"></div>'+(ports.stale?note('领星暂时无法连接，正在展示最近一次成功同步的组合。',true):'')+`<div id="totals"></div><section class="panel"><div class="toolbar">${switcher([['','全部站点'],...countries.map(k=>[k,markets[k]||k])],filters.market,'market')}<div class="actions"><label class="check"><input id="enabled" type="checkbox" ${onlyEnabled?'checked':''}>仅看已启用</label>${select('shop',[['','全部店铺'],...[...shops].sort((a,b)=>a[1].localeCompare(b[1],'zh'))],filters.shop,'选择店铺')}${search('portQ','搜索组合名称或 ID',filters.q)}</div></div><div id="portList"></div></section>`;
 showPorts()
}
function showPorts(){
 const all=ports.items.filter(p=>(!filters.market||p.country===filters.market)&&(!filters.shop||p.profile_id===filters.shop)&&matches(filters.q,p.name,p.portfolio_id,p.store));
 const amounts=new Map();
 for(const p of all){
   const a=amounts.get(p.currency)||{spend:0,orders:0,sales:0,clicks:0};
   for(const k in a)a[k]+=p[k]||0;
   amounts.set(p.currency,a)
 }
 const sums=[...amounts].sort((a,b)=>a[0]==='USD'?-1:b[0]==='USD'?1:String(a[0]).localeCompare(String(b[0])));
 const card=(i,t,fmt)=>{const vals=sums.map(([c,a])=>fmt(a,c)+`<span class="unit">${esc(c==='USD'?'美国':c==='CAD'?'加拿大':c)}</span>`);return [i,t,vals[0]||'—',vals.slice(1).join(' · ')]};
 $('#totals').innerHTML=metrics([card('wallet','广告花费',(a,c)=>money(a.spend,c)),card('bag','广告订单',a=>n(a.orders)),card('aim','平均 CPA',(a,c)=>money(div(a.spend,a.orders),c)),card('chart','整体 ACOS',a=>pct(div(a.spend,a.sales)))]);
 const col=(id,name)=>btn('sort',name+(filters.sort===id?(filters.desc?' ↓':' ↑'):ico('sort',13)),'','sort '+(filters.sort===id?'marked':''),id);
 const get=p=>filters.sort==='cpa'?div(p.spend,p.orders):filters.sort==='acos'?div(p.spend,p.sales):p[filters.sort];
 const sorted=all.sort((a,b)=>{
   if(a.currency!==b.currency&&['cpa','spend'].includes(filters.sort))return a.currency==='USD'?-1:b.currency==='USD'?1:String(a.currency).localeCompare(String(b.currency));
   let x=get(a),y=get(b);return x==null?(y==null?bySpend(a,b):1):y==null?-1:(filters.desc?-1:1)*(typeof x==='string'?x.localeCompare(y,'zh'):x-y)||bySpend(a,b)
 });
 $('#portList').innerHTML=!all.length?empty('没有符合条件的组合',btn('reset','清除筛选')):table([col('name','广告组合')+`<small>${all.length}</small>`,'店铺 / 站点','状态',col('clicks','点击'),col('spend','花费'),col('orders','订单'),col('cpa','CPA'),col('acos','ACOS'),ports.labels_time?'SP 启用 / 总数':'广告活动','操作'],sorted.map(p=>{
   const k=key(p),open=k===active;
   return `<tr class="port ${open?'open':''}" data-port="${k}"><td><button class="folderBtn" aria-expanded="${open}" data-do="toggle" data-v="${k}">${ico(open?'down':'right',16)}<i>${ico('folder',17)}</i><b>${esc(p.name)}</b></button></td><td class="store">${esc(p.store?.replace(/^亚马逊-/,'').replace(/-[A-Z]{2}$/,''))} <small>${esc(p.country)}</small></td><td>${badge(p.state)}</td>${metricCols(p)}<td>${p.sp_count==null?'—':`<b>${n(p.sp_enabled)}</b> <span class="muted">/ ${n(p.sp_count)}</span>`}</td><td>${btn('toggle',open?'收起':children.has(k)?children.get(k).items.length+' 个活动':'展开活动','','link',k)}</td></tr>${open?'<tr><td class="nested" colspan="10"><div id="campaigns"></div></td></tr>':''}`
 }).join(''),'portTable');
 if($('#campaigns'))showCampaigns()
}
function metricCols(p){
 return `<td>${n(p.clicks)}</td><td>${money(p.spend,p.currency)}</td><td>${n(p.orders)}</td><td>${money(div(p.spend,p.orders),p.currency)}</td><td>${pct(div(p.spend,p.sales))}</td>`
}
async function showCampaigns(refresh=false){
 const k=active,p=ports.items.find(o=>key(o)===k),target=$('#campaigns');
 if(!target||!p)return;
 let res=children.get(k);
 if(!res||refresh){
   target.innerHTML=loading('正在读取该组合下的全部广告活动…');
   try{res=await api(campaignURL(p,refresh))}
   catch(e){target.innerHTML=empty(e.message,btn('reloadC','重试','reload'));return}
   if(!target.isConnected||k!==active)return;
   children.set(k,res)
 }
 const a=childState.get(k)||{q:'',state:'',type:'',page:1};childState.set(k,a);
 const list=res.items;
 const count=s=>list.filter(c=>c.state===s).length;
 target.innerHTML=(res.pending_count?note('领星有 '+res.pending_count+' 个新 SP 活动尚未入库，已单独标记。'):'' )+(res.partial?note('领星补充数据暂未更新，非 SP 活动可能不完整。',true):'')+(res.stale?note('当前显示上次同步的活动。开始分析时，系统会重新查询活动信息。',true):'')+`<div class="ctools"><b>${onlyEnabled?'已启用活动':'广告活动'} <small>${list.length}</small></b><div class="actions">${search('campQ','搜索活动名称或 ID',a.q)}${select('type',[['','全部类型'],...[...new Set(list.map(c=>c.type))].map(t=>[t,t.toUpperCase()])],a.type,'广告类型')}${onlyEnabled?'':select('state',[['',onlyEnabled?'仅已启用':'全部状态'],...(onlyEnabled?[]:['enabled','paused','archived']).map(s=>[s,statusNames[s]+' ('+count(s)+')'])],a.state,'活动状态')}${btn('reloadC','刷新活动','reload','icon')}</div></div>${res.source==='PostgreSQL'?`<div class="muted sources">SP 状态以数据库为准 · 组合内最近响应 ${when(res.db_time||p.db_time)||'暂无记录'}　领星补充 · ${when(res.extra_time)||'未获取'}</div>`:''}${codexMode(cfg)?'<div class="muted sources">点击搜索词分析后，程序汇总该活动的搜索词和指标，Codex 结合商品信息判断。分析不会修改广告。</div>':''}<div id="campRows"></div>`;
 showCampRows()
}
function showCampRows(){
 const a=childState.get(active),rs=children.get(active);
 const items=rs.items.filter(c=>(!a.type||c.type===a.type)&&(!a.state||c.state===a.state)&&matches(a.q,c.name,c.campaign_id))
 .sort((a,b)=>Number(b.state==='enabled')-Number(a.state==='enabled')||bySpend(a,b));
 $('#campRows').innerHTML=!items.length?empty('没有符合条件的广告活动'):pages(items,a.page,12,'cpage',chunk=>table(['活动名称 / ID','类型','状态','点击','花费','订单','CPA','ACOS','操作'],chunk.map(c=>`<tr><td><div class="campname">${esc(c.name)}</div><div class="meta">${esc(c.campaign_id)}</div></td><td><small>${esc(c.type.toUpperCase())}</small></td><td>${badge(c.state)}<div class="meta">${c.pending_db?'领星 · 待入库':esc(c.state_source||'领星')}</div></td>${metricCols(c)}<td>${c.supports_terms?cfg.canAnalyze===false?'<span class="muted">远程分析未开启</span>':btn('analyze','搜索词分析','spark','soft sm',c.campaign_id):'<span class="muted">暂无搜索词接口</span>'}</td></tr>`).join(''),'campaignTable'))
}

async function analyze(c){
 if(busy||!c)return;busy=true;
 const [start,end]=c.period.split(' - '),v=seq;
 const {profile_id,portfolio_id,campaign_id}=c;
 try{
   const j=await api('analyze',{profile_id,portfolio_id,campaign_id,start,end});
   if(v===seq){lastJob=c;lastJobId=j.id;location.hash='job/'+j.id}
 }finally{busy=false}
}
async function waitJob(id){
 const version=seq;
 while(version===seq){
   const job=await api('jobs/'+id);
   if(version!==seq)return;
   if(job.status==='done'){location.replace('#report/'+id);return}
   if(job.status==='failed'){
      main.innerHTML=`<section class="panel">${empty(job.message,btn('home','返回组合','back')+(lastJobId===id&&lastJob?btn('rerun','重新分析','reload','primary'):''))}</section>`;return
   }
   main.innerHTML=`<section class="panel job"><i class="spin"></i><h2>${job.step===0?'等待分析':'搜索词分析中'}</h2><div class="muted">${esc(job.message)}</div><div class="steps">${['核对活动','获取搜索词','汇总指标','Codex 研判','生成报告'].map((s,i)=>`<span class="${i<job.step?'done':''}">${s}</span>`).join('')}</div>${btn('home','后台运行，返回组合','back')}<p class="muted">综合判断可能需要几分钟，离开后可在「分析记录」查看进度。</p></section>`;
   await new Promise(r=>setTimeout(r,1000))
 }
}
function statisticsNotice(r){
 const message=r.plan.review?.notice||r.plan.notes?.[0]||'搜索词数据已汇总，模型复核未完成。';
 return note('<strong>仅统计</strong>　'+esc(message),true)
}
function reportHead(){
 const r=report,c=r.campaign;
 sheetList=workbookSheets(r.stats,r.statisticsOnly?{...r.plan,statisticsOnly:true}:r.plan);

 main.innerHTML=`<div class="crumbs">${btn('home','广告组合','back','link')} / ${esc(c.portfolio_name)} / 搜索词报告 ${reportEdition(r)}${r.snapshot_of?' · 历史明细复算':''}</div>`+
 heading(esc(c.name),`${esc(c.store)}　${esc(c.type.toUpperCase())}　活动 ID ${esc(c.campaign_id)}　<span class="nobr">${esc(c.period)}</span>`,(cfg.canAnalyze===false?'':btn('rerun','重新分析','reload'))+btn('evidence','查看明细','search')+btn('export','导出明细','download','','csv')+btn('export','导出 Excel','download','primary','xlsx'))+
 (c.directory_fallback?note('仅分析 · 当前活动使用最近同步的目录信息。可查看、复制和导出结果，无法提交广告变更。'):'')+
 (statisticsOnly(r)?statisticsNotice(r):oldRules(r)?note('旧版报告保留当时的规则和结论，仅供查看、预览和导出。点击「重新分析」将按当前规则另存新报告。',true):'')+
 `<section class="panel"><div id="tabs"></div><div id="results"></div></section>`;
 showResult()
}
function abaNote(a){
 if(!a)return '';
 return note((a.month?esc(a.prior)+' → '+esc(a.month)+'　':'')+esc(a.note)+' 排名不代表商品自然位或广告位。'+(a.source&&a.index?` <a href="${esc(a.source)}" target="_blank" rel="noopener">月度变动 ↗</a>　<a href="${esc(a.index)}" target="_blank" rel="noopener">月度分析 ↗</a>`:''))
}
function abaCell(k){
 const m=report.aba?.ranks?.[k];
 if(!m)return '—';
 const delta=m.now&&m.before?m.before-m.now:0;
 return `${n(m.before)} → ${n(m.now)}${delta?` <span class="${delta>0?'green':'red'}">${delta>0?'↑':'↓'}${n(Math.abs(delta))}</span>`:''}`
}
const recType=k=>k==='phrase'?'词组否定':'精准否定';
const orderStatuses=new Map([['selected','已推荐'],['existing','已有完整词'],['negative','否定覆盖'],['excluded','未推荐'],['duplicate','重复组合']]);
const harvestStatuses=new Map([['selected','收割'],['blocked','否定冲突'],['excluded','暂不收割'],['observe','未过门槛']]);
function auditInfo(r){
 if(statisticsOnly(r))return null;
 const v=r.plan.review;
 if(!v)return null;
 if(sub==='exact'&&Array.isArray(v.exactReview))return {
   title:'精否复核',rows:v.exactReview,statuses:new Map([['selected','入选'],['excluded','未入选'],['covered','被拟加词组覆盖']]),
   placeholder:'搜索完整词、原词或理由',
   help:'逐词查看达到花费门槛、未被已有否定覆盖的零单搜索词。筛选只影响此处的复核记录，不改变正式清单或复制范围。'
 };
 if(sub==='harvest'&&(hasConflictReview(r)||v5Report(r))&&Array.isArray(v.harvestReview))return {
   title:'收割复核',rows:v.harvestReview,statuses:hasConflictReview(r)?new Map([['selected','收割'],['excluded','暂不收割'],['observe','未过门槛'],['conflict','有否定提示']]):harvestStatuses,placeholder:'搜索完整词、原词或理由',
   help:'查看合并后有成交的完整词。复核筛选不影响正式收割清单。'
 };
 if(sub==='tests'&&Array.isArray(v.orderReview))return {
   title:pairsFirst(r)?'初选词序复核':hasV9Review(r)?'全部词序复核':hasFocusReview(r)?'组合词序复核':'全部词序复核',rows:v.orderReview,statuses:hasConflictReview(r)?new Map([['selected','已推荐'],['existing','已有完整词'],['excluded','未推荐'],['duplicate','重复组合'],['conflict','有否定提示']]):orderStatuses,placeholder:'搜索组合或复核理由',
   help:pairsFirst(r)?'只列出本次初选的词序及复核结论。筛选不会改变正式清单或复制范围。':hasV9Review(r)?'这里包含有效属性的双属性、三属性搭配及其全部词序。可查每个词序的去留理由。这里的筛选不影响正式清单或复制范围。':v8Report(r)?'按完整词序核对实际出现、重复、否定范围和商品条件。筛选只影响本次复核视图。':v7Report(r)?'这里列出本期提出的组合及复核结果。已有完整查询或重复目标不再作为新词。':v6Report(r)?'已展开全部双、三属性排列。未选定核心词时只显示属性词序。':v5Report(r)?'仅复核入选属性组的所有词序。这里的筛选不影响正式推荐清单。':'这里的筛选仅用于复核。复制词表只复制下方推荐清单。'
 };
 if(sub==='roots'&&v.wordForms&&typeof v.wordForms==='object')return {
   title:'合并词形',rows:Object.entries(v.wordForms),placeholder:'搜索原词或合并词',
   help:'按合并后的词形统计点击、花费和订单。可在「查看明细」内查阅原词。'
 };
 return null
}
function auditPanel(r){
 const info=auditInfo(r);
 if(!info)return '';
 const {title,help,placeholder,rows,statuses}=info;
 const counts=new Map();
 if(statuses)for(const row of rows){counts.set(row.status,(counts.get(row.status)||0)+1);if(row.conflicts?.length)counts.set('conflict',(counts.get('conflict')||0)+1)}
 const filters=statuses?select('auditStatus',[['','全部结论'],...[...statuses].map(([k,label])=>[k,label+' · '+n(counts.get(k)||0)])],'','按复核结论筛选'):'';
 const controls=rows.length?'<div class="resultTop"><div>'+help+'</div><div class="actions">'+filters+search('auditQ',placeholder,'')+'</div></div>':'';
 return '<details class="explanation reviewNotes" id="auditPanel"><summary>'+ico('info')+'<b>'+title+'</b><span>'+n(rows.length)+' 条</span>'+ico('down',15)+'</summary>'+controls+'<div id="auditTable"></div></details>'
}
function auditTable(page=1){
 const target=$('#auditTable');
 if(!target)return;
 const {statuses,rows}=auditInfo(report);
 const query=$('#auditQ')?.value||'',status=$('#auditStatus')?.value||'';
 const label=code=>statuses?.get(code)||code;
 const termData=q=>report.stats.terms[q]||{};
 const termReview=sub==='harvest'||sub==='exact';
 if(!rows.length){target.innerHTML=empty(sub==='exact'?'本期没有符合精否复核条件的完整搜索词':sub==='harvest'?'本期没有需要复核的成交词':sub==='tests'?'本期没有需要复核的组合':'本期没有合并词形记录');return}
 const result=rows.filter(row=>!statuses?matches(query,...row):
   (!status||row.status===status||(status==='conflict'&&row.conflicts?.length))&&matches(query,row.term,label(row.status),row.reason,row.designReason||'',row.condition||'',termReview?termData(row.term).variants?.join(' '):''));
 const columns=termReview?['完整搜索词','复核结论','点击','订单','花费',...(sub==='harvest'?['CPA','ACoS']:[]),'判断依据']:
   sub==='tests'?['完整组合','复核结论','判断依据']:['原词形','合并词形'];
 target.innerHTML=result.length?pages(result,page,25,'auditPage',chunk=>table(columns,chunk.map(row=>{
   if(!statuses)return '<tr><td>'+esc(row[0])+'</td><td><b>'+esc(row[1])+'</b></td></tr>';
   const {term,status,reason}=row;
   const x=termData(term),cash=v=>money(v,report.campaign.currency);
   const detail=termReview&&x.variants?.some(q=>q!==term)?'<div class="meta">'+esc(x.variants.join(' · '))+'</div>':'';
   const metrics=termReview?[n(x.clicks),n(x.orders),cash(x.spend),...(sub==='harvest'?[cash(x.cpa),pct(x.acos)]:[])].map(value=>'<td>'+value+'</td>').join(''):'';
   const state=termReview?'<span class="badge '+(status==='selected'?'ok':['blocked','covered'].includes(status)?'warn':'')+'">'+esc(label(status))+'</span>':esc(label(status));
   const design=sub==='tests'&&status!=='selected'&&row.designReason?'<div class="meta">初选依据 · '+esc(row.designReason)+'</div>':'';
   return '<tr><td><b>'+esc(term)+'</b>'+detail+'</td><td>'+state+'</td>'+metrics+'<td class="reason">'+esc(reason)+design+'</td></tr>'
 }).join(''),'resultRows')):empty('未找到匹配的复核记录')
}
// One versioned guide powers the full rules page and each current report tab.
const previousGuide = [
 ['base','整体基准','以所选活动的有效搜索词明细为准，先合计再算比率。',[
   ['统计范围','按店铺和活动 ID 获取所选日期内的全部广告组及投放对象。默认近 30 天，实际日期以报告为准。首页只列符合配置前缀的组合。'],
   ['样本处理','排除带否定标记的行。未标记的 ASIN 计入整体，不参与文字词根与选词。保留活动、原始明细、有效样本各自的合计，不分摊差额。'],
   ['计算方法','CPA = 花费 ÷ 订单，ACoS = 花费 ÷ 销售额，CVR = 订单 ÷ 点击。分母为零时不计算比率。'],
   ['综合判断','每个活动独立比较。主看 CPA，再参考 ACoS、转化和成交分布。多变体商品可能因低客单价出现较高 ACoS，不能单凭这一项否定。']
 ]],
 ['phrase','词组否定','汇总含同一连续词根的全部流量，检查整体低效和误伤风险。',[
   ['统计范围','按原词序匹配完整词段，统计覆盖词数、点击、花费、销售额和订单，同时纳入出单与未出单流量。'],
   ['综合判断','样本充分且整体明显低效时，有订单的词根也可否定。对照更具体的低效词、其他拟否范围及扣除重叠后的成交和成本。没有固定的 CPA 倍数或最低覆盖数。'],
   ['当前限制','同一个词已有覆盖全活动的精准否定时，本版也会排除同词面的词组否定建议。已有词组覆盖的词、互相覆盖的拟否词组，以及与拟否范围冲突的正向建议不能同时列入。'],
   ['影响范围','按完整搜索词去重计算历史覆盖。先看受影响的成交词及订单，历史花费不能直接当作未来节省。']
 ]],
 ['exact','精准否定','仅评估合并后零订单的完整搜索词。',[
   ['必要条件','完整搜索词本期订单为 0。已有否定或本次词组建议覆盖的完整词不再单列。'],
   ['综合判断','结合活动 CPA、实际花费和点击基数判断证据是否充分。原案例参考 15 美元和约 20 次点击，优先看超过 20 次点击的词。这两项是案例参考值。'],
   ['适用范围','仅针对该完整词。一个具体词无成交时，仍须单独判断含该词的长尾和所属词根。']
 ]],
 ['harvest','优质词收割','以合并后的完整搜索词为单位，三项数值条件需同时满足。',[
   ['必要条件','点击 > 20 次，订单 ≥ 2 单，花费 ≥ 20 美元。非美元站点按本期汇率折算，缺少有效汇率时不能确认收割资格。'],
   ['综合判断','达到门槛后仍需比较该词 CPA 与活动基准，参考 ACoS、转化率和成交情况。词根总订单不能替代这个完整词的订单。'],
   ['匹配方式','优先精准，其次词组。与数据型拓词重合时仅投放一次。'],
   ['月度 ABA','数值越小，搜索频率相对越高。月榜只作热度参考，缺失不降级，也不能据此推断商品自然排名或广告位。']
 ]],
 ['roots','词根词频','同一完整搜索词对每个词根只贡献一次，不同词根的汇总可以重叠。',[
   ['提取方式','从有效文字搜索词中提取产品、场景、功能、卖点、风格、人群、材质、花型、颜色与尺寸等。多词属性保留内部词序，如 non slip。'],
   ['展示范围','后台按连续词段计算，网页和 Excel 只展示已分类且未标作连接词的条目。只出现一次也可展示，无需达到 3 单。属性共现不代表可以投放。'],
   ['指标含义','覆盖数是命中词根的不同合并搜索词数。各词根不可相加还原活动总数，也不能当成新组合的搜索量。'],
   ['核心词选择','Codex 比较真实买家用词及覆盖数、点击、订单和 CPA，选择本次核心产品词。两类拓词共用该词，不预设固定产品名。']
 ]],
 ['expand','数据型拓词','一个有效属性词根加本期核心产品词，展示的是属性词根的实际数据。',[
   ['必要条件','属性词根至少 3 单，且与核心产品词不同。多词属性作为一个整体。'],
   ['综合判断','用该属性的全量 CPA 和实际成交分布判断是否适合拓展。核对单次点击多单、混合意图以及商品适用性。产品词中的片段如果有独立属性含义，也可选用。'],
   ['优先顺序','数据充分的优先，样本小的可作补充。证据不足时可以跳过，不强求数量。'],
   ['匹配方式','词组优先，其次精准，最后广泛。与收割词重合时保留来源说明，复制新增词表时跳过该词。']
 ]],
 ['tests','人造组合测试','枚举 2 个或 3 个不同属性的排列，再加同一个核心产品词。',[
   ['候选来源','单属性拓词及另外选出的组合属性共同参与排列。每个属性至少 3 单，CPA 合理。多词属性不拆分，核心词置于末尾。'],
   ['程序复核','按完整词区分词序。相同组合、已有推荐、否定覆盖及原始报告已出现的完整词不再作为新词推荐。'],
   ['综合判断','Codex 逐条检查其余词序的自然度、含义和商品适用性。不同顺序都自然时均可保留。涉及未确认的颜色、尺寸或风格时注明条件。'],
   ['匹配方式','词组优先，精准补充，不建议广泛。按来源数据安排批次。新词没有独立实绩，可展开“全部词序复核”查看每个排列的去留理由。']
 ]],
 ['terms','合并搜索词','先统一词形和等价尺寸写法，再按完整词序汇总。',[
   ['归一处理','合并大小写、空格、确认的单复数及常见等价尺寸写法，例如 rugs 与 rug、5 by 7 与 5x7。未知复数结合本期语境核对，歧义保留。'],
   ['统计范围','只统计未标记否定的文字行。相同完整词在不同广告组或投放条件下的有效记录合计。词序不同的表达分开，如 rug 5x7 和 5x7 rug。'],
   ['如何核对','在词根词频页展开“合并词形”，或在原始明细中搜索合并词，核对原始拼写和明细指标。']
 ]],
 ['raw','原始明细','保留各广告组的原始搜索词、合并词和否定标记，便于追溯。',[
   ['数据来源','广告组合和活动目录优先读取 PostgreSQL，搜索词按活动 ID 从领星逐页读取。不按投放词、买家词或匹配方式预先筛选。'],
   ['核对方式','同一买家词可以有多条独立记录。已否定行仍可在本页查找。先核对统计周期、广告组与标记，再对照有效样本。'],
   ['导出范围','导出明细为原始记录 CSV。导出 Excel 包含整体基准、两类否定、优质词收割、词根词频、数据型拓词和人造组合测试七张表。']
 ]],
 ['operation','否定操作','生成报告、预览和复制都不会提交广告变更。',[
   ['预览范围','仅支持推荐清单中的词。预览活动、匹配方式、覆盖词和可能影响的历史成交。'],
   ['执行条件','写入开启后，仅支持已启用、已同步入库的 SP 活动。必须使用当前版本、一小时内生成、截至昨天的该活动最新报告。历史明细复算不支持写入。'],
   ['操作确认','执行时重新检查活动与推荐项。只读模式仅可预览和复制，不能提交。']
 ]]
];
const updatedGuides={
 harvest:['harvest','优质词收割','按合并后的完整搜索词评估成交表现，再核对否定冲突。',[
   ['必要条件','点击 > 20 次，订单 ≥ 2 单，花费 ≥ 20 美元，三项须同时满足。非美元站点按本期汇率折算，缺少有效汇率时无法确认花费门槛。'],
   ['综合判断','比较完整词的实际 CPA 和活动基准，结合 ACoS、转化率及成交情况判断获客成本是否合理。不能借用包含这个词的其他搜索词实绩。'],
   ['收割复核','查看有成交的完整词及其去留理由。否定冲突的词保留有效实绩，不进入正式收割清单。复制词表只复制当前筛选的正式建议。'],
   ['匹配方式','精准优先，词组补充。与数据型拓词重合时仅建一次投放。'],
   ['月度 ABA','仅辅助了解搜索热度，数值越小代表搜索频率相对越高。缺失时不降级，也不能据此推断商品自然排名或广告位。']
 ]],
 roots:['roots','词根词频','重点词根用于运营判断，全部词段可查明细。两种视图采用同一统计口径。',[
   ['统计范围','从有效买家搜索词中提取产品、场景、功能、卖点、风格、人群、材质、花型、颜色、尺寸等。多词属性如 non slip 保留完整词序。'],
   ['重点词根','结合词义、实际流量和成交表现，保留有分析价值的词根及投放、否定依据。零单或只出现一次的词也可保留。Excel 的词根词频表与此视图一致。'],
   ['全部词段','可搜索连续词段，包括单词、短语及片段。词段出现或属性相邻不代表适合投放。'],
   ['指标含义','每个合并后的完整搜索词对同一根只计一次，出单和未出单流量一起统计。不同根覆盖范围可以重叠，不能加总，也不能推断新组合的搜索量。'],
   ['核心产品词','根据实际买家用词、覆盖词数、点击、订单和 CPA 选择。两类拓词共用本次核心词。']
 ]],
 tests:['tests','人造组合测试','先选择有测试价值的属性组，再逐条检查各组的自然词序。',[
   ['选择属性','Codex 从本期真实搜索词中判断哪些高频有效属性适合组合。每个属性至少 3 单、CPA 合理。单独拓词和组合属性分别判断，完整多词属性不拆分。'],
   ['自由组合','结合成交表现、商品属性和搜索意图，选择值得测试的 2 个或 3 个不同属性组成一组，再加核心产品词。无需在同一条搜索词中共同出现，不按样例数量截断。'],
   ['词序复核','程序展开入选属性组的全部排列。重复、已有完整词、已有推荐或否定覆盖的组合不再作为新词推荐。Codex 逐条核对其余表达，保留符合商品且自然的不同词序，排除无意义或相互矛盾的组合。'],
   ['批次与投放','数据充分的优先主推，较小样本作补充。需核实的组合先确认适用条件。词组优先，精准补充，不建议广泛。来源词根的表现不能当作新词实绩。']
 ]]
};
const guideV5=previousGuide.map(item=>updatedGuides[item[0]]||item);
const guide6={
 roots:['roots','词根词频','按实际买家搜索统计有独立含义的词根，不设曝光、点击、覆盖或成交门槛。',[
   ['识别范围','产品、场景、功能、卖点、风格、颜色、花型、尺寸、人群、材质等均可统计。多词表达保持完整。未成交或只出现一次也计入。'],
   ['怎样汇总','单复数及等价尺寸合并。覆盖数按不同完整搜索词计数。每个完整词对同一根只贡献一次，汇总出单和未出单流量，再计算 CPA、ACoS 与 CVR。各行可能重叠。'],
   ['原表写法','标点和连字符作为词根边界，避免漏计。按原表，non slip 同时含连写 nonslip，另列的连写数据不能再相加。此处理不扩张实际否定范围。'],
   ['查看范围','表内为已识别的独立词根。不会再按业绩精选、机械拼接词根或因否定建议强制加行。点击「检索全部词段」可查统计明细。']
 ]],
 harvest:['harvest','优质词收割','合并后按完整词的实际表现收割，否定冲突只提示。',[
   ['原文条件','点击超过 20 次、至少 2 单、花费至少 20 美元。其他币种按期间汇率折算。活动之间独立判断。'],
   ['判断依据','对比实际 CPA 与本活动基准，结合转化、成交、ACoS 判断。没有额外 CPA 倍数、ACoS 上限或独立成交次数要求。不能借用其他查询或词根表现。'],
   ['冲突提示','已标记的否定行排除在基准外。其他有效行照实合并。即使已否定或拟否定与合格词冲突，仍保留收割和复制。提示用于投放前核对，拟否定尚未执行。'],
   ['匹配建议','精准优先，词组扩展。和数据型拓词重合时不重复建词。ABA 只作搜索热度参考。']
 ]],
 tests:['tests','人造组合测试','先按本期表现选有效属性，再自由组合并逐序核对核心词。',[
   ['属性依据','使用本期高频有效属性，至少 3 单且 CPA 合理。多词属性整体参与。数据量大优先，较小数据可补充。没有同搜或标题命中要求。'],
   ['核心产品词','根据实际覆盖、点击、订单、CPA 和需求选择适用的核心词，允许多种产品表达。逐组判断合适的核心及词序。'],
   ['组合与复核','程序展开所选有效属性的全部双属性和三属性排列。结合自然度、实际含义和商品适用性逐一判断，保留自然变序。三属性须有具体测试价值。已见完整词按实际表现处理，相同目标只列一次。'],
   ['测试建议','第一批与补充批次。词组优先，精准补充，不建议广泛。需确认的商品条件和否定冲突写进组合逻辑，拟否定不当作生效。属性业绩不代表新词实绩。']
 ]]
};
const guideV6=guideV5.map(item=>{
 if(guide6[item[0]])return guide6[item[0]];
 const details=item[3].map(([label,value])=>{
   if(item[0]==='phrase'&&label==='当前限制')return ['作用范围','避免重复建议否定。投放词与已有或拟加否定相冲突时单独提示，投放前核对。'];
   if(item[0]==='raw'&&label==='导出范围')return [label,'明细导出原始记录。Excel 按原表的七个模块、表头与顺序输出。'];
   return [label,value]
 });
 return [item[0],item[1],item[2],details]
});
const guide7={
 roots:['roots','词根词频','基于全量统计，选出能解释本期需求、成交和低效消耗的代表词根。',[
   ['词频口径','先合并单复数及等价尺寸，再按包含该词根的不同完整搜索词数计算覆盖。每个完整词只为同一根贡献一次，包含成交与未成交流量。不同根之间可能重叠。'],
   ['如何选取','结合本期覆盖、点击、花费、订单、转化与 CPA，看买家反复表达的主要需求。高消耗、低效或零单的根也有分析价值。没有统一的覆盖、订单或行数门槛。'],
   ['词根范围','完整保留有意义的多词属性及自然产品表达。标点和连字符用于识别边界。non slip 统计含连写 nonslip，分项不能再相加，否定匹配范围不变。'],
   ['核对明细','点击「检索全部词段」可看未上表的词段和指标。展示词根与组合属性分开判断。']
 ]],
 tests:['tests','人造组合测试','从高频有效属性中挑出值得测试的搭配，双属性为主，三属性补充。',[
   ['选属性','每个属性至少 3 单，CPA 合理。综合覆盖、点击、实际成交来源、买家意图与商品适用性判断。数据量大的优先，较小但有明确需求的方向可以补充，证据不足可以跳过。'],
   ['选核心词','结合本期覆盖、点击、订单、CPA 与商品含义，采用与数据型拓词相同的核心产品词。多词属性作为一个整体。无需历史同搜或标题逐字出现。'],
   ['选组合和词序','直接挑选有测试价值的搭配。双属性正反词序都自然且有意义时均保留，第三个属性能进一步明确需求时再少量补充。没有数量配额，不自动生成所有排列。'],
   ['复核与投放','程序核对本期已有完整查询和重复目标。否定冲突单独提示。第一批优先数据充分的方向，其他适用方向列入补充批次。词组优先、精准补充，不建议广泛。属性表现不代表新词实绩。']
 ]]
};
const guideV7=guideV6.map(item=>guide7[item[0]]||item);
const guide8={
 exact:['exact','精准否定','完整搜索词合并后零订单且花费至少 15 美元，再结合点击样本判断。',[
   ['必要条件','按同一完整词序合并单复数及等价尺寸写法。花费至少 15 美元，订单为零。非美元站点按本期汇率折算，缺少有效汇率时无法核实金额。'],
   ['点击依据','以约 20 次点击为参考，结合本期活动 CPA、花费及点击样本综合判断，优先关注超过 20 次点击的词。'],
   ['否定范围','仅针对该完整搜索词。已否定或已被本次词组否定建议覆盖的搜索词不重复列出。']
 ]],
 roots:['roots','词根词频',guide7.roots[2],[
   ...guide7.roots[3].slice(0,3),
   ['有效属性','从本期词根中选出买家反复使用、至少 3 单且 CPA 合理的高频有效属性。结合实际商品、覆盖、点击和成交来源判断。数据型拓词和人造组合测试共用这些属性。'],
   ['核对明细','点击「检索全部词段」可查看未上表的连续词段和指标。']
 ]],
 expand:['expand','数据型拓词','一个有效属性加本期核心产品词。表中实绩来自属性词根，完整词表现另行核对。',[
   ['属性与核心词','从两类拓词共用的有效属性中选取单个属性。结合实际搜索覆盖、点击、订单、CPA 和商品含义选定同一个核心产品词。完整多词属性保留原词序。'],
   ['商品适用性','核对尺寸、颜色、风格及花型是否与商品相符。相邻需求有成交，也不能据此认定商品具备该属性。尚待核实的条件应在投放前确认。'],
   ['完整词复核','核对生成的完整词及历史表现，去掉明显低效、表达不自然或与商品不符的词。排除低效属性和与已有、本次拟加否定范围冲突的拓词。'],
   ['投放方式','样本充分的优先，较小但有效的方向可补充。词组优先，其次精准，最后广泛。已有收割词可展示属性依据，复制新增词表时自动跳过。']
 ]],
 tests:['tests','人造组合测试','选取两个或三个有效属性，加上与数据型拓词相同的核心产品词。',[
   ['属性来源','共用词根词频中选出的高频有效属性。每个属性至少 3 单、CPA 合理，并符合商品。完整多词属性作为一个整体。'],
   ['组合与词序','选择有明确测试价值的搭配，双属性为主，三属性细化需求。正反词序均自然且有意义时都可保留。不要求历史同搜，不自动生成全部排列，不设数量配额。'],
   ['清洗规则','核对真实商品和否定范围。剔除不自然、相互矛盾、与实物不符或命中否定范围的组合。不使用已判低效的属性。重复目标、已收割词和本期已有完整查询不再列为新词。'],
   ['第一批','数据量较大的优质属性之间组合。'],
   ['第二批','主属性与数据较少但有价值的补充属性组合。'],
   ['第三批','在两个属性基础上，再用第三个属性明确细分需求。'],
   ['条件补充','投放前先确认对应尺寸、颜色、风格等条件。'],
   ['匹配方式','词组优先，精准补充，不建议广泛匹配。属性词根的历史表现不能当作新组合的实绩。']
 ]]
};
const guideV8=guideV7.map(item=>{
 if(guide8[item[0]])return guide8[item[0]];
 if(!['phrase','raw'].includes(item[0]))return item;
 const details=item[3].map(([label,value])=>{
   if(item[0]==='phrase'&&label==='作用范围')return [label,'按实际作用范围核对已有和拟加否定，避免重复建议。两类拓词排除冲突。优质词收割按完整词实绩判断，冲突另行提示。'];
   if(item[0]==='raw'&&label==='导出范围')return [label,'明细导出原始记录。Excel 依次为整体基准、词组否定、精准否定、优质词收割、词根词频、数据型拓词和人造组合测试。'];
   return [label,value]
 });
 return [item[0],item[1],item[2],details]
});
const guide9={
 phrase:['phrase','词组否定','按整根实绩判断低效。表中指标对应否定预览的连续词组匹配范围。',[
   ['整根判断','同一词根的成交和未成交查询一起计算。以整根 CPA 对照活动 CPA，结合实际花费、点击、转化和 ACoS 判断，不设统一门槛。零单时看消耗是否充分。有成交时核对可能误伤的词。'],
   ['否定范围','已有精准否定只覆盖同名完整词，仍可判断是否需要否定包含它的长尾。已有词组覆盖的范围不重复建议。拓词排除否定冲突，优质词收割保留实绩并提示冲突。'],
   ['核对数值','表中按合并后的连续词组估算历史影响，与否定预览一致。词频统计还会识别标点分隔和部分连写。两者有差异时查看判断说明，或在「查看明细」中查全部词段。'],
   ['重叠与风险','选词后再对交叉命中的查询去重，提示影响范围。不会扣除其他拟否项后再筛整根。历史花费不能直接当作未来节省。']
 ]],
 tests:['tests','人造组合测试','用同一批有效属性和核心产品词，逐组复核所有双属性、三属性搭配及其词序。',[
   guide8.tests[3][0],
   ['词序复核','程序列出有效属性的全部双属性和三属性搭配，多词属性保持完整。按组核查各词序，结合购买意图、自然表达和商品适用性判断。不同词序都自然且有意义时均可保留，不要求历史同搜，不限制三属性数量。'],
   ['去重和冲突','已有完整查询、已收割词、重复推荐、命中已有或拟加否定的词不列为新词。剔除不自然、矛盾或与实物不符的搭配。「全部词序复核」可查各词的去留。'],
   ['第一批','两个数据量大的主属性组合。'],
   ['第二批','主属性与补充属性搭配，或两个有测试价值的补充属性搭配。'],
   ['第三批','三个有效属性组合，检验更具体的购买需求。'],
   ['条件补充','商品标题、活动名等线索不一致或实物条件待确认时，先核实对应变体的尺寸、颜色、风格等信息。'],
   ['匹配方式','词组优先，精准补充，不建议广泛。来源属性的历史实绩不能替代新词表现。']
 ]]
};
const guideV9=guideV8.map(item=>guide9[item[0]]||item);
const guide10Details={
 base:['多条否定命中','同一条原始记录命中多条已有否定时，分别保留每条否定的匹配方式和活动或广告组范围。该记录只从有效样本中排除一次。'],
 terms:['尺寸写法','合并 ft、feet 等表示英尺的等价写法。英尺和英寸混写时，按明确标出的单位核对尺寸。保留尺寸方向和原有词序。'],
 phrase:['无连续匹配','整根有统计数据，但连续词组预览未覆盖任何搜索词时，只保留复核说明，不列入词组否定建议。'],
 exact:['精否复核','对未被已有否定覆盖、零订单且花费达到 15 美元或等值本币的每个完整词，逐一给出结论和理由。约 20 次点击仅作参考。拟加词组已覆盖的词在复核中单独标明，不重复列入精准否定清单。']
};
const originalV10Guide=guideV9.map(item=>{
 const extra=guide10Details[item[0]];
 return extra?[item[0],item[1],item[2],[...item[3],extra]]:item
});
// Current rules are shared by the guide and new report tabs. Keep earlier editions intact.
function guideFor(rules){
 return [
 ['base','整体基准','先汇总本次活动的有效数据，再算每单广告成本（CPA）。',[
   ['分析范围','默认截至昨天的近 30 个完整自然日。使用所选活动下全部广告组、全部投放的买家搜索词，以报告所列周期为准。'],
   ['有效样本','排除带否定标记的行。未否定的 ASIN 计入活动总量，文字分析仅使用有效文本。打开「查看明细」可核对日报、活动、搜索词报告与有效样本。'],
   ['多重否定','同一行命中多条否定时，保留每条否定的词面、匹配方式和活动或广告组范围，原行只扣一次。同时命中词组和精准时，汇总计入词组。'],
   ['计算方法','CPA = 花费 ÷ 订单，ACoS = 花费 ÷ 广告销售额，CVR = 订单 ÷ 点击。各项先求和，分母为零时不计算比率。'],
   ['判断依据','每个活动单独建立基准。先比较 CPA，再结合点击、花费、转化率和 ACoS。低客单价变体可能拉高 ACoS，仅凭这一项不足以否定。']
 ]],
 ['phrase','词组否定','先看整个词根的获客成本，再核对实际可能拦截的成交词。',[
   ['整根判断','逐一评估全部词根，合并同根下的成交和未成交搜索词。数据量大时分批评估，各批都与同一活动基准比较。'],
   ['判断依据','零单时看点击和花费是否充分。有成交时看整根 CPA 是否明显偏高，ACoS 辅助判断。词组否定不设固定点击数、花费或 CPA 倍数。'],
   ['覆盖范围','已有精准否定仅拦截同名完整词。词组否定按连续词组估算覆盖，已有词组覆盖的范围不再推荐。广告组级否定按所属组核对。'],
   ['数值差异','词组表展示整根实绩，计入标点分隔和部分连写。执行预览另按连续词组估算，合计影响按完整词去重。'],
   ['独立判断','长短词组按各自完整表现判断，互相包含不删词。连续预览无命中时保留整根判断，不计入预计影响。'],
   ['成交风险','整根判断后再对交叉命中的查询去重。执行前核对可能受影响的成交词，历史花费不能当作预计节省金额。']
 ]],
 ['exact','精准否定','只复核零订单、累计花费至少 '+rules.exactSpend+' 美元且未被已有否定覆盖的完整搜索词。',[
   ['点击参考','约 20 次点击用来判断样本是否充分。结合活动 CPA 和该词实际消耗判断，点击次数没有硬性下限。'],
   ['金额换算','按 '+rules.exactSpend+' 美元或本期汇率折算的等值本币复核零订单完整词。缺少有效汇率时，暂不能核实金额门槛。'],
   ['精否复核','每个达标词都要说明入选或未入选的理由。若拟加词组已覆盖，在「精否复核」中单列去重原因，不重复加入正式清单。'],
   ['否定边界','仅针对该完整词序。例如 rug 5x7 零单时，5x7 rug 仍按自身实绩判断。']
 ]],
 ['harvest','优质词收割','三项样本条件同时达标后，逐词判断是否适合单独投放。',[
   ['统计单位','按买家输入的完整搜索词统计，不限单词数量。合并单复数和同一词序的等价尺寸，保留不同词序。'],
   ['合并示例','round rug 和 round rugs 合并。washable round rug 单独计算。查看包含 round rug 的所有搜索词的合计表现，请到「词根词频」。'],
   ['样本条件','点击超过 '+rules.harvestClicks+' 次、订单至少 '+rules.harvestOrders+' 单、历史花费至少 '+rules.harvestSpend+' 美元。非美元报告按本期汇率折算，缺少汇率时无法确认资格。'],
   ['收割复核','以本期活动 CPA 为基准，结合完整词的转化率、订单和 ACoS 判断。可在「收割复核」查看每个成交词的去留理由。'],
   ['冲突提示','已标记否定的原行先排除。其他有效记录合并后若与已有或拟加否定冲突，保留合格词及提示。复制仍包含这些词，投放前须核对范围。'],
   ['匹配建议','优先精准匹配，其次词组匹配。与数据型拓词重合的目标只建一次。'],
   ['月度 ABA','数值越小，搜索频率相对越高。仅辅助了解热度，缺失不降级。不能据此推断商品自然排名或广告位。']
 ]],
 ['roots','词根词频','覆盖数表示包含该词根的不同合并搜索词数，每个完整词对同一词根只计一次。',[
   ['提取词根','统计产品词、尺寸、场景、功能、卖点、风格、颜色等。保留 non slip、living room 等完整短语。'],
   ['重叠统计','同一个搜索词可贡献给多个词根。non slip 可覆盖 non-slip 和 nonslip，连写还可单列。各根数据不能相加，词频也不等于市场搜索量。'],
   ['展示范围','表内列出能解释本期主要需求与效率的代表词根。零单或低效词根也可展示。点击「检索全部词段」核对表外数据。'],
   ['拓词条件','用于拓词的属性至少 '+rules.attributeOrders+' 单且 CPA 合理，还要看搜索覆盖、点击、转化、实际成交来源与商品适用性。排除已选低效根及明确不符的属性。']
 ]],
 ['expand','数据型拓词','一个有效属性加核心产品词。表内点击、订单和 CPA 来自属性词根。',[
   ['核心产品词','结合本期买家用词、覆盖数、点击、订单和 CPA 选择，例如 rug 或 runner rug。两种拓词共用同一核心词和同一批有效属性。'],
   ['补选核心词','已有有效属性但缺少核心词时，再结合商品标题、买家用词和成交数据补选。仍无法确认时，在报告中说明原因。'],
   ['独立属性','属性需至少 '+rules.attributeOrders+' 单且 CPA 合理。多词属性作为一个整体。例如 non slip 加 runner rug 得到 non slip runner rug。优先考虑数据充分的属性，样本小但高效的可作补充。'],
   ['完整词复核','核对历史表现、表达及实物，排除明确低效、语义冲突、与实物不符或被已有及拟加否定覆盖的目标。'],
   ['匹配与复制','优先词组，其次精准，最后广泛。已收割词可保留来源说明，复制新增词表时自动跳过。']
 ]],
 ['tests','人造组合测试','先设计双属性组合，再判断第三个属性能否带来值得单独测试的购买需求。',[
   ['双属性初选','沿用数据型拓词的有效属性与核心产品词，每个属性至少 '+rules.attributeOrders+' 单且 CPA 合理。主属性优先，再选有价值的补充搭配。无需属性曾同时出现。多词属性内部不换序，正反词序都自然且有购买意义时均可提议。'],
   ['三属性补充','结合双属性初选和全期数据，说明第三个属性增加了什么测试价值。仅在依据充分时少量补充，否则跳过。不展开所有排列，不设固定条数或比例。'],
   ['初选词序复核','只检查两轮实际提议的完整词序。排除本期已有查询、已有或拟加否定覆盖的词、收割与单属性拓词目标及重复项。可检索初选依据和去留理由。'],
   ['正式清单','只展示复核后保留的新词。初选数包含后续淘汰和重复的词序。正式清单按批次或关键词筛选后再复制，复核面板的筛选不会改变复制范围。'],
   ['第一批','两个数据充分的主属性搭配。'],
   ['第二批','主属性配补充属性，或两个有测试价值的补充属性搭配。'],
   ['第三批','三个有效属性共同表达更具体的购买需求。'],
   ['条件补充','尺寸、颜色、风格等仍需核实时，优先归入此批。投放前先确认实物和对应变体。'],
   ['匹配建议','优先词组匹配，精准匹配作补充，不建议广泛匹配。来源属性的实绩只能解释选词依据，新词仍需测试。']
 ]],
 ['terms','合并搜索词','统一等价词形和尺寸写法，保留尺寸方向与完整词序。',[
   ['词形合并','合并大小写、空格、同义的单复数。保留有歧义的词形和品牌。点击「词根词频」中的「合并词形」可核对。'],
   ['等价尺寸','5 ft x 7 ft、5 feet by 7 feet、60" x 84" 可统一为 5x7。无单位的 24x60 保留原值。英寸不能精确换为有限小数英尺时保留英寸。'],
   ['汇总范围','相同完整词在不同广告组或投放条件下的有效记录合并计算。5x7 rug 与 rug 5x7 分开统计。原词可在「原始明细」中追溯。']
 ]],
 ['raw','原始明细','按活动取齐所选周期内各广告组的买家搜索词，保留原始词面和否定标记。',[
   ['核对来源','活动目录优先读取数据库，搜索词从领星逐页读取。核对报告日期、活动、广告组和投放对象。'],
   ['查找否定','一条记录可按任一命中的否定类型筛选，原行只显示一次。导出明细 CSV 保留全部原始行和否定关系。'],
   ['Excel 导出','按目录中七张工作表的顺序导出。已有否定与核心产品词的选择依据可在「整体基准」查看。']
 ]],
 ['operation','否定操作与局域网权限','生成报告、预览和复制都不会提交广告变更。',[
   ...originalV10Guide.find(item=>item[0]==='operation')[3],
   ['局域网访问','在部署电脑打开「局域网」面板取得地址和固定访问码。只有手动更换时原码才失效。登录后可查看规则与报告、导出词表、预览否定范围。局域网不能提交否定或核验回执。'],
   ['远程分析','部署电脑开启远程分析后，所有已登录用户都能在广告活动中点击「搜索词分析」，也能在报告中点击「重新分析」。分析共用部署电脑的 Codex 额度。重启或换码后需要重新登录，分析权限保持不变。']
 ]]
 ];
}
function guideBody(item){
 return '<dl class="guideBody">'+item[3].map(([label,value])=>'<div><dt>'+esc(label)+'</dt><dd>'+esc(value)+'</dd></div>').join('')+'</dl>'
}
function guidePanel(key,r){
 if(statisticsOnly(r))return '';
 if(!hasConflictReview(r)&&!v5Report(r)&&r.policy!=='dialogue-codex-v4')return '';
 const item=(archivedCombinations(r)?originalV10Guide:isCurrent(r)?guideFor(analysisRules(r.plan.rules)):v9Report(r)?guideV9:v8Report(r)?guideV8:v7Report(r)?guideV7:v6Report(r)?guideV6:v5Report(r)?guideV5:previousGuide).find(x=>x[0]===key);
 if(!item)return '';
 if(key==='phrase'&&isCurrent(r)&&!archivedCombinations(r)&&!r.plan.review?.rootReview)
   return '<div class="explanation"><a href="#rules/phrase">查看当前词组否定规则 '+ico('right',14)+'</a></div>';
 const review=r.plan.review||{};
 const rows=hasFocusReview(r)&&key==='roots'?[['本期取舍',review.focusSummary]]:
   hasFocusReview(r)&&key==='tests'?[['本期核心词',r.plan.coreReason],['本期组合',review.groupSummary],...Object.entries(review.attributeReasons||{})]:[];
 if(hasV9Review(r)&&key==='tests'&&Array.isArray(review.orderReview)){
   if(pairsFirst(r)){
     rows.unshift(['初选与复核','初选 '+n(review.orderReview.length)+' 条词序，复核后保留 '+n(r.plan.tests.length)+' 个新词。'],
                  ['双属性取舍',review.pairSummary],['三属性取舍',review.tripleSummary]);
   }else rows.unshift(['本期复核',n(review.orderReview.length)+' 条词序，建议测试 '+n(r.plan.tests.length)+' 个新词。']);
 }
 if(hasFourBatches(r)&&key==='expand'){
   rows.push(['本期核心词',r.plan.coreReason]);
   for(const row of review.expansionReview||[])if(row.status==='excluded')rows.push(['未选 · '+row.term,row.reason]);
 }
 const detail=rows.filter(([k,v])=>v);
 const threshold=key==='harvest'?r.plan.minHarvestSpend:hasFourBatches(r)&&key==='exact'?r.plan.minSpend:null;
 const summary=threshold?'本期花费门槛 '+money(threshold,r.campaign.currency):esc(item[2]);
 return '<details class="explanation guideInline" data-guide="'+key+'"><summary>'+ico('book',16)+'<b>'+esc(item[1])+'规则</b><span>'+summary+'</span>'+ico('down',15)+'</summary>'+guideBody(item)+(detail.length?guideBody([null,null,null,detail]):'')+'<a href="#rules/'+key+'">'+(oldRules(r)?'查看当前版本规则':'查看全部规则')+' '+ico('right',14)+'</a></details>'
}
// The overview links to the same definitions as the report tabs.
function guideOverview(rules){
 const gates=[
  ['phrase','词组否定','同一词根','比较整根 CPA 与活动基准','综合点击、花费和成交风险判断，重叠词根按各自实绩复核。'],
  ['exact','精准否定','完整搜索词','零订单，花费 ≥ '+rules.exactSpend+' 美元','约 20 次点击只作参考。达标逐词复核，拟加词组覆盖的词不重复列入。'],
  ['harvest','优质词收割','完整搜索词','点击 > '+rules.harvestClicks+'，订单 ≥ '+rules.harvestOrders+'，花费 ≥ '+rules.harvestSpend+' 美元','不限单词数量。三项同时满足后，再与活动 CPA 比较。'],
  ['expand','数据型拓词','单个属性','属性 ≥ '+rules.attributeOrders+' 单且 CPA 合理','结合覆盖与商品适用性选属性，加核心产品词后再查完整词实绩。'],
  ['tests','人造组合测试','多个属性','沿用已筛选的有效属性','先选双属性，有充分依据再补三属性。逐词核查后只列可测试的新词。']
 ];
 return `<section class="panel guideItem ruleOverview" id="guide-overview" aria-labelledby="thresholdTitle">
 <h2 id="thresholdTitle">筛选速查</h2>
 <p>按活动汇总有效搜索词，以每单广告成本（CPA）为主，结合 ACoS 和转化率判断。金额按本期汇率折算为等值本币。</p>
 <div class="ruleTable"><table aria-label="分析模块的筛选与复核条件">
 <thead><tr><th scope="col">模块</th><th scope="col">统计单位</th><th scope="col">筛选依据</th><th scope="col">如何复核</th></tr></thead>
 <tbody>${gates.map(([id,title,unit,condition,decision])=>`<tr><th scope="row"><a href="#rules/${id}">${esc(title)}${ico('right',13)}</a></th><td data-field="统计单位">${esc(unit)}</td><td data-field="筛选依据">${esc(condition)}</td><td data-field="如何复核">${esc(decision)}</td></tr>`).join('')}</tbody>
 </table></div>
 <p><a href="#rules/changelog">查看更新日志 ${ico('right',14)}</a></p>
 </section>`
}
function guideChangelog(){
 const releases=[
  ['2026-12-31','分析规则版本',[
   ['overview','筛选门槛','筛选速查与各模块说明同步展示生效门槛。新提交的分析使用当前版本，历史报告和排队中的分析保留原版本。']
  ]],
  ['2026-12-31','词组否定、精准否定与优质词收割',[
   ['phrase','全量评估词根','所有词根都按本期完整数据判断。长短词组可同时入选，缺少评审说明时补上实绩。'],
   ['phrase','分开看实绩和影响','新报告和 Excel 展示整根实绩。否定预览按连续匹配去重，无命中时仍保留整根建议。'],
   ['exact','精准否定','零单且花费达到 15 美元的完整词逐一复核。约 20 次点击仅供参考。结论明确但缺少说明时补上实绩。'],
   ['harvest','优质词收割','统一按完整搜索词复核，不限单词数量。点击超过 20 次、订单至少 2 单、花费至少 20 美元的条件保持不变。'],
   ['expand','补选核心词','有有效属性但缺少核心词时，结合商品和搜索数据补选，供两类拓词共用。'],
   ['roots','词根分类','自动补全缺失分类。部分评审未完成时，保留其他模块已有的结果。']
  ]],
  ['2026-12-30','局域网分析与多人使用',[
   ['operation','远程分析','同事登录后可按权限使用部署电脑上的 Codex CLI，浏览器端无需安装分析工具。'],
   ['operation','并发任务','区分各任务的分析日期和排队状态，减少并行评审遇到短期限流时的中断。']
  ]]
 ];
 return `<section class="panel guideItem" id="guide-changelog">
 <div class="ruleSectionHead"><h2>更新日志</h2><a class="ruleReturn" href="#rules">返回分析规则</a></div>
 <p>新规则用于新建和重新分析的报告。已保存的报告保留原数据和结论。点击下方条目可查看当前规则。</p>
 ${releases.map(([date,title,items])=>`<div class="ruleVersions"><h3><time datetime="${date}">${date}</time> · ${esc(title)}</h3>
 <div class="ruleChanges">${items.map(([id,label,detail])=>`<a href="#rules/${id}"><b>${esc(label)}${ico('right',13)}</b><span>${esc(detail)}</span></a>`).join('')}</div></div>`).join('')}
 </section>`
}
function showRules(key,refreshOnly=false){
 const current=cfg.policy===guidePolicy&&pairsFirst(cfg);
 const rules=analysisRules(cfg.rules),ruleGuide=guideFor(rules);
 const active=key==='changelog'||ruleGuide.some(x=>x[0]===key)?key:'overview';
 const groups=[['报告工作表',['base','phrase','exact','harvest','roots','expand','tests']],['明细与操作',['terms','raw','operation']]];
 const link=(id,title,number='')=>`<a href="#rules/${id}"${id===active?' aria-current="location"':''}>${number?'<span aria-hidden="true">'+number+'</span>':''}${esc(title)}</a>`;
 const links=link('overview','筛选速查')+link('changelog','更新日志')+groups.map(([group,ids],section)=>'<div><h3>'+group+'</h3>'+ids.map((id,i)=>{
   const item=ruleGuide.find(x=>x[0]===id);
   return link(id,item[1],section?'':String(i+1).padStart(2,'0'))
 }).join('')+'</div>').join('');
 const list=ruleGuide.map(([id,title,summary,details],i)=>{
   const number=i<groups[0][1].length?String(i+1).padStart(2,'0'):'';
   return `<article class="panel guideItem" id="guide-${id}">
    <div class="ruleSectionHead"><h2>${number?'<span class="ruleNumber">'+number+'</span>':ico('book',18)}${esc(title)}</h2><a href="#rules" class="ruleReturn">返回目录</a></div>
    <p>${esc(summary)}</p>${guideBody([id,title,summary,details])}</article>`
 }).join('');
 const edition='V10 · '+ruleLabel(cfg)+' · 双属性优先';
 const sections=active==='changelog'?guideChangelog():guideOverview(rules)+list;
 if(refreshOnly){
   $('.ruleEdition').textContent=edition;
   $('.guideMenu').innerHTML=links;
   $('.guideList').innerHTML=sections;
   return
 }
 const sidebar=cfg.canManageRules?`<button type="button" class="rdLauncher" data-do="ruleDesk" aria-controls="ruleDeskMount" aria-expanded="false">${ico('spark',18)}规则助手</button>
   <div class="rdShade" data-do="ruleDesk" hidden></div>
   <aside id="ruleDeskMount" aria-label="规则助手" hidden></aside>`:'';
 main.innerHTML=heading('分析规则 <span class="ruleEdition">'+edition+'</span>','程序核算指标，Codex 结合本期数据复核。已取得明细但模型复核未完成时，报告标注「仅统计」，不提供操作建议。历史报告保留当时的规则和结论。',btn('home','返回广告组合','back'))+
   (!current?note('服务版本与本页不同。请在报告内查看生成时使用的规则。',true):'')+
   '<div class="rulesWorkspace"><div class="guideLayout currentGuide"><aside class="panel guideMenu" aria-label="按模块查看规则">'+links+'</aside><div class="guideList">'+sections+'</div></div>'+sidebar+'</div>';
 if(key===active)$('#guide-'+active).scrollIntoView({block:'start'})
}

let workbookSheets,analysisRules,sheetList=[];
function currentSheet(){return sheetList.find(item=>item.key===sub)}
function showResult(){
 const r=report,item=currentSheet(),only=statisticsOnly(r);
 $('#tabs').innerHTML=switcher(sheetList.map(x=>[x.key,x.name,x.key==='base'||(only&&x.key!=='roots')?null:n(x.rows.length)]),sub,'tab','tabs');
 const review=auditInfo(r);
 const controls=[
  !only&&sub==='tests'&&(hasConflictReview(r)||v5Report(r))?batchMenu(r):'',
  search('subQ','搜索本表',subQ),
  review?btn('review',review.title,'info','sm'):'',
  sub==='roots'?btn('evidence','检索全部词段','search','sm','roots'):'',
  !only&&r.counts[sub]?btn('copyList','复制词表','copy','sm'):''
 ].join('');
 $('#results').innerHTML=guidePanel(sub,r)+
   (sub==='phrase'&&hasV9Review(r)&&item.rows.length?note(r.plan.review?.rootReview?'表中按整根统计。长短词组独立判断，覆盖可能重叠。连续匹配的影响范围见预览。':'此历史报告的表格按连续匹配统计，与否定预览一致。重新分析可查看整根实绩。'):'')+
   '<div class="resultTop"><strong>'+esc(item.name)+'</strong><div class="actions reportFilters">'+controls+'</div></div><div id="resultTable"></div>';
 resultTable()
}
function openReview(){
 const info=auditInfo(report);
 if(!info)return;
 modal(info.title,auditPanel(report));
 $('#auditPanel').open=true;
 auditTable()
}
function rootCategory(r,q){
 const other=r.plan.review?.detailCategories;
 if(Object.hasOwn(r.plan.categories,q))return r.plan.categories[q];
 return (hasConflictReview(r)||v5Report(r))?(other&&Object.hasOwn(other,q)?other[q]:'连续词段'):'其他'
}
function batchMenu(r){
 const counts=new Map();
 for(const [,batch] of r.plan.tests)counts.set(batch,(counts.get(batch)||0)+1);
 const batches=hasFourBatches(r)?['第一批','第二批','第三批','条件补充']:hasConflictReview(r)?['第一批','补充批次']:['主推','补充','需核实'];
 const options=[...new Set([...batches,...counts.keys()])].map(b=>[b,b+' · '+n(counts.get(b)||0)]);
 return select('testBatch',[['','全部批次 · '+n(r.plan.tests.length)],...options],testBatch,'按测试批次筛选')
}

function visibleItems(){
 const item=currentSheet();
 return item.rows.map((cells,index)=>({cells,index,q:cells[sub==='roots'?1:0]}))
   .filter(({cells,q})=>(sub!=='tests'||!testBatch||cells[4]===testBatch)
      &&matches(subQ,...cells,...(report.stats.terms[q]?.variants||[])))
}
function sheetCell(sheet,row,index,col){
 const v=row[col];
 let type=sheet.formats.findIndex(chars=>chars.includes(String.fromCharCode(65+col)));
 if(sub==='base'&&col===1){
   const excelRow=index+2;
   type=[12,17,18].includes(excelRow)?2:[13,14,15,19].includes(excelRow)?1:typeof v==='number'?0:-1;
 }
 let value=v==null?'n.a.':type===2?pct(v):type===1?money(v,report.campaign.currency):type===0?n(v):esc(v);
 const primary=col===(sub==='roots'?1:0);
 let cl=primary?'mainCell':type>=0?'numeric':'word';
 if(primary)value='<b>'+value+'</b>';
 if(col===0&&['phrase','exact'].includes(sub)){
  const live=cfg.write&&!report.campaign.directory_fallback&&report.campaign.type==='sp'&&!report.snapshot_of&&isCurrent(report)&&!oldRules(report);
  value+='<div class="inlinePreview">'+btn('preview',live?'执行否定':'否定预览','block','sm danger',v)+'</div>';
 }
 if(sub==='tests'&&col===4)value='<span class="badge '+((v==='主推'||v==='第一批')?'ok':(v==='需核实'||v==='条件补充')?'warn':'')+'">'+value+'</span>';
 return '<td class="'+cl+'">'+value+'</td>'
}
function resultTable(){
 const sheet=currentSheet(),items=visibleItems(),t=$('#resultTable');
 const render=chunk=>table(sheet.headers,chunk.map(({cells,index})=>'<tr>'+
     cells.map((v,col)=>sheetCell(sheet,cells,index,col)).join('')+'</tr>').join(''),'resultRows workbook sheet-'+sheet.key);
 if(!items.length){
   t.innerHTML=render([])+empty(subQ||testBatch?'未找到匹配的行':report.plan.empty?.[sheet.name]||(statisticsOnly(report)?sheet.key==='roots'?'本次未识别出可列示的词根，可在明细中查看全部词段。':'模型复核未完成，本次不提供建议。':'本期没有符合条件的记录'));
   return
 }
 t.innerHTML=pages(items,rPage,25,'rpage',render);
 for(const [i,th] of [...t.querySelectorAll('th')].entries())if(sheet.formats.some(chars=>chars.includes(String.fromCharCode(65+i))))th.classList.add('numberHead')
}
// Source records and reconciliation stay available outside the seven report sheets.
let detailScope='raw';
function openEvidence(view='raw'){
 const r=report,a=r.aba,c=r.campaign,t=r.total,z=r.stats.counts,m=x=>money(x,c.currency);
 const excluded=r.rows.filter(x=>x.negative!=='none');
 detailScope=view||'raw';rowFilter='';
 modal('查看明细',`<div id="sourceDialog"><details class="panel explanation"><summary>${ico('info')}<b>整体基准与数据核对</b>${statisticsOnly(r)?statisticsBadge:codexMode(r)?'<span>Codex 综合判断</span>':''}<span>${n(z.raw)} 条原始记录　·　排除 ${excluded.length} 条已否定　·　合并后 ${n(z.normalized)} 个搜索词${r.plan.core?'　·　核心词 '+esc(r.plan.core):''}</span>${ico('down',15)}</summary>
 <div class="content">${c.advertised_asins?.length?note('投放 ASIN　'+esc(c.advertised_asins.join('、'))):''}<div class="muted">报告生成于 ${when(r.time)}　币种 ${esc(c.currency)}　${esc(r.plan.basis)}</div>
 ${table(['统计范围','点击','花费','订单','销售额','CPA','ACOS'],[...(c.sql_total?[['数据库 SP 日报',c.sql_total]]:[]),['广告活动 · '+esc(c.activity_source||'领星'),c],['搜索词报告',r.stats.raw_total],['有效样本',t]].map(([title,o])=>`<tr><td>${title}</td><td>${n(o.clicks)}</td><td>${m(o.spend)}</td><td>${n(o.orders)}</td><td>${m(o.sales)}</td><td>${m(div(o.spend,o.orders))}</td><td>${pct(div(o.spend,o.sales))}</td></tr>`).join(''))}
 <ul>${[...new Set(r.plan.notes.filter(Boolean))].map(s=>`<li>${esc(s)}</li>`).join('')}</ul>${abaNote(a)}</div></details>
  <div class="resultTop"><div class="actions reportFilters">${select('detailScope',[['raw','原始明细'],['terms','合并搜索词'],['roots','全部词段']],detailScope,'选择明细')}
  ${select('negFilter',[['','全部标记'],['none','未否定'],['exact','精准否定'],['phrase','词组否定']],'','否定标记')}
  ${search('detailQ','搜索词面、属性或广告组','')}</div></div><div id="detailRows"></div></div>`);
 detailRows()
}
function negativeEntries(row){
 return Array.isArray(row.negative_entries)?row.negative_entries:[]
}
function matchesNegative(row,filter){
 if(!filter)return true;
 const entries=negativeEntries(row);
 return entries.length?entries.some(entry=>entry.kind===filter):row.negative===filter
}
function negativeLabels(row){
 const entries=negativeEntries(row);
 if(!entries.length)return [row.negative==='none'?'—':recType(row.negative)];
 return entries.map(entry=>{
   const scope=entry.scope==='campaign'?'活动':('广告组'+(entry.group_id?' '+entry.group_id:''));
   const word=entry.raw_term||entry.term;
   return scope+' · '+recType(entry.kind)+(word?' · '+word:'')
 })
}
function detailRows(page=1){
 const r=report,raw=detailScope==='raw',root=detailScope==='roots',query=$('#detailQ').value;
 $('#negFilter').parentNode.hidden=!raw;
 const source=raw?r.rows.map(m=>[m.term,m]):Object.entries(r.stats[detailScope]).sort((a,b)=>b[1].spend-a[1].spend);
 const items=source.filter(([q,m])=>(!raw||matchesNegative(m,rowFilter))&&
    matches(query,q,m.normalized,m.group_name,m.keyword,...(m.variants||[]),root?rootCategory(r,q):'',
      ...(raw&&query.trim()?negativeEntries(m).flatMap(e=>[e.raw_term,e.term,e.group_id]):[])));
 const fields=raw?['买家搜索词','合并词','否定标记','广告组与投放词']:root?['连续词段','分类','覆盖搜索词数']:['合并搜索词','原词面'];
 const header=[...fields,'点击','花费','订单','CPA','ACoS','广告销售额','曝光','直接 / 间接单',...(!raw?['月度 ABA 排名']:[])];
 const cash=x=>money(x,r.campaign.currency);
 $('#detailRows').innerHTML=items.length?pages(items,page,25,'detailPage',part=>table(header,part.map(([q,x])=>{
   const left=raw?[q,x.normalized,negativeLabels(x),[x.group_name||x.group_id,x.keyword,x.match_type].join(' · ')]:
     root?[q,rootCategory(r,q),n(x.coverage)]:[q,(x.variants||[]).join(' · ')];
   const cols=[...left.map(v=>Array.isArray(v)?v.map(esc).join('<br>'):esc(v)),n(x.clicks),cash(x.spend),n(x.orders),cash(div(x.spend,x.orders)),pct(div(x.spend,x.sales)),cash(x.sales),n(x.impressions),
    n(x.direct_orders)+' / '+n(x.indirect_orders),...(!raw?[abaCell(q)]:[])];
   return '<tr>'+cols.map((v,i)=>'<td class="'+(i<left.length?'reason':'')+'">'+v+'</td>').join('')+'</tr>'
 }).join(''),'resultRows')):empty('没有匹配的明细')
}
function phraseScopeNote(r,p){
 if(!hasV9Review(r)||p.kind!=='phrase')return '';
 const all=r.stats.roots[p.term],impact=r.stats.phrase_impact?.[p.term];
 if(!all||!impact||['coverage','clicks','spend','orders','sales'].every(k=>impact[k]===undefined||all[k]===impact[k]))return '';
 return note('词根统计还包括连续匹配范围外的写法。整根覆盖 '+n(all.coverage)+' 个搜索词、'+n(all.clicks)+' 次点击、花费 '+money(all.spend,r.campaign.currency)+'、'+n(all.orders)+' 单。下方只列连续词组匹配的历史范围。')
}
async function negative(q){
 preview=null;modal('否定预览',loading('核对受影响的搜索词…'));
 let p;
 try{p=await api('negatives/preview',{report:report.id,kind:sub,term:q})}catch(e){dlg.close();throw e}
 if(!dlg.open)return;preview=p;
 const c=p.campaign,sp=c.type==='sp',analysisOnly=report.campaign.directory_fallback||c.directory_fallback;
 modal(analysisOnly?'否定预览':'确认'+recType(p.kind),`<div class="pad">
 <div class="phrase">${esc(p.term)} ${btn('copy','复制','copy','sm',p.term)}</div>
 <b>${esc(c.name)}</b><div class="muted sp">${esc(c.store)} · ${esc(c.type.toUpperCase())} · ${esc(c.campaign_id)}<br>${esc(c.period)}</div>
 ${note(sp?'范围为整个广告活动，影响该活动下所有广告组。以下按合并词估算历史影响，实际匹配以平台为准。':'此广告类型不支持活动级否定。以下只显示合并词的历史表现。')}
 ${phraseScopeNote(report,p)}
 <div class="impact">${[['覆盖词',n(p.coverage)],['点击',n(p.clicks)],['花费',money(p.spend,c.currency)],['订单',n(p.orders)]].map(([l,v])=>`<div>${l}<b>${v}</b></div>`).join('')}</div>
 ${p.orders?`<div class="risk"><b>可能影响 ${n(p.orders)} 个历史订单</b>${p.conversions.map(x=>`<div>${esc(x.term)}　${n(x.orders)} 单</div>`).join('')}</div>`:''}
 ${guidePanel('operation',report)}
 ${analysisOnly?note('仅分析 · 本报告不支持提交否定。'):p.allowed?`<label class="accept"><input type="checkbox" id="ack"> 我已核对活动、否定方式和成交风险，确认提交至领星</label>`:note(esc(p.reason),true)}
 </div><div class="modalfoot">${btn('close','关闭')}${analysisOnly?'':btn('confirm','确认否定','block','solidRed','',true)}</div>`)
}
async function commit(){
 if(!preview?.allowed||report?.campaign?.directory_fallback||preview.campaign?.directory_fallback||!$('#ack')?.checked||busy)return;
 busy=true;let token=preview.token;preview=null;
 modal('正在提交',loading('正在提交并核对领星回执，请勿重复操作…'));
 try{const r=await api('negatives/confirm',{token,confirmed:true});
 if(dlg.open)modal('否定处理结果',`<div class="pad">${badge(r.status)}<p>${esc(r.message)}</p></div><div class="modalfoot">${btn('close','关闭')}${btn('events','查看否定记录','clock','primary')}</div>`);
 else toast(r.message)
 }catch(e){dlg.close();toast(e.message+' 请先核对否定记录。')}finally{busy=false}
}
async function download(id,fmt,b){
 if(b.disabled)return;
 const prev=b.innerHTML;b.disabled=true;b.innerHTML='<i class="spin"></i>生成中…';
 try{
  const res=await api('export/'+id+'/'+fmt,undefined,true);
  const name=decodeURIComponent((res.headers.get('content-disposition')||'').split("''")[1]||'搜索词分析.'+fmt);
  const url=URL.createObjectURL(await res.blob()),a=document.createElement('a');a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
  toast('已生成 '+(fmt==='xlsx'?'Excel 分析表':'CSV 明细'))
 }finally{b.innerHTML=prev;b.disabled=false}
}

function listHistory(){
 const rows=recent.filter(r=>matches(historyQ,r.campaign.name,r.campaign.portfolio_name,r.campaign.campaign_id));
 const t=$('#histRows');
 t.innerHTML=!rows.length?empty(historyQ?'未找到匹配的记录':'还没有分析报告，展开广告组合即可开始分析。',btn('home','查看组合','back')):pages(rows,histPage,15,'hpage',chunk=>table(['广告活动','分析周期','花费','订单','CPA','否定建议','生成时间','操作'],chunk.map(r=>{
  const c=r.campaign;
  return `<tr><td><div class="campname">${esc(c.name)}</div><div class="meta">${esc(c.portfolio_name)} · ${esc(c.store)}</div></td><td>${esc(c.period)}</td><td>${money(r.total.spend,c.currency)}</td><td>${n(r.total.orders)}</td><td>${money(r.total.cpa,c.currency)}</td><td>${statisticsOnly(r)?'—':n(r.counts.exact+r.counts.phrase)}</td><td>${when(r.time)}<div class="meta">${reportEdition(r)} ${statisticsOnly(r)?statisticsBadge:oldRules(r)?'旧版报告':codexMode(r)?'Codex 综合判断':'当前规则'}</div></td><td>${btn('report','查看报告','','link',r.id)}${btn('xlsx','导出','download','sm',r.id)}</td></tr>`
 }).join(''),'hist'))
}
const accountBus=typeof BroadcastChannel==='function'?new BroadcastChannel('workbench-account'):null;
if(accountBus)accountBus.onmessage=()=>location.reload();
function personalLogin(){
 modal('访问码登录',`<form id="personalForm" class="pad personalForm">
 <p class="muted">输入访问码后自动识别权限。登录有效期为 8 小时，共用电脑用完请退出。</p>
 <label>访问码<input type="password" name="code" required maxlength="28" autofocus autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="输入访问码"></label>
 <p id="personalError" role="alert"></p><button type="submit" class="primary">进入工作台</button></form>`);
 const form=$('#personalForm');
 form.onsubmit=async ev=>{
  ev.preventDefault();const submit=form.querySelector('button');submit.disabled=true;
  try{
   const result=await api('personal/login',{code:form.elements.code.value});
   form.reset();accountBus?.postMessage('changed');
   if(result.admin)location.replace('#rules/assistant');
   location.reload()
  }catch(error){form.querySelector('[role=alert]').textContent=error.message;form.elements.code.value='';form.elements.code.focus()}
  finally{submit.disabled=false}
 }
}
function updateRuleGuide(data){
 if(!data.rules||data.ruleRevision<=cfg.ruleRevision)return;
 cfg.rules=data.rules;cfg.ruleRevision=data.ruleRevision;
 if(route==='rules'&&$('.guideList'))showRules(location.hash.split('/')[1],true)
}
async function checkPersonal(){
 if(!cfg?.canManageRules&&route!=='rules')return;
 const current=seq;
 try{
  const latest=await api('settings');
   if(current!==seq)return;
   if(latest.canManageRules!==cfg.canManageRules||latest.ruleAdmin!==cfg.ruleAdmin){location.reload();return}
   if(latest.ruleRevision>cfg.ruleRevision){
     updateRuleGuide(latest);
     if(route==='rules'){
       toast('分析规则已更新至 R'+cfg.ruleRevision);
       stopDesk?.refresh?.()
     }
   }
 }catch{if($('#ruleDeskMount'))toast('正在等待工作台恢复连接。')}
}
let stopDesk;
async function toggleRuleDesk(open){
 const mount=$('#ruleDeskMount');
 if(!mount||!cfg.canManageRules)return;
 if(open&&!stopDesk){
   const desk=await import('/api/rule-admin/desk.mjs');
   if(!mount.isConnected||stopDesk)return;
   stopDesk=desk.openDesk({main:mount,api,esc,toast,ico,user:cfg.ruleAdmin,checkPersonal,updateRuleGuide})
 }
 stopDesk?.toggle(open)
}
async function navigate(){
 const [r,id]=location.hash.slice(1).split('/');
 // Let the guide change sections without discarding the conversation or a pending preview.
 if(route==='rules'&&r==='rules'&&$('.guideList')){
   showRules(id,true);
   if(id==='assistant')await toggleRuleDesk(true);
   const target=id&&document.getElementById('guide-'+id);
   if(target)target.scrollIntoView({block:'start'});else window.scrollTo(0,0);
   await checkPersonal();return
 }
 stopDesk?.();stopDesk=null;
 const v=++seq;dlg.close();preview=null;
 route=['history','events','job','report','rules'].includes(r)?r:'home';
 controls();window.scrollTo(0,0);
 main.innerHTML=loading('正在加载…');
 try{
 if(['rules','history','report'].includes(route)){
   // Another administrator can activate a new revision while this tab is open.
   const latest=await api('settings');if(v!==seq)return;
   cfg={...latest,interval:latest.interval||300};controls()
 }
 if(route==='home'){
   if(ports?.labels_time)ports=null;await home();
   if(v===seq&&active)$('#campaigns')?.parentElement?.closest('tr')?.previousElementSibling?.scrollIntoView({block:'start'})
 }else if(route==='rules'){
   showRules(id);
   if(cfg.canManageRules&&id==='assistant')await toggleRuleDesk(true);
 }
 else if(route==='job'){await waitJob(id)}
 else if(route==='report'){
   const rr=await api('reports/'+encodeURIComponent(id));if(v!==seq)return;
   report=rr;lastJob=rr.campaign;lastJobId='';sub='base';subQ='';rowFilter='';testBatch='';rPage=1;reportHead()
 }else if(route==='history'){
   const a=await api('history');if(v!==seq)return;recent=a.items;running=a.running;historyQ='';histPage=1;
   main.innerHTML=heading('分析记录','本机保存的最近 300 份报告，可按活动追溯和导出。',btn('refresh','刷新','reload'))+
   running.map(j=>`<div class="notice"><i class="spin"></i>活动 ${esc(j.campaign_id)}　${esc(j.period)}　${esc(j.message)}${btn('job','查看进度','','link',j.id)}</div>`).join('')+
   `<section class="panel"><div class="toolbar"><h2>全部报告 <small>${recent.length}</small></h2>${search('histQ','搜索组合、活动或 ID','')}</div><div id="histRows"></div></section>`;
   listHistory()
 }else{
   const a=await api('events');if(v!==seq)return;eventRows=a.items;
   main.innerHTML=heading('否定记录','仅展示通过本站确认提交的操作。预览和复制不会创建记录。',btn('refresh','刷新','reload'))+`<section class="panel">${eventRows.length?table(['广告活动','关键词','操作','提交时间','结果','回执','操作'],eventRows.map(e=>`<tr><td><div class="campname">${esc(e.campaign.name)}</div></td><td>${esc(e.term)}</td><td>${recType(e.kind)}</td><td>${when(e.created)}</td><td>${badge(e.status)}</td><td class="reason">${esc(e.message)}</td><td>${btn('report','来源报告','','link',e.report)}${!cfg.remote&&['unknown','pending'].includes(e.status)?btn('verify','核验回执','reload','sm',e.id):''}</td></tr>`).join(''),'hist'):empty('暂无提交记录')}</section>`
 }
 }catch(e){if(v===seq)main.innerHTML=`<section class="panel">${empty(e.message,btn('refresh','重试','reload')+(route!=='home'?btn('home','返回组合','back'):''))}</section>`}
}
function rerenderHome(force=false){
 ++seq;home(force).catch(e=>{main.innerHTML=`<section class="panel">${empty(e.message,btn('sync','重新读取','reload'))}</section>`})
}
async function action(b){
 const a=b.dataset.do,v=b.dataset.v;
 if(a==='personal')return personalLogin();
 if(a==='ruleDesk')return toggleRuleDesk($('#ruleDeskMount')?.hidden);
 if(a==='personalOut'){await api('personal/logout',{});accountBus?.postMessage('changed');location.replace('#rules');location.reload();return}
 if(a==='lanPanel')return lanPanel();
 if(a==='lanPolicy')return lanPanel(v);
 if(a==='rotateCode')return lanPanel('rotate');
 if(a==='copyInvite')return copyWords($('#lanAddress').value+'\n访问码 '+$('#lanKey').value,'地址和访问码已复制');
 if(a==='lanLogout'){await api('lan/logout',{});accountBus?.postMessage('changed');location.reload();return}
 if(a==='toggle'){
   active=active===v?'':v;if(active&&ports.labels_time)children.delete(v);showPorts();
   if(active){const row=$('tr.open');if(row&&row.getBoundingClientRect().top>innerHeight*.47)row.scrollIntoView({behavior:'smooth',block:'start'})}
 }
 if(a==='analyze')await analyze(children.get(active).items.find(o=>o.campaign_id===v));
 if(a==='reloadC')await showCampaigns(true);
 if(a==='rerun')await analyze(route==='report'?report.campaign:lastJob);
 if(a==='market'){filters.market=v;filters.shop='';active='';rerenderHome()}
 if(a==='reset'){filters={q:'',market:'',shop:'',sort:'spend',desc:true};active='';rerenderHome()}
 if(a==='sort'){filters.desc=filters.sort===v?!filters.desc:v!=='name';filters.sort=v;showPorts()}
 if(a==='dates')dateModal();
 if(a==='quick'){const d=new Date(cfg.end);d.setUTCDate(d.getUTCDate()-Number(v)+1);$('#to').value=cfg.end;$('#from').value=d.toISOString().slice(0,10)}
 if(a==='apply'){
   const start=$('#from').value,end=$('#to').value;
   if(!start||!end||start>end||end>cfg.end||new Date(end)-new Date(start)>=90*86400000){toast('请选择截至昨天、不超过 90 天的有效日期');return}
   range={start,end};dlg.close();ports=null;rerenderHome()
 }
 if(a==='sync'){checkDb();rerenderHome(true)}
 if(a==='dbinfo'){dbDetails();await checkDb();if(dlg.open&&$('#dt')?.innerText==='数据同步状态')dbDetails()}
 if(a==='dbcheck'){await checkDb();if(dlg.open)dbDetails()}
 if(a==='close')dlg.close();
 if(a==='home'||a==='events'){dlg.close();location.hash=a}
 if(a==='refresh')await navigate();
 if(a==='report'||a==='job')location.hash=a+'/'+v;
 if(a==='export')await download(report.id,v,b);
 if(a==='xlsx')await download(v,'xlsx',b);
 if(a==='preview')await negative(v);
 if(a==='confirm')await commit();
 if(a==='verify'){b.disabled=true;try{const r=await api('events/'+v+'/refresh',{});toast(r.message);await navigate()}finally{b.disabled=false}}
 if(a==='copy'||a==='copyList'){
   const words=a==='copy'?v:visibleItems().filter(row=>sub!=='expand'||!report.plan.harvest.includes(row.q)).map(r=>r.q).join('\n');
   if(!words)return toast(sub==='expand'?'没有需要新增投放的词':'当前列表为空');
   const conflicts=words.split('\n').filter(q=>report?.plan?.review?.conflicts?.[q]?.length);
   await copyWords(words,conflicts.length?'已复制。'+conflicts.length+' 个词涉及否定提示，投放前请核对。':'已复制到剪贴板')
 }
 if(a==='tab'){sub=v;subQ='';rPage=1;rowFilter='';testBatch='';showResult()}
 if(a==='evidence')openEvidence(v);
 if(a==='review')openReview();
 if(a==='detailPage'){detailRows(Number(v));dlg.scrollTop=0}
 if(a==='auditPage'){auditTable(Number(v));$('#auditPanel').scrollIntoView({block:'start'})}
 if(a==='rpage'){rPage=Number(v);resultTable();$('#tabs').scrollIntoView({block:'start'})}
 if(a==='hpage'){histPage=Number(v);listHistory();window.scrollTo(0,0)}
 if(a==='cpage'){childState.get(active).page=Number(v);showCampRows();$('tr.open').scrollIntoView({block:'start'})}
}
document.addEventListener('click',ev=>{
 const b=ev.target.closest('button[data-do]')||ev.target.closest('tr.port')?.querySelector('button');
 if(b&&!b.disabled)action(b).catch(e=>toast(e.message))
});
document.addEventListener('input',({target:t})=>{
 if(t.id==='portQ'){filters.q=t.value;showPorts()}
 if(t.id==='campQ'){Object.assign(childState.get(active),{q:t.value,page:1});showCampRows()}
 if(t.id==='auditQ')auditTable();
 if(t.id==='detailQ')detailRows();
 if(t.id==='subQ'){subQ=t.value;rPage=1;resultTable()}
 if(t.id==='histQ'){historyQ=t.value;histPage=1;listHistory()}
});
document.addEventListener('change',({target:t})=>{
 if(t.id==='shop'){filters.shop=t.value;active='';showPorts()}
 if(t.id==='auditStatus')auditTable();
 if(t.id==='negFilter'){rowFilter=t.value;detailRows()}
 if(t.id==='detailScope'){detailScope=t.value;detailRows()}
 if(t.id==='testBatch'){testBatch=t.value;rPage=1;resultTable()}
 if(t.id==='ack')$('#dialog [data-do="confirm"]').disabled=!t.checked;
 if(t.id==='type'||t.id==='state'){Object.assign(childState.get(active),{[t.id]:t.value,page:1});showCampRows()}
 if(t.id==='enabled'){onlyEnabled=t.checked;sessionStorage.setItem('enabled',onlyEnabled?'1':'0');ports=null;rerenderHome()}
});
dlg.addEventListener('close',()=>{if(dlg.querySelector('.lanShare,.personalForm'))dlg.replaceChildren()});
async function init(){
 ({workbookSheets,analysisRules}=await import('/static/workbook.mjs'));
 cfg=await api('settings');
 const marker=document.createElement('span');
 marker.className='instanceMark'+(cfg.production?' prod':'');
 marker.textContent=cfg.production?'线上':'开发';
 marker.title=cfg.revision||'本地工作副本';
 $('.brand').append(marker);
 document.title=marker.textContent+' · '+document.title;
 cfg.interval=cfg.interval||300;range={start:cfg.start,end:cfg.end};
 window.addEventListener('hashchange',navigate);
 document.addEventListener('visibilitychange',()=>{if(!document.hidden){checkPersonal();checkDb();autoSync()}});
 setInterval(()=>{if(!document.hidden)checkPersonal()},12000);
 window.addEventListener('pageshow',e=>{if(e.persisted)checkPersonal()});
 setInterval(checkDb,60000);setInterval(autoSync,5000);
 checkDb();await navigate()
}
let onlyEnabled=sessionStorage.getItem('enabled')==='1';
init().catch(()=>{main.innerHTML=empty('本站未连接，请重新打开启动程序。')})
