import {useEffect,useRef,useState} from 'react'
import {createRoot} from 'react-dom/client'
import * as charts from 'echarts/core'
import {BarChart} from 'echarts/charts'
import {GridComponent,TooltipComponent} from 'echarts/components'
import {CanvasRenderer} from 'echarts/renderers'
import './style.css'

charts.use([BarChart,GridComponent,TooltipComponent,CanvasRenderer])
type Totals={orders:number;net_cents:number;refund_cents:number}
type Metric={total:Totals;groups:(Totals & {label:string})[]}
type Order={order_id:string;order_date:string;city:string;product:string;quantity:number;unit_price:string;refund_amount:string}
type Driver={label:string;delta_cents:number}
type Answer={summary:string;status:string;mode:string;model_note:string;citations:{id:string;title:string;text:string}[];tools:string[];evidence:{drivers?:Record<string,Driver[]>;previous_window?:string[];current_window?:string[]}}
type Imported={accepted:number;rejected:number;errors:{record:number;order_id:string;reason:string}[]}
const yuan=(n:number)=>'¥'+(n/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2})
async function api<T>(path:string,body?:unknown,method='POST'):Promise<T>{
 const res=await fetch('/api'+path,body===undefined?undefined:{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
 if(!res.ok){const data=await res.json().catch(()=>({}));throw new Error(typeof data.detail==='string'?data.detail:JSON.stringify(data.detail??res.status))}
 return res.json()
}
function Bar({data}:{data:Metric['groups']}){
 const target=useRef<HTMLDivElement>(null)
 useEffect(()=>{
  if(!target.current)return
  const chart=charts.init(target.current)
  chart.setOption({grid:{left:65,right:25,top:20,bottom:50},tooltip:{trigger:'axis'},xAxis:{type:'category',data:data.map(r=>r.label),axisLabel:{rotate:28}},yAxis:{type:'value',name:'元'},series:[{type:'bar',data:data.map(r=>r.net_cents/100),itemStyle:{color:'#207b69',borderRadius:[5,5,0,0]}}]})
  const observer=new ResizeObserver(()=>chart.resize());observer.observe(target.current)
  return()=>{observer.disconnect();chart.dispose()}
 },[data])
 return <div ref={target} className="chart" aria-label="净销售额柱状图"/>
}
function App(){
 const [start,setStart]=useState('2026-11-23'),[end,setEnd]=useState('2026-11-29'),[dimension,setDimension]=useState('city')
 const [metric,setMetric]=useState<Metric>(),[orders,setOrders]=useState<Order[]>([]),[total,setTotal]=useState(0),[page,setPage]=useState(0)
 const [question,setQuestion]=useState('本周净销售额为什么下降？'),[answer,setAnswer]=useState<Answer>()
 const [result,setResult]=useState<Imported>(),[error,setError]=useState(''),[busy,setBusy]=useState(''),[edit,setEdit]=useState<Order>()
 const params=()=>new URLSearchParams({start,end,dimension})
 async function refresh(next=page){
  const q=params()
  const [m,o]=await Promise.all([api<Metric>('/metrics?'+q),api<{orders:Order[];total:number}>('/orders?'+q+'&offset='+next*20+'&limit=20')])
  setMetric(m);setOrders(o.orders);setTotal(o.total);setPage(next)
 }
 async function run(label:string,task:()=>Promise<void>){
  setError('');setBusy(label)
  try{await task()}catch(e){setError(e instanceof Error?e.message:String(e))}finally{setBusy('')}
 }
 useEffect(()=>{void run('加载',()=>refresh(0))},[])
 const importCsv=async (file:File)=>{if(file.size>2_000_000)throw new Error('CSV 超过 2 MB');setResult(await api<Imported>('/import',{csv:await file.text()}));setAnswer(undefined);await refresh(0)}
 return <main>
  <header><small>MERCHANT GROWTH AI COPILOT / V4 REFERENCE</small><h1>商家经营分析工作台</h1><p>用订单数据解释净销售额变动，让每个数字都能追溯。</p></header>
  <section aria-label="数据导入"><h2>01 / 订单数据</h2><div className="row"><button disabled={!!busy} onClick={()=>void run('导入样例',async()=>{setResult(await api<Imported>('/demo',{}));setAnswer(undefined);await refresh(0)})}>载入样例订单</button><label>导入 UTF-8 CSV <input type="file" accept=".csv,text/csv" disabled={!!busy} onChange={e=>{const f=e.currentTarget.files?.[0];e.currentTarget.value='';if(f)void run('导入CSV',()=>importCsv(f))}}/></label></div>
  {result&&<div role="status"><p>导入成功 {result.accepted} 条；拒绝 {result.rejected} 条。</p>{result.errors.length>0&&<details><summary>查看异常记录</summary><ul>{result.errors.map(e=><li key={e.record}>记录 {e.record} / {e.order_id}：{e.reason}</li>)}</ul></details>}</div>}</section>
  <section><h2>02 / 经营看板</h2><form className="row" onSubmit={e=>{e.preventDefault();setAnswer(undefined);void run('查询',()=>refresh(0))}}><label>开始 <input type="date" required value={start} onChange={e=>{setStart(e.target.value);setAnswer(undefined)}}/></label><label>结束 <input type="date" required value={end} onChange={e=>{setEnd(e.target.value);setAnswer(undefined)}}/></label><label>维度 <select value={dimension} onChange={e=>setDimension(e.target.value)}><option value="city">城市</option><option value="product">商品</option><option value="date">日期</option></select></label><button disabled={!!busy}>查询</button></form>
  {metric&&<><div className="cards"><div>净销售额<strong>{yuan(metric.total.net_cents)}</strong></div><div>退款<strong>{yuan(metric.total.refund_cents)}</strong></div><div>订单<strong>{metric.total.orders}</strong></div></div>{metric.groups.length>0?<Bar data={metric.groups}/>:<p>这个统计窗口暂无订单。</p>}</>}
  <details><summary>订单明细（{total} 条）</summary><div className="scroll"><table><thead><tr>{['订单','日期','城市','商品','数量','单价','退款','操作'].map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>{orders.map(o=><tr key={o.order_id}><td>{o.order_id}</td><td>{o.order_date}</td><td>{o.city}</td><td>{o.product}</td><td>{o.quantity}</td><td>{o.unit_price}</td><td>{o.refund_amount}</td><td><button disabled={!!busy} onClick={()=>setEdit(o)}>编辑</button></td></tr>)}</tbody></table></div><div className="row"><button disabled={!!busy||page===0} onClick={()=>void run('上一页',()=>refresh(page-1))}>上一页</button><span>第 {page+1} 页</span><button disabled={!!busy||(page+1)*20>=total} onClick={()=>void run('下一页',()=>refresh(page+1))}>下一页</button></div></details>
  {edit&&<form className="row" onSubmit={e=>{e.preventDefault();void run('保存',async()=>{await api('/orders/'+encodeURIComponent(edit.order_id),edit,'PUT');setEdit(undefined);setAnswer(undefined);await refresh(page)})}}><strong>编辑 {edit.order_id}</strong>{([['order_date','日期'],['city','城市'],['product','商品'],['quantity','数量'],['unit_price','单价'],['refund_amount','退款']] as const).map(([key,label])=><label key={key}>{label} <input required aria-label={label} type={key==='order_date'?'date':'text'} value={edit[key]} onChange={e=>setEdit({...edit,[key]:key==='quantity'?Number(e.target.value):e.target.value})}/></label>)}<button disabled={!!busy}>保存</button><button type="button" onClick={()=>setEdit(undefined)}>取消</button></form>}</section>
  <section><h2>03 / 经营助手</h2><form onSubmit={e=>{e.preventDefault();setAnswer(undefined);void run('生成报告',async()=>setAnswer(await api<Answer>('/agent',{question,start,end})) )}}><label>经营问题<textarea maxLength={500} required value={question} onChange={e=>setQuestion(e.target.value)}/></label><button disabled={!!busy}>生成分析报告</button></form>
  {answer&&<article aria-live="polite"><h3>分析报告</h3><p>{answer.summary}</p>{answer.evidence.current_window&&<p>本期 {answer.evidence.current_window.join(' 至 ')} ｜ 上期 {answer.evidence.previous_window?.join(' 至 ')}</p>}{answer.evidence.drivers&&Object.entries(answer.evidence.drivers).map(([key,rows])=><details key={key}><summary>{key==='city'?'城市':'商品'}变化贡献</summary><ul>{rows.map(r=><li key={r.label}>{r.label}：{yuan(r.delta_cents)}</li>)}</ul></details>)}<p>运行模式：{answer.mode}；调用：{answer.tools.join('、')||'无'}</p>{answer.citations.map(c=><details key={c.id}><summary>规则出处：{c.title}</summary><p>{c.text}</p></details>)}{answer.model_note&&<p>模型建议（未核实）：{answer.model_note}</p>}</article>}</section>
  <div aria-live="polite">{busy&&<p>正在{busy}…</p>}{error&&<p className="error" role="alert">{error}</p>}</div>
 </main>
}
createRoot(document.getElementById('root')!).render(<App/>)
