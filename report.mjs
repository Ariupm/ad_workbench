// Export reviewed decisions against the canonical metrics. No ad platform access.
import {workbookSheets} from './static/workbook.mjs';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
import {FileBlob, SpreadsheetFile, Workbook} from '@oai/artifact-tool';

const [statsPath, planPath, output] = process.argv.slice(2);
assert(output && /\.xlsx$/i.test(output),'Usage: node report.mjs stats.json plan.json new.xlsx');
const read = async path => JSON.parse((await fs.readFile(path,'utf8')).replace(/^\uFEFF/,''));
const [s,p] = await Promise.all([read(statsPath),read(planPath)]);
const layout=workbookSheets(s,p,assert);
const names=layout.map(x=>x.name), headers=layout.map(x=>x.headers), sets=layout.map(x=>x.rows);
const wb=Workbook.create({defaultFont:'Calibri'});
const sheets=names.map(name=>wb.worksheets.add(name));
const widths=layout.map(x=>x.widths);
const money=p.currency==='USD'?'"$"#,##0.00':'#,##0.00';
const ratio=(a,b)=>'=IF(OR(COUNT('+a+','+b+')<>2,'+b+'=0),"n.a.",'+a+'/'+b+')';
const printValue=x=>x==null?'n.a.':(typeof x==='string' && x.startsWith('=')?"'"+x:x);
const len=x=>Array.from(String(x)).reduce((n,c)=>n+(c.charCodeAt(0)>255?2:1),0);
const matrix=[];
for(const [i,sheet] of sheets.entries()){
  const data=[headers[i],...sets[i]].map(row=>row.map(printValue));
  const h=data.length,w=headers[i].length,r=sheet.getRangeByIndexes(0,0,h,w);
  r.values=data;
  if(h>1){
    const table=sheet.tables.add(r,true,'SearchTermReport'+i);
    table.style='TableStyleLight1';
    table.showFilterButton=true;
    table.showBandedRows=false;
  }
  r.format.font={name:'Calibri',size:11,color:'#223C36'};
  r.format.verticalAlignment='center';r.format.wrapText=true;
  for(let j=0;j<w;j++)sheet.getCell(0,j).format.columnWidth=widths[i][j];
  for(let k=0;k<h;k++){
    const lines=Math.max(...data[k].map((v,j)=>typeof v==='string'?Math.ceil(len(v)/(widths[i][j]*0.82)):1));
    sheet.getCell(k,0).format.rowHeight=Math.max(k?23:28,lines*18+6);
  }
  const hd=sheet.getRangeByIndexes(0,0,1,w);
  hd.format.fill='#D9EDE7';hd.format.font={name:'Calibri',size:11,bold:true,color:'#173B32'};
  hd.format.horizontalAlignment='center';
  sheet.freezePanes.freezeRows(1);
  if(!i){
    for(const addr of ['B6:B11','B16','B22:B24'])sheet.getRange(addr).setNumberFormat('#,##0');
    for(const addr of ['B13:B15','B19'])sheet.getRange(addr).setNumberFormat(money);
    for(const addr of ['B12','B17:B18'])sheet.getRange(addr).setNumberFormat('0.00%');
    for(const addr of ['B6:B19','B22:B24'])sheet.getRange(addr).format.horizontalAlignment='right';
    for(const [addr,a,b] of [['B12','B11','B10'],['B13','B14','B11'],['B17','B16','B11'],['B18','B14','B15'],['B19','B14','B16']])sheet.getRange(addr).formulas=[[ratio(a,b)]];
    sheet.getRange('A19:B19').format.fill='#D9EDE7';sheet.getRange('A19:B19').format.font.bold=true;
  }else if(h>1){
    const cols=layout[i].formats;
    for(const [idx,fmt] of ['#,##0',money,'0.00%'].entries())for(const c of cols[idx]){
      const col=sheet.getRange(c+'2:'+c+h);
      col.setNumberFormat(fmt);col.format.horizontalAlignment='right';
    }

    for(const [dest,a,b] of layout[i].formulas){
      sheet.getRange(dest+'2').formulas=[[ratio(a+'2',b+'2')]];
      if(h>2)sheet.getRange(dest+'2:'+dest+h).fillDown();
    }
  }
  matrix.push(data);
}
wb.recalculate();
const exported=await SpreadsheetFile.exportXlsx(wb);
await fs.writeFile(output,exported.data,{flag:'wx'});
const check=await SpreadsheetFile.importXlsx(await FileBlob.load(output));
assert.deepEqual(check.worksheets.items.map(s=>s.name),names);
for(const [i,expected] of matrix.entries()){
  const sheet=check.worksheets.getItem(names[i]);
  const actual=sheet.getRangeByIndexes(0,0,expected.length,headers[i].length).values;
  for(const [k,row] of expected.entries())for(const [j,v] of row.entries()){
    const got=actual[k][j];
    assert(typeof v==='number'?typeof got==='number' && Math.abs(v-got)<1e-7:(v==='' && got==null)||got===v||v==="'"+got, names[i]+' ['+(k+1)+','+(j+1)+'] 期望 '+v+' 读到 '+got);
  }
}
console.log(JSON.stringify(Object.fromEntries(names.map((name,i)=>[name,sets[i].length]))));
