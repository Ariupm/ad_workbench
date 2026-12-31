// Column order, values, and formatting come from a single model for the website and its Excel export.
const keys=['base','phrase','exact','harvest','expand','roots','tests'];
const widths=[[26,72],[24,15,12,14,17,12,13,13,13,52],[43,13,14,12,56],[46,12,14,17,12,13,13,35],[38,23,16,19,14,12,13,32,40],[18,27,19,13,15,12,14,13,13],[47,61,26,27,16]];
const cols=[[],['BCF','DEG','HI'],['BD','C',''],['BE','CDF','G'],['DEF','G',''],['CDF','EG','HI'],['','','']];
const forms={1:['GDF','HDE','IFC'],3:['FCE','GCD'],5:['GEF','IFD']};
// Older reports have no saved settings. Never borrow the active thresholds for them.
const originalRules=Object.freeze({exactSpend:15,harvestClicks:20,harvestOrders:2,harvestSpend:20,attributeOrders:3});
export function analysisRules(source,assert=()=>{}){
  if(source==null)return originalRules;
  assert(Object.keys(source).length===Object.keys(originalRules).length,'分析规则项数不符');
  const result={};
  for(const [key,initial] of Object.entries(originalRules)){
    const value=source[key],ok=Number.isSafeInteger(value)&&value>0&&value<=100000;
    assert(ok,'分析规则参数无效 '+key);
    result[key]=ok?value:initial;
  }
  return result;
}
export function workbookSheets(s,p,assert=()=>{}){
const {counts:n,total:t,roots,terms,negatives:neg}=s;
const rules=analysisRules(p.rules,assert);
const only=p.statisticsOnly===true||p.review?.mode==='statistics_only';
// Never surface an unfinished review. The metrics and identified roots remain available.
if(only)p={...p,phrase:[],exact:[],harvest:[],expand:[],tests:[]};
const names=['整体基准','词组否定','精准否定','优质词收割','数据型拓词','词根词频','人造组合测试'];
const headers=[
 ['项目',only?'数据（仅统计）':'数据'],
 ['词根','搜索词数','点击','花费','广告销售额','订单','CPA','ACoS','CVR','判断说明'],
 ['精准否定搜索词','点击','花费','订单','说明'],
 ['优质搜索词','点击','花费','广告销售额','订单','CPA','ACoS','建议匹配方式'],
 ['数据型拓展关键词','来源词根','词根类别','词根搜索词数','合并点击','订单','CPA','匹配方式建议','备注'],
 ['分类','词根','覆盖搜索词数','点击','花费','订单','CPA','ACoS','CVR'],
 ['人造组合关键词','组合逻辑','属性类别','推荐匹配方式','测试批次']
];
const text=x=>typeof x==='string' && x.trim().length>0;
for(const key of ['period','campaign','group','target','market','currency','source','basis'])assert(text(p[key]),'缺少 '+key);
for(const key of ['phrase','exact','harvest','expand','tests'])assert(Array.isArray(p[key]),'缺少清单 '+key);
assert(p.categories && typeof p.categories==='object','缺少词根分类');
assert(n.raw===n.active+n.negative_exact+n.negative_phrase && n.text+n.asin===n.active && Object.keys(terms).length===n.normalized,'明细行数不一致');
// Archived plans predate the spend floor for harvested terms. Preserve their original decisions.
const current=Object.hasOwn(p,'minHarvestSpend');
const floor=(value,usd)=>Number.isFinite(value) && value>0 && (p.currency!=='USD' || (p.rules?value===usd:value>=usd));
if(p.rules && p.currency==='USD'){
  assert(p.minSpend===rules.exactSpend && p.minHarvestSpend===rules.harvestSpend,'报告金额与规则快照不符');
}
if(current && p.minHarvestSpend>0)assert(floor(p.minHarvestSpend,rules.harvestSpend),'优质词收割金额与规则不符');
const hit=(q,r)=>(' '+q+' ').includes(' '+r+' ');
const v10=p.policy==='dialogue-codex-v10';
const v9=v10||p.policy==='dialogue-codex-v9';
const v8=v9||p.policy==='dialogue-codex-v8';
const v6=v8||['dialogue-codex-v6','dialogue-codex-v7'].includes(p.policy);
const labelOf=q=>p.categories[q]||p.rootLabels?.[q]||'属性';
const expanded=new Set();
const independent=!!p.review?.rootReview;
const used=new Set(), barred=[...neg.phrase];
const add=(q,kind)=>{
  assert(text(q) && q===q.trim().replace(/\s+/g,' ').toLowerCase(),'请提供规范词 '+q);
  if(v6&&kind==='positive')return;
  assert(!used.has(q) && ((v9&&kind==='phrase')||!neg.exact.includes(q)) && !(independent&&kind==='phrase'?neg.phrase:barred).some(x=>hit(q,x)),'重复、已否定或词组冲突 '+q);
  assert(!(p.exclude||[]).includes(q),'已排除 '+q);
  used.add(q);
  if(kind==='phrase')barred.push(q);
};
const group=(dict,q)=>{assert(Object.hasOwn(dict,q),'未命中规范词 '+q);return dict[q]};
const [base,phrase,exact,harvest,expand,freq,tests]=headers.map(()=>[]);
for(const [q,cls] of Object.entries(p.categories).sort(([a],[b])=>roots[b].clicks-roots[a].clicks||roots[b].coverage-roots[a].coverage||(a<b?-1:a>b?1:0))){
  const x=group(roots,q);
  assert(text(cls),'缺分类 '+q);
  freq.push([cls,q,x.coverage,x.clicks,x.spend,x.orders,x.cpa,x.acos,x.cvr]);
}
for (const [q,note] of p.phrase) {
  const x=group(v9&&!independent?s.phrase_impact:roots,q);
  if(v10&&!independent)assert(x.coverage>0,'词组缺少连续覆盖 '+q);
  assert(text(note) && (v6||text(p.categories[q])),'缺词根分类或说明 '+q);
  if(!independent)assert(!p.phrase.some(([r])=>r!==q && hit(q,r)),'否定词组重复覆盖 '+q);
  add(q,'phrase');
  phrase.push([q,x.coverage,x.clicks,x.spend,x.sales,x.orders,x.cpa,x.acos,x.cvr,note]);
}
for(const [q,note] of p.exact){
  const x=group(terms,q);
  assert(x.orders===0 && text(note),'精准否定须有零单实绩与本活动判断依据 '+q);
  if(v8)assert(floor(p.minSpend,rules.exactSpend) && Number.isFinite(x.spend) && x.spend>=p.minSpend,'精准否定花费未达到本期门槛 '+q);
  add(q);
  exact.push([q,x.clicks,x.spend,x.orders,note]);
}
for(const q of p.harvest){
  const x=group(terms,q);
  assert(x.clicks>rules.harvestClicks && x.orders>=rules.harvestOrders,'收割样本不足 '+q);
  if(current)assert(floor(p.minHarvestSpend,rules.harvestSpend) && Number.isFinite(x.spend) && x.spend>=p.minHarvestSpend,
                    '优质词花费未达到本期收割门槛 '+q);
  add(q,'positive');
  const risk=v6?p.review?.conflicts?.[q]:null;
  const warning=risk?.length?'。投放前请核对'+risk.join('、')+'。'+(risk.some(w=>w.startsWith('本次建议'))?'拟加项尚未提交。':''):'';
  harvest.push([q,x.clicks,x.spend,x.sales,x.orders,x.cpa,x.acos,'精准匹配首选，词组匹配可扩展'+warning]);
}
function combine(attrs,core=p.core){
  assert(text(core) && (new Set(attrs)).size===attrs.length,'核心词缺失或属性重复');
  for(const r of attrs){
    const x=group(roots,r);
    assert(x.orders>=rules.attributeOrders && (v6||text(p.categories[r])) && r!==core,'属性不足或重复 '+r);
  }
  const q=[...attrs,core].join(' ');
  if(attrs.length!==1 || !p.harvest.includes(q))add(q,'positive');
  assert(!expanded.has(q),'组合重复 '+q);
  expanded.add(q);
  return q;
}
for(const [r,note] of p.expand){
  const q=combine([r]), x=roots[r];
  const overlap=p.harvest.includes(q);
  const explanation=overlap&&!String(note||'').includes('不重复')?'已收割，仅展示依据，不重复建词。'+(note||''):note||'';
  expand.push([q,r,labelOf(r),x.coverage,x.clicks,x.orders,x.cpa,overlap?'已收割，沿用原精准建议':'词组优先，其次精准，最后广泛',explanation]);
}
const familyId = a=>JSON.stringify([...a].sort());
const families = new Map((p.review?.families||[]).map(f=>[familyId(f.attributes),f.reason]));
for(const [attrs,batch,condition,core=p.core] of p.tests){
  assert(Array.isArray(attrs) && [2,3].includes(attrs.length) && text(batch),'检查组合与批次');
  const q=combine(attrs,core);
  if(current)assert(!Object.hasOwn(terms,q),'完整组合已有实绩，请按原搜索词分析 '+q);
  const basis=v6?condition:[families.get(familyId(attrs)),condition].filter(Boolean).join(' ');
  tests.push([q,[...attrs,core].join(' + ')+(basis?'（'+basis+'）':''),attrs.map(labelOf).join('+'),'词组首选，精准补充',batch]);
}
base.push(['报告周期',p.period],['广告活动',p.campaign],['广告组',p.group],['投放类型',p.target],
 ['原始搜索词行数',n.raw],['已标记精准否定行数',n.negative_exact],['未否定搜索词行数',n.active],
 ['未否定文本搜索词数',n.text],['未否定曝光量',t.impressions],['未否定点击量',t.clicks],
 ['CTR',t.ctr],['CPC',t.cpc],['广告花费',t.spend],['广告销售额',t.sales],['广告订单',t.orders],
 ['CVR',t.cvr],['ACoS',t.acos],['CPA',t.cpa],[only?'统计口径':'判断原则',p.basis],
 ['站点及币种',p.market+' / '+p.currency],['已标记词组否定行数',n.negative_phrase],['有效 ASIN 行数',n.asin],
 ['归一后完整搜索词组数',n.normalized],['来源',p.source]);
if(v10){
  const revision=p.ruleRevision??1;
  assert(Number.isSafeInteger(revision)&&revision>0&&(revision===1||!!p.rules),'规则版本或快照缺失');
  base.push(['分析规则','V10 · R'+revision]);
}
// The site supplies a combined threshold note. Standalone skill plans may omit it.
if(only){
  const message=p.review?.notice||p.notes?.[0]||'已汇总搜索词，模型复核未完成。';
  base.push(['报告状态','仅统计 · 本次未生成否定、收割或拓词建议。'],['统计说明',message]);
  for(const note of (p.notes||[]))if(note&&note!==message)base.push(['补充说明',note]);
}else{
if(p.review?.provider==='Codex')base.push(['运营判断','Codex 根据原对话综合判断，表内实绩由程序计算核对。']);
const stated=current && (p.notes||[]).some(note=>typeof note==='string'
  && note.startsWith('精准否定') && note.includes('收割需超过 '+rules.harvestClicks+' 次点击、至少 '+rules.harvestOrders+' 单'));
if(v8 && !stated && p.minSpend>0)base.push(['本次精准否定条件','零订单，花费至少 '+p.minSpend+' '+p.currency+'，参考约 20 次点击，结合活动 CPA 综合判断。']);
if(!v8 && !stated && p.minClicks>0 && p.minSpend>0)base.push(['本次精准否定参考','零订单，约 '+p.minClicks+' 次点击，参考花费 '+p.minSpend+' '+p.currency+'，结合活动 CPA 判断。']);
if(!stated && current && floor(p.minHarvestSpend,rules.harvestSpend)){
  base.push(['本次优质词收割参考','点击超过 '+rules.harvestClicks+' 次，订单至少 '+rules.harvestOrders+' 单，花费至少 '+p.minHarvestSpend+' '+p.currency+'。以活动 CPA 为主，ACoS 辅助判断。']);
}
if(p.rules&&!(p.notes||[]).some(note=>typeof note==='string'&&note.includes('用于拓词和组合的属性根至少 '+rules.attributeOrders+' 单'))){
  base.push(['拓词属性条件','属性词根至少 '+rules.attributeOrders+' 单且 CPA 合理。词根词频展示不设订单门槛。']);
}
for(const note of (p.notes||[]))base.push(['复核说明',note]);
}
const sets=[base,phrase,exact,harvest,expand,freq,tests];
// Keep data, formatting, headers and formulas together when restoring the final seven-sheet order.
const order=v8?['base','phrase','exact','harvest','roots','expand','tests']:keys;
const sheets=order.map(key=>{
  const index=keys.indexOf(key);
  return {key,name:names[index],headers:headers[index],rows:sets[index],widths:widths[index],
          formats:cols[index],formulas:forms[index]||[]};
});
for(const sheet of sheets.slice(1))if(!sheet.rows.length)base.push([sheet.name,p.empty?.[sheet.name]||(only?(sheet.key==='roots'?'本次未识别出可列示的词根。':'模型复核未完成，本次不提供建议。'):'本期无足够证据，不列建议。')]);
return sheets;
}
