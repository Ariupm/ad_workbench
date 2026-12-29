"""Use the same effective month and direction for both legs of a USD threshold."""
from decimal import Decimal
import catalog

def rate_for_month(currency, month):
    if currency=='USD':return 1.0
    key='ebay_settlement_currency_options'
    tool=catalog.lx.call('search',toolId=key)
    if tool.get('toolType')!='read' or tool.get('toolId')!=key:raise ValueError()
    rates={}
    offset=0
    while True:
        obj=catalog.lx.call('action',toolId=key,params=dict(date=month,end_date=month,is_list=1,offset=offset,length=200))
        if str(obj.get('code'))!='1' or not isinstance(obj.get('list'),list):raise ValueError()
        rows=obj['list']
        for row in rows:
            code=row.get('code')
            if (row.get('date')!=month or code not in ('USD',currency) or
                    row.get('target_code')!='CNY' or str(row.get('is_cny'))!='1'):continue
            rate=Decimal(str(row['rate_long']))
            if not rate.is_finite() or rate<=0 or (code in rates and rates[code]!=rate):
                raise ValueError()
            rates[code]=rate
        offset+=len(rows)
        if offset>=int(obj.get('total',offset)):break
        if len(rows)!=200 or offset>=2000:raise ValueError()
    if currency=='CNY':rates['CNY']=Decimal(1)
    return float(rates['USD']/rates[currency])
