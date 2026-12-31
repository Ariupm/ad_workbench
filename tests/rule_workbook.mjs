// Exercise the same seven-sheet model that both the browser and report.mjs use.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {analysisRules,workbookSheets} from '../static/workbook.mjs';

const rules={exactSpend:12,harvestClicks:16,harvestOrders:1,harvestSpend:17,attributeOrders:2};
const plan={
  policy:'dialogue-codex-v10',ruleRevision:2,rules,period:'test',campaign:'demo',
  market:'US',currency:'USD',group:'demo',target:'demo',source:'test',basis:'test',
  review:{combinationMode:'pairs-first'},minSpend:12,minHarvestSpend:17,
  core:'rug',categories:{soft:'属性',cream:'颜色'},
  phrase:[],exact:[['gray rug','零单']],harvest:['small rug'],
  expand:[['soft','测试']],tests:[[['cream','soft'],'第一批','测试']]
};
const stats={
  counts:{raw:2,active:2,normalized:2,text:2,asin:0,negative_exact:0,negative_phrase:0},
  total:{},negatives:{phrase:[],exact:[]},
  terms:{'gray rug':{clicks:15,orders:0,spend:12},'small rug':{clicks:17,orders:1,spend:17}},
  roots:{soft:{clicks:12,orders:2},cream:{clicks:13,orders:2}}
};
const exportModel=(settings={},metrics=stats)=>workbookSheets(metrics,{...plan,...settings},assert);
const sheets=exportModel();
assert.deepEqual(sheets.map(x=>x.key),['base','phrase','exact','harvest','roots','expand','tests']);
const base=Object.fromEntries(sheets[0].rows);
assert.equal(base['分析规则'],'V10 · R2');
assert.match(base['本次精准否定条件'],/至少 12 USD/);
assert.match(base['本次优质词收割参考'],/超过 16 次，订单至少 1 单，花费至少 17 USD/);
assert.match(base['拓词属性条件'],/至少 2 单/);
assert.throws(()=>exportModel({rules:{...rules,harvestClicks:17}}),/收割样本不足/);
assert.throws(()=>exportModel({rules:{...rules,harvestOrders:2}}),/收割样本不足/);
assert.throws(()=>exportModel({rules:{...rules,attributeOrders:3},expand:[]}),/属性不足/);
assert.throws(()=>exportModel({rules:{...rules,attributeOrders:3},tests:[]}),/属性不足/);
assert.throws(()=>exportModel({rules:{...rules,exactSpend:13},minSpend:13}),/精准否定花费/);
assert.throws(()=>exportModel({rules:{...rules,harvestSpend:18},minHarvestSpend:18}),/优质词花费/);
assert.throws(()=>exportModel({minHarvestSpend:20}),/金额与规则快照不符/);
assert.throws(()=>exportModel({rules:{...rules,attributeOrders:'<img>'}}),/参数无效/);
assert.throws(()=>exportModel({currency:'CAD',minSpend:null}),/精准否定花费/);
const foreign=exportModel({currency:'CAD',minSpend:16.01,minHarvestSpend:22.68},
  {...stats,terms:{'gray rug':{orders:0,spend:16.01},'small rug':{clicks:17,orders:1,spend:22.68}}});
assert.match(Object.fromEntries(foreign[0].rows)['本次优质词收割参考'],/22.68 CAD/);

// An older V10 report does not have a revision or threshold snapshot.
const original={...plan,minSpend:15,minHarvestSpend:20};
delete original.rules;
delete original.ruleRevision;
assert.throws(()=>workbookSheets(stats,original,assert),/精准否定花费/);
const oldSheets=workbookSheets(stats,{...original,statisticsOnly:true},assert);
assert.equal(Object.fromEntries(oldSheets[0].rows)['分析规则'],'V10 · R1');
assert.equal(oldSheets.find(s=>s.key==='harvest').rows.length,0);

// Load only the app definitions. No startup calls, network access or real DOM are needed.
const app=readFileSync(new URL('../static/app.js',import.meta.url),'utf8').split('\ninit().catch(')[0];
const mock={addEventListener(){},querySelector(){return mock}};
const browser=vm.createContext({document:mock,location:{hash:'#rules/assistant'},sessionStorage:{getItem(){}},settings:plan,
                                original,snapshot:analysisRules});
const run=code=>vm.runInContext(code,browser);
run(app);
run("analysisRules=snapshot;cfg={...settings,combinationMode:'pairs-first'};showRules()");
assert.match(mock.innerHTML,/V10 · R2/);
assert.match(mock.innerHTML,/点击 &gt; 16，订单 ≥ 1，花费 ≥ 17 美元/);
assert.match(mock.innerHTML,/零订单，花费 ≥ 12 美元/);
assert.match(mock.innerHTML,/属性 ≥ 2 单/);
run("report={policy:settings.policy,plan:original,campaign:{currency:'USD'}}");
assert.equal(run('oldRules(report)'),true);
assert.match(run('reportEdition(report)'),/V10 · R1/);
assert.match(run("guidePanel('harvest',report)"),/超过 20 次、订单至少 2 单、历史花费至少 20 美元/);
run('cfg.ruleRevision=3;report.plan=settings');
assert.equal(run('oldRules(report)'),true);
assert.match(run("guidePanel('harvest',report)"),/超过 16 次、订单至少 1 单、历史花费至少 17 美元/);
assert.match(run("guidePanel('tests',report)"),/每个属性至少 2 单/);
assert.match(run("guidePanel('exact',report)"),/按 12 美元/);
run('cfg.ruleRevision=2');
assert.equal(run('oldRules(report)'),false);

// Only an authenticated admin gets the in-page editor. Confirm and revert
// regenerate both the quick lookup and the descriptive sections, not the chat.
run("cfg.canManageRules=false;showRules('assistant')");
assert.doesNotMatch(mock.innerHTML,/ruleDeskMount|规则助手/);
run("cfg.canManageRules=true;showRules('assistant')");
assert.match(mock.innerHTML,/ruleDeskMount/);
assert.match(mock.innerHTML,/class="rulesWorkspace"><div class="guideLayout currentGuide"[\s\S]*class="guideList"[\s\S]*class="rdLauncher"[\s\S]*<aside id="ruleDeskMount"/);
assert.doesNotMatch(mock.innerHTML.split('class="rulesWorkspace"')[0],/data-do="ruleDesk"/);
run("route='rules';updateRuleGuide({ruleRevision:3,rules:{...cfg.rules,harvestSpend:25}})");
assert.match(mock.textContent,/R3/);
assert.match(mock.innerHTML,/花费 ≥ 25 美元/);
assert.match(mock.innerHTML,/历史花费至少 25 美元/);
run("updateRuleGuide({ruleRevision:4,rules:settings.rules})");
assert.match(mock.textContent,/R4/);
assert.match(mock.innerHTML,/花费 ≥ 17 美元/);
assert.doesNotMatch(mock.innerHTML,/花费 ≥ 25 美元/);
