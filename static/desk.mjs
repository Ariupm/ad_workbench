// Loaded only after the server has verified the personal session.
const names={exactSpend:'精否最低花费',harvestClicks:'收割点击数',harvestOrders:'收割最低订单',harvestSpend:'收割最低花费',attributeOrders:'拓词属性最低订单'};
const format=(key,value)=>key.endsWith('Spend')?'≥ $'+value:key==='harvestClicks'?'> '+value+' 次':'≥ '+value+' 单';
const day=value=>value.slice(0,16).replace('T',' ');
const groups={exact:'精否完整词',harvest:'收割完整词',attributes:'非核心词段'};
export function openDesk({main,api,esc,toast,ico,user,checkPersonal,updateRuleGuide}){
 const root=document.createElement('div');
 main.replaceChildren(root);
 root.className='ruleDesk';
 const $=sel=>root.querySelector(sel);
 const request=(url,data)=>api('rule-admin/'+url,data);
 const lifetime=new AbortController();
 let state,history=[],timer,busy=false,preview=null,earlier=[],reportId='',generation=0;
 const active=()=>root.isConnected&&!lifetime.signal.aborted;
 const action=(key,label,css='sm',id='')=>`<button type="button" data-rule="${key}" data-id="${esc(id)}" class="${css}">${esc(label)}</button>`;
 const diff=(before,after)=>Object.keys(names).map(k=>{
   const changed=before[k]!==after[k];
   return `<div class="rdLine${changed?' rdChanged':''}"><span>${names[k]}</span><b>${changed?'<del>'+format(k,before[k])+'</del> → ':''}${format(k,after[k])}</b></div>`
 }).join('');
 const fail=error=>{if(active()){toast(error.message);checkPersonal()}};
 root.innerHTML=`<div class="rdHead rdCaption"><h2>${ico('spark',19)}规则助手</h2>
   <div class="actions"><button data-rule="refresh" title="刷新" aria-label="刷新对话">${ico('reload',16)}</button>
   <button data-rule="hide" title="收起规则助手" aria-label="收起规则助手">${ico('right',18)}</button></div></div>
   <div class="rdTabs" role="group" aria-label="助手内容">
     <button data-view="chat" aria-pressed="true">需求对话</button>
     <button data-view="versions" aria-pressed="false">规则版本</button>
     <button data-view="source" aria-pressed="false">原对话摘要</button>
   </div>
   <div class="rdGrid"><section class="rdChat" data-pane="chat">
   <div class="rdMessages" role="log" aria-label="本人对话记录">正在加载对话…</div>
   <form class="rdCompose"><textarea required maxlength="1600" rows="2" aria-label="需求" placeholder="例如，收割最低花费调到 25 美元，其他条件不变。"></textarea>
   <div class="rdFoot"><small>使用部署机的 Codex 额度，请勿输入敏感信息。</small><button class="primary" disabled>发送</button></div></form></section>
   <div class="rdReview" data-pane="review" hidden></div>
   <div data-pane="versions" hidden><section class="rdCard"></section><section class="rdTimeline"></section></div>
   <div data-pane="source" hidden><section class="rdSource"></section>
   <small>${esc(user)} · 同一专属码可查看此前的对话。确认的规则适用于全部活动。</small></div></div>`;
 const log=$('.rdMessages'),form=$('.rdCompose'),input=$('textarea'),send=$('.rdCompose button');
 const launcher=main.parentElement.querySelector('.rdLauncher');
 const shade=main.parentElement.querySelector('.rdShade');
 const narrow=matchMedia('(max-width: 1023px)');
 const background=[document.querySelector('header'),document.querySelector('#main>.heading'),document.querySelector('.guideLayout')];
 const events={signal:lifetime.signal};
 function fit(){
   if(!main.hidden&&!narrow.matches){
     const top=Math.max(14,main.parentElement.getBoundingClientRect().top);
     main.style.setProperty('--desk-top',Math.round(top)+'px')
   }
 }
 function layout(){
   const drawer=!main.hidden&&narrow.matches;
   shade.hidden=!drawer;
   for(const block of background)if(block)block.inert=drawer;
   main.setAttribute('role',drawer?'dialog':'complementary');
   if(drawer)main.setAttribute('aria-modal','true');else main.removeAttribute('aria-modal');
   fit()
 }
 function toggle(open){
   main.hidden=!open;launcher.hidden=open;
   launcher.setAttribute('aria-expanded',String(open));
   layout();
   if(!open)launcher.focus({preventScroll:true});
   else if(narrow.matches)$('[data-rule="hide"]').focus({preventScroll:true})
 }
 function view(name){
   for(const item of root.querySelectorAll('[data-pane]'))item.hidden=item.dataset.pane!==name;
   for(const tab of root.querySelectorAll('[data-view]'))tab.setAttribute('aria-pressed',String(tab.dataset.view===name));
   if(name==='review')$('.rdReview').scrollTop=0;
   if(name==='chat')log.scrollTop=log.scrollHeight
 }
 window.addEventListener('scroll',fit,{...events,passive:true});
 window.addEventListener('resize',layout,events);
 const observer=new ResizeObserver(fit);observer.observe(document.querySelector('header'));observer.observe(main.parentElement);
 shade.addEventListener('click',()=>toggle(false),events);
 document.addEventListener('keydown',e=>{
   if(e.key==='Escape'&&!main.hidden&&!e.isComposing)toggle(false)
 },events);
 function renderTurn(turn,latest){
  const a=turn.answer;
  let body=!a?'<span class="spin"></span> 正在等待 Codex 回复…':esc(a.reply);
  if(a?.kind==='development')body+=`<div class="rdInset"><b>需要开发验证</b><p>${esc(a.reason)}</p><p>验收示例　${esc(a.acceptance)}</p>${action('copy','复制需求和验收示例','sm',turn.id)}</div>`;
  if(a?.kind==='draft'){
   const base=state.versions.find(v=>v.revision===turn.base)?.settings;
   const valid=latest&&turn.base===state.ruleRevision;
   body+=`<div class="rdInset"><b>参数草案 · 基于 R${turn.base}</b><p>${esc(a.reason)}</p>${base?diff(base,a.target):''}
    ${valid?action('preview','选择报告并试算','soft',turn.id):'<small>这是历史草案，当前门槛见「规则版本」。</small>'}</div>`
  }
  if(a?.kind==='error')body+=`<br>${action('retry','取回问题','sm',turn.id)}`;
  return `<article><div class="rdWho">我　${esc(day(turn.created))}</div><div class="rdBubble mine">${esc(turn.message)}</div>
    <div class="rdWho">规则助手</div><div class="rdBubble">${body}</div></article>`
 }
 function draw(){
  const {rules,ruleRevision,turns,versions,source}=state;
  const all=[...earlier,...turns];
  const pending=turns.length&&!turns.at(-1).answer;
  log.innerHTML=(all.length>=25&&all[0].id>1?action('older','加载更早对话','sm'):'')+
    (all.map((t,i)=>renderTurn(t,i===all.length-1)).join('')||
      `<div class="rdIntro"><h2>想调整哪一条分析规则？</h2><p>讨论后先用同一份报告对照入围变化，再决定是否启用。聊天内容不会直接修改规则或广告。</p>
      ${action('hint','解释精否和收割的点击条件','soft','当前精否和收割对点击次数的要求有什么区别？')}
      ${action('hint','试调收割门槛','soft','将全部活动的优质词收割最低花费改为 25 美元，保留其他门槛，先给我草案。')}</div>`);
  log.scrollTop=log.scrollHeight;
  send.disabled=Boolean(pending);send.textContent=pending?'回复中…':'发送';
  $('.rdCard').innerHTML=`<div class="rdHead"><h2>当前分析门槛</h2><span class="badge ok">生效中 · R${ruleRevision}</span></div>${diff(rules,rules)}
  <small>金额按美元计。点击数仅对收割设硬门槛，精否还要看合并后零单及活动 CPA。</small>`;
  $('.rdTimeline').innerHTML=`<details><summary>规则版本　${versions.length}</summary>${versions.map((v,i)=>
   `<div class="rdVersion"><b>R${v.revision}　${esc(v.username)}</b>　<small>${esc(day(v.created))}</small><p>${esc(v.reason)}</p>
    <details><summary>查看门槛</summary>${diff(versions[i+1]?.settings||v.settings,v.settings)}</details>
    ${i&&Object.keys(names).some(k=>rules[k]!==v.settings[k])?action('rollback','预览回退','sm',v.revision):''}</div>`).join('')}</details>`;
  $('.rdSource').innerHTML=source?`<details open><summary>原对话摘要 · ${source.turns} 轮</summary>
    <a href="${esc(source.url)}" rel="noreferrer" target="_blank">${esc(source.title)} ↗</a>
    <small>本地摘要，不自动同步网页后续对话。</small>${source.notes.map(n=>'<p>'+esc(n)+'</p>').join('')}</details>`:
    '<small>此实例未载入原对话摘要。讨论将参考当前规则和最近对话。</small>';
  clearTimeout(timer);if(pending)timer=setTimeout(()=>refresh().catch(fail),2500)
 }
 async function refresh(){
  const id=++generation;
  clearTimeout(timer);
  let data;
  try{data=await request('state')}
  catch(e){
   if(active()&&generation===id&&e.status!==403)timer=setTimeout(()=>refresh().catch(fail),5000);
   throw e
  }
  if(!active()||generation!==id)return;
  if(state&&data.ruleRevision<state.ruleRevision)return;
  if(preview&&preview.base!==data.ruleRevision)clearPreview();
  const position=log.scrollTop,scroll=log.scrollHeight-position-log.clientHeight<40;
  const keep=state&&earlier.length?[...earlier,...state.turns].filter(t=>t.id<data.turns[0]?.id):[];
  updateRuleGuide(data);earlier=keep;state=data;draw();
  if(!scroll)log.scrollTop=position
 }
 function clearPreview(){
  preview=null;$('.rdReview').replaceChildren();
  if(!$('.rdReview').hidden)view('chat')
 }
 function selectSample(kind,id){
  clearPreview();
  const version=kind==='rollback';
  const title=version?'回退到 R'+id:'试算参数草案';
  $('.rdReview').innerHTML=`<div class="panel"><h2>${title}</h2><label>对照样本<select aria-label="对照样本"><option value="">内置模拟样本 · 美元</option>${history.map(r=>`<option value="${esc(r.id)}">${esc(r.campaign.name)} · ${esc(r.campaign.period)} · ${esc(day(r.time))}</option>`).join('')}</select></label>
    <small>仅在本机复用已合并数据，不调模型、不写入分析记录。</small>
    <div class="actions">${action('compare','开始试算','primary',id)}${action('cancel','取消')}</div></div>`;
  const sel=$('.rdReview select');sel.dataset.type=version?'rollback':'draft';sel.value=reportId;
  view('review')
 }
 function showPreview(p){
  preview=p;
  $('.rdReview').innerHTML=`<div class="panel"><div class="rdHead"><h2>确认变更</h2><span class="badge warn">R${p.base} → R${p.base+1}</span></div>
    <p>${esc(p.reason)}</p>${diff(p.before,p.after)}<h3>入围变化 · ${esc(p.sample)}</h3>
    ${Object.entries(p.groups).map(([key,g])=>`<details class="rdDelta"><summary>${groups[key]}　${g.before} → ${g.after}</summary>
    <p>新增　${esc(g.added.join('、')||'无')}</p><p>移出　${esc(g.removed.join('、')||'无')}</p></details>`).join('')}
    <small>${p.missingRate?'汇率缺失，金额相关分组无法核实。':''}此处只比数字门槛。词段还需筛选有效属性，最终建议须经过语义、CPA 和覆盖复核。</small>
    <form class="rdConfirm"><label class="rdAck"><input type="checkbox" required>确认应用于全部活动之后新提交的分析。保留在途任务和历史报告，不提交广告。</label>
    <small>预览有效期为 5 分钟，过期后请重新试算。</small><div class="actions"><button type="submit" class="primary">确认生效</button>${action('cancel','返回讨论')}</div></form></div>`;
  view('review')
 }
 async function run(fn){
  if(busy)return;busy=true;
  try{await fn()}catch(e){
   if(e.status===409&&active()){clearPreview();await refresh().catch(fail)}
   fail(e)
  }finally{busy=false}
 }
 root.addEventListener('click',e=>{
  const tab=e.target.closest('button[data-view]');
  if(tab&&!busy){clearPreview();view(tab.dataset.view);return}
  const b=e.target.closest('button[data-rule]');if(!b)return;
  if(b.dataset.rule==='hide'){toggle(false);return}
  const {rule:key,id}=b.dataset;
  run(async()=>{
   if(key==='cancel')return clearPreview();
   if(key==='refresh'){clearPreview();await refresh();return}
   if(key==='hint'){input.value=id;input.focus();return}
   if(key==='older'){
    const first=(earlier[0]||state.turns[0]).id;
    const data=await request('state?before='+first);if(!active())return;
    const height=log.scrollHeight;earlier=[...data.turns,...earlier];draw();
    if(data.turns.length<25)log.querySelector('[data-rule="older"]')?.remove();
    log.scrollTop=Math.max(0,log.scrollHeight-height);return
   }
   if(key==='retry'||key==='copy'){
    const t=[...earlier,...state.turns].find(t=>t.id===Number(id));
    if(key==='retry'){input.value=t.message;input.focus();return}
    await navigator.clipboard.writeText([t.message,t.answer.reason,t.answer.acceptance].join('\n'));toast('已复制需求和验收示例');return
   }
   if(key==='preview'||key==='rollback'){
    history=(await api('history')).items.filter(r=>r.policy==='dialogue-codex-v10');
    if(active())selectSample(key,Number(id));return
   }
   if(key==='compare'){
    const sel=$('.rdReview select');reportId=sel.value;
    const p=await request('preview',{base:state.ruleRevision,[sel.dataset.type]:Number(id),report:reportId});
    if(active())showPreview(p)
   }
  })
 });
 root.addEventListener('submit',e=>{
  e.preventDefault();
  run(async()=>{
   if(e.target===form){
    const message=input.value.trim();if(!message||!state||send.disabled)return;
    clearPreview();send.disabled=true;
    try{await request('chat',{base:state.ruleRevision,message});if(input.value.trim()===message)input.value='';await refresh()}
    catch(err){send.disabled=false;throw err}
   }else if(e.target.matches('.rdConfirm')&&preview){
    const buttons=e.target.querySelectorAll('button');
    buttons.forEach(b=>b.disabled=true);buttons[0].textContent='正在确认…';
    try{
     const result=await request('confirm',{token:preview.token,confirmed:true});
     if(active()){clearPreview();updateRuleGuide(result);toast('规则 R'+result.ruleRevision+' 已生效，筛选速查和模块说明已更新');await refresh()}
    }finally{buttons.forEach(b=>b.disabled=false);buttons[0].textContent='确认生效'}
   }
  })
 });
 input.addEventListener('keydown',e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)&&!e.isComposing)form.requestSubmit()});
 refresh().catch(fail);
 const close=()=>{main.hidden=true;layout();observer.disconnect();lifetime.abort();clearTimeout(timer);root.remove()};
 close.toggle=toggle;
 close.refresh=()=>{clearPreview();refresh().catch(fail)};
 return close
}
