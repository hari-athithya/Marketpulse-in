'use strict';
const $=(s,r=document)=>r.querySelector(s);
const ls=(k,d)=>{try{return JSON.parse(localStorage.getItem(k))??d}catch(e){return d}};
const save=(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v))}catch(e){}};
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const U=JSON.parse($('#universe-data').textContent),byName=Object.fromEntries(U.map(e=>[e.name,e]));
const grp=e=>e.market==='India'?(e.kind==='etf'?'India ETFs':'India Stocks'):e.market;
const GROUPS=['All','Watchlist','India Stocks','India ETFs','US','Crypto','Forex','Commodities'];
const PRESETS={oversold:['Oversold RSI<35',q=>q.rsi!=null&&q.rsi<35],overbought:['Overbought RSI>70',q=>q.rsi!=null&&q.rsi>70],movers:['Big movers ±2%',q=>Math.abs(q.change)>=2],buys:['Buy signals',q=>q.signal==='buy']};
const SORTS={'chg-desc':['change',-1],'chg-asc':['change',1],'price-desc':['price',-1],'rsi-asc':['rsi',1],'rsi-desc':['rsi',-1],'vol-desc':['avg_volume_3m',-1]};
let Q={},IDX={},FL={},W=ls('mp_watch',[]),P=ls('mp_portfolio',[]),busy=false,cur=null,range='1D',newsLoaded=false;
const S={g:'All',sec:'All',pre:'',sig:'all',sort:'chg-desc',q:''};
const ok=q=>!!q&&q.status==='ok'&&q.price>0;
const val=(e,f)=>ok(Q[e.name])?Q[e.name][f]:null;
function money(e,v){v=+v;if(!Number.isFinite(v))return '—';const c=e&&e.currency,sym=c==='INR'?'₹':c==='USD'?'$':'',d=(c==='FX'||v<1)?4:2;
  return sym+v.toLocaleString(c==='INR'?'en-IN':'en-US',{minimumFractionDigits:d,maximumFractionDigits:d})}
const pill=v=>`<span class="pill ${v>0?'up':v<0?'dn':''}">${v>0?'▲':v<0?'▼':'•'} ${Math.abs(v).toFixed(2)}%</span>`;
const badge=s=>s?`<span class="badge ${esc(s)}">${esc(s).toUpperCase()}</span>`:'<span class="muted">—</span>';
const rsiBar=r=>r==null?'—':`<span class="rsi"><i class="${r<35?'lo':r>70?'hi':''}" style="width:${r}%"></i></span>${r}`;
function tm(iso){const d=new Date(iso);return iso&&!isNaN(d)?d.toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour12:false}):'—'}
function toast(m){const t=$('#toast');t.textContent=m;t.classList.add('show');clearTimeout(toast.t);toast.t=setTimeout(()=>t.classList.remove('show'),2400)}
function why(q){if(q.rsi==null)return 'Not enough history for RSI.';const r=q.rsi<35?'oversold':q.rsi>70?'overbought':'neutral';return `RSI ${q.rsi} is ${r}; today ${q.change>0?'+':''}${q.change}%.`}

function chips(el,items,curv,attr){el.innerHTML=items.map(([k,l])=>`<button class="${k===curv?'on':''}" ${attr}="${esc(k)}">${esc(l)}</button>`).join('')}
function visible(){const list=U.filter(e=>{
  if(S.g==='Watchlist'){if(!W.includes(e.name))return false}else if(S.g!=='All'&&grp(e)!==S.g)return false;
  if(S.sec!=='All'&&e.sector!==S.sec)return false;
  if(S.q&&!(e.name+' '+e.symbol+' '+e.sector).toLowerCase().includes(S.q))return false;
  const q=Q[e.name];
  if(S.sig!=='all'&&!(ok(q)&&q.signal===S.sig))return false;
  if(S.pre&&!(ok(q)&&PRESETS[S.pre][1](q)))return false;
  return true});
  list.sort((a,b)=>{if(S.sort==='name')return a.name.localeCompare(b.name);const[f,d]=SORTS[S.sort],x=val(a,f),y=val(b,f);
    if(x==null&&y==null)return 0;if(x==null)return 1;if(y==null)return -1;return(x-y)*d});return list}
function row(e){const q=Q[e.name],st=W.includes(e.name);
  const nm=`<td><button class="star${st?' on':''}" data-star="${esc(e.name)}" aria-label="Toggle watchlist">★</button></td><td class="nm" data-open="${esc(e.name)}"><b>${esc(e.name)}</b><small>${esc(e.sector)} · ${esc(e.symbol)}</small></td>`;
  if(!ok(q))return `<tr>${nm}<td colspan="5" class="muted">Data unavailable</td></tr>`;
  return `<tr>${nm}<td class="${FL[e.name]||''}">${money(e,q.price)}${q.stale?` <small>stale ${esc(tm(q.as_of))}</small>`:''}</td><td>${pill(q.change)}</td><td class="hm">${rsiBar(q.rsi)}</td><td>${badge(q.signal)}</td><td class="hm muted">${q.avg_volume_3m==null?'—':q.avg_volume_3m.toLocaleString('en-IN')}</td></tr>`}
function movers(){const pool=U.filter(e=>(S.g==='All'||S.g==='Watchlist'||grp(e)===S.g)&&ok(Q[e.name])).sort((a,b)=>Q[b.name].change-Q[a.name].change);
  const card=e=>`<div class="mc" data-open="${esc(e.name)}"><b>${esc(e.name)}</b><span>${money(e,Q[e.name].price)}</span>${pill(Q[e.name].change)}</div>`;
  $('#gainers').innerHTML=pool.filter(e=>Q[e.name].change>0).slice(0,4).map(card).join('')||'<span class="muted">No gainers</span>';
  $('#losers').innerHTML=pool.filter(e=>Q[e.name].change<0).slice(-4).reverse().map(card).join('')||'<span class="muted">No losers</span>'}
function ticker(){const h=Object.entries(IDX).map(([n,q])=>`<span class="ti"><b>${esc(n)}</b> ${ok(q)?`${Math.round(q.price).toLocaleString('en-IN')} <i class="${q.change>=0?'upt':'dnt'}">${q.change>=0?'▲':'▼'} ${Math.abs(q.change).toFixed(2)}%</i>`:'—'}</span>`).join('');
  $('#ticker').innerHTML=h?`<div class="tk">${h}${h}</div>`:''}
function render(){
  chips($('#gchips'),GROUPS.map(g=>[g,g==='Watchlist'?`★ Watchlist (${W.length})`:g]),S.g,'data-g');
  const secs=[...new Set(U.filter(e=>S.g==='All'||S.g==='Watchlist'||grp(e)===S.g).map(e=>e.sector))];
  chips($('#schips'),[['All','All sectors'],...secs.map(s=>[s,s])],S.sec,'data-s');
  chips($('#pchips'),Object.entries(PRESETS).map(([k,v])=>[k,v[0]]),S.pre,'data-p');
  const list=visible();$('#rows').innerHTML=list.map(row).join('');$('#empty').hidden=list.length>0;
  movers();ticker();if(cur)drawD()}

async function load(force){if(busy)return;busy=true;$('#refresh').classList.add('spin');
  const slow=setTimeout(()=>{$('#asof').textContent='Waking up the server…'},6000);
  try{const f=force?'?force=1':'';
    const[s,i]=await Promise.all([fetch('/api/stocks'+f).then(r=>r.json()),fetch('/api/indices'+f).then(r=>r.json()).catch(()=>null)]);
    FL={};for(const[n,q]of Object.entries(s.items||{})){const o=Q[n];if(ok(q)&&ok(o)&&o.price!==q.price)FL[n]=q.price>o.price?'fu':'fd'}
    Q=s.items||{};if(i)IDX=i.items||{};render();FL={};checkAlerts();
    $('#dot').className='dot '+(s.market_open?'live':'idle');
    $('#asof').textContent=(s.market_open?'India market open':'India market closed')+' · updated '+tm(s.as_of);
  }catch(e){$('#asof').textContent='Server unreachable. Retrying…';$('#dot').className='dot'}
  finally{clearTimeout(slow);busy=false;$('#refresh').classList.remove('spin')}}

function drawD0(){const e=byName[cur],q=Q[cur];if(!e)return;
  $('#dbody').innerHTML=`<h2>${esc(e.name)}</h2><p class="muted">${esc(e.symbol)} · ${esc(e.sector)} · ${esc(grp(e))}</p>`+
  (ok(q)?`<div class="big">${money(e,q.price)} ${pill(q.change)}</div><p>${badge(q.signal)} <span class="muted">${esc(why(q))}</span></p>`:'<p>Data unavailable right now.</p>')+
  `<div class="rng">${['1m','5m','15m','1h','1D','1W'].map(r=>`<button data-r="${r}" class="${r===range?'on':''}">${r}</button>`).join('')}</div><div class="rng"><button data-ct="${ctype==='candle'?'line':'candle'}" class="tg">${ctype==='candle'?'📈 Line':'🕯 Candles'}</button><button data-sma class="tg${showSma?' on':''}">SMA 20/50</button><button data-ind class="tg${showInd?' on':''}">RSI · MACD</button><button data-alert class="tg">🔔 Alert</button></div><div id="ohlc" class="ohlc muted">Hover the chart for OHLC</div><div id="chart" class="chart muted">Loading chart…</div>${stats(e)}
  <div class="acts"><button class="btn" data-star="${esc(e.name)}">${W.includes(e.name)?'★ Remove from watchlist':'☆ Add to watchlist'}</button><button class="btn pri" data-addp="${esc(e.name)}">+ Portfolio</button></div>`}
let CD=null,DT=null,ctype='candle',showSma=true,showInd=true,liveT=null,lastC=0,AL=ls('mp_alerts',[]);
const INTRA=['1m','5m','15m','1h'];
const ema=(a,n)=>{const k=2/(n+1);let p=a[0];return a.map(v=>p=v*k+p*(1-k))};
function rsiS(a,n=14){const r=a.map(()=>null);if(a.length<=n)return r;let g=0,l=0;for(let i=1;i<=n;i++){const d=a[i]-a[i-1];d>0?g+=d:l-=d}g/=n;l/=n;r[n]=100-100/(1+g/(l||1e-9));
  for(let i=n+1;i<a.length;i++){const d=a[i]-a[i-1];g=(g*(n-1)+Math.max(d,0))/n;l=(l*(n-1)+Math.max(-d,0))/n;r[i]=100-100/(1+g/(l||1e-9))}return r}
function setAlert(){const q=Q[cur];if(!ok(q))return toast('Price unavailable');const v=parseFloat(prompt(`Alert ${cur} when price reaches (now ${q.price}):`));if(!(v>0))return;
  AL.push({name:cur,dir:v>q.price?'above':'below',price:v});save('mp_alerts',AL);try{Notification.requestPermission()}catch(e){}toast(`Alert set: ${cur} ${v>q.price?'≥':'≤'} ${v}`)}
function checkAlerts(){AL=AL.filter(a=>{const q=Q[a.name];if(!ok(q))return true;const hit=a.dir==='above'?q.price>=a.price:q.price<=a.price;
  if(hit){const m=`${a.name} reached ${a.price} (now ${q.price})`;toast('🔔 '+m);try{if(Notification.permission==='granted')new Notification('MarketPulse alert',{body:m})}catch(e){}}return !hit});save('mp_alerts',AL)}
function live(){if(!cur||document.hidden)return;if(INTRA.includes(range)||Date.now()-lastC>55000)chart()}
const sma=(a,n)=>a.map((_,i)=>i<n-1?null:a.slice(i-n+1,i+1).reduce((x,y)=>x+y,0)/n);
async function chart(){const n=cur,r=range;lastC=Date.now();
  try{const d=await fetch(`/api/chart/${encodeURIComponent(n)}?period=${r}`).then(x=>x.json());if(n!==cur||r!==range)return;
    CD=(d.candles||[]).length>1?d.candles:null;if(CD)paint();else if($('#chart'))$('#chart').textContent='Chart unavailable for this range.'}
  catch(e){if(n===cur&&$('#chart'))$('#chart').textContent='Chart unavailable.'}}
async function detail(){const n=cur;try{const d=await fetch('/api/detail/'+encodeURIComponent(n)).then(x=>x.json());if(n!==cur)return;DT=d.status==='ok'?d:null;drawD()}catch(e){}}
function stats(e){const d=DT;if(!d)return '<div class="muted stats">Loading key stats…</div>';
  const pos=Math.max(0,Math.min(100,(d.price-d.low_52w)/((d.high_52w-d.low_52w)||1)*100));
  const rt=Object.entries(d.returns).map(([k,v])=>`<div><small>${k}</small>${v==null?'—':pill(v)}</div>`).join('');
  const ma=[['SMA 20',d.sma20],['SMA 50',d.sma50],['SMA 200',d.sma200]].map(([k,v])=>`<div><small>${k}</small><b>${v==null?'—':money(e,v)}</b>${v==null?'':`<span class="${d.price>=v?'upt':'dnt'}">${d.price>=v?'price above':'price below'}</span>`}</div>`).join('');
  return `<div class="stats"><h4>52-week range</h4><div class="rg"><span>${money(e,d.low_52w)}</span><div class="rb"><i style="left:${pos}%"></i></div><span>${money(e,d.high_52w)}</span></div><small>${pill(d.from_high_pct)} from 52w high · ${pill(d.from_low_pct)} from 52w low</small><h4>Returns</h4><div class="gr">${rt}</div><h4>Trend</h4><div class="gr">${ma}<div><small>Avg volume</small><b>${d.avg_volume==null?'—':d.avg_volume.toLocaleString('en-IN')}</b></div></div></div>`}
function paint(hi=-1){const box=$('#chart');if(!box||!CD)return;let cv=$('#cv');
  if(!cv){box.innerHTML='<canvas id="cv"></canvas>';cv=$('#cv');
    cv.addEventListener('mousemove',ev=>{const r=cv.getBoundingClientRect(),i=Math.floor((ev.clientX-r.left)/(r.width-60)*CD.length);paint(i>=0&&i<CD.length?i:-1)});
    cv.addEventListener('mouseleave',()=>paint(-1))}
  const dpr=window.devicePixelRatio||1,W=box.clientWidth,H=box.clientHeight;cv.width=W*dpr;cv.height=H*dpr;cv.style.width=W+'px';cv.style.height=H+'px';
  const g=cv.getContext('2d');g.scale(dpr,dpr);const cs=getComputedStyle(document.documentElement),mu=cs.getPropertyValue('--mu').trim(),up=cs.getPropertyValue('--up').trim(),dn=cs.getPropertyValue('--dn').trim();
  const n=CD.length,pw=W-60,ph=showInd?H*.56:H*.78,mn=Math.min(...CD.map(c=>c.l)),mx=Math.max(...CD.map(c=>c.h)),sp=(mx-mn)||1,y=v=>8+(mx-v)/sp*(ph-16),x=i=>(i+.5)*pw/n,bw=Math.max(1,pw/n*.7),vm=Math.max(...CD.map(c=>c.v||0))||1;
  g.font='11px sans-serif';g.lineWidth=1;
  for(let k=0;k<5;k++){const v=mn+sp*k/4,yy=y(v);g.strokeStyle=mu+'33';g.beginPath();g.moveTo(0,yy);g.lineTo(pw,yy);g.stroke();g.fillStyle=mu;g.fillText(v.toFixed(v<1?4:2),pw+6,yy+4)}
  CD.forEach((c,i)=>{const col=c.c>=c.o?up:dn,vh=(c.v||0)/vm*(ph*.18);g.fillStyle=col+'55';g.fillRect(x(i)-bw/2,ph-vh,bw,vh);
    if(ctype==='candle'){g.strokeStyle=col;g.fillStyle=col;g.beginPath();g.moveTo(x(i),y(c.h));g.lineTo(x(i),y(c.l));g.stroke();g.fillRect(x(i)-bw/2,Math.min(y(c.o),y(c.c)),bw,Math.max(1,Math.abs(y(c.o)-y(c.c))))}});
  if(ctype==='line'){g.beginPath();CD.forEach((c,i)=>i?g.lineTo(x(i),y(c.c)):g.moveTo(x(i),y(c.c)));g.strokeStyle=CD[n-1].c>=CD[0].c?up:dn;g.lineWidth=2;g.stroke();g.lineWidth=1}
  if(showSma){const cl=CD.map(c=>c.c);[[20,'#f59e0b'],[50,'#38bdf8']].forEach(([p,col])=>{let st=false;g.beginPath();sma(cl,p).forEach((v,i)=>{if(v==null)return;st?g.lineTo(x(i),y(v)):g.moveTo(x(i),y(v));st=true});g.strokeStyle=col;g.stroke()})}
  {const lc=CD[n-1].c,ly=y(lc),lcol=lc>=CD[n-1].o?up:dn;g.setLineDash([4,4]);g.strokeStyle=lcol;g.beginPath();g.moveTo(0,ly);g.lineTo(pw,ly);g.stroke();g.setLineDash([]);g.fillStyle=lcol;g.fillRect(pw,ly-8,58,16);g.fillStyle='#fff';g.fillText(lc.toFixed(lc<1?4:2),pw+4,ly+4)}
  if(showInd){const cl=CD.map(c=>c.c),t1=ph+14,h1=H*.17,t2=t1+h1+16,h2=H*.17,ry=v=>t1+h1-v/100*h1;
    g.strokeStyle=mu+'55';[30,70].forEach(v=>{g.beginPath();g.moveTo(0,ry(v));g.lineTo(pw,ry(v));g.stroke()});g.fillStyle=mu;g.fillText('RSI 14',4,t1+10);
    g.beginPath();let s1=false;rsiS(cl).forEach((v,i)=>{if(v==null)return;s1?g.lineTo(x(i),ry(v)):g.moveTo(x(i),ry(v));s1=true});g.strokeStyle='#a78bfa';g.stroke();
    const e12=ema(cl,12),e26=ema(cl,26),ml=e12.map((v,i)=>v-e26[i]),sg=ema(ml,9),hs=ml.map((v,i)=>v-sg[i]),m=Math.max(...ml.map(Math.abs),...hs.map(Math.abs))||1,my=v=>t2+h2/2-v/m*(h2/2);
    g.fillStyle=mu;g.fillText('MACD 12·26·9',4,t2+10);hs.forEach((v,i)=>{g.fillStyle=(v>=0?up:dn)+'99';g.fillRect(x(i)-bw/2,Math.min(my(v),my(0)),bw,Math.abs(my(v)-my(0))||1)});
    [[ml,'#38bdf8'],[sg,'#f59e0b']].forEach(([a,col])=>{g.beginPath();a.forEach((v,i)=>i?g.lineTo(x(i),my(v)):g.moveTo(x(i),my(v)));g.strokeStyle=col;g.stroke()})}
  if(hi>=0){const c=CD[hi],e=byName[cur];g.strokeStyle=mu;g.beginPath();g.moveTo(x(hi),0);g.lineTo(x(hi),H);g.stroke();
    const dt=new Date(c.x).toLocaleString('en-IN',{dateStyle:'medium',...(INTRA.includes(range)?{timeStyle:'short'}:{})});
    $('#ohlc').innerHTML=`${esc(dt)} · O ${money(e,c.o)} H ${money(e,c.h)} L ${money(e,c.l)} C ${money(e,c.c)} · Vol ${(c.v||0).toLocaleString('en-IN')}`}}
function drawD(){drawD0();if(CD)paint()}
function openD(n){cur=n;range='1D';CD=null;DT=null;drawD();$('#drawer').classList.add('open');$('#scrim').classList.add('open');$('#drawer').setAttribute('aria-hidden','false');chart();detail();clearInterval(liveT);liveT=setInterval(live,15000)}
function closeD(){clearInterval(liveT);cur=null;CD=null;DT=null;$('#drawer').classList.remove('open');$('#scrim').classList.remove('open');$('#drawer').setAttribute('aria-hidden','true')}

function renderP(){const tot={};
  $('#pbody').innerHTML=P.length?P.map((h,i)=>{const e=byName[h.name],q=Q[h.name],b=`<td><b>${esc(h.name)}</b></td><td>${esc(h.qty)}</td><td>${money(e,h.bp)}</td>`;
    if(!e||!ok(q))return `<tr>${b}<td class="muted" colspan="2">Data unavailable</td><td><button class="x" data-del="${i}" aria-label="Remove">✕</button></td></tr>`;
    const t=tot[e.currency]=tot[e.currency]||{inv:0,now:0},inv=h.bp*h.qty,now=q.price*h.qty,pl=now-inv;t.inv+=inv;t.now+=now;
    return `<tr>${b}<td>${money(e,q.price)}</td><td class="${pl>=0?'upt':'dnt'}">${pl>=0?'+':'−'}${money(e,Math.abs(pl))} (${(pl/inv*100).toFixed(2)}%)</td><td><button class="x" data-del="${i}" aria-label="Remove">✕</button></td></tr>`}).join('')
    :'<tr><td colspan="6" class="muted">No holdings yet. Add one above or from a stock’s detail panel.</td></tr>';
  $('#psum').innerHTML=Object.entries(tot).map(([c,t])=>{const e={currency:c},pl=t.now-t.inv;
    return `<div class="sc"><small>${c==='FX'?'Rates':esc(c)} value</small><b>${money(e,t.now)}</b><span class="${pl>=0?'upt':'dnt'}">${pl>=0?'+':'−'}${money(e,Math.abs(pl))} (${(pl/t.inv*100).toFixed(2)}%)</span><small>Invested ${money(e,t.inv)}</small></div>`}).join('')}
function addP(){const name=$('#pn').value.trim(),qty=parseInt($('#pq').value,10),bp=parseFloat($('#pb').value);
  if(!byName[name])return toast('Pick a name from the list');if(!(qty>0)||!(bp>0))return toast('Quantity and price must be above 0');
  P.push({name,qty,bp});save('mp_portfolio',P);['#pn','#pq','#pb'].forEach(s=>$(s).value='');renderP();toast('Added to portfolio')}
async function news(){const b=$('#nbody');b.textContent='Loading news…';
  try{const d=await fetch('/api/news').then(r=>r.json());b.replaceChildren();
    if(!(d.items||[]).length){b.textContent='News unavailable right now.';return}
    d.items.forEach(it=>{const link=/^https?:\/\//i.test(it.link||''),a=document.createElement(link?'a':'div');a.className='ni';if(link){a.href=it.link;a.target='_blank';a.rel='noopener noreferrer'}
      const t=document.createElement('b'),m=document.createElement('small'),s=/fall|drop|crash|slump|loss|decline/i.test(it.title)?'🔻 Bearish':/rise|gain|jump|surge|rally|profit/i.test(it.title)?'🔺 Bullish':'▫ Neutral';
      t.textContent=it.title;m.textContent=`${s} · ${it.stock||'Market'} · ${it.publisher||''}`;a.append(t,m);b.append(a)})}
  catch(e){b.textContent='News unavailable right now.'}}
function csv(){const rows=[['Name','Symbol','Sector','Price','Change %','RSI','Signal']];
  visible().forEach(e=>{const q=Q[e.name];if(ok(q))rows.push([e.name,e.symbol,e.sector,q.price,q.change,q.rsi??'',q.signal??''])});
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([rows.map(r=>r.map(c=>`"${String(c).replace(/"/g,'""')}"`).join(',')).join('\n')],{type:'text/csv'}));a.download='marketpulse.csv';a.click();toast('CSV downloaded')}
function star(n){W=W.includes(n)?W.filter(x=>x!==n):[...W,n];save('mp_watch',W);render();toast(W.includes(n)?'Added to watchlist':'Removed from watchlist')}

document.addEventListener('click',ev=>{const t=ev.target.closest('[data-star],[data-open],[data-r],[data-ct],[data-sma],[data-ind],[data-alert],[data-addp],[data-del],[data-tab],[data-g],[data-s],[data-p]');if(!t){if(ev.target.id==='scrim')closeD();return}
  const d=t.dataset;
  if(d.star)star(d.star);else if(d.open)openD(d.open);
  else if(d.r){range=d.r;drawD();chart()}else if(d.ct){ctype=d.ct;drawD()}else if(d.sma!==undefined){showSma=!showSma;drawD()}else if(d.ind!==undefined){showInd=!showInd;drawD()}else if(d.alert!==undefined)setAlert()
  else if(d.addp){closeD();document.querySelector('[data-tab=portfolio]').click();$('#pn').value=d.addp;$('#pq').focus()}
  else if(d.del!==undefined){P.splice(+d.del,1);save('mp_portfolio',P);renderP()}
  else if(d.tab){document.querySelectorAll('.tab,#tabs button').forEach(x=>x.classList.remove('on'));$('#tab-'+d.tab).classList.add('on');t.classList.add('on');
    if(d.tab==='portfolio')renderP();if(d.tab==='news'&&!newsLoaded){newsLoaded=true;news()}}
  else if(d.g!==undefined){S.g=d.g;S.sec='All';render()}
  else if(d.s!==undefined){S.sec=d.s;render()}
  else if(d.p!==undefined){S.pre=S.pre===d.p?'':d.p;render()}});
$('#q').addEventListener('input',e=>{S.q=e.target.value.trim().toLowerCase();render()});
$('#signal').addEventListener('change',e=>{S.sig=e.target.value;render()});
$('#sort').addEventListener('change',e=>{S.sort=e.target.value;render()});
$('#refresh').addEventListener('click',()=>load(true));$('#csv').addEventListener('click',csv);$('#padd').addEventListener('click',addP);$('#dclose').addEventListener('click',closeD);
$('#theme').addEventListener('click',()=>{const n=document.documentElement.dataset.theme==='dark'?'light':'dark';document.documentElement.dataset.theme=n;try{localStorage.setItem('mp_theme',n)}catch(e){}});
document.addEventListener('keydown',e=>{const typing=/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName);
  if(e.key==='Escape'){closeD();document.activeElement.blur()}
  else if(!typing&&e.key==='/'){e.preventDefault();$('#q').focus()}else if(!typing&&e.key==='t')$('#theme').click()});
$('#names').innerHTML=U.map(e=>`<option value="${esc(e.name)}">`).join('');
$('#rows').innerHTML='<tr><td colspan="7"><div class="sk"></div><div class="sk"></div><div class="sk"></div></td></tr>';
load(false);setInterval(()=>{if(!document.hidden)load(false)},60000);
