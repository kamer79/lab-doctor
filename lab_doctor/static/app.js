
let R=null, TAB=location.hash.slice(1)||'overview', HF='all';
let PROOF=(()=>{const m=/^(\d{4}-\d{2})\.(\d+)\.([0-9a-f]{16})$/.exec(new URLSearchParams(location.search).get('proof')||'');return m?m[1]+' · '+m[2]+' records · '+m[3]:''})();
if(PROOF)TAB='audit';
const RANK={crit:0,warn:1,update:2,info:3,ok:4};
const $=id=>document.getElementById(id);
const HTTPS_PORTS=[443,8443,9443];
function el(tag,attrs={},...kids){const e=document.createElement(tag);for(const[k,v]of Object.entries(attrs)){if(v==null||v===false)continue;if(k==='class')e.className=v;else if(k.startsWith('on'))e[k]=v;else e.setAttribute(k,v)}for(const c of kids.flat()){if(c==null||c===false)continue;e.append(c.nodeType?c:document.createTextNode(c))}return e}
function worst(fs){return fs.reduce((w,f)=>RANK[f.level]<RANK[w]?f.level:w,'ok')}
function toast(t){const e=$('toast');e.textContent=t;e.style.display='block';clearTimeout(e._t);e._t=setTimeout(()=>e.style.display='none',3500)}
function ago(ts){const s=Math.max(0,Math.round(R.now-ts));return s<60?s+' s ago':s<3600?Math.round(s/60)+' min ago':Math.round(s/3600)+' h ago'}
function card(f){const c=el('div',{class:'card '+f.level},el('div',{class:'t'},f.title));
 if(f.summary)c.append(el('div',{class:'l ai'},el('span',{class:'k'},'🤖 In plain words: '),f.summary));
 else if(R.ai_enabled&&(f.level==='crit'||f.level==='warn'))c.append(el('div',{class:'l ai muted'},'🤖 Writing a plain-language summary…'));
 if(f.affects&&f.affects.length){const d=el('details',{class:'l affects'},el('summary',{},el('span',{class:'k'},'⤷ Affects '+f.affects.length+': '),f.affects.slice(0,4).map(a=>a.title.replace(/ not answering.*$/,'')).join(', ')+(f.affects.length>4?'…':'')),
  ...f.affects.map(a=>el('div',{class:'row'},el('span',{class:'dot '+a.level}),a.title)));c.append(d)}
 if(f.root)c.append(el('div',{class:'l'},el('span',{class:'k'},'Caused by: '),f.root_title));
 if(f.detail)c.append(el('div',{class:'l'},f.detail));
 if(f.cause)c.append(el('div',{class:'l'},el('span',{class:'k'},'Likely cause: '),f.cause));
 if(f.fix)c.append(el('div',{class:'l'},el('span',{class:'k'},'Known fix: '),f.fix));
 if(f.id==='ver.self'&&f.level==='update')c.append(el('div',{class:'l'},el('button',{class:'small primary',onclick:goUpdate},'⬆ Update Lab Doctor'),' '));
 if(f.link&&f.link.startsWith('https://'))c.append(el('div',{class:'l'},el('a',{href:f.link,target:'_blank',rel:'noopener'},'Release notes ↗')));const fb=fixBox(f);if(fb)c.append(fb);const ch=chartFor(f);if(['warn','crit','update'].includes(f.level))c.append(el('div',{class:'l',style:'text-align:right'},ch?el('button',{class:'small',style:'margin-right:8px',title:'Open the Day to day chart for this',onclick:()=>dashGo(ch)},'📈 See the chart'):null,el('button',{class:'small',title:'Hide this until it clears and comes back, or becomes critical',onclick:e=>dismissF(f,e.target)},'Dismiss')));return c}
// 1.2.0: problems that have a chart on the Day to day tab
function chartFor(f){if(f.level!=='warn'&&f.level!=='crit')return null;const id=f.id||'';return/^internet\./.test(id)?'#ch-speed':/^backup\./.test(id)?'#ch-bak':f.chart?'closer:'+f.chart:/^node\./.test(id)?'#ch-nodes':null}
function row(f){const t=el('div',{},el('div',{},f.title));const x=[f.detail,f.cause&&('Likely cause: '+f.cause),f.fix&&('Known fix: '+f.fix)].filter(Boolean).join('\n');
 if(x)t.append(el('div',{class:'x'},x));if(f.accept)t.append(el('div',{style:'margin-top:6px'},el('button',{class:'small',title:'Keep it on purpose: the note goes away and Lab Doctor warns if it goes missing',onclick:e=>acceptDisk(f,e.target)},'✋ I know, it\'s needed')));
 return el('div',{class:'row'},el('span',{class:'dot '+f.level}),t)}
// 1.8.0: a disk whose health can't be read, kept on purpose with a reason (shown on the Map; a warning if it goes missing)
async function acceptDisk(f,btn){const why=prompt('Why is it needed? A few words, shown on the Map under its node.\nFor example: boot stick, must stay plugged in');if(why==null)return;
 if(!why.trim())return toast('Say in a few words why it is needed');btn.disabled=true;const[ok,d]=await api('/api/disks/accept',{key:f.accept,reason:why});
 if(!ok){btn.disabled=false;if(d.error&&d.error.includes('log in')){TAB='settings';location.hash='settings';render();toast('Log in to Settings first, then come back')}else toast(d.error||'Failed');return}toast('Kept. Lab Doctor will warn if it goes missing');load()}
function problems(){return R.findings.filter(f=>(f.level==='crit'||f.level==='warn')&&!f.root)}
// 1.2.0: on a computer the tabs are cards in a side menu: icon, name and what is in it
const TABINFO={overview:['🩺','What needs attention'],apps:['🧩','Your apps at a glance'],links:['🔗','Every page of your lab'],day:['📈','Charts of your lab'],updates:['⬆️','New versions'],map:['🗺️','What depends on what'],history:['🕘','Problems and events'],audit:['🔏','Everything Lab Doctor did'],tools:['🧰','AI prompt, test alerts'],settings:['⚙️','Change the setup']};
function setHH(){const h=document.querySelector('header');if(h)document.documentElement.style.setProperty('--hh',h.offsetHeight+'px')}
window.addEventListener('resize',setHH);
function tabs(){setHH();const p=problems(), u=R.findings.filter(f=>f.level==='update').length;
 const ad=((R.apps&&R.apps.cards)||[]).filter(c=>c.up===false).length;
 const ld=((R.links&&R.links.groups)||[]).flatMap(g=>g.tiles).filter(t=>t.watch&&t.state==='down').length;
 const defs=[['overview','Overview',p.length,worst(p)],['apps','Apps',ad,'warn'],['links','Links',ld,'warn'],['day','Day to day',0,''],['updates','Updates',u,'update'],['map','Map',0,''],['history','History',0,''],['audit','Audit',0,''],['tools','Tools',0,''],['settings','Settings',0,'']];
 $('tabs').replaceChildren(...defs.map(([id,name,n,l])=>el('button',{class:TAB===id?'on':'','aria-current':TAB===id?'page':null,onclick:()=>{TAB=id;location.hash=id;if(id==='audit')$('tab-audit').dataset.loaded='';if(id==='settings')$('tab-settings').dataset.loaded='';if(id==='map')$('tab-map').dataset.loaded='';render();if(innerWidth>=1100)scrollTo({top:0})}},el('span',{class:'ti','aria-hidden':'true'},TABINFO[id][0]),el('span',{},name,el('small',{},TABINFO[id][1])),n?el('span',{class:'badge '+l},String(n)):null)));
 for(const[id]of defs)$('tab-'+id).classList.toggle('hide',TAB!==id||!!WIZ)}
function header(){$('ver').textContent='v'+R.version;const w=worst(problems());
 const s=$('status');s.className='pill '+(w==='crit'?'crit':w==='warn'?'warn':'ok');
 s.textContent=R.ran_at?(w==='crit'?'🔴 Critical problem':w==='warn'?'🟠 Needs attention':'🟢 All good'):'⏳ First check…';
 let m='';if(R.running)m='Checking now…';else if(R.ran_at){const nx=Math.max(0,Math.round(R.ran_at+R.interval-R.now));m=`Checked ${ago(R.ran_at)} (${Math.round(R.duration)} s) · next in ${Math.floor(nx/60)}:${String(nx%60).padStart(2,'0')}`}
 $('meta').textContent=m;{const n=(R.maintenance||[]).length,b=$('maintbtn');b.textContent=n?'🛠 Maintenance · '+n+' on':'🛠 Maintenance';b.classList.toggle('on',!!n)}$('runbtn').disabled=!!R.running;$('runbtn').textContent=R.running?'Checking…':'Run checks now'}
function overview(){const box=$('tab-overview');const open={};box.querySelectorAll('details.section').forEach(d=>open[d.id]=d.open);
 const tiles=el('div',{class:'tiles'});
 for(const c of R.categories){const fs=R.findings.filter(f=>f.category===c.id);if(!fs.length)continue;const w=worst(fs);
  const bad=fs.filter(f=>RANK[f.level]<=2).length, ok=fs.filter(f=>f.level==='ok').length, notes=fs.filter(f=>f.level==='info').length;
  const txt=RANK[w]>=3?`${ok} OK`+(notes?` · ${notes} note${notes>1?'s':''}`:''):c.id==='updates'?`${bad} available`:`${bad} to look at`;
  tiles.append(el('div',{class:'tile '+(w==='info'?'ok':w),onclick:()=>{if(c.id==='updates'){TAB='updates';location.hash='updates';render();return}const d=$('sec-'+c.id);if(d){d.open=true;d.scrollIntoView({behavior:'smooth',block:'start'})}}},el('div',{class:'n'},c.icon+' '+c.name),el('div',{class:'s'},txt)))}
 const probs=problems().sort((a,b)=>RANK[a.level]-RANK[b.level]);
 const mb=maintBanner();const head=mb?[mb,tiles]:[tiles];const parts=[el('h2',{},'Needs attention')];
 parts.push(...(probs.length?probs.map(card):[el('div',{class:'empty'},R.ran_at?'Nothing needs attention right now. ✅':'Waiting for the first check…')]));
 const xb=maintBox();if(xb){xb.open=('sec-maint' in open)?open['sec-maint']:false;parts.push(xb)}
 const db=dismissedBox();if(db){db.open=('sec-dismissed' in open)?open['sec-dismissed']:false;parts.push(db)}
 const right=[el('h2',{},'All checks')];
 for(const c of R.categories){if(c.id==='updates')continue;const fs=R.findings.filter(f=>f.category===c.id);if(!fs.length)continue;
  fs.sort((a,b)=>RANK[a.level]-RANK[b.level]);const w=worst(fs);const id='sec-'+c.id;const d=el('details',{class:'section',id});
  d.open=id in open?open[id]:false;
  const nOk=fs.filter(f=>f.level==='ok').length,nNote=fs.filter(f=>f.level==='info').length,nBad=fs.length-nOk-nNote;
  d.append(el('summary',{},el('span',{class:'dot '+(w==='info'?'ok':w)}),c.icon+' '+c.name,el('span',{class:'c'},[nBad?`${nBad} to look at`:'',`${nOk} OK`,nNote?`${nNote} note${nNote>1?'s':''}`:''].filter(Boolean).join(' · '))),...fs.map(row));right.push(d)}
 box.replaceChildren(...head,el('div',{class:'ovcols'},el('div',{},...parts),el('div',{},...right)))}
// ---- Map tab: how the lab hangs together (0.9.14) ----
let MAPD=null;
const HOW={discovered:['Proxmox','Read directly from Proxmox'],inferred:['matched','Matched by Lab Doctor (name, address or folder)'],configured:['yours','Set by you on this tab']};
const ICON={node:'🖥️',guest:'📦',svc:'🌐',storage:'💾',nas:'🗄️',bridge:'🔌',folder:'📁'};
function mapLabel(id){const[k,v]=[id.split(':')[0],id.slice(id.indexOf(':')+1)];const D=MAPD||{};
 if(k==='guest'){const g=(D.guests||[]).find(x=>x.id===id);return ICON.guest+' '+(g?(g.type==='lxc'?'CT ':'VM ')+g.vmid+' '+g.name:v)}
 if(k==='bridge')return ICON.bridge+' '+v.split('/')[1]+' on '+v.split('/')[0];
 if(k==='folder'){const i=v.indexOf(':');return ICON.folder+' '+v.slice(i+1)+' on '+v.slice(0,i)}
 return (ICON[k]||'')+' '+v}
function howTag(lk){const h=HOW[lk.how]||[lk.how,''];return el('span',{class:'how '+lk.how,title:h[1]+(lk.why?': '+lk.why:'')},h[0])}
function mapChanges(){const c=(MAPD&&MAPD.changes)||{};return {add:(c.add||[]).map(x=>[...x]),hide:(c.hide||[]).map(x=>[...x])}}
async function saveMap(ch,msg){if(!await needSettings('make the change again'))return;
 const[ok,d]=await api('/api/settings',{depmap:ch});if(!ok)return toast('Not saved: '+(d.error||'error'));S=d.settings;toast(msg||'Map saved');$('tab-map').dataset.loaded='';mapTab()}
function hideLink(lk){const ch=mapChanges();
 if(lk.how==='configured'){ch.add=ch.add.filter(([a,b])=>!(a===lk.from&&b===lk.to));return saveMap(ch,'Link removed')}
 if(!confirm('Hide this link? '+mapLabel(lk.from)+' → '+mapLabel(lk.to)+'\nYou can bring it back under "Hidden links".'))return;
 ch.hide.push([lk.from,lk.to]);saveMap(ch,'Link hidden')}
function chip(lk,target){return el('span',{class:'chip'},mapLabel(target),howTag(lk),el('button',{class:'x',title:lk.how==='configured'?'Remove this link':'Hide this link (wrong)',onclick:()=>hideLink(lk)},'✕'))}
function dependentsOf(start){const up={};for(const lk of MAPD.links)(up[lk.to]=up[lk.to]||[]).push(lk.from);
 const seen=new Set(),todo=[start];while(todo.length){const x=todo.pop();for(const y of up[x]||[])if(!seen.has(y)){seen.add(y);todo.push(y)}}return [...seen]}
function impact(id){const deps=dependentsOf(id),by=k=>deps.filter(d=>d.startsWith(k+':')).map(mapLabel).sort();
 const p=panel('If '+mapLabel(id)+' goes down',deps.length?deps.length+' things depend on it, directly or through something else.':'Nothing in the map depends on it.',
  ...[['guest','Guests'],['svc','Services'],['storage','Storages'],['folder','Folders'],['bridge','Network bridges']].map(([k,t])=>by(k).length?el('div',{style:'margin-top:8px'},el('b',{},t+' ('+by(k).length+')'),el('div',{class:'chips'},...by(k).map(x=>el('span',{class:'chip'},x)))):null),
  el('p',{class:'hint',style:'margin-top:10px'},'Maintenance on a node also covers everything listed here that depends on that node.'),el('button',{onclick:closeModal},'Close'));
 document.body.append(el('div',{class:'modal',id:'modal',onclick:e=>{if(e.target.id==='modal')closeModal()}},p))}
// ---- Map drawing (1.4.0): the lab Lab Doctor knows, as a picture. Colours are set on the shapes so a saved picture keeps them ----
const MC={bg:'#0d1117',panel:'#161b22',panel2:'#1c232c',line:'#30363d',text:'#e6edf3',mute:'#8b949e',ok:'#3fb950',warn:'#d29922',crit:'#f85149',maint:'#58a6ff',off:'#6e7681'};
const MMARK={ok:'✓',warn:'!',crit:'✕',maint:'‖',off:'–'},MWORD={ok:'OK',warn:'Needs a look',crit:'Problem',maint:'Maintenance',off:'Stopped'},MRANK={ok:0,off:0,maint:1,warn:2,crit:3};
let MSEL=null,MRUN=null,MVIEW=(()=>{try{return localStorage.getItem('ld_map_view2')||'net'}catch(e){return 'net'}})();
function fit(t,px,size){const n=Math.max(3,Math.floor(px/(size*0.58)));t=String(t||'');return t.length>n?t.slice(0,n-1)+'…':t}
function mapHealth(id){return (MAPD.health||{})[id]}
function svcsOf(id){return MAPD.links.filter(l=>l.to===id&&l.from.startsWith('svc:')).map(l=>l.from)}
function mapLevel(id){const k=id.split(':')[0],h=mapHealth(id);let l=h?h.level:'ok';
 if(k==='guest'){for(const s of svcsOf(id)){const x=mapHealth(s);if(x&&MRANK[x.level]>MRANK[l])l=x.level}
  const g=MAPD.guests.find(x=>x.id===id);if(l==='ok'&&g&&g.status!=='running')l='off'}
 if(k==='node'){const n=MAPD.nodes.find(x=>x.id===id);if(n&&n.status!=='online'&&MRANK[l]<3)l='crit'}
 return l}
function mapProblems(id){const out=[...((mapHealth(id)||{}).problems||[])];if(id.startsWith('guest:'))for(const s of svcsOf(id))out.push(...((mapHealth(s)||{}).problems||[]));return out}
function dependsOnOf(start){const down={};for(const lk of MAPD.links)(down[lk.from]=down[lk.from]||[]).push(lk.to);
 const seen=new Set(),todo=[start];while(todo.length){const x=todo.pop();for(const y of down[x]||[])if(!seen.has(y)){seen.add(y);todo.push(y)}}return [...seen]}
function mapSelect(id){MSEL=MSEL===id?null:id;const svg=$('map-svg');if(!svg)return;
 const rel=MSEL?new Set([MSEL,...dependentsOf(MSEL),...dependsOnOf(MSEL)]):null;
 if(rel)for(const x of [...rel])if(x.startsWith('guest:'))for(const y of dependsOnOf(x))if(y.startsWith('node:'))rel.add(y);
 for(const g of svg.querySelectorAll('[data-id]')){const on=!rel||rel.has(g.dataset.id);g.setAttribute('opacity',on?1:0.3);g.setAttribute('aria-pressed',g.dataset.id===MSEL?'true':'false')}
 mapDetail()}
function diskLine(x){if(x.type==='zfs')return [x.size,x.health==='ONLINE'?'healthy':x.health,x.used_pct!=null?x.used_pct+'% full':''].filter(Boolean).join(' · ');
 const ok=x.health==='PASSED'||x.health==='OK';return [x.type?x.type.toUpperCase():'',x.size,ok?'healthy':x.health==='UNKNOWN'?'health unknown':x.health,x.life_left!=null?x.life_left+'% life left':'',x.temp!=null?x.temp+' °C':'',x.known?'kept on purpose: '+x.known:''].filter(Boolean).join(' · ')}
function mapDetail(){const box=$('map-detail');if(!box)return;if(!MSEL){box.replaceChildren(el('p',{class:'hint',style:'margin:0'},'Tap or click a block to see its details and light up what it is tied to.'));return}
 const id=MSEL,k=id.split(':')[0],l=mapLevel(id),D=MAPD,rows=[];const row=(a,b)=>{if(b!=null&&b!=='')rows.push(el('div',{class:'row',style:'border-top:0;padding:2px 0'},el('span',{class:'k',style:'min-width:110px'},a),el('span',{},String(b))))};
 if(k==='guest'){const g=D.guests.find(x=>x.id===id)||{};row('Type',g.type==='lxc'?'Container (CT)':'Virtual machine (VM)');row('Runs on',g.node);row('Address',(g.ips||[]).join(', ')||'not known');row('State',g.status);
  row('Services',svcsOf(id).map(s=>s.slice(4)).join(', '));row('Uses',[...new Set(D.links.filter(x=>x.from===id&&!x.to.startsWith('node:')).map(x=>mapLabel(x.to)))].join(', '))}
 if(k==='node'){const n=D.nodes.find(x=>x.id===id)||{};row('State',n.status);row('Guests',D.guests.filter(g=>g.node===n.name).length);
   for(const x of (((R||{}).disks||{}).nodes||{})[n.name]||[])row(x.type==='zfs'?'ZFS '+x.pool:x.dev,diskLine(x));
  row('Local storage',D.storages.filter(s=>!s.shared&&(s.nodes||[]).includes(n.name)).map(s=>s.name).join(', '))}
 if(k==='storage'){const s=D.storages.find(x=>x.id===id)||{};row('Type',s.type);row('Server',s.server);row('Path',s.path||s.pool);row('Nodes',(s.nodes||[]).join(', '));
  row('Used by',dependentsOf(id).filter(x=>x.startsWith('guest:')).length+' guests')}
 if(k==='nas'){const n=D.nas.find(x=>x.id===id)||{};row('Address',n.ip);row('Storages on it',D.links.filter(x=>x.to===id&&x.from.startsWith('storage:')).map(x=>x.from.slice(8)).join(', '))}
 const probs=mapProblems(id);
 box.replaceChildren(...[el('div',{style:'display:flex;align-items:center;gap:8px;flex-wrap:wrap'},el('b',{},mapLabel(id)),el('span',{class:'mst '+l},MMARK[l]+' '+MWORD[l])),...rows,
  probs.length?el('div',{style:'margin-top:6px'},el('b',{},'Problems'),...probs.map(p=>el('div',{class:'row',style:'border-top:0;padding:2px 0'},el('span',{class:'dot '+(l==='maint'?'info':l)}),p)),el('p',{class:'hint',style:'margin:4px 0 0'},'The fix for each is under Overview → Needs attention.')):null,
  el('div',{style:'display:flex;gap:8px;margin-top:8px;flex-wrap:wrap'},['node','guest','storage'].includes(k)?el('button',{class:'small',onclick:()=>closerGo(id)},'📈 Charts'):null,el('button',{class:'small',onclick:()=>impact(id)},'What depends on it?'),el('button',{class:'small',onclick:()=>mapSelect(id)},'Clear'))].filter(Boolean))}
function drawMap(){const wrap=$('map-draw');if(!wrap||!MAPD)return;const D=MAPD,W=Math.max(300,Math.floor(wrap.clientWidth||1000)),P=16,G=14;
 const cols=Math.max(1,Math.floor((W-2*P+G)/(214+G))),cw=Math.floor(Math.min(320,(W-2*P-(cols-1)*G)/cols));
 const bg=sv('rect',{x:0,y:0,width:W,height:10,fill:MC.bg}),back=sv('g'),lines=sv('g',{fill:'none',stroke:MC.line,'stroke-width':2}),front=sv('g'),pos={};
 const svg=sv('svg',{id:'map-svg',xmlns:'http://www.w3.org/2000/svg',role:'group','aria-label':'Drawing of your lab','font-family':'system-ui,-apple-system,Segoe UI,Roboto,sans-serif'},bg,back,lines,front);
 const head=(t,yy)=>front.append(sv('text',{x:P,y:yy,fill:MC.mute,'font-size':12,'font-weight':700,'letter-spacing':'0.06em'},t.toUpperCase()));
 const block=(id,x,y,w,h,name,sub,small)=>{const l=mapLevel(id),c=MC[l],ip=id.startsWith('guest:')?((D.guests.find(g=>g.id===id)||{}).ips||[]).join(', '):id.startsWith('nas:')?((D.nas.find(n=>n.id===id)||{}).ip||''):'';
  const g=sv('g',{'data-id':id,tabindex:0,role:'button',cursor:'pointer','aria-label':name+', '+MWORD[l]+(ip?', '+ip:'')},
   sv('title',{},name+' · '+MWORD[l]+(ip?'\n'+ip:'')+(mapProblems(id).length?'\n'+mapProblems(id).join('\n'):'')),
   sv('rect',{class:'b',x,y,width:w,height:h,rx:small?6:8,fill:small?MC.panel2:MC.panel,stroke:l==='ok'?MC.line:c,'stroke-width':l==='ok'?1:1.5}),
   sv('rect',{x,y:y+3,width:3,height:h-6,rx:1.5,fill:c}),
   sv('circle',{cx:x+16,cy:y+(sub?15:h/2),r:8,fill:c}),
   sv('text',{x:x+16,y:y+(sub?15:h/2)+4,'text-anchor':'middle','font-size':11,'font-weight':700,fill:l==='warn'?'#000':'#fff'},MMARK[l]),
   sv('text',{x:x+30,y:y+(sub?19:h/2+4.5),fill:MC.text,'font-size':small?12.5:13.5,'font-weight':small?500:700},fit(name,w-38,small?12.5:13.5)),
   sub?sv('text',{x:x+30,y:y+34,fill:MC.mute,'font-size':11},fit(sub,w-38,11)):null);
  g.addEventListener('click',()=>mapSelect(id));g.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();mapSelect(id)}});
  front.append(g);pos[id]={x,y,w,h}};
 let y=P+12;const nas=D.nas,shared=D.storages.filter(s=>s.shared);
 const grid=(items,draw)=>{items.forEach((it,i)=>{const c=i%cols,r=Math.floor(i/cols);draw(it,P+c*(cw+G),y+r*(48+G))});if(items.length)y+=Math.ceil(items.length/cols)*(48+G)};
 if(nas.length||shared.length){head('Shared storage and NAS',y);y+=10;
  grid(nas,(n,x,yy)=>block(n.id,x,yy,cw,48,'🗄️ '+n.name,n.ip||'NAS'));if(nas.length&&shared.length)y+=10;
  grid(shared,(s,x,yy)=>{const n=dependentsOf(s.id).filter(z=>z.startsWith('guest:')).length;block(s.id,x,yy,cw,48,'💾 '+s.name,[s.type,'used by '+n+' guest'+(n===1?'':'s')].filter(Boolean).join(' · '))});
  for(const lk of D.links)if(lk.from.startsWith('storage:')&&lk.to.startsWith('nas:')&&pos[lk.from]&&pos[lk.to]){const a=pos[lk.from],b=pos[lk.to],ax=a.x+a.w/2,ay=a.y,bx=b.x+b.w/2,by=b.y+b.h,m=(ay+by)/2;
   lines.append(sv('path',{d:`M${ax},${ay} C${ax},${m} ${bx},${m} ${bx},${by}`,'stroke-dasharray':lk.how==='configured'?'5 4':null}))}
  y+=14}
 head('Nodes and their guests',y);y+=10;const colY=Array(cols).fill(y);
 for(const n of D.nodes.slice().sort((a,b)=>a.name.localeCompare(b.name))){
  const gs=D.guests.filter(g=>g.node===n.name).sort((a,b)=>a.vmid-b.vmid),local=D.storages.filter(s=>!s.shared&&(s.nodes||[]).includes(n.name)).map(s=>s.name),fold=(D.folders||[]).filter(f=>f.node===n.name).map(f=>f.path);
  const rowH=g=>(svcsOf(g.id).length||(g.ips||[]).length)?40:28,foot=(local.length?18:0)+(fold.length?18:0);
  const h=8+48+gs.reduce((a,g)=>a+rowH(g)+6,0)+(gs.length?0:22)+foot+8;
  const c=colY.indexOf(Math.min(...colY)),x=P+c*(cw+G);let yy=colY[c];colY[c]+=h+G;
  back.append(sv('rect',{x,y:yy,width:cw,height:h,rx:10,fill:MC.bg,stroke:MC.line}));
  block(n.id,x+6,yy+6,cw-12,44,'🖥️ '+n.name,(n.status==='online'?'online':n.status||'unknown')+' · '+gs.length+' guest'+(gs.length===1?'':'s'));yy+=56;
  if(!gs.length){back.append(sv('text',{x:x+14,y:yy+14,fill:MC.mute,'font-size':11},'No guests'));yy+=22}
  for(const g of gs){const sub=svcsOf(g.id).map(s=>s.slice(4)).join(', ')||(g.ips||[]).join(', ');block(g.id,x+10,yy,cw-20,rowH(g),(g.type==='lxc'?'CT ':'VM ')+g.vmid+' '+g.name,sub,true);yy+=rowH(g)+6}
  if(local.length){back.append(sv('text',{x:x+14,y:yy+12,fill:MC.mute,'font-size':11},fit('💾 Local: '+local.join(', '),cw-28,11)));yy+=18}
  if(fold.length){back.append(sv('text',{x:x+14,y:yy+12,fill:MC.mute,'font-size':11},fit('📁 Mounted: '+fold.join(', '),cw-28,11)))}}
 y=Math.max(...colY)+4;
 const leg=sv('g',{});let lx=P;for(const k of ['ok','warn','crit','maint','off']){leg.append(sv('circle',{cx:lx+7,cy:y+7,r:7,fill:MC[k]}),sv('text',{x:lx+7,y:y+11,'text-anchor':'middle','font-size':10,'font-weight':700,fill:k==='warn'?'#000':'#fff'},MMARK[k]),sv('text',{x:lx+19,y:y+11,fill:MC.mute,'font-size':11},MWORD[k]));lx+=24+MWORD[k].length*6.4+14;if(lx>W-120&&k!=='off'){lx=P;y+=20}}
 front.append(leg);y+=26;
 front.append(sv('text',{x:P,y:y+8,fill:MC.mute,'font-size':11},fit('Lab Doctor · read from Proxmox '+new Date(D.at*1000).toLocaleString([], {dateStyle:'medium',timeStyle:'short'})+' · not the real cabling',W-2*P,11)));y+=22;
 bg.setAttribute('height',y);svg.setAttribute('viewBox',`0 0 ${W} ${y}`);svg.setAttribute('width',W);svg.setAttribute('height',y);
 wrap.replaceChildren(svg);const keep=MSEL;MSEL=null;if(keep&&pos[keep])mapSelect(keep);else mapDetail()}
function mapSave(kind){const svg=$('map-svg');if(!svg)return;const c=svg.cloneNode(true);for(const g of c.querySelectorAll('[data-id]')){g.removeAttribute('opacity');g.removeAttribute('tabindex')}
 const txt=new XMLSerializer().serializeToString(c),name='lab-map-'+new Date().toISOString().slice(0,10);
 const get=(blob,ext)=>{const a=el('a',{href:URL.createObjectURL(blob),download:name+'.'+ext});document.body.append(a);a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove()},1000)};
 if(kind==='svg')return get(new Blob([txt],{type:'image/svg+xml'}),'svg');
 const w=+svg.getAttribute('width'),h=+svg.getAttribute('height'),img=new Image();
 img.onload=()=>{const cv=el('canvas',{width:w*2,height:h*2}),x=cv.getContext('2d');x.scale(2,2);x.drawImage(img,0,0);cv.toBlob(b=>b?get(b,'png'):toast('Could not make the picture'),'image/png')};
 img.onerror=()=>toast('Could not make the picture; try "Save as SVG"');img.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(txt)}
function mapView(v){MVIEW=v;try{localStorage.setItem('ld_map_view2',v)}catch(e){}
 for(const b of document.querySelectorAll('#map-views button'))b.setAttribute('aria-pressed',b.dataset.v===v?'true':'false'),b.className=b.dataset.v===v?'on':'';
 $('map-pic').classList.toggle('hide',v!=='draw');$('map-list').classList.toggle('hide',v!=='list');$('map-net').classList.toggle('hide',v!=='net');if(v==='draw')drawMap();if(v==='net')netDraw()}
async function mapRefresh(){if(!$('map-draw')){$('tab-map').dataset.loaded='';return mapTab()}const[ok,d]=await api('/api/depmap');if(ok&&d.at){MAPD=d;if(MVIEW==='draw')drawMap();if(MVIEW==='net')netDraw()}}
let MRS_T=0;window.addEventListener('resize',()=>{clearTimeout(MRS_T);MRS_T=setTimeout(()=>{if(MAPD&&TAB==='map'&&MVIEW==='draw')drawMap()},250)});
async function mapTab(){const box=$('tab-map');if(box.dataset.loaded){if(MAPD&&R&&R.ran_at!==MRUN){MRUN=R.ran_at;mapRefresh()}return}box.dataset.loaded='1';MRUN=R&&R.ran_at;
 const[ok,d]=await api('/api/depmap');if(!ok){box.replaceChildren(el('div',{class:'empty'},'Map not available: '+(d.error||'error')));return}MAPD=d;
 if(!d.at){box.replaceChildren(el('div',{class:'empty'},'The map is built on the next check that reaches Proxmox. Press "Run checks now".'));return}
 const L=d.links,from=id=>L.filter(l=>l.from===id),to=id=>L.filter(l=>l.to===id);
 const uniq=ls=>{const m=new Map();for(const l of ls){const k=l.to;if(!m.has(k)||l.how==='configured')m.set(k,l)}return [...m.values()]};
 const uniqFrom=ls=>{const m=new Map();for(const l of ls){if(!m.has(l.from)||l.how==='configured')m.set(l.from,l)}return [...m.values()]};
 const lead=el('p',{class:'hint'},'How your lab hangs together, rebuilt on every check from Proxmox. Each link says where it comes from: ',
  el('span',{class:'how discovered'},'Proxmox'),' read directly, ',el('span',{class:'how inferred'},'matched'),' found by Lab Doctor, ',el('span',{class:'how configured'},'yours'),' set by you. Press ✕ on a wrong link to hide it. Lab Doctor only reads Proxmox to build this.');
 const nodeCards=d.nodes.slice().sort((a,b)=>a.name.localeCompare(b.name)).map(n=>{
  const gs=to(n.id).filter(l=>l.from.startsWith('guest:')).map(l=>d.guests.find(g=>g.id===l.from)).filter(Boolean).sort((a,b)=>a.vmid-b.vmid);
  const local=to(n.id).filter(l=>l.from.startsWith('storage:')).map(l=>l.from);
  const rows=gs.map(g=>{const svcs=to(g.id).filter(l=>l.from.startsWith('svc:'));const outs=uniq(from(g.id).filter(l=>!l.to.startsWith('node:')));
   return el('div',{class:'grow'},el('div',{class:'gname'},el('span',{class:'dot '+(g.status==='running'?'ok':'off')}),mapLabel(g.id),g.ips.length?el('span',{class:'hint',style:'margin:0 0 0 6px'},g.ips.join(', ')):null),
    el('div',{class:'chips'},...svcs.map(l=>chip(l,l.from)),...outs.map(l=>chip(l,l.to))))});
  return el('div',{class:'panel',style:'margin-top:12px'},el('h3',{},ICON.node+' '+n.name+' ',el('span',{class:'tag '+(n.status==='online'?'ok':'crit')},n.status),
    el('button',{class:'small',style:'float:right',onclick:()=>impact(n.id)},'What depends on it?')),
   local.length?el('p',{class:'hint'},'Local storage: '+local.map(x=>x.slice(8)).join(', ')):null,
   ...(rows.length?rows:[el('div',{class:'empty'},'No guests')]))});
 const shared=d.storages.filter(s=>s.shared).map(s=>{const users=uniqFrom(to(s.id).filter(l=>l.from.startsWith('guest:')));const nas=from(s.id).filter(l=>l.to.startsWith('nas:'));
  return el('div',{class:'grow'},el('div',{class:'gname'},mapLabel(s.id),el('span',{class:'hint',style:'margin:0 0 0 6px'},s.type+(s.server?' · '+s.server:'')),
    el('button',{class:'small',style:'margin-left:auto',onclick:()=>impact(s.id)},'What depends on it?')),
   el('div',{class:'chips'},...nas.map(l=>chip(l,l.to)),...users.map(l=>chip(l,l.from))))});
 const nasRows=d.nas.map(n=>el('div',{class:'grow'},el('div',{class:'gname'},mapLabel(n.id),el('span',{class:'hint',style:'margin:0 0 0 6px'},n.ip),
   el('button',{class:'small',style:'margin-left:auto',onclick:()=>impact(n.id)},'What depends on it?'))));
 const srcOpts=[['','— not set —'],...d.nas.map(n=>[n.id,mapLabel(n.id)]),...d.storages.filter(x=>x.shared).map(x=>[x.id,mapLabel(x.id)])];
 const folderRows=(d.folders||[]).map(f=>{const users=uniqFrom(to(f.id).filter(l=>l.from.startsWith('guest:')));const cur=from(f.id).find(l=>!l.to.startsWith('node:'));
  const sel=opts('',cur?cur.to:'',srcOpts);sel.onchange=()=>{const ch=mapChanges();ch.add=ch.add.filter(([a,b])=>!(a===f.id&&!b.startsWith('node:')));if(sel.value)ch.add.push([f.id,sel.value]);saveMap(ch,sel.value?'Folder linked':'Link removed')};
  return el('div',{class:'grow'},el('div',{class:'gname'},mapLabel(f.id),el('span',{style:'margin-left:auto'}),el('span',{class:'hint',style:'margin:0 6px 0 0'},'comes from'),sel,
    el('button',{class:'small',onclick:()=>impact(f.id)},'What depends on it?')),
   el('div',{class:'chips'},...users.map(l=>chip(l,l.from))))});
 const guestOpts=[['','— not placed —'],...d.guests.slice().sort((a,b)=>a.vmid-b.vmid).map(g=>[g.id,mapLabel(g.id)])];
 const svcRows=d.services.slice().sort((a,b)=>a.name.localeCompare(b.name)).map(sv=>{const cur=from(sv.id).find(l=>l.to.startsWith('guest:'));
  const sel=opts('', cur?cur.to:'', guestOpts);sel.onchange=()=>{const ch=mapChanges();ch.add=ch.add.filter(([a,b])=>!(a===sv.id&&b.startsWith('guest:')));
   ch.hide=ch.hide.filter(([a,b])=>!(a===sv.id&&b===sel.value));
   if(sel.value)ch.add.push([sv.id,sel.value]);else if(cur&&cur.how!=='configured')ch.hide.push([sv.id,cur.to]);saveMap(ch,'Service placed')};
  return el('tr',{},el('td',{},ICON.svc+' '+sv.name),el('td',{},sel),el('td',{},cur?howTag(cur):el('span',{class:'hint',style:'margin:0'},'not found')))});
 const all=[...d.guests.map(g=>g.id),...d.services.map(x=>x.id),...d.storages.map(x=>x.id),...(d.folders||[]).map(x=>x.id),...d.nas.map(x=>x.id),...d.nodes.map(x=>x.id)];
 const aOpts=[['','Choose…'],...all.filter(x=>!x.startsWith('node:')&&!x.startsWith('nas:')).map(x=>[x,mapLabel(x)])],bOpts=[['','Choose…'],...all.map(x=>[x,mapLabel(x)])];
 const fa=opts('map-a','',aOpts),fb=opts('map-b','',bOpts);
 const add=el('details',{class:'panel',style:'margin-top:12px'},el('summary',{},'➕ Add a missing link'),
  el('p',{class:'hint'},'For what Proxmox can\'t see, for example a service that needs another container (Sonarr needs qBittorrent) or a container that needs the NAS.'),
  el('div',{class:'f'},fa,el('span',{},'depends on'),fb,el('button',{class:'primary',onclick:()=>{if(!fa.value||!fb.value)return toast('Choose both');if(fa.value===fb.value)return toast('Choose two different items');
   const ch=mapChanges();ch.hide=ch.hide.filter(([a,b])=>!(a===fa.value&&b===fb.value));if(!ch.add.some(([a,b])=>a===fa.value&&b===fb.value))ch.add.push([fa.value,fb.value]);saveMap(ch,'Link added')}},'Add link')));
 const hid=(d.hidden||[]).map(h=>el('div',{class:'f'},el('span',{style:'flex:1'},mapLabel(h.from)+' → '+mapLabel(h.to)),
  el('button',{class:'small',onclick:()=>{const ch=mapChanges();ch.hide=ch.hide.filter(([a,b])=>!(a===h.from&&b===h.to));saveMap(ch,'Link restored')}},'Restore')));
 const missing=L.filter(l=>l.missing);
 const views=el('div',{class:'filters',id:'map-views',role:'group','aria-label':'How to show the map'},el('button',{'data-v':'net',onclick:()=>mapView('net')},'🌐 Network'),el('button',{'data-v':'draw',onclick:()=>mapView('draw')},'🖼️ Drawing'),el('button',{'data-v':'list',onclick:()=>mapView('list')},'📋 List and changes'));
 const pic=el('div',{id:'map-pic'},el('p',{class:'hint'},'Your lab as Lab Doctor knows it from Proxmox, with live colours. Point at a block for its address; tap or click it for details and to light up what it is tied to. Not the real cabling.'),
  el('div',{style:'display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px'},el('button',{class:'small',onclick:()=>mapSave('png')},'⬇️ Save as picture (PNG)'),el('button',{class:'small',onclick:()=>mapSave('svg')},'Save as SVG')),
  el('div',{id:'map-draw',class:'mapdraw'}),el('div',{id:'map-detail',class:'panel',style:'margin-top:10px','aria-live':'polite'}));
 box.replaceChildren(views,el('div',{id:'map-net',class:'hide'}),pic,el('div',{id:'map-list'},...[lead,
  d.errors&&d.errors.length?el('p',{class:'hint'},'⚠️ Some parts could not be read: '+d.errors.join('; ')):null,
  missing.length?el('p',{class:'hint'},'⚠️ '+missing.length+' of your links point at something Proxmox no longer shows (removed or renamed guest or storage).'):null,
  el('h2',{},'Nodes and their guests'),...nodeCards,
  folderRows.length?el('h2',{},'Folders mounted on the nodes'):null,
  folderRows.length?el('div',{class:'panel'},el('p',{class:'hint',style:'margin-top:0'},'Mounts made on a node itself (not Proxmox storages) that containers use. Lab Doctor can\'t see where they come from: choose it once, then "What depends on it?" on that NAS includes these containers and their services.'),...folderRows):null,
  shared.length||nasRows.length?el('h2',{},'Shared storage and NAS'):null,shared.length||nasRows.length?el('div',{class:'panel'},...nasRows,...shared):null,
  el('h2',{},'Services'),d.services.length?el('table',{},el('tr',{},el('th',{},'Service'),el('th',{},'Runs in'),el('th',{},'')),...svcRows):el('div',{class:'empty'},'No services set up (Settings → Checks).'),
  add,hid.length?el('details',{class:'panel',style:'margin-top:12px'},el('summary',{},'Hidden links ('+hid.length+')'),...hid):null,
  el('p',{class:'hint'},'Map read '+new Date(d.at*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})+'. Changes here are saved in Lab Doctor\'s settings and recorded in the audit log.')].filter(Boolean)));mapView(MVIEW)}
function every(sec){const h=sec/3600;return h>=24?(h===24?'day':h/24+' days'):(h===1?'hour':h+' hours')}
function copyText(t){const done=()=>toast('Copied — paste it where you run the update');
 if(navigator.clipboard&&window.isSecureContext)return navigator.clipboard.writeText(t).then(done,()=>toast('Copy failed'));
 const a=el('textarea',{style:'position:fixed;opacity:0'});a.value=t;document.body.append(a);a.select();try{document.execCommand('copy');done()}catch(e){toast('Copy failed')}a.remove()}
function cmdBox(line){return el('div',{class:'cmd'},el('code',{},line),el('button',{class:'small',onclick:()=>copyText(line)},'Copy'))}
function noteView(app,n){const cmds=(n.commands||'').split('\n').filter(l=>l.trim());
 return el('div',{class:'note'},n.steps?el('div',{class:'steps'},n.steps):null,...cmds.map(cmdBox),
  el('div',{style:'display:flex;gap:6px;margin-top:6px'},cmds.length>1?el('button',{class:'small',onclick:()=>copyText(cmds.join('\n'))},'Copy all commands'):null,
   el('button',{class:'small',onclick:()=>editNote(app)},'✏️ Edit')),
  el('div',{class:'hint',style:'margin:6px 0 0'},'Lab Doctor never runs these. You copy them and run them yourself (for example in the Proxmox console of the container).'))}
async function editNote(app){if(!await needSettings('open the note again'))return;closeModal();const n=(R.update_notes||{})[app]||{};
 const st=el('textarea',{rows:5,style:'width:100%'});st.value=n.steps||'';
 const cm=el('textarea',{rows:6,style:'width:100%;font-family:monospace;font-size:13px',placeholder:'One command per line, e.g.\ncd /opt/immich\ndocker compose pull\ndocker compose up -d'});cm.value=n.commands||'';
 const save=async(del)=>{const notes=JSON.parse(JSON.stringify(R.update_notes||{}));if(del)delete notes[app];else notes[app]={steps:st.value,commands:cm.value};
  const[ok,d]=await api('/api/settings',{update_notes:notes});if(!ok)return toast('Not saved: '+(d.error||'error'));S=d.settings;toast(del?'Note removed':'Saved');closeModal();await load();OPEN_NOTE=del?null:app;updates()};
 const p=panel('📝 How to update '+app,'For apps that need their own steps (for example Immich: a backup first, then new images). Shown in the Updates tab with copy buttons. Don\'t put passwords or keys here.',
  el('div',{class:'hint',style:'margin:8px 0 2px'},'Steps (what to check or do around the commands)'),st,
  el('div',{class:'hint',style:'margin:8px 0 2px'},'Commands (each line gets its own Copy button)'),cm,
  el('div',{style:'display:flex;gap:6px;margin-top:10px'},el('button',{class:'primary',onclick:()=>save(false)},'Save note'),
   n.steps||n.commands?el('button',{onclick:()=>{if(confirm('Remove the update note for '+app+'?'))save(true)}},'Remove note'):null,
   el('button',{style:'margin-left:auto',onclick:closeModal},'Cancel')));
 document.body.append(el('div',{class:'modal',id:'modal',onclick:e=>{if(e.target.id==='modal')closeModal()}},p));st.focus()}
let OPEN_NOTE=null;
function updates(){const box=$('tab-updates');const vs=R.findings.filter(f=>f.app&&f.id!=='ver.self');const notes=R.update_notes||{};
 const other=R.findings.filter(f=>f.category==='updates'&&!(f.app&&f.id!=='ver.self'));
 vs.sort((a,b)=>RANK[a.level]-RANK[b.level]||a.app.localeCompare(b.app));
 const rows=[];for(const f of vs){const n=notes[f.app];
  rows.push(el('tr',{},el('td',{},f.app),el('td',{},f.installed),el('td',{},f.level==='update'?el('span',{class:'tag update'},'⬆ '+f.latest):el('span',{class:'tag ok'},'✓ up to date')),
   el('td',{},el('div',{class:'vacts'},f.link?el('a',{href:f.link,target:'_blank',rel:'noopener'},'notes ↗'):'',
    n?el('button',{class:'small'+(f.level==='update'?' primary':''),onclick:()=>{OPEN_NOTE=OPEN_NOTE===f.app?null:f.app;updates()}},OPEN_NOTE===f.app?'Hide steps':'📝 How to update')
     :el('button',{class:'small',title:'Add your own update steps for this app',onclick:()=>editNote(f.app)},'+ Steps')))));
  if(n&&OPEN_NOTE===f.app)rows.push(el('tr',{},el('td',{colspan:4},noteView(f.app,n))))}
 const t=el('table',{class:'vtab'},el('tr',{},el('th',{},'App'),el('th',{},'Installed'),el('th',{},'Latest'),el('th',{},'')),...rows);
 const iv=every(R.version_interval||21600);
 const parts=[el('h2',{},'Apps'),vs.length?t:el('div',{class:'empty'},'No version data yet (checked every '+iv+').'),el('h2',{},'Proxmox nodes and Lab Doctor itself')];
 parts.push(...(other.length?other.sort((a,b)=>RANK[a.level]-RANK[b.level]).map(f=>f.level==='ok'?el('div',{class:'section'},row(f)):card(f)):[el('div',{class:'empty'},'No package updates waiting on the nodes. ✅')]));
 parts.push(el('p',{class:'hint'},'App versions are checked every '+iv+' (change it in Settings → Checks). Lab Doctor never updates anything by itself.'));box.replaceChildren(...parts)}
function history(){const box=$('tab-history');const F={all:'All',problems:'Problems',alerts:'Alerts sent',failed:'Failures'};
 const ev=R.events.filter(e=>HF==='all'||(HF==='problems'&&(e.kind==='PROBLEM'||e.kind==='CLEARED'))||(HF==='alerts'&&e.kind==='ALERT-SENT')||(HF==='failed'&&(e.kind.includes('FAIL')||e.kind.includes('ERROR'))));
 const lab=e=>e.kind==='CLEARED'?['clear','✓ Cleared']:e.kind==='PROBLEM'?[e.level,'Problem']:e.kind==='ALERT-SENT'?['ok','🔔 Alert sent']:(e.kind.includes('FAIL')||e.kind.includes('ERROR'))?['crit','✗ Failed']:['',e.kind];
 const t=el('table',{},el('tr',{},el('th',{},'When'),el('th',{},'Event'),el('th',{},'What')),...ev.map(e=>{const[c,n]=lab(e);return el('tr',{},el('td',{style:'white-space:nowrap'},e.date.slice(5)+' '+e.time.slice(0,5)),el('td',{},el('span',{class:'tag '+c},n)),el('td',{},e.title))}));
 const incs=R.incidents||[],ago=s=>{const m=Math.round(s/60);return m<60?m+' min':m<1440?Math.floor(m/60)+' h '+(m%60)+' min':Math.floor(m/1440)+' d'};
 const incList=incs.length?incs.map(i=>el('details',{class:'section inc'},el('summary',{},el('span',{class:'dot '+(i.resolved?'ok':i.level)}),
   el('span',{style:'flex:1'},i.title+(i.max_affected?' · '+i.max_affected+' affected':'')),
   el('span',{class:'c'},i.resolved?'resolved · lasted '+ago(i.resolved-i.opened):'open for '+ago(Date.now()/1000-i.opened))),
  ...i.timeline.map(t=>el('div',{class:'row'},el('span',{class:'hint',style:'margin:0;min-width:110px'},new Date(t.at*1000).toLocaleString([], {month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})),el('span',{},t.text))))):[el('div',{class:'empty'},'No incidents yet.')];
 box.replaceChildren(el('h2',{},'Incidents'),el('p',{class:'hint'},'Each problem from when it was detected until it was resolved, with what it affected and any fix. Problems caused by another one are part of its incident.'),...incList,
  el('h2',{},'Events'),el('div',{class:'filters'},...Object.entries(F).map(([k,v])=>el('button',{class:HF===k?'on':'',onclick:()=>{HF=k;history()}},v))),ev.length?t:el('div',{class:'empty'},'Nothing here yet.'),el('p',{class:'hint'},'Showing the latest 150 events.'))}
function tools(){const box=$('tab-tools');if(!box.dataset.built){box.dataset.built=1;
 box.append(el('div',{class:'grid2'},
  el('div',{class:'panel'},el('h3',{},'🤖 Ask an outside AI'),el('p',{class:'hint'},'A report of the current problems, with passwords, keys, tokens and usernames removed. Copy it into any AI chat.'),
   el('button',{class:'primary',onclick:genPrompt},'Generate prompt'),' ',el('button',{onclick:copyPrompt},'Copy'),el('textarea',{id:'prompt',readonly:'',placeholder:'Press Generate prompt…'})),
  el('div',{},el('div',{class:'panel'},el('h3',{},'🔔 Test alerts'),el('p',{class:'hint'},'Sends a harmless test message.'),
    el('button',{onclick:()=>test('/test-alert')},'Test phone alert'),' ',el('button',{onclick:()=>test('/test-telegram')},'Test Telegram')),
   el('div',{class:'panel',style:'margin-top:12px'},el('h3',{},'⚙️ Setup status'),el('div',{id:'setup'})))),
  el('div',{class:'panel',style:'margin-top:12px'},el('h3',{},'🛰️ Node reporters'),
   el('p',{class:'hint'},'Experimental, off unless you switch it on in Settings → Checks. It was paused after the cluster it ran on lost quorum while it was active (README → Roadmap → On hold), so try it on one node first.'),
   el('p',{class:'hint'},'A small read-only reporter on each Proxmox node tells Lab Doctor whether its network shares and container folders still answer. To install it, open each node in Proxmox → Shell, paste this line and press Enter:'),
   el('textarea',{id:'installcmd',readonly:'',style:'min-height:0;height:46px'}),' ',el('button',{onclick:()=>{const t=$('installcmd');t.select();(navigator.clipboard?navigator.clipboard.writeText(t.value):Promise.reject()).then(()=>toast('Copied'),()=>{document.execCommand('copy');toast('Copied')})}},'Copy'),
   el('div',{id:'reporters',style:'margin-top:8px'})))}
 $('installcmd').value=R.install_cmd;
 $('reporters').replaceChildren(...(R.reporters.length?R.reporters.map(n=>el('div',{class:'row',style:'border-top:0;padding:4px 0'},el('span',{class:'dot '+(n.age<600?'ok':'warn')}),
  el('div',{},`${n.node} — last report ${n.age<90?Math.round(n.age)+' s':Math.round(n.age/60)+' min'} ago · ${n.shares} share(s), ${n.containers} container folder(s)`)))
  :[el('div',{class:'hint'},'No node has reported yet.')]));
 $('setup').replaceChildren(...R.setup.map(x=>el('div',{class:'row',style:'border-top:0;padding:4px 0'},el('span',{class:'dot '+(x.ok?'ok':'warn')}),
  el('div',{},el('div',{},x.name+(x.detail?' — '+x.detail:'')),x.ok?null:el('div',{class:'x'},'Not set: '+x.hint)))))}
async function genPrompt(){let r;try{r=await fetch('/prompt')}catch(e){return toast('Lab Doctor did not answer: try again')}
 if(r.status===401){$('prompt').value='';toast('Log in first, then press Generate prompt again');TAB='settings';location.hash='settings';$('tab-settings').dataset.loaded='';render();return}
 if(!r.ok)return toast('Could not make the prompt (error '+r.status+')');$('prompt').value=await r.text();toast('Prompt ready (scrubbed)')}
function copyPrompt(){const t=$('prompt');if(!t.value)return toast('Generate it first');t.select();(navigator.clipboard?navigator.clipboard.writeText(t.value):Promise.reject()).then(()=>toast('Copied'),()=>{document.execCommand('copy');toast('Copied')})}
async function test(p){toast('Sending…');toast(await(await fetch(p,{method:'POST'})).text())}
async function runNow(){await fetch('/run',{method:'POST',headers:{'X-Lab-Doctor':'1'}});toast('Checks started');load()}
let AM=null;
async function auditTab(month){const box=$('tab-audit');box.dataset.loaded=1;const ar=await fetch('/api/audit'+(month||AM?'?month='+(month||AM):''));
 if(ar.status===401){box.dataset.loaded='';box.replaceChildren(el('div',{class:'empty'},'🔒 The audit log needs the Settings password. ',el('button',{class:'small',onclick:()=>{TAB='settings';location.hash='settings';$('tab-settings').dataset.loaded='';render()}},'Log in')));return}
 const d=await ar.json();AM=d.month;
 const K={'ai.summary':['ok','🤖 AI summary'],'ai.summary.failed':['crit','🤖 AI failed'],'alert':['update','🔔 Alert'],'prompt.generated':['','📋 Prompt'],'escalation.round':['warn','↔ Escalation'],
 'settings.changed':['warn','⚙️ Settings'],'secret.set':['warn','🔑 Key saved'],'secret.removed':['warn','🔑 Disconnected'],'integration.test':['','🧪 Test'],'login':['','🔓 Login'],'login.failed':['crit','🔒 Wrong password'],'audit.pruned':['','🗂️ Cleanup'],'update.started':['update','⬆️ Update'],'update.installed':['update','⬆️ Update'],'update.finished':['ok','⬆️ Updated'],'update.failed':['crit','⬆️ Update failed'],'update.rollback':['warn','↩️ Roll back'],'fix.offered':['','🔧 Fix offered'],'fix.approved':['warn','🔧 Fix approved'],'fix.verified':['ok','✓ Fix verified'],'fix.unverified':['crit','✗ Fix not confirmed'],'fix.result':['ok','🔧 Fix result'],'dismiss':['','🙈 Dismissed'],'dismiss.ended':['','👁️ Back on the list'],'maintenance.started':['warn','🛠 Maintenance'],'maintenance.ended':['ok','🛠 Maintenance over'],'fix.link.revoked':['','🔧 Link closed'],'pin.learned':['','🔒 Certificate remembered'],'pin.mismatch':['crit','🔒 Certificate changed'],'pin.trusted':['warn','🔒 Certificate trusted'],'update.copy_failed':['crit','⬆️ Install failed'],'access.denied':['','🔒 Refused'],'tls.certificate':['warn','🔒 HTTPS certificate'],'tls.ca':['warn','🔒 Lab Doctor CA'],'audit.checkpoint':['','🔏 Proof']};
 const line=r=>r.kind==='alert'?`${r.channel}: ${r.title}`+(r.ok?'':' — FAILED'):r.kind.startsWith('ai.')?`${r.title} (${r.model}${r.seconds?', '+r.seconds+' s':''})`:r.kind==='prompt.generated'?'Prompt generated for an outside AI':(r.title||'');
 const rows=d.records.map(r=>{const[c,n]=K[r.kind]||['',r.kind];const det=el('pre',{class:'x',style:'white-space:pre-wrap;margin:6px 0 0;font-size:12px'},JSON.stringify(Object.fromEntries(Object.entries(r).filter(([k])=>!['ts','kind','hash','prev'].includes(k))),null,2));
  const tr=el('details',{class:'section',style:'margin:6px 0'},el('summary',{},el('span',{style:'color:var(--mute);font-weight:400;white-space:nowrap'},r.ts.slice(5,16).replace('T',' ')),el('span',{class:'tag '+c},n),el('span',{style:'font-weight:400'},line(r))),el('div',{class:'row',style:'display:block'},det,el('div',{class:'hint'},'Record '+r.hash+' · follows '+r.prev)));return tr});
 box.replaceChildren(el('div',{class:'filters'},el('span',{class:'hint',style:'margin:6px 6px 0 0'},'Month:'),...(d.months.length?d.months:[d.month]).map(m=>el('button',{class:m===d.month?'on':'',onclick:()=>auditTab(m)},m))),
  el('p',{class:'hint'},(d.chain_ok?'🔒 Chain intact — no record in this month has been changed or removed.':'⚠️ Chain broken at record '+d.broken_at+' — this file was edited by hand.')+' Every AI exchange, alert, generated prompt and settings change is recorded here (after scrubbing; keys are never recorded). Click a record to see it in full.'),
  ...(d.link_problem?[el('p',{class:'hint',style:'color:var(--crit)'},'⚠️ '+d.link_problem)]:[]),
  auditCompare(d.checkpoints),
  ...(rows.length?rows:[el('div',{class:'empty'},'No records this month yet.')]))}
function auditCompare(c){const cp=c||{},last=cp.last;
 const st=!cp.telegram?'🔏 Proofs need Telegram (Settings → Integrations).':!cp.on?'🔏 Proofs are switched off (Settings → History and audit log).':
  last?('🔏 Last proof '+new Date(last.at*1000).toLocaleString([], {dateStyle:'medium',timeStyle:'short'})+(last.ok?' sent to Telegram: '+last.line:' — not sent; tried again within an hour')):'🔏 The first proof goes to Telegram within 5 minutes.';
 const inp=el('input',{placeholder:'Paste the second line of a proof, e.g. 2026-12 · 154 records · a1b2c3d4e5f60718',style:'flex:1;min-width:220px'}),out=el('div',{class:'hint',style:'margin:6px 0 0'});
 const go=async()=>{if(!inp.value.trim())return;const[ok,r]=await api('/api/audit/compare',{line:inp.value});out.textContent=ok?(r.ok?'✓ ':'⚠️ ')+r.text:(r.error||'Failed');out.style.color=ok&&r.ok?'var(--ok)':'var(--crit)'};
 inp.onkeydown=e=>{if(e.key==='Enter')go()};
 const auto=!!PROOF;if(auto){inp.value=PROOF;PROOF='';try{history.replaceState(null,'',location.pathname+'#audit')}catch(e){}setTimeout(go,0)}
 return el('details',Object.assign({class:'section',style:'margin:6px 0 10px'},auto?{open:''}:{}),el('summary',{},st),
  el('p',{class:'hint'},'This log is Lab Doctor\'s diary of everything it does. Now and then it sends a proof to your Telegram: a short message showing what the diary looked like at that moment. If anyone ever changes or deletes part of the diary, it won\'t match your proofs any more. You don\'t need to do anything: just keep the messages. To check, tap “Check now” in a proof message, or paste its second line here. Optional: forward a proof now and then to yourself in Telegram (the “Saved Messages” chat, with the 🔖 icon); there, nobody else can delete it.'),
  el('div',{style:'display:flex;gap:8px;flex-wrap:wrap'},inp,el('button',{onclick:go},'Compare')),out)}
let S=null;
async function api(path,body){const r=await fetch(path,{method:body===undefined?'GET':'POST',headers:{'X-Lab-Doctor':'1','Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});
 let d={};try{d=await r.json()}catch(e){}if(r.status===401&&path!=='/api/login'){S=null;settingsTab();toast('Please log in again')}return[r.ok,d]}
function fld(label,input,hint){return el('div',{class:'f'},el('label',{},label),input,hint?el('span',{class:'hint',style:'margin:0'},hint):null)}
function num(id,v,min,max){return el('input',{type:'number',id,value:String(v??''),min:String(min),max:String(max),style:'width:110px'})}
function sw(id,on){const i=el('input',{type:'checkbox',id});i.checked=!!on;return el('label',{class:'sw'},i,el('span',{}))}
function opts(id,v,list){const s=el('select',{id});for(const[val,txt]of list){const o=el('option',{value:String(val)},txt);if(String(val)===String(v))o.selected=true;s.append(o)}return s}
function panel(title,hint,...kids){return el('div',{class:'panel',style:'margin-top:12px'},el('h3',{},title),hint?el('p',{class:'hint'},hint):null,...kids)}
async function saveSettings(changes,btn){if(btn)btn.disabled=true;const[ok,d]=await api('/api/settings',changes);if(btn)btn.disabled=false;
 if(!ok)return toast('Not saved: '+(d.error||'error'));S=d.settings;toast(d.changed&&d.changed.length?'Saved':'Nothing changed');settingsRender();load()}
async function settingsTab(){const box=$('tab-settings');box.dataset.loaded=1;const[,ss]=await api('/api/session');
 if(!ss.admin_set){box.replaceChildren(panel('⚙️ Settings is locked','Settings needs an admin password first. It is set on the Lab Doctor machine itself, so nobody on the network can set it before you.',
  el('ol',{class:'hint'},el('li',{},'Open a terminal on the Lab Doctor machine (or SSH to it).'),el('li',{},'Type: cd ~/labdoctor and press Enter.'),
   el('li',{},'Type: ./set-secret.sh admin and press Enter.'),el('li',{},'Type a password of at least 8 characters (nothing shows while you type), press Enter, type it again.'),el('li',{},'Come back here and refresh the page.'))));return}
 if(!ss.logged_in){const pw=el('input',{type:'password',id:'adminpw',autocomplete:'current-password',placeholder:'Settings password'});
  const go=async()=>{const[ok,d]=await api('/api/login',{password:pw.value});pw.value='';if(!ok)return toast(d.error||'Wrong password');settingsTab()};
  pw.onkeydown=e=>{if(e.key==='Enter')go()};
  box.replaceChildren(panel('⚙️ Settings','Enter the admin password to change Lab Doctor\'s setup. You stay logged in for 8 hours on this browser.',el('div',{class:'f'},pw,el('button',{class:'primary',onclick:go},'Open Settings')),
   location.protocol==='https:'?null:el('p',{class:'hint'},'Note: this page uses plain HTTP, so the password and any keys you type travel unencrypted inside your LAN. Turn on HTTPS in Settings → Access.')));pw.focus();return}
 const[ok,d]=await api('/api/settings');if(!ok)return;S=d;settingsRender()}
const ST={set:['ok','Connected'],half:['warn','Half set up'],unset:['','Not set'],failing:['crit','Test failed']};
function intCard(i){const[c,n]=ST[i.state];const open=OPEN_INT===i.id;
 const head=el('div',{style:'display:flex;align-items:center;gap:8px'},el('b',{},i.icon+' '+i.name),el('span',{class:'pill '+c,style:'margin-left:auto;font-size:12px'},n));
 const pins=i.pins&&i.pins.length?el('div',{class:'hint',style:'margin:6px 0 0'},(i.ca?'🔒 Certificates checked against the cluster CA. ':'🔒 Trusted certificates: '),...(i.ca?[]:i.pins.map(p=>el('div',{},p.host+(p.changed?' ⚠️ changed ':' ✓ ')+(p.fp?p.fp+'…':''),p.changed?el('button',{class:'small',onclick:async()=>{if(!confirm('Trust the new certificate of '+p.host+'? Only do this if you renewed or replaced it.'))return;const[ok,d]=await api('/api/pins/trust',{host:p.host});if(!ok)return toast(d.error||'Failed');S=d.settings;toast('Trusted');redrawInts();load()}},'Trust new certificate'):null)))):null;
 const res=i.test&&i.state!=='unset'?el('div',{class:'hint',style:'margin:6px 0 0'},(i.test.ok?'✓ ':'✗ ')+i.test.msg):null;
 const btns=el('div',{style:'margin-top:8px;display:flex;gap:6px;flex-wrap:wrap'},
  el('button',{onclick:()=>{OPEN_INT=open?null:i.id;redrawInts()}},open?'Close':i.state==='unset'?'Set up':'Change'),
  i.state!=='unset'?el('button',{onclick:e=>intAct(i,'test',e.target)},'Test'):null,
  i.state!=='unset'?el('button',{onclick:e=>{if(confirm('Disconnect '+i.name+'? Its saved keys are deleted from this machine.'))intAct(i,'remove',e.target)}},'Disconnect'):null);
 const box=el('div',{class:'panel'},head,pins,res,btns);
 if(open){const form=el('div',{style:'margin-top:10px'},el('ol',{class:'hint',style:'padding-left:18px'},...i.steps.map(s=>el('li',{},s))));
  for(const f of i.config)form.append(fld(f.label,el('input',{id:'ic-'+f.key,value:f.value||'',placeholder:f.placeholder,style:'flex:1;min-width:200px'})));
  for(const f of i.fields)form.append(fld(f.label,el('input',{id:'if-'+f.key,type:f.kind==='secret'?'password':'text',autocomplete:'new-password',
   placeholder:f.saved?'saved - type to replace':(f.placeholder||''),style:'flex:1;min-width:200px'})));
  form.append(el('p',{class:'hint'},'Keys are stored only on this machine (secrets.env, owner-only). They are never shown again on this page and never written to the logs.'),
   el('button',{class:'primary',onclick:e=>intSave(i,e.target)},'Save'));box.append(form)}
 return box}
let OPEN_INT=null;
async function intSave(i,btn){const fields={},config={};for(const f of i.fields){const v=$('if-'+f.key).value.trim();if(v)fields[f.key]=v}
 for(const f of i.config)config[f.key]=$('ic-'+f.key).value.trim();
 btn.disabled=true;const[ok,d]=await api('/api/integration/'+i.id+'/save',{fields,config});btn.disabled=false;
 if(!ok)return toast('Not saved: '+(d.error||'error'));S=d.settings;toast(d.saved.length?'Saved - now press Test':'Saved');redrawInts();load()}
async function intAct(i,action,btn){btn.disabled=true;if(action==='test')toast('Testing…');const[ok,d]=await api('/api/integration/'+i.id+'/'+action,{});btn.disabled=false;
 if(d.settings)S=d.settings;toast(action==='test'?d.msg:ok?'Disconnected':'Failed');if(action==='remove')OPEN_INT=null;redrawInts();load()}
function svcRow(s){return el('tr',{},el('td',{},el('input',{class:'s-name',value:s.name||'',style:'width:120px'})),
 el('td',{},el('input',{class:'s-ip',value:s.ip||'',placeholder:'IP address',style:'width:130px'}),el('div',{class:'hint',style:'margin:2px 0'},'or container name:'),el('input',{class:'s-match',value:s.match||'',placeholder:'e.g. sonarr',style:'width:130px'})),
 el('td',{},el('input',{class:'s-port',type:'number',value:String(s.port||''),style:'width:85px',onchange:e=>{if(HTTPS_PORTS.includes(+e.target.value))e.target.closest('tr').querySelector('.s-https').checked=true}}),el('label',{class:'hint',style:'display:block;margin:2px 0',title:'Tick it when the app\'s address starts with https://'},el('input',{class:'s-https',type:'checkbox',...(s.scheme==='https'?{checked:''}:{})}),' https')),
 el('td',{},el('input',{class:'s-path',value:s.path||'',placeholder:'check, e.g. /health',title:'Optional page Lab Doctor checks for an answer',style:'width:130px'}),el('div',{class:'hint',style:'margin:2px 0'},'page to open:'),el('input',{class:'s-open',value:s.open||'',placeholder:'optional, e.g. /web',title:'Where the app\'s name on the Apps tab takes you (empty: its home page)',style:'width:130px'})),
 el('td',{},el('button',{title:'Remove',onclick:e=>e.target.closest('tr').remove()},'✕')))}
function nasRow(n){return el('div',{class:'f nasrow'},el('input',{class:'n-name',value:n.name||'',placeholder:'Name',style:'width:140px'}),el('input',{class:'n-ip',value:n.ip||'',placeholder:'IP address',style:'width:140px'}),
 el('input',{class:'n-fix',value:n.fix||'',placeholder:'What to do when it is down (optional)',style:'flex:1;min-width:200px'}),el('button',{onclick:e=>e.target.closest('.nasrow').remove()},'✕'))}
function settingsRender(){if(!S)return;const v=S.values,box=$('tab-settings');const val=id=>$(id).value,on=id=>$(id).checked;
 const ints=el('div',{class:'ints'},...S.integrations.map(intCard));
 const checks=panel('🩺 Checks','Switch off a group you don\'t have. Switched-off checks are skipped completely.',
  ...S.checks.map(c=>fld(c.name,sw('chk-'+c.id,c.on))),
  fld('Node reporters (experimental, off by default)',sw('set-nr',v.node_reporters_enabled)),
  fld('Warn when a disk is fuller than',num('set-disk',v.disk_warn_pct??85,50,99),'% (node disks and container disks)'),
  fld('Warn when the last backup is older than',num('set-bak',v.backup_max_age_days??8,1,60),'days'),
  fld('Warn when a node uses more memory than',num('set-ram',v.ram_warn_pct??90,70,99),'%'),
  fld('Warn when a storage is fuller than',num('set-stor',v.storage_warn_pct??85,50,99),'%'),
  el('button',{class:'primary',onclick:e=>saveSettings({checks:Object.fromEntries(S.checks.map(c=>[c.id,on('chk-'+c.id)])),node_reporters_enabled:on('set-nr'),
   disk_warn_pct:+val('set-disk'),backup_max_age_days:+val('set-bak'),ram_warn_pct:+val('set-ram'),storage_warn_pct:+val('set-stor')},e.target)},'Save checks'),
  (S.known_disks||[]).length?el('div',{style:'margin-top:14px'},el('h3',{},'💽 Disks you keep on purpose'),el('p',{class:'hint'},'Their health can\'t be read, and you said they are needed. Lab Doctor warns if one goes missing. Forget one you removed on purpose.'),
   ...S.known_disks.map(k=>el('div',{class:'row'},el('span',{style:'flex:1'},k.node+': '+k.model+' · '+k.reason),el('button',{class:'small',onclick:async e=>{if(!confirm('Forget '+k.model+' on '+k.node+'? Lab Doctor will stop warning if it goes missing, and its note comes back while it is still plugged in.'))return;
    e.target.disabled=true;const[ok,d]=await api('/api/disks/forget',{key:k.key});if(!ok){e.target.disabled=false;return toast(d.error||'Failed')}S.known_disks=S.known_disks.filter(x=>x.key!==k.key);toast('Forgotten');settingsRender()}},'Forget')))):null);
 const timing=panel('⏱ Automatic checks','How often Lab Doctor looks at the lab by itself. A new time applies right away. "Run checks now" at the top always works too.',
  fld('Run checks every',opts('set-int',v.interval_seconds??300,[[60,'1 minute'],[120,'2 minutes'],[300,'5 minutes'],[600,'10 minutes'],[900,'15 minutes'],[1800,'30 minutes'],[3600,'1 hour']])),
  fld('Look for new app versions every',opts('set-ver',v.version_interval_seconds??21600,[[3600,'hour'],[10800,'3 hours'],[21600,'6 hours'],[43200,'12 hours'],[86400,'day'],[604800,'week']]),'uses the internet; Proxmox package updates are read every check'),
  fld('Run the test download every',opts('set-spd',v.speed_interval_minutes??60,[[15,'15 minutes'],[60,'hour'],[180,'3 hours'],[360,'6 hours'],[720,'12 hours'],[1440,'day']]),'or on Run checks now'),
  fld('Check disk health every',opts('set-dsk',v.disk_interval_hours??1,[[1,'hour'],[6,'6 hours'],[24,'day']]),'asks every disk on every node through Proxmox, or on Run checks now'),
  fld('Look for devices on the network every',opts('set-net',v.netmap_interval_hours??6,[[1,'hour'],[6,'6 hours'],[24,'day']]),'one ping to each address, for Map → Network; or press Scan now there'),
  el('button',{class:'primary',onclick:e=>saveSettings({interval_seconds:+val('set-int'),version_interval_seconds:+val('set-ver'),speed_interval_minutes:+val('set-spd'),disk_interval_hours:+val('set-dsk'),netmap_interval_hours:+val('set-net')},e.target)},'Save timing'));timing.id='p-timing';
 const alerts=panel('🔔 Alerts','How alerts reach you is set under Integrations above.',
  fld('Send alerts',sw('set-al',v.alerts_enabled??true)),
  fld('Alert after a problem is seen',opts('set-after',v.alert_after_runs??2,[[1,'1 check (fastest)'],[2,'2 checks in a row'],[3,'3 checks in a row']])),
  fld('Don\'t repeat the same alert within',num('set-cool',v.realert_cooldown_minutes??60,5,1440),'minutes'),
  fld('Remind me of a critical problem every',num('set-rem',v.critical_reminder_hours??6,1,48),'hours'),
  fld('Approve button in phone alerts (one-click fixes)',sw('set-fpa',v.fix_phone_approval??true),'link valid 15 min, one use'),
  el('div',{class:'f'},el('label',{},'Open phone approval links'),S.approvals.length?el('span',{},S.approvals.map(a=>a.label+' (until '+new Date(a.expires*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})+')').join(', ')):el('span',{class:'hint',style:'margin:0'},'none'),S.approvals.length?el('button',{class:'small',onclick:async()=>{if(!confirm('Close all open approval links? They stop working at once.'))return;const[ok,d]=await api('/api/approvals/revoke',{ref:'all'});if(!ok)return toast(d.error||'Failed');S.approvals=d.approvals;toast('Links closed');settingsRender()}},'Revoke all'):null),
  el('button',{class:'primary',onclick:e=>saveSettings({alerts_enabled:on('set-al'),alert_after_runs:+val('set-after'),realert_cooldown_minutes:+val('set-cool'),critical_reminder_hours:+val('set-rem'),fix_phone_approval:on('set-fpa')},e.target)},'Save alerts'));

 const ai=S.ai?panel('🤖 Built-in AI (experiment)',S.ai.installed?'A tiny model on this machine ('+S.ai.model+') rewrites each problem in plain words. Nothing leaves this machine. It loads only when needed.':'The built-in AI is not installed on this machine.',
  fld('Write plain-language summaries',sw('set-ai',S.ai.enabled)),
  fld('Free its memory after idle for',opts('set-aiu',S.ai.idle_unload_seconds,[[60,'1 minute'],[300,'5 minutes'],[900,'15 minutes'],[1800,'30 minutes'],[3600,'1 hour']])),
  el('button',{class:'primary',onclick:e=>saveSettings({ai:{enabled:on('set-ai'),idle_unload_seconds:+val('set-aiu')}},e.target)},'Save AI')):null;
 const stb=el('tbody',{},...S.services.map(svcRow));
 const services=panel('🧩 Services','Each service is checked for an answer. Give its IP address, or the container name to look for in Proxmox (the address is then found by itself).',
  el('div',{style:'overflow-x:auto'},el('table',{},el('thead',{},el('tr',{},el('th',{},'Name'),el('th',{},'Where'),el('th',{},'Port'),el('th',{},'Paths'),el('th',{},''))),stb)),
  el('div',{style:'margin-top:8px;display:flex;gap:6px'},el('button',{onclick:()=>stb.append(svcRow({}))},'+ Add service'),
   el('button',{class:'primary',onclick:e=>saveSettings({services:[...stb.querySelectorAll('tr')].map(tr=>({name:tr.querySelector('.s-name').value,ip:tr.querySelector('.s-ip').value,match:tr.querySelector('.s-match').value,port:+tr.querySelector('.s-port').value,path:tr.querySelector('.s-path').value,open:tr.querySelector('.s-open').value,scheme:tr.querySelector('.s-https').checked?'https':'http'}))},e.target)},'Save services')));
 const ltb=el('tbody',{},...(S.links||[]).map(linkRow));
 const groups=[...new Set((S.links||[]).map(l=>l.group).filter(Boolean))];
 const links=panel('🔗 Links','Your own tiles on the Links tab, next to the ones Lab Doctor finds by itself. Tick watch to check one like an app: it then alerts when it stops answering. Unticked, it is only a link.',
  el('datalist',{id:'k-groups'},...groups.map(g=>el('option',{value:g}))),
  el('div',{style:'overflow-x:auto'},el('table',{},el('thead',{},el('tr',{},el('th',{},'Icon'),el('th',{},'Name'),el('th',{},'Address'),el('th',{},'Group'),el('th',{},'Watch'),el('th',{},''))),ltb)),
  el('div',{style:'margin-top:8px;display:flex;gap:6px'},el('button',{onclick:()=>ltb.append(linkRow({}))},'+ Add link'),
   el('button',{class:'primary',onclick:e=>saveSettings({links:[...ltb.querySelectorAll('tr')].map(tr=>({icon:tr.querySelector('.k-icon').value,name:tr.querySelector('.k-name').value,url:tr.querySelector('.k-url').value.trim(),group:tr.querySelector('.k-group').value,watch:tr.querySelector('.k-watch').checked}))},e.target)},'Save links')));
 const nasBox=el('div',{},...S.nas.map(nasRow));
 const lab=panel('🏠 Lab addresses','',
  fld('Proxmox nodes',el('input',{id:'set-pve',value:(v.pve_hosts||[]).join(', '),style:'flex:1;min-width:220px'}),'comma-separated'),
  fld('Router',el('input',{id:'set-router',value:v.router_ip||'',style:'width:150px'})),
  fld('Pi-hole (empty = none)',el('input',{id:'set-ph',value:S.pihole_ip||'',style:'width:150px'})),
  fld('This page\'s address (used in alerts)',el('input',{id:'set-url',value:v.page_url||'',placeholder:'empty = this machine\'s address',style:'flex:1;min-width:220px'}),'To open the page by name, e.g. https://labdoctor.lan:8443: first add the name in your DNS (in Pi-hole: Local DNS Records) pointing to this machine, then save it here. The name must end in .lan, .local or .home.arpa. Lab Doctor then makes a new certificate and restarts.'),
  fld('About my lab (for the outside-AI prompt)',el('textarea',{id:'set-desc',rows:'3',maxlength:'800',placeholder:'e.g. 3 Proxmox nodes, a NAS shared over SMB, media apps in containers. Empty = a short summary from the Map.',style:'flex:1;min-width:220px'},v.lab_description||'')),
  el('div',{class:'hint',style:'margin-top:10px'},'NAS'),nasBox,el('button',{onclick:()=>nasBox.append(nasRow({}))},'+ Add NAS'),' ',
  el('button',{class:'primary',onclick:e=>saveSettings({pve_hosts:val('set-pve').split(/[\s,]+/).filter(Boolean),router_ip:val('set-router'),pihole_ip:val('set-ph'),page_url:val('set-url'),lab_description:val('set-desc'),
   nas:[...nasBox.querySelectorAll('.nasrow')].map(r=>({name:r.querySelector('.n-name').value,ip:r.querySelector('.n-ip').value,fix:r.querySelector('.n-fix').value}))},e.target)},'Save addresses'));
 const pr=S.printer||{};
 const printer=panel('🖨️ 3D printer','A Klipper printer, read through Moonraker (Fluidd, Mainsail). Lab Doctor only reads: its state, the last print, the active Spoolman spool, board temperatures and waiting updates. A printer that is switched off is not a problem.',
  fld('Name',el('input',{id:'set-pr-name',value:pr.name||'3D printer',maxlength:'40',style:'width:200px'})),
  fld('Address (empty = no printer)',el('input',{id:'set-pr-ip',value:pr.ip||'',placeholder:'e.g. 192.0.2.50',style:'width:150px'})),
  fld('Moonraker port',num('set-pr-port',pr.port||7125,1,65535)),
  fld('Warn when filament is below',num('set-pr-fil',pr.filament_min_g??100,0,5000),'grams, from Spoolman'),
  fld('Warn when a board is hotter than',num('set-pr-temp',pr.temp_max_c??70,30,120),'°C'),
  el('button',{class:'primary',onclick:e=>saveSettings({printer:{name:val('set-pr-name'),ip:val('set-pr-ip').trim(),port:+val('set-pr-port'),filament_min_g:+val('set-pr-fil'),temp_max_c:+val('set-pr-temp')}},e.target)},'Save printer'));
 const page=panel('📺 Overview page','The strip of lab facts and tips at the top of the Overview. It stops when you touch it or point at it.',
  fld('Show the moving strip',sw('set-tk',v.ticker??true)),
  el('button',{class:'primary',onclick:e=>saveSettings({ticker:on('set-tk')},e.target)},'Save'));
 const hist=panel('🗂️ History and audit log','The audit log is always on and can\'t be switched off here. You can only choose how long old months are kept.',
  fld('Keep event history',opts('set-ev',v.events_keep_days??0,[[0,'Forever'],[30,'30 days'],[90,'90 days'],[180,'6 months'],[365,'1 year']])),
  fld('Keep audit log',opts('set-au',v.audit_keep_months??0,[[0,'Forever'],[12,'12 months'],[24,'2 years'],[36,'3 years']])),
  fld('Send a proof of the audit log to Telegram',sw('set-cp',v.audit_checkpoints??true),'silent; lets you check later that nobody changed the log'),
  fld('Send a proof every',opts('set-cph',v.audit_checkpoint_hours??168,[[6,'6 hours'],[12,'12 hours'],[24,'day'],[168,'week']]),'after a fix, setting change or update, at most one a day; none when nothing changed'),
  el('button',{class:'primary',onclick:e=>saveSettings({events_keep_days:+val('set-ev'),audit_keep_months:+val('set-au'),audit_checkpoints:on('set-cp'),audit_checkpoint_hours:+val('set-cph')},e.target)},'Save history'));
 box.replaceChildren(el('div',{style:'display:flex;align-items:center;gap:8px'},el('h2',{style:'margin:6px 0'},'Integrations'),
   el('button',{style:'margin-left:auto',title:'Connect Proxmox and find your apps step by step',onclick:()=>wizOpen()},'🧭 Setup wizard'),
   el('button',{onclick:async()=>{await api('/api/logout',{});S=null;settingsTab()}},'Log out')),
  el('p',{class:'hint'},'Connect or change an outside service at any time. Every change here is written to the Audit tab (never the keys themselves).'),ints,
  el('h2',{},'Checks'),timing,panel('🛠 Maintenance mode','Silence alerts while you upgrade or restart something. It now lives on the 🛠 Maintenance button at the top of every tab.',el('button',{onclick:openMaint},'Open maintenance')),el('h2',{},'Access'),mayDoPanel(),accessPanel(),el('h2',{},'Lab Doctor'),panel('⬆️ Lab Doctor version','',el('div',{id:'updbox'},el('div',{class:'hint'},'Loading…'))),checks,alerts,ai,services,links,lab,printer,page,hist);updPanel()}
let U=null;
async function updPanel(){const[ok,d]=await api('/api/update');if(ok){U=d;drawUpd()}}
function drawUpd(){const box=$('updbox');if(!box||!U)return;const newer=U.latest&&U.latest!==U.current&&vt(U.latest)>vt(U.current);
 const kids=[el('div',{class:'f'},el('label',{},'Running'),el('b',{},'v'+U.current)),
  el('div',{class:'f'},el('label',{},'Newest release'),el('span',{},U.latest?'v'+U.latest:(U.checked?'none found':'not checked yet')),
   el('button',{disabled:U.busy?'':null,onclick:async e=>{e.target.disabled=true;toast('Checking GitHub…');const[ok,d]=await api('/api/update/check',{});e.target.disabled=false;if(!ok)return toast(d.error||'Check failed');U=d;drawUpd();toast(newerOf(d)?'v'+d.latest+' is available':'You have the newest version')}},'Check now'))];
 if(!U.token&&U.error)kids.push(el('p',{class:'hint'},'If updates come from a private copy of Lab Doctor, add the GitHub integration (above).'));
 if(newer){kids.push(el('div',{class:'card update'},el('div',{class:'t'},'v'+U.current+' → v'+U.latest),U.notes?el('div',{class:'l'},U.notes):null,
   el('div',{class:'l hint'},'Your settings, keys, history, audit log and AI files are kept. The current version is saved first, so you can roll back.')),
  el('button',{class:'primary',disabled:U.busy?'':null,onclick:async e=>{if(!confirm('Install v'+U.latest+' now? Lab Doctor restarts (about 10 seconds).'))return;e.target.disabled=true;const[ok,d]=await api('/api/update/install',{});if(!ok){e.target.disabled=false;return toast(d.error||'Failed')}U=d;drawUpd();watchUpd()}},'Update now'))}
 if(U.busy)kids.push(el('p',{class:'hint'},'⏳ '+(U.step||'Working…')));
 if(U.error)kids.push(el('p',{class:'hint',style:'color:var(--crit)'},'✗ Update failed, nothing was changed: '+U.error));
 if(U.backups.length){const sel=opts('rbsel',U.backups[0].name,U.backups.map(b=>[b.name,'v'+b.version+' (saved '+b.at+')']));
  kids.push(el('div',{class:'f',style:'margin-top:8px'},el('label',{},'Roll back to'),sel,
   el('button',{disabled:U.busy?'':null,onclick:async()=>{const b=U.backups.find(x=>x.name===sel.value);if(!confirm('Put back v'+b.version+'? Lab Doctor restarts.'))return;const[ok,d]=await api('/api/update/rollback',{backup:sel.value});if(!ok)return toast(d.error||'Failed');U=d;drawUpd();watchUpd()}},'Roll back')))}
 kids.push(el('p',{class:'hint'},'Lab Doctor never updates by itself. Each update and roll back is recorded in the Audit tab.'));
 box.replaceChildren(...kids);
 if(GO_UPD&&!newer&&!U.busy&&!GO_UPD_CHECKED){GO_UPD_CHECKED=true;api('/api/update/check',{}).then(([ok,d])=>{if(ok){U=d}drawUpd()});return}
 if(GO_UPD){GO_UPD=false;GO_UPD_CHECKED=false;box.scrollIntoView({behavior:'smooth',block:'center'});box.classList.add('flash');setTimeout(()=>box.classList.remove('flash'),2500)}}
let GO_UPD=false,GO_UPD_CHECKED=false;   // the update card's button: check GitHub if needed, then show the update screen
function goUpdate(){GO_UPD=true;TAB='settings';location.hash='settings';$('tab-settings').dataset.loaded='';render()}
function caUrl(t){return (t.http_port?'http://'+location.hostname+':'+t.http_port:location.origin)+'/ca.crt'}
function vt(v){return v.split('.').map(Number).reduce((a,n)=>a*1000+n,0)}
function newerOf(d){return d.latest&&vt(d.latest)>vt(d.current)}
function watchUpd(){const start=U.current;let n=0,fails=0;const t=setInterval(async()=>{n++;try{const r=await fetch('/api/report');if(r.ok){const d=await r.json();
 if(d.version!==start){clearInterval(t);toast('Now running v'+d.version);setTimeout(()=>location.reload(),1200);return}}
 const[ok,d]=await api('/api/update');if(ok){U=d;drawUpd();if(!d.busy&&d.error)clearInterval(t)}}catch(e){if(U){U.step='Restarting…';drawUpd()}fails=(fails||0)+1;if(fails>=10){clearInterval(t);if(!tryReload())lostBar(true);return}}
 if(n>60){clearInterval(t);lostBar(true)}},2000)}
let FIXUI={};
function fixBox(f){if(!f.fix_label)return null;
 if(!f.fix_ready)return el('div',{class:'l hint'},'🔧 A one-click fix exists for this. Set up the Proxmox power token in Settings → Integrations to use it.');
 const fs=R.fix_state||{};const live=FIXUI.fid===f.id&&FIXUI.running?FIXUI.prog:(fs.fid===f.id&&(fs.busy||fs.steps&&fs.steps.length)?fs:null);
 const box=el('div',{class:'fixbox'});
 if(live){box.append(el('div',{class:'t'},(live.busy?'⏳ Running: ':live.ok?'✅ ':'❌ ')+(live.label||f.fix_label)),el('ol',{class:'hint'},...(live.steps||[]).map(s=>el('li',{},s.text))));return box}
 if(FIXUI.fid===f.id&&FIXUI.plan){const p=FIXUI.plan;
  box.append(el('div',{class:'t'},'🔧 '+p.label),el('div',{class:'hint',style:'margin:4px 0'},'What will happen:'),el('ol',{class:'hint'},...p.steps.map(s=>el('li',{},s))),
   el('div',{class:'hint'},'Where: '+p.where+'. '+p.affects),
   el('div',{style:'display:flex;gap:6px;margin-top:6px'},el('button',{class:'primary',onclick:e=>approveFix(f.id,e.target)},'Approve and run'),el('button',{onclick:()=>{FIXUI={};render()}},'Cancel')));return box}
 box.append(el('button',{onclick:()=>planFix(f.id)},'🔧 '+f.fix_label+'…'));return box}
async function planFix(id){const[ok,d]=await api('/api/fix/plan/'+encodeURIComponent(id));
 if(!ok){if(d.error&&d.error.includes('log in')){TAB='settings';location.hash='settings';render();toast('Log in to Settings first, then come back to Overview')}else toast(d.error||'No fix');return}
 FIXUI={fid:id,plan:d};render()}
async function approveFix(id,btn){btn.disabled=true;const[ok,d]=await api('/api/fix/approve/'+encodeURIComponent(id),{});
 if(!ok){btn.disabled=false;return toast(d.error||'Refused')}FIXUI={fid:id,running:true,prog:{busy:true,steps:[],label:FIXUI.plan.label}};render();pollFix(id)}
async function pollFix(id,miss=0){let d=null;try{const r=await fetch('/api/fix/progress');if(r.ok)d=await r.json()}catch(e){}
 if(!d){if(miss>=150){FIXUI={};render();return toast('Lab Doctor did not come back after 5 minutes - check the machine')}   // 1.10.0: a restart takes the page away for a while
  const p=FIXUI.prog||{};FIXUI.prog=Object.assign({},p,{busy:true,steps:[...(p.steps||[]).filter(s=>!s.wait),{text:'⏳ Waiting for Lab Doctor to come back…',wait:1}]});render();return setTimeout(()=>pollFix(id,miss+1),2000)}
 if(miss){toast(d.ok?'✅ '+(d.result||'Back again'):'Lab Doctor is back: '+(d.result||'see the steps'));return setTimeout(()=>location.reload(),2500)}
 FIXUI.prog=d;render();
 if(d.busy)return setTimeout(()=>pollFix(id),2000);toast(d.ok?'Fix worked':'Fix did not work - see the steps');setTimeout(()=>{FIXUI={};load()},8000)}
async function dismissF(f,btn){if(!confirm('Dismiss "'+f.title+'"?\n\nIt is hidden and sends no alerts. It comes back by itself if it clears and appears again, or if it becomes critical.'))return;
 btn.disabled=true;const[ok,d]=await api('/api/dismiss',{id:f.id});if(!ok){btn.disabled=false;if(d.error&&d.error.includes('log in')){TAB='settings';location.hash='settings';render();toast('Log in to Settings first, then come back')}else toast(d.error||'Failed');return}toast('Dismissed');load()}
async function undismissF(f){const[ok,d]=await api('/api/undismiss',{id:f.id});if(!ok){if(d.error&&d.error.includes('log in')){TAB='settings';location.hash='settings';render();toast('Log in to Settings first')}else toast(d.error||'Failed');return}toast('Restored');load()}
function dismissedBox(){const ds=R.dismissed||[];if(!ds.length)return null;const d=el('details',{class:'section',id:'sec-dismissed'});
 d.append(el('summary',{},el('span',{class:'dot'}),'🙈 Dismissed',el('span',{class:'c'},ds.length+' hidden · they come back if they clear and return, or become critical')),
  ...ds.map(f=>el('div',{class:'row'},el('span',{class:'dot '+f.level}),el('span',{style:'flex:1'},f.title),el('span',{class:'hint',style:'margin:0 8px'},'since '+new Date(f.dismissed.at*1000).toLocaleString()),el('button',{class:'small',onclick:()=>undismissF(f)},'Restore'))));return d}
function maintBanner(){const ms=R.maintenance||[];if(!ms.length)return null;
 return el('div',{class:'panel maintbar'},el('b',{},'🛠 Maintenance mode'),...ms.map(m=>el('div',{class:'f',style:'padding:2px 0'},el('span',{style:'flex:1'},m.label+' until '+new Date(m.until*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})+(m.note?' · '+m.note:'')),
  el('button',{class:'small',onclick:()=>endMaint(m.id)},'End now'))),el('div',{class:'hint',style:'margin:4px 0 0'},'Problems it covers send no alerts and wait below. Monitoring resumes by itself.'))}
function maintBox(){const fs=R.maint_findings||[];if(!fs.length)return null;const d=el('details',{class:'section',id:'sec-maint'});
 d.append(el('summary',{},el('span',{class:'dot warn'}),'🛠 Silenced by maintenance',el('span',{class:'c'},fs.length+' problem'+(fs.length>1?'s':'')+' · back on the list when maintenance ends')),
  ...fs.map(f=>el('div',{class:'row'},el('span',{class:'dot '+f.level}),el('span',{style:'flex:1'},f.title),el('span',{class:'hint',style:'margin:0 8px'},f.maint.label))));return d}
async function endMaint(id){const[ok,d]=await api('/api/maintenance/end',{id});if(!ok){if(d.error&&d.error.includes('log in')){TAB='settings';location.hash='settings';render();toast('Log in to Settings first')}else toast(d.error||'Failed');return}toast('Maintenance ended');load();if(S)settingsTab()}
function maintPanel(){const kind=opts('m-kind','node',[['node','A node'],['group','A check group'],['all','The whole lab']]);
 const node=opts('m-node',S.nodes[0]||'',S.nodes.map(n=>[n,n]));const grp=opts('m-grp','cluster',Object.entries(S.maint_groups));
 const sync=()=>{node.style.display=kind.value==='node'?'':'none';grp.style.display=kind.value==='group'?'':'none'};kind.onchange=sync;
 const box=panel('🛠 Maintenance mode','Planning to upgrade or restart something? Silence it for a while: no alerts for what it covers, and monitoring resumes by itself when the time is up.',
  el('div',{class:'f'},el('label',{},'What'),kind,node,grp),
  fld('For',opts('m-min',60,[[30,'30 minutes'],[60,'1 hour'],[120,'2 hours'],[240,'4 hours'],[480,'8 hours'],[1440,'24 hours']])),
  fld('Note (optional)',el('input',{id:'m-note',placeholder:'e.g. Proxmox upgrade',style:'flex:1;min-width:200px'})),
  el('button',{class:'primary',onclick:async e=>{const k=kind.value;const[ok,d]=await api('/api/maintenance/start',{kind:k,target:k==='node'?node.value:k==='group'?grp.value:'',minutes:+$('m-min').value,note:$('m-note').value});
   if(!ok)return toast(d.error||'Failed');toast('Maintenance started');closeModal();load()}},'Start maintenance'));sync();
 return box}
function closeModal(){const m=$('modal');if(m)m.remove()}
async function needSettings(why){const[,ss]=await api('/api/session');if(!ss.logged_in){closeModal();TAB='settings';location.hash='settings';$('tab-settings').dataset.loaded='';render();toast('Log in to Settings first, then '+why);return false}
 if(!S){const[ok,d]=await api('/api/settings');if(!ok)return false;S=d}return true}
async function openMaint(){if(!await needSettings('press 🛠 Maintenance again'))return;closeModal();
 const ms=(R&&R.maintenance)||[];const p=maintPanel();
 p.querySelector('h3').append(el('button',{class:'small',style:'float:right',onclick:closeModal},'✕ Close'));
 if(ms.length){p.append(el('div',{style:'margin-top:12px'},el('b',{},'Active now'),...ms.map(m=>el('div',{class:'f',style:'padding:2px 0'},
  el('span',{style:'flex:1'},m.label+' until '+new Date(m.until*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})+(m.note?' · '+m.note:'')),
  el('button',{class:'small',onclick:async()=>{await endMaint(m.id);closeModal()}},'End now')))))}
 const m=el('div',{class:'modal',id:'modal',onclick:e=>{if(e.target.id==='modal')closeModal()}},p);document.body.append(m);const f=$('m-note');if(f)f.focus()}
async function openTiming(){if(!await needSettings('click the timer again'))return;TAB='settings';location.hash='settings';render();
 if(!$('p-timing'))settingsRender();const t=$('p-timing');if(t){t.scrollIntoView({behavior:'smooth',block:'center'});t.style.outline='2px solid var(--brand)';setTimeout(()=>t.style.outline='',2000)}}
document.addEventListener('keydown',e=>{if(e.key==='Escape')closeModal()});
async function showLogin(){if($('loginbox')||showLogin.busy)return;showLogin.busy=1;const[,ss]=await api('/api/session');showLogin.busy=0;if($('loginbox'))return;
 if(!ss.admin_set){document.querySelector('main').prepend(el('div',{class:'panel',id:'loginbox',style:'max-width:560px;margin:40px auto'},el('h2',{style:'margin:4px 0'},'👋 Welcome to Lab Doctor'),
  el('p',{},'First, set a password. It is set on the Lab Doctor machine itself, so nobody else on your network can set it before you.'),
  el('ol',{class:'hint'},el('li',{},'Open a terminal on the Lab Doctor machine (or SSH to it).'),el('li',{},'Type: cd ~/labdoctor and press Enter.'),
   el('li',{},'Type: ./set-secret.sh admin and press Enter.'),el('li',{},'Type a password of at least 8 characters (nothing shows while you type), press Enter, type it again.')),
  el('button',{class:'primary',onclick:()=>location.reload()},'Done, continue')));document.querySelectorAll('main section').forEach(x=>x.classList.add('hide'));return}
 const pw=el('input',{type:'password',id:'viewpw',autocomplete:'current-password',placeholder:'Lab Doctor password'});
 const go=async()=>{const[ok,d]=await api('/api/login',{password:pw.value});pw.value='';if(!ok)return toast(d.error||'Wrong password');location.reload()};pw.onkeydown=e=>{if(e.key==='Enter')go()};
 const box=el('div',{class:'panel',id:'loginbox',style:'max-width:460px;margin:40px auto'},el('h3',{},'🔒 Log in to Lab Doctor'),el('p',{class:'hint'},'Same password as Settings. You stay logged in on this browser for the time set in Settings.'),el('div',{class:'f'},pw,el('button',{class:'primary',onclick:go},'Log in')));
 document.querySelector('main').prepend(box);document.querySelectorAll('main section').forEach(x=>x.classList.add('hide'));pw.focus()}
// 1.11.0: what Lab Doctor may do (chosen at install), and for each action whether it is ready or what it still needs
function mayDoPanel(){const A=S.access||{mode:'act',restart:{}},act=A.mode==='act',R2=A.restart||{};
 const pick=el('select',{id:'set-access','aria-label':'What Lab Doctor may do'},el('option',{value:'look'},'Look only: checks and alerts'),el('option',{value:'act'},'Look, plus actions you approve'));pick.value=A.mode;
 const row=(ok,what,how)=>el('div',{class:'nrow'},el('span',{class:'dot '+(ok?'ok':'off')}),el('span',{class:'nn'},what),el('span',{class:'hint',style:'margin:0;text-align:right'},how));
 const rs=R2.ready?(R2.how==='guest'?'✓ ready (through Proxmox, power token)':'✓ ready (through the system)'):R2.why==='power'?'needs the power token (Integrations)':R2.why==='permission'?'needs a one-time step as root':'not possible here';
 return panel('🧰 What Lab Doctor may do','Chosen when you installed it. Lab Doctor never gets full admin rights: each action is one thing, and runs only after you approve it on the page or by phone.',
  fld('Lab Doctor may',pick),
  act?el('div',{},row(A.power_token,'▶️ Start a guest that should be running',A.power_token?'✓ ready (power token)':'needs the power token: Integrations → Proxmox power token'),
   row(R2.ready,'🔄 Restart this machine after an update',rs),
   !R2.ready&&R2.why==='permission'?el('div',{class:'hint',style:'margin:6px 0 0'},'On this machine, once, as root (allows restarting, nothing else): ',el('code',{},R2.cmd)):null)
   :el('p',{class:'hint'},'Look only: no fix or restart buttons, and alerts carry no approve links.'),
  el('button',{class:'primary',style:'margin-top:8px',onclick:e=>{const v=$('set-access').value;if(v===A.mode)return toast('No change');
   if(v==='act'&&!confirm('Allow actions you approve? Lab Doctor can then start a stopped guest and restart this machine, each only after you press Approve.'))return;
   saveSettings({access:v},e.target)}},'Save'))}
function accessPanel(){const v=S.values;return panel('🔒 Access','Who can open this page on your network.',
  fld('Ask for the password to view the page',sw('set-rlv',v.require_login_to_view??true),'recommended'),
  fld('Stay logged in for',opts('set-sh',v.session_hours??8,[[1,'1 hour'],[8,'8 hours'],[24,'1 day'],[72,'3 days'],[168,'7 days']])),
  fld('Listen on network address',el('input',{id:'set-bind',value:v.bind_address||'0.0.0.0',style:'width:150px'}),'0.0.0.0 = all; Lab Doctor restarts to apply'),
  fld('Use HTTPS (encrypted)',sw('set-https',v.https??true),'recommended'),
  fld('HTTPS port',num('set-hport',v.https_port??8443,1024,65535),'the old address forwards here'),
  tlsBox(),
  el('button',{class:'primary',onclick:e=>{const ch=(on2('set-https')!==(v.https??true))||(+$('set-hport').value!==(v.https_port??8443))||($('set-bind').value.trim()!==(v.bind_address||'0.0.0.0'));
   if(ch&&!confirm('Lab Doctor restarts to apply this (about 10 seconds). With HTTPS on, open the page at https://<address>:'+$('set-hport').value+' afterwards; the old address forwards there.'))return;
   saveSettings({require_login_to_view:on2('set-rlv'),session_hours:+$('set-sh').value,bind_address:$('set-bind').value.trim(),https:on2('set-https'),https_port:+$('set-hport').value},e.target)}},'Save access'))}
function tlsBox(){const t=S.tls||{};if(!t.fingerprint&&!t.problem)return null;
 const exp=t.expires?new Date(t.expires*1000).toLocaleDateString():'?',ca=t.ca;
 const mono=x=>el('div',{style:'font-family:monospace;font-size:12px;word-break:break-all;color:var(--text)'},x);
 return el('div',{class:'hint',style:'margin:8px 0'},
  el('div',{},t.active?'🔒 This page is served over HTTPS.':(t.problem?'⚠️ HTTPS is not working: '+t.problem:'HTTPS is off; the page uses plain HTTP.')),
  ca?el('div',{style:'margin-top:8px'},el('b',{style:'color:var(--text)'},'Trust Lab Doctor on your devices (once per device)'),
   el('div',{},'Install the Lab Doctor CA and the browser warning goes away for good, even after the page certificate renews. It can only vouch for home-network addresses and local names, never for real websites.'),
   el('div',{style:'margin-top:4px'},'CA fingerprint (SHA-256) — browsers and phones show this one:'),mono(ca.fingerprint),
   el('div',{style:'margin-top:4px'},'Thumbprint (SHA-1) — Windows shows this one in its install warning:'),mono(ca.sha1||''),
   el('a',{href:caUrl(t),target:'_blank',rel:'noopener'},el('button',{class:'small',style:'margin-top:6px'},'⬇ Download Lab Doctor CA')),
   el('div',{style:'margin-top:4px'},'If the download doesn\'t start, type this address in the browser: ',el('b',{},caUrl(t)),'. Chrome may say the file is from an insecure connection: choose Keep (or Download anyway); you check its fingerprint after installing.'),
   el('details',{style:'margin-top:6px'},el('summary',{},'How to install it'),
    el('div',{},el('b',{},'Windows (Chrome, Edge): '),'open the downloaded lab-doctor-ca.crt → Install Certificate… → Current User → Next → "Place all certificates in the following store" → Browse… → Trusted Root Certification Authorities → OK → Next → Finish → Yes. Close the browser completely and open the page again.'),
    el('div',{style:'margin-top:4px'},el('b',{},'Android: '),'Don\'t open the downloaded file directly: some phones then install it as "VPN and apps", which Chrome ignores. Instead: Settings → Security (or Security & privacy) → More security settings → Encryption & credentials → Install a certificate (on some phones Install from storage) → choose CA certificate → Install anyway → pick lab-doctor-ca.crt from Downloads. Menu names differ a little between phone makers. If Lab Doctor CA shows under User credentials, it went in the wrong way: remove it there and install it again as above. Then check it: Encryption & credentials → Trusted credentials → User → Lab Doctor CA: its SHA-256 fingerprint must be the one above. If it isn\'t, remove it, because the file was changed on the way.'),
    el('div',{style:'margin-top:4px'},el('b',{},'Firefox: '),'it keeps its own list: Settings → Privacy & Security → Certificates → View Certificates → Authorities → Import… → tick "Trust this CA to identify websites".'),
    el('div',{style:'margin-top:4px'},'If you earlier trusted the old page certificate "Lab Doctor (labdoctor)" on Windows, you can remove it: Start → type "Manage user certificates" → Trusted Root Certification Authorities → Certificates → right-click it → Delete.'))):null,
  t.fingerprint?el('div',{style:'margin-top:8px'},'Page certificate fingerprint (SHA-256):'):null,t.fingerprint?mono(t.fingerprint):null,
  t.fingerprint?el('div',{},'Valid until '+exp+' · for '+[...(t.ips||[]),...(t.names||[])].join(', ')+'. Renewed by itself 30 days before it ends'+(ca?' — no need to install anything again.':'.')):null,
  el('button',{class:'small',style:'margin-top:6px',onclick:async()=>{if(!confirm('Make a new page certificate? Lab Doctor restarts (about 10 seconds). Devices that trust the Lab Doctor CA keep trusting it.'))return;
   const[ok,d]=await api('/api/tls/renew',{});if(!ok)return toast(d.error||'Failed');toast('New certificate made — restarting');setTimeout(()=>location.reload(),9000)}},'Make a new page certificate'))}
function on2(id){return $(id).checked}
// ---------------------------------------------------------------- setup wizard (first run; reopen from Settings)
let WIZ=null;const WSTEPS=['Welcome','Proxmox','What we found','Network','Alerts','Done'];
async function wizOpen(step){const[,ss]=await api('/api/session');if(!ss.logged_in){try{sessionStorage.setItem('ld_wiz_later','1')}catch(e){}TAB='settings';location.hash='settings';$('tab-settings').dataset.loaded='';render();return toast('Log in first, then open the setup wizard from Settings')}
 const[ok,st]=await api('/api/wizard');if(!ok)return;WIZ={step:step||1,st,host:(st.pve_hosts||[])[0]||'',tid:'root@pam!labdoctor'};
 if(!S){const[k,d]=await api('/api/settings');if(k)S=d}document.querySelectorAll('main section').forEach(x=>x.classList.add('hide'));wizDraw()}
function wizClose(){try{sessionStorage.setItem('ld_wiz_later','1')}catch(e){}WIZ=null;const b=$('wizbox');if(b)b.remove();TAB='overview';location.hash='overview';render();load()}
function wizGo(n){WIZ.step=n;wizDraw();window.scrollTo(0,0)}
function wizDraw(){if(!WIZ)return;let box=$('wizbox');if(!box){box=el('div',{class:'panel',id:'wizbox',style:'max-width:860px;margin:16px auto'});document.querySelector('main').prepend(box)}
 const s=WIZ.step,steps=el('div',{class:'wizsteps'},...WSTEPS.map((t,i)=>el('span',{class:i+1===s?'on':i+1<s?'done':''},(i+1<s?'✓ ':(i+1)+'. ')+t)));
 const nav=el('div',{style:'display:flex;gap:8px;margin-top:16px;flex-wrap:wrap;border-top:1px solid var(--line);padding-top:12px'},
  s>1?el('button',{onclick:()=>wizGo(s-1)},'← Back'):null,
  s>1&&s<6?el('button',{style:'margin-left:auto',onclick:()=>wizGo(s+1)},WIZ.saved===s?'Next →':'Skip this step →'):null);
 box.replaceChildren(el('div',{style:'display:flex;align-items:center;gap:8px'},el('h2',{style:'margin:4px 0'},'🧭 Set up Lab Doctor'),
  el('button',{class:'small',style:'margin-left:auto',title:'Close the wizard. Everything saved so far stays saved.',onclick:wizClose},'✕ Close')),steps,
  ...[[wizWelcome,wizPve,wizFound,wizNet,wizAlerts,wizDone][s-1]()].flat(),nav)}
function wizWelcome(){return [el('p',{},'This takes about 5 minutes. Lab Doctor connects to Proxmox with a read-only token, finds your nodes, guests and apps, and suggests what to watch. You choose what to keep.'),
 el('ul',{class:'hint'},el('li',{},'Nothing is changed in Proxmox: the wizard only reads.'),el('li',{},'Every step can be skipped and done later in ⚙️ Settings.'),el('li',{},'Every step is written to the Audit tab (never the keys themselves).')),
 el('div',{class:'note'},el('b',{},'📌 Give this machine a fixed address'),el('p',{class:'hint',style:'margin:4px 0 0'},'Lab Doctor is at '+location.hostname+' now. If that address comes from DHCP it can change, and then your bookmark, the links in phone alerts and the page certificate stop matching. In your router, reserve this address for the Lab Doctor machine (DHCP reservation), or give the machine a static address outside the DHCP range.')),
 el('div',{style:'display:flex;gap:8px;flex-wrap:wrap'},el('button',{class:'primary',onclick:()=>wizGo(2)},'Start'),
  el('button',{onclick:async e=>{e.target.disabled=true;await api('/api/wizard/skip',{});toast('You can open the wizard again from Settings');wizClose()}},'Skip setup, I\'ll use Settings'))]}
function wizPve(){const W=WIZ,mono=x=>el('div',{style:'font-family:monospace;font-size:13px;word-break:break-all;color:var(--text);background:#0b0f14;padding:6px 8px;border-radius:6px'},x);
 if(W.pve)return [el('p',{},'✅ Connected to Proxmox '+W.pve.version+'.'),el('table',{},el('tr',{},el('th',{},'Node'),el('th',{},'Address'),el('th',{},'Certificate')),
   ...W.pve.nodes.map(n=>el('tr',{},el('td',{},n.name+(n.online?'':' (offline)')),el('td',{},n.ip||'?'),el('td',{},n.trust||'')))),
  el('p',{class:'hint'},'Lab Doctor asks the nodes in this order and uses the first that answers. You can change the list in Settings → Lab addresses.'),
  el('button',{class:'primary',onclick:()=>wizGo(3)},'Next: what we found →')];
 const host=el('input',{id:'wz-host',value:W.host,placeholder:'IP address of one Proxmox node',style:'width:220px',oninput:e=>{W.host=e.target.value.trim();W.fp=null}});
 const out=[el('p',{},'Lab Doctor reads your cluster through the Proxmox API with a read-only token.'),
  fld('Proxmox node address',host,'any one node; the others are found by themselves'),
  el('button',{onclick:async e=>{e.target.disabled=true;const[ok,d]=await api('/api/wizard/fingerprint',{host:W.host});e.target.disabled=false;if(!ok)return toast(d.error||'Failed');W.fp=d;W.same=false;wizDraw()}},'Check its certificate')];
 if(!W.fp)return out;
 if(!W.fp.ca){const same=el('input',{type:'checkbox',id:'wz-same'});same.checked=!!W.same;same.onchange=()=>{W.same=same.checked;wizDraw()};
  out.push(el('div',{class:'note',style:'margin-top:10px'},el('b',{},'1. Is this really your Proxmox?'),
   el('p',{class:'hint',style:'margin:4px 0'},'Before any token is sent, compare the certificate fingerprint. In the Proxmox web UI: click the node → System → Certificates → double-click pve-ssl.pem (or pveproxy-ssl.pem if you uploaded your own) and look at Fingerprint.'),
   mono(W.fp.shown),el('label',{style:'display:flex;gap:8px;align-items:center;margin-top:8px'},same,'It is the same as in Proxmox')))}
 if(!W.fp.ca&&!W.same)return out;
 const tid=el('input',{id:'wz-tid',value:W.tid,style:'width:240px',oninput:e=>W.tid=e.target.value.trim()});
 const sec=el('input',{id:'wz-sec',type:'password',autocomplete:'new-password',placeholder:'shown once when you create the token',style:'flex:1;min-width:220px'});
 out.push(el('div',{class:'note',style:'margin-top:10px'},el('b',{},(W.fp.ca?'1':'2')+'. Make a read-only token'),
  el('ol',{class:'hint',style:'padding-left:18px'},el('li',{},'In Proxmox: Datacenter → Permissions → API Tokens → Add. User root@pam, Token ID labdoctor, keep Privilege Separation ticked. Copy the Secret (it is shown only once).'),
   el('li',{},'Datacenter → Permissions → Add → API Token Permission: path /, token root@pam!labdoctor, role PVEAuditor, Propagate ticked.')),
  fld('Token ID',tid),fld('Token secret',sec),
  el('p',{class:'hint'},'A token that can change things (more than PVEAuditor) is refused. The secret is stored only on this machine.'),
  el('button',{class:'primary',onclick:async e=>{e.target.disabled=true;toast('Connecting…');const[ok,d]=await api('/api/wizard/proxmox',{host:W.host,token_id:W.tid,secret:sec.value.trim(),fingerprint:W.fp.fingerprint||''});
   e.target.disabled=false;if(!ok)return toast(d.error||'Failed');sec.value='';W.pve=d;W.saved=2;W.found=null;S=null;toast('Connected');wizDraw()}},'Connect and test')));
 return out}
async function wizFind(){WIZ.found={loading:true};const[ok,d]=await api('/api/wizard/discover');if(!WIZ)return;WIZ.found=ok?d:{error:d.error||'Failed'};wizDraw()}
function wizFound(){const W=WIZ,F=W.found;if(!F){wizFind();return [el('p',{class:'hint'},'Reading Proxmox…')]}
 if(F.loading)return [el('p',{class:'hint'},'Reading Proxmox…')];
 if(F.error)return [el('p',{},'⚠️ Could not read Proxmox: '+F.error),el('p',{class:'hint'},'Connect Proxmox in step 2 first, or skip this step and add services later in Settings → Services.'),el('button',{onclick:()=>wizFind()},'Try again')];
 const run=F.guests.filter(g=>g.running).length;
 const rows=F.services.map((s,i)=>{const t=el('input',{type:'checkbox',class:'wz-tick','data-i':String(i)});t.checked=s.tick;
  return el('tr',{},el('td',{},t),el('td',{},el('b',{},s.name)),el('td',{class:'hint'},s.guest+' on '+s.node+(s.running?'':' (stopped)')),
   el('td',{},s.match!==undefined?el('span',{class:'hint',title:'Its address is looked up in Proxmox by container name, so it follows DHCP changes'},'found by name'):el('input',{class:'wz-ip','data-i':String(i),placeholder:'VM IP address',style:'width:130px'})),
   el('td',{},el('input',{class:'wz-port','data-i':String(i),type:'number',value:String(s.port),style:'width:85px'})))});
 return [el('p',{},'Found '+F.nodes.length+' node(s), '+F.guests.length+' VMs and containers ('+run+' running) and '+F.storages.length+' storages.'),
  el('details',{},el('summary',{},'Show all guests'),el('table',{},...F.guests.map(g=>el('tr',{},el('td',{},String(g.vmid)),el('td',{},g.name),el('td',{class:'hint'},g.type+' on '+g.node),el('td',{},g.running?'running':'stopped'),el('td',{class:'hint'},g.ip))))),
  el('h3',{style:'margin-top:12px'},'Apps we recognised'),
  F.services.length?el('div',{},el('p',{class:'hint'},'Tick the ones Lab Doctor should check. Check each port: it is the usual default, yours may differ. A VM\'s address can\'t be read from Proxmox, so type it.'),
   el('table',{},el('tr',{},el('th',{},''),el('th',{},'App'),el('th',{},'Guest'),el('th',{},'Address'),el('th',{},'Port')),...rows),
   el('button',{class:'primary',style:'margin-top:8px',onclick:async e=>{const box=$('wizbox'),pick=[];
    for(const t of box.querySelectorAll('.wz-tick'))if(t.checked){const i=+t.dataset.i,s=F.services[i],ip=box.querySelector('.wz-ip[data-i="'+i+'"]');
     const item={name:s.name,port:+box.querySelector('.wz-port[data-i="'+i+'"]').value};if(s.path)item.path=s.path;if(s.open)item.open=s.open;const sch=HTTPS_PORTS.includes(item.port)?'https':(item.port===s.port?s.scheme:'');if(sch)item.scheme=sch;
     if(s.match!==undefined)item.match=s.match;else{item.ip=ip?ip.value.trim():'';if(!item.ip)return toast(s.name+': type the VM\'s IP address, or untick it')}pick.push(item)}
    e.target.disabled=true;const[ok,d]=await api('/api/wizard/services',{services:pick});e.target.disabled=false;if(!ok)return toast('Not saved: '+(d.error||'error'));
    W.saved=3;S=null;toast(d.added.length?'Added: '+d.added.join(', '):'Nothing new to add');wizGo(4)}},'Add ticked apps')):
   el('p',{class:'hint'},'No apps recognised by guest name. Add them in Settings → Services (name, address, port).'),
  F.have_services.length?el('p',{class:'hint'},'Already checked: '+F.have_services.join(', ')+'.'):null]}
function wizNet(){const W=WIZ,F=W.found||{},st=W.st||{};
 const nas=(st.nas&&st.nas.length?st.nas:(F.nas||[]).filter(n=>n.answers).map(n=>({name:n.name,ip:n.ip}))),dead=(F.nas||[]).filter(n=>!n.answers);
 const list=el('div',{id:'wz-nas'},...nas.map(nasRow));
 return [el('p',{},'Optional checks for the rest of your network. Leave a box empty if you don\'t have it: its check is switched off.'),
  fld('Router (gateway)',el('input',{id:'wz-router',value:F.router||st.router||'',style:'width:160px'}),'guessed from this machine\'s own network settings'),
  fld('Pi-hole (optional)',el('input',{id:'wz-pihole',value:F.pihole||st.pihole||'',placeholder:'IP address',style:'width:160px'}),F.pihole?'found in Proxmox':''),
  el('h3',{style:'margin-top:10px'},'NAS'),el('p',{class:'hint'},(F.nas&&F.nas.length?'Found from your Proxmox storages: '+F.nas.map(n=>n.ip+' ('+n.storages.join(', ')+')').join('; ')+'. ':'')+(dead.length?'Not answering now, so not added: '+dead.map(n=>n.ip).join(', ')+' (perhaps a retired server; add it below if it should be checked). ':'')+'Lab Doctor checks each NAS answers, and explains which guests depend on it.'),
  list,el('button',{onclick:()=>list.append(nasRow({}))},'+ Add a NAS'),
  el('div',{style:'margin-top:10px'},el('button',{class:'primary',onclick:async e=>{const box=$('wizbox');
   const n=[...box.querySelectorAll('.nasrow')].map(r=>({name:r.querySelector('.n-name').value.trim(),ip:r.querySelector('.n-ip').value.trim(),fix:r.querySelector('.n-fix').value.trim()})).filter(x=>x.name||x.ip);
   e.target.disabled=true;const[ok,d]=await api('/api/wizard/network',{router_ip:$('wz-router').value.trim(),pihole_ip:$('wz-pihole').value.trim(),nas:n});e.target.disabled=false;
   if(!ok)return toast('Not saved: '+(d.error||'error'));W.saved=4;S=null;toast('Saved');wizGo(5)}},'Save network'))]}
function wizAlerts(){if(!S){api('/api/settings').then(([ok,d])=>{if(ok&&WIZ){S=d;wizDraw()}});return [el('p',{class:'hint'},'Loading…')]}
 const pick=S.integrations.filter(i=>['homeassistant','telegram','heartbeat'].includes(i.id));
 return [el('p',{},'How should Lab Doctor reach you? All optional, and you can set them up later in Settings → Integrations. Each has a Test button.'),
  el('div',{class:'ints'},...pick.map(intCard)),
  el('p',{class:'hint'},'Tip: the Heartbeat tells you when Lab Doctor itself (or its machine) is down, which it can\'t report by itself.')]}
function wizDone(){const W=WIZ;const pve=!!(W.pve||(W.st&&W.st.connected));
 return [el('p',{},pve?'✅ Lab Doctor is ready. Press Finish to run the first check.':'Proxmox is not connected yet, so most checks can\'t run. You can connect it later in Settings → Integrations → Proxmox.'),
  el('b',{},'Next steps (whenever you like)'),
  el('ul',{class:'hint'},el('li',{},'If you haven\'t yet: reserve this machine\'s address in your router, so links and the certificate keep working.'),el('li',{},'Settings → Integrations: API keys for Sonarr, Radarr, Prowlarr and qBittorrent let Lab Doctor read their own health pages.'),
   el('li',{},'Settings → Integrations → Proxmox power token: enables one-click fixes (start a stopped guest), always after your approval.'),
   el('li',{},'Settings → Access: install the Lab Doctor CA on your devices so the browser stops warning.'),
   el('li',{},'Settings → Lab addresses → About my lab: a few lines about your setup make the AI prompt more useful.')),
  el('button',{class:'primary',onclick:async e=>{e.target.disabled=true;const[ok,d]=await api('/api/wizard/done',{});if(!ok){e.target.disabled=false;return toast(d.error||'Failed')}
   toast(pve?'Setup finished — first check running':'Setup finished');wizClose()}},'Finish')]}
function redrawInts(){if(WIZ&&WIZ.step===5)wizDraw();else settingsRender()}
// ---- Overview dashboard and ticker (1.2.0): charts drawn here, numbers from /api/dashboard ----
let D=null,D_AT=0,D_RAN=-1;const DASH=document.createElement('div');DASH.id='dash';
const NS='http://www.w3.org/2000/svg',C1='#338ced',C2='#e76624';
function sv(tag,a={},...k){const e=document.createElementNS(NS,tag);for(const[x,y]of Object.entries(a))if(y!=null)e.setAttribute(x,y);for(const c of k)if(c!=null)e.append(c.nodeType?c:document.createTextNode(c));return e}
function fmtSpeed(k){return k>=1024?(k/1024).toFixed(1)+' MB/s':Math.round(k)+' KB/s'}
function fmtSize(b){const u=['B','KB','MB','GB','TB'];let i=0;while(b>=1024&&i<4){b/=1024;i++}return(b>=10||!i?Math.round(b):b.toFixed(1))+' '+u[i]}
function fmtDur(s){return s>=3600?Math.floor(s/3600)+' h '+Math.round(s%3600/60)+' min':s>=60?Math.round(s/60)+' min':s+' s'}
function agoD(t){const s=Math.max(0,(D?D.now:Date.now()/1000)-t);return s<90?'just now':s<5400?Math.round(s/60)+' min ago':s<172800?Math.round(s/3600)+' h ago':Math.round(s/86400)+' days ago'}
const WD=['Sun','Mon','Tue','Wed','Thu','Fri','Sat'],MO=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
function hm(t){const d=new Date(t*1000);return String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0')}
function dn(t){const d=new Date(t*1000);return WD[d.getDay()]+' '+d.getDate()}
function dd(s){const[y,m,d]=s.split('-').map(Number);return MO[m-1]+' '+d}
function dayTicks(x0,x1){const out=[],d=new Date(x0*1000);d.setHours(24,0,0,0);for(let t=d/1000;t<=x1;t+=86400)out.push([t,WD[new Date(t*1000).getDay()]]);return out}
function hourTicks(x0,x1){const out=[],d=new Date(x0*1000);d.setMinutes(0,0,0);d.setHours(Math.ceil((d.getHours()+1)/6)*6);for(let t=d/1000;t<=x1;t+=21600)out.push([t,hm(t)]);return out}
function niceMax(v,min){v=Math.max(v,min);const p=Math.pow(10,Math.floor(Math.log10(v))),f=v/p;return(f<=1?1:f<=2?2:f<=5?5:10)*p}
function tipShow(card,x,y,kids){let t=card.querySelector('.ctip');if(!t){t=el('div',{class:'ctip'});card.append(t)}t.replaceChildren(...kids);t.style.display='block';
 const cw=card.clientWidth,tw=t.offsetWidth;t.style.left=Math.max(4,Math.min(cw-tw-4,x+12))+'px';t.style.top=Math.max(4,y-t.offsetHeight-8)+'px'}
function tipHide(card){const t=card.querySelector('.ctip');if(t)t.style.display='none'}
function tipRow(color,value,name){return el('div',{class:'tr'},color?el('span',{class:'key',style:'background:'+color}):null,el('b',{},value),' ',el('span',{class:'muted'},name))}
function cardXY(card,ev){const r=card.getBoundingClientRect();return[ev.clientX-r.left,ev.clientY-r.top]}
// A line chart: thin lines, a dashed reference line, a crosshair that finds the nearest time, one tooltip for every series.
function lineChart(o){const W=o.w,H=o.h||150,L=64,Rr=12,T=12,B=o.noX?6:22,pw=W-L-Rr,ph=H-T-B;
 const x=t=>L+(t-o.x0)/(o.x1-o.x0)*pw,y=v=>T+ph-Math.min(v,o.ymax)/o.ymax*ph;
 const g=sv('svg',{viewBox:`0 0 ${W} ${H}`,width:W,height:H,class:'chart',role:'img','aria-label':o.label});
 for(const v of o.yticks)g.append(sv('line',{x1:L,x2:W-Rr,y1:y(v),y2:y(v),class:v?'grid':'base'}),sv('text',{x:L-6,y:y(v)+4,'text-anchor':'end',class:'ax'},o.yfmt(v)));
 if(!o.noX)for(const[t,l]of o.xticks)if(t>o.x0&&t<o.x1)g.append(sv('text',{x:x(t),y:H-6,'text-anchor':'middle',class:'ax'},l));
 for(const m of o.marks||[]){const a=Math.max(o.x0,m.t),b=Math.min(o.x1,m.end||o.x1);if(b<o.x0||a>o.x1)continue;const c=m.level==='crit'?'#f85149':'#d29922';
  g.append(sv('rect',{x:x(a),y:T,width:Math.max(2,x(b)-x(a)),height:ph,fill:c,'fill-opacity':0.13},sv('title',{},'Problem: '+m.title)));if(m.t>=o.x0)g.append(sv('line',{x1:x(a),x2:x(a),y1:T,y2:T+ph,stroke:c,'stroke-width':1.5,'stroke-dasharray':'4 3'}))}
 if(o.ref&&o.ref.v<o.ymax)g.append(sv('line',{x1:L,x2:W-Rr,y1:y(o.ref.v),y2:y(o.ref.v),class:'ref'}),sv('text',{x:W-Rr,y:y(o.ref.v)-5,'text-anchor':'end',class:'ax'},o.ref.label));
 for(const s of o.series){let d='',prev=null;for(const[t,v]of s.pts){if(v==null){prev=null;continue}d+=(prev==null||t-prev>o.gap?'M':'L')+x(t).toFixed(1)+' '+y(v).toFixed(1);prev=t}
  g.append(sv('path',{d,class:'ln',stroke:s.color}));const last=[...s.pts].reverse().find(p=>p[1]!=null);
  if(last)g.append(sv('circle',{cx:x(last[0]),cy:y(last[1]),r:4,fill:s.color,class:'end'}))}
 const ch=sv('line',{y1:T,y2:T+ph,class:'cross',visibility:'hidden'});g.append(ch);
 const times=[...new Set(o.series.flatMap(s=>s.pts.map(p=>p[0])))].sort((a,b)=>a-b);
 const lnMove=ev=>{if(!times.length)return;const r=g.getBoundingClientRect(),t=o.x0+((ev.clientX-r.left)/r.width*W-L)/pw*(o.x1-o.x0);
  let best=times[0];for(const tt of times)if(Math.abs(tt-t)<Math.abs(best-t))best=tt;ch.setAttribute('x1',x(best));ch.setAttribute('x2',x(best));ch.setAttribute('visibility','visible');
  const rows=o.series.map(s=>{const p=s.pts.find(p=>p[0]===best);return tipRow(o.series.length>1?s.color:null,p&&p[1]!=null?o.vfmt(p[1]):'no data',o.series.length>1?s.name:'')});
  const card=g.closest('.ccard'),[cx,cy]=cardXY(card,ev);tipShow(card,cx,cy,[el('div',{class:'muted'},o.tfmt(best)),...rows])};g.addEventListener('pointermove',lnMove);g.addEventListener('pointerdown',lnMove);
 g.addEventListener('pointerleave',ev=>{if(ev.pointerType==='touch')return;ch.setAttribute('visibility','hidden');tipHide(g.closest('.ccard'))});return g}
// Columns: one per day, rounded 4px at the top only, square at the baseline, 2px surface gap between stacked parts.
function colPath(x,y,w,h,round){if(h<=0)return'';const r=round?Math.min(4,h,w/2):0;return`M${x} ${y+h}V${y+r}`+(r?`Q${x} ${y} ${x+r} ${y}H${x+w-r}Q${x+w} ${y} ${x+w} ${y+r}`:`H${x+w}`)+`V${y+h}Z`}
function columns(o){const W=o.w,H=o.h||150,L=64,Rr=12,T=14,B=22,pw=W-L-Rr,ph=H-T-B,n=o.rows.length,band=pw/n,bw=Math.min(24,band-4);
 const y=v=>T+ph-v/o.ymax*ph,g=sv('svg',{viewBox:`0 0 ${W} ${H}`,width:W,height:H,class:'chart',role:'img','aria-label':o.label});
 for(const v of o.yticks)g.append(sv('line',{x1:L,x2:W-Rr,y1:y(v),y2:y(v),class:v?'grid':'base'}),sv('text',{x:L-6,y:y(v)+4,'text-anchor':'end',class:'ax'},o.yfmt(v)));
 o.rows.forEach((r,i)=>{const x0=L+i*band+(band-bw)/2;let base=0;const parts=o.parts.map(p=>({p,v:r[p.key]||0})).filter(q=>q.v>0);
  parts.forEach((q,j)=>{const top=j===parts.length-1,y0=y(base+q.v),y1=y(base)-(j?2:0);g.append(sv('path',{d:colPath(x0,y0,bw,Math.max(0,y1-y0),top),fill:q.p.color}));base+=q.v});
  if(!parts.length&&r._none)g.append(sv('circle',{cx:x0+bw/2,cy:y(0)-3,r:2,class:'nodata'}));
  if((n-1-i)%o.every===0)g.append(sv('text',{x:i===n-1?Math.min(W-2,x0+bw):x0+bw/2,y:H-6,'text-anchor':i===n-1?'end':'middle',class:'ax'},o.xl(r)));
  if(o.mark&&o.mark(r)&&base>0)g.append(sv('text',{x:x0+bw/2,y:y(base)-4,'text-anchor':'middle',class:'val'},o.vfmt(base)));
  const hit=sv('rect',{x:L+i*band,y:T,width:band,height:ph,class:'hit'});
  const hm_=ev=>{const card=g.closest('.ccard'),[cx,cy]=cardXY(card,ev);tipShow(card,cx,cy,o.tip(r))};hit.addEventListener('pointermove',hm_);hit.addEventListener('pointerdown',hm_);hit.addEventListener('pointerleave',ev=>{if(ev.pointerType!=='touch')tipHide(g.closest('.ccard'))});g.append(hit)});
 return g}
function tableView(head,rows){return el('details',{class:'tview'},el('summary',{},'Show the numbers'),el('div',{class:'tscroll'},el('table',{},el('tr',{},...head.map(h=>el('th',{},h))),...rows.map(r=>el('tr',{},...r.map(c=>el('td',{},String(c))))))))}
function chartCard(id,title,sub,body,legend,table){return el('div',{class:'ccard',id},el('div',{class:'ct'},title),sub?el('div',{class:'cs'},sub):null,legend||null,body,table||null)}
function legendOf(items){return el('div',{class:'legend'},...items.map(([c,name,kind])=>el('span',{},el('span',{class:kind==='line'?'lkey':'bkey',style:'background:'+c}),name)))}
async function dashLoad(force){if(!force&&D&&(R.ran_at===D_RAN||Date.now()-D_AT<60000))return;D_AT=Date.now();D_RAN=R.ran_at;
 try{const r=await fetch('/api/dashboard');if(!r.ok)return;D=await r.json();drawDash();drawTicker()}catch(e){}}
function drawDash(){if(!D){DASH.replaceChildren(el('div',{class:'hint'},'Loading the charts…'));return}
 const full=DASH.clientWidth||$('tab-overview').clientWidth||600,cols=full>=1300?3:full>=760?2:1,two=cols>1,cw=Math.floor((full-14*(cols-1))/cols-26),wideW=two?Math.floor(2*(cw+26)+14-26):cw;
 const up=D.uptime,sp=D.speed,last=sp.length?sp[sp.length-1]:null,newest=D.backups.reduce((a,b)=>b.time>(a?a.time:0)?b:a,null),
  failed=D.backups.filter(b=>!b.ok).length,week=D.problems.slice(-7).reduce((a,d)=>a+d.warn+d.crit,0);
 const stat=(label,value,note,target)=>el('div',{class:'stat',role:'button',tabindex:'0',onclick:()=>dashGo(target),onkeydown:e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();dashGo(target)}}},el('div',{class:'sl'},label),el('div',{class:'sv'},value),el('div',{class:'sn'},note));
 const stats=el('div',{class:'stats'},
  stat('Lab Doctor running',up.pct==null?'—':up.pct+' %','of the last 30 days','#ch-up'),
  stat('Internet test download',last?fmtSpeed(last[1]):'—',last?agoD(last[0]):'no test yet','#ch-speed'),
  stat('Newest backup',newest?agoD(newest.time):'—',newest?(failed?`${failed} of ${D.backups.length} failed`:`${D.backups.length} guests, all OK`):'none found yet','#ch-bak'),
  stat('New problems',String(week),'in the last 7 days','#ch-prob'));
 const cards=[];
 // 1. Lab Doctor itself: was it running every day?
 {const rows=up.days.map(d=>({...d,_none:d.pct==null}));
  const g=columns({w:cw,h:130,rows,parts:[{key:'pct',color:C1}],ymax:100,yticks:[0,50,100],yfmt:v=>v+' %',every:7,xl:r=>dd(r.d),vfmt:v=>v+' %',label:'Lab Doctor running per day, last 30 days',
   tip:r=>[el('div',{class:'muted'},dd(r.d)),tipRow(null,r.pct==null?'not installed yet':r.pct+' %','of the day running')]});
  const c=chartCard('ch-up','🩺 Lab Doctor itself','How much of each day Lab Doctor was running its checks. A short bar means the machine was off or Lab Doctor had stopped.',g,null,
   tableView(['Day','Running'],up.days.map(d=>[dd(d.d),d.pct==null?'—':d.pct+' %'])));cards.push(c)}
 // 2. Internet test download, last 7 days
 {const x1=D.now,x0=x1-7*86400,top=Math.max(...sp.map(p=>p[1]),D.speed_warn*2),mb=top>=1024,ymax=mb?niceMax(top/1024,1)*1024:niceMax(top,100);
  const g=lineChart({w:cw,h:150,x0,x1,ymax,yticks:[0,ymax/2,ymax],yfmt:v=>!v?'0':mb?+(v/1024).toFixed(1)+' MB/s':v+' KB/s',xticks:dayTicks(x0,x1),gap:3*3600+600,
   series:[{name:'Test download',color:C1,pts:sp}],vfmt:fmtSpeed,tfmt:t=>dn(t)+' '+hm(t),ref:{v:D.speed_warn,label:'Slow below '+fmtSpeed(D.speed_warn)},label:'Internet test download speed, last 7 days'});
  const c=chartCard('ch-speed','🌐 Internet speed',sp.length?'The small test download, last 7 days. Higher is better.':'No test download yet. Set a test address in Settings → Lab addresses.',g,null,
   tableView(['Time','Speed'],sp.slice(-48).reverse().map(p=>[dn(p[0])+' '+hm(p[0]),fmtSpeed(p[1])])));cards.push(c)}
 // 3. New problems per day, last 14 days
 {const rows=D.problems,mx=niceMax(Math.max(...rows.map(r=>r.warn+r.crit)),4),top=Math.max(...rows.map(r=>r.warn+r.crit));
  const g=columns({w:cw,h:150,rows,parts:[{key:'warn',color:'var(--warn)'},{key:'crit',color:'var(--crit)'}],ymax:mx,yticks:[0,mx/2,mx],yfmt:v=>String(v),every:3,xl:r=>dd(r.d),vfmt:String,
   mark:r=>top>0&&r.warn+r.crit===top,label:'New problems per day, last 14 days',
   tip:r=>[el('div',{class:'muted'},dd(r.d)),tipRow('var(--crit)',String(r.crit),'critical'),tipRow('var(--warn)',String(r.warn),'to look at')]});
  const c=chartCard('ch-prob','⚠️ New problems per day','Every problem Lab Doctor found, on the day it started. Last 14 days.',g,
   legendOf([['var(--crit)','Critical','bar'],['var(--warn)','To look at','bar']]),tableView(['Day','Critical','To look at'],rows.map(r=>[dd(r.d),r.crit,r.warn])));cards.push(c)}
 // 4. Backups: the newest backup of each guest
 {const mx=Math.max(1,...D.backups.map(b=>b.size));
  const list=el('div',{class:'hbars'},...D.backups.map(b=>{const row=el('div',{class:'hrow',tabindex:'0'},el('div',{class:'hl'},(b.ok?'':'✗ ')+b.vmid+(b.name?' '+b.name:'')),
    el('div',{class:'htrack'},el('div',{class:'hbar',style:`width:${Math.max(1.5,b.size/mx*78).toFixed(1)}%;background:${b.ok?C1:'var(--crit)'}`}),el('span',{class:'hv'},b.ok?fmtSize(b.size):'failed')));
   const show=ev=>{const c=$('ch-bak');const[cx,cy]=ev.clientX!=null?cardXY(c,ev):[row.offsetLeft+80,row.offsetTop];tipShow(c,cx,cy,[el('div',{class:'muted'},b.vmid+(b.name?' '+b.name:'')),
    tipRow(null,b.ok?fmtSize(b.size):'failed',b.ok?'backup size':''),tipRow(null,fmtDur(b.secs),'took'),tipRow(null,agoD(b.time),'finished')])};
   row.addEventListener('pointermove',show);row.addEventListener('pointerdown',show);row.addEventListener('focus',show);row.addEventListener('pointerleave',ev=>{if(ev.pointerType!=='touch')tipHide($('ch-bak'))});row.addEventListener('blur',()=>tipHide($('ch-bak')));return row}));
  const c=chartCard('ch-bak','💾 Backups','The newest backup of each guest, biggest first.'+(D.backups_more?` ${D.backups_more} smaller ones not shown.`:''),
   D.backups.length?list:el('div',{class:'hint'},'No backups found in the last weeks of Proxmox task logs.'),null,
   tableView(['Guest','Size','Took','Finished','Result'],D.backups.map(b=>[b.vmid+(b.name?' '+b.name:''),fmtSize(b.size),fmtDur(b.secs),agoD(b.time),b.ok?'OK':'failed'])));cards.push(c)}
 // 5. Nodes: CPU and memory, last 24 hours, one small chart per node
 {const names=Object.keys(D.nodes).sort(),x1=D.now,x0=x1-86400;
  const minis=names.map(n=>{const pts=D.nodes[n],lastp=pts[pts.length-1];const now=lastp&&lastp[1]!=null?`CPU ${lastp[1]} % · memory ${lastp[2]==null?'—':lastp[2]+' %'}`:'offline now';
   const box=el('div',{class:'mini'},el('div',{class:'mt'},el('b',{},n),' ',el('span',{class:'muted'},now)));
   const g=lineChart({w:wideW,h:96,x0,x1,ymax:100,yticks:[0,50,100],yfmt:v=>v+' %',xticks:hourTicks(x0,x1),gap:1800,noX:n!==names[names.length-1],
    series:[{name:'CPU',color:C1,pts:pts.map(p=>[p[0],p[1]])},{name:'Memory',color:C2,pts:pts.map(p=>[p[0],p[2]])}],vfmt:v=>v+' %',tfmt:hm,label:n+' CPU and memory, last 24 hours'});
   box.append(g);return box});
  const c=chartCard('ch-nodes','🖥️ Nodes','CPU and memory use of each node, last 24 hours.',names.length?el('div',{},...minis):el('div',{class:'hint'},'No node numbers yet. They need the Proxmox connection.'),
   names.length?legendOf([[C1,'CPU','line'],[C2,'Memory','line']]):null,
   tableView(['Node','Time','CPU','Memory'],names.flatMap(n=>D.nodes[n].slice(-6).reverse().map(p=>[n,hm(p[0]),p[1]==null?'offline':p[1]+' %',p[2]==null?'—':p[2]+' %']))));cards.push(c)}
 const empty=!D.since?el('p',{class:'hint'},'The charts fill in as Lab Doctor runs. The first points appear within 10 minutes.'):null;
 if(two)cards[cards.length-1].classList.add('span2');
 DASH.replaceChildren(...[el('h2',{},'Your lab, day to day'),stats,empty].filter(Boolean),el('div',{class:'cgrid c'+cols},...cards),CLOSER);
 if(LC.item&&(!LC.data||Date.now()-LC.at>300000)&&!LC.busy)closerLoad();else closerDraw()}
// ---- Apps tab (1.3.0): each app as a card sized to what it shows. Problems stay findings with their fix.
function appCard(c){const off=c.up===null||c.state==='off'||c.state==='refused',down=c.up===false&&!off||c.kind==='printer'&&(c.state==='error'||c.state==='shutdown');
 const attn=!down&&!off&&(c.stats||[]).some(r=>r[2]==='warn');
 const label=down?'DOWN':off?(c.state==='off'?'OFF':c.state==='refused'?'NO ACCESS':(c.state||'—').toUpperCase()):c.kind==='printer'?(c.state==='ready'?'READY':(c.state||'').toUpperCase()):c.kind==='storage'?'':'UP';
 const title=c.link?el('a',{href:c.link,target:'_blank',rel:'noopener noreferrer',title:'Open '+c.name},c.name):c.name;
 const sub=[];if(c.version)sub.push(c.version);if(c.ms!=null)sub.push(c.ms+' ms');
 const rows=(c.stats||[]).flatMap(r=>[el('dt',{},r[0]),el('dd',{class:r[2]||'',title:r[1]},r[1])]);
 const wide=rows.length>=6;
 return el('div',{class:'app'+(wide?' wide':'')+(down?' down':off?' off':attn?' attn':''),role:'group','aria-label':c.name+(label?': '+label:'')},
  el('div',{class:'ah'},el('b',{title:c.name},title),label?el('span',{class:'st'},label):null),
  sub.length||c.update?el('p',{class:'sub'},sub.join(' · '),c.update?el('span',{class:'up'},(sub.length?' · ':'')+'⬆ '+c.update):null):null,
  rows.length?el('dl',{},...rows):null)}
function appsTab(){const box=$('tab-apps'),A=(R.apps&&R.apps.cards)||[];
 if(!A.length){box.replaceChildren(panel('🧩 Apps','No apps yet. Add them in Settings → Services, or set your 3D printer in Settings → 3D printer.'));return}
 // cards with numbers first (sized to what they show), then the simple ones in a tighter grid; anything down leads each group
 const bad=c=>c.up===false&&c.state!=='off'&&c.state!=='refused'||c.kind==='printer'&&(c.state==='error'||c.state==='shutdown');
 const order=l=>l.map((c,i)=>[c,i]).sort((a,b)=>bad(b[0])-bad(a[0])||(a[0].kind==='storage')-(b[0].kind==='storage')||a[1]-b[1]).map(x=>x[0]);
 const rich=order(A.filter(c=>(c.stats||[]).length)),plain=order(A.filter(c=>!(c.stats||[]).length));
 const at=R.apps.at?'Checked '+new Date(R.apps.at*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})+' · ':'';
 box.replaceChildren(el('p',{class:'hint',style:'margin:4px 0 0'},at+'A problem on a card also shows under Overview → Needs attention, with its fix.'),
  rich.length?el('div',{class:'apps'},...rich.map(appCard)):'',plain.length?el('div',{class:'apps mini'},...plain.map(appCard)):'')}
// ---- Network view (1.9.0): the setup as Lab Doctor finds it on the network, grouped by how fast devices answer
const NETICON={router:'🌐',node:'🖥️',nas:'🗄️',labdoctor:'🩺',printer:'🖨️',app:'📦',device:'📟'};
const ms=v=>v==null?'':(v<10?v.toFixed(1):Math.round(v))+' ms';
function netDot(i){if(i.kind==='node'&&R&&R.findings.some(f=>f.id==='node.offline.'+i.name))return 'crit';return i.up?'ok':'crit'}
function netName(i){return i.name||i.vendor||'Unknown device'}
function netBox(i){const dot=netDot(i),gs=i.guests||[];
 const tip=[i.ip,i.vendor,i.mac,i.best!=null?'fastest answer '+ms(i.best):'',i.avg!=null?'now about '+ms(i.avg):'',i.up?'':'not found by the last scan'].filter(Boolean).join(' · ');
 return el('div',{class:'nbox '+(dot==='crit'?'down':''),title:tip},
  el('div',{class:'nh'},el('span',{class:'ni','aria-hidden':'true'},NETICON[i.kind]||'📟'),el('span',{class:'nn'},netName(i)),el('span',{class:'dot '+dot,role:'img','aria-label':dot==='crit'?'not answering':'answering'})),
  el('div',{class:'ns'},[i.ip,i.name&&i.vendor&&i.kind!=='node'?i.vendor:'',i.best!=null&&i.kind!=='labdoctor'?ms(i.best):''].filter(Boolean).join(' · ')),
  gs.length?el('div',{class:'ng'},...gs.map(g=>el('span',{class:'gchip',title:(g.type==='lxc'?'CT ':'VM ')+g.vmid+(g.ips.length?' · '+g.ips.join(', '):'')+(g.apps.length?' · '+g.apps.join(', '):'')},
   el('span',{class:'dot '+(g.status==='running'?'ok':'off')}),g.name+((a=>a.length?' · '+a.join(', '):'')(g.apps.filter(x=>x.toLowerCase().replace(/[^a-z0-9]/g,'')!==g.name.toLowerCase().replace(/[^a-z0-9]/g,''))))))):null)}
function netSmall(i){return el('div',{class:'nrow',title:[i.ip,i.vendor,i.mac].filter(Boolean).join(' · ')},el('span',{class:'dot '+(i.up?'ok':'off')}),el('span',{class:'nn'},netName(i)),el('span',{class:'hint',style:'margin:0'},i.ip+(i.best!=null?' · '+ms(i.best):'')))}
function netArea(title,hint,items){const big=items.filter(i=>['router','node','nas','labdoctor','printer'].includes(i.kind)||i.name),small=items.filter(i=>!big.includes(i));
 return el('section',{class:'narea','aria-label':title},el('h3',{},title),hint?el('p',{class:'hint',style:'margin-top:0'},hint):null,
  big.length?el('div',{class:'nboxes'},...big.map(netBox)):null,
  small.length?el('details',{class:'nother'},el('summary',{},(big.length?'Other devices':'Devices')+' ('+small.length+')'),...small.map(netSmall)):null)}
let NETD=null;
async function netDraw(){const box=$('map-net');if(!box)return;const[ok,d]=await api('/api/netmap');if(!ok){box.replaceChildren(el('div',{class:'empty'},'Network view not available.'));return}NETD=d;if(!LEDIT)LAY=layOf(d);
 const N=d.map,when=d.at?new Date(d.at*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'}):'';
 const scanBtn=el('button',{class:'small',disabled:d.scanning?'':null,onclick:async e=>{e.target.disabled=true;const[ok2,r]=await api('/api/netmap/scan',{});if(!ok2){e.target.disabled=false;return toast(r.error&&r.error.includes('log in')?'Log in to Settings first':(r.error||'Failed'))}toast('Scanning… about a minute');setTimeout(netDraw,4000)}},d.scanning?'Scanning…':'🔍 Scan now');
 const lead=el('p',{class:'hint'},'Your network as Lab Doctor finds it by itself: one ping to each address every '+d.interval_hours+' h, grouped by how fast each device answers. Point at a box for its details. Lab Doctor only reads; it can\'t see cables: draw the ones you know under 🏠 Your layout.');
 const mode=NMODE||((d.layout&&(d.layout.areas||[]).length)?'layout':'found');
 const seg=el('div',{class:'filters',role:'group','aria-label':'Which picture of the network'},...[['found','🔎 Found by itself'],['layout','🏠 Your layout']].map(([v,t])=>el('button',{class:mode===v?'on':'','aria-pressed':mode===v?'true':'false',onclick:()=>{NMODE=v;try{localStorage.setItem('ld_net_mode',v)}catch(e){}netDraw()}},t)));
 if(mode==='layout'){box.replaceChildren(seg,el('div',{id:'lay-box'}));layDraw();return}
 if(d.scanning&&!N)setTimeout(netDraw,5000);
 if(!N){box.replaceChildren(seg,lead,el('div',{class:'empty'},d.scanning?'Looking at your network… this takes about a minute.':d.error?'Not available: '+d.error:'No scan yet. It runs by itself after the next check, or press Scan now.',' ',scanBtn));return}
 const A=N.areas,scans=Math.max(0,...[...A.near,...A.far].map(i=>i.scans||0));
 const path=el('div',{class:'npath','aria-label':'The way to the internet'},el('span',{class:'pchip'},'🌍 Internet'),...N.route.slice().reverse().flatMap(h=>[el('span',{class:'parrow','aria-hidden':'true'},'↓'),el('span',{class:'pchip'},(h.name==='Router'?'🌐 ':'🏢 ')+h.name+' · '+h.ip)]));
 const L=N.link,live=d.link_live;let link=null;
 if(L&&A.far.length){const lv=live&&Date.now()/1000-live.at<1800?live:null,bad=lv&&!lv.ok,slow=lv&&(lv.loss>0||(lv.avg||0)>=20);
  link=el('div',{class:'nlink '+(bad?'crit':slow?'warn':'ok')},el('b',{},'⇅ A slower link joins the two parts'),el('div',{class:'hint',style:'margin:2px 0 0'},'Probably Wi-Fi (a bridge, repeater or mesh). Usually '+ms(L.min)+' to '+ms(L.avg)+(L.loss?' · '+L.loss+'% lost':'')+(lv?' · now '+(lv.ok?ms(lv.avg)+(lv.loss?', '+lv.loss+'% lost':''):'not answering'):'')))}
 const areas=A.far.length?[netArea('Next to Lab Doctor','Answer fastest: on the same switch or access point as this machine.',A.near),link,netArea('Across the slower link','',A.far)]:[netArea('Your network','',A.near)];
 const extra=[A.wifi.length?netArea('📶 On Wi-Fi','Uneven answers: phones, tablets, smart-home gadgets.',A.wifi):null,A.quiet.length?netArea('🤫 Seen but silent','On the network, but they don\'t answer ping.',A.quiet):null,
  A.unknown.length?netArea('Not found on the network','Proxmox knows them, but the scan didn\'t find them.',A.unknown):null].filter(Boolean);
 box.replaceChildren(seg,lead,el('div',{style:'display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px'},scanBtn,el('span',{class:'hint',style:'margin:0'},'Last scan '+when+(N.network?' · '+N.network:'')+(scans?' · grouping from '+scans+' scan'+(scans>1?'s':'')+(scans<3?' (gets surer after a few)':''):''))),
  N.route.length?path:'',el('div',{class:'nareas'+(A.far.length?' two':'')},...areas.filter(Boolean)),...extra)}
// ---- Your layout (1.10.0): your own areas or rooms, where each device is, and the cables you know. Colours stay live.
let NMODE=(()=>{try{return localStorage.getItem('ld_net_mode')||''}catch(e){return ''}})(),LAY=null,LEDIT=false,LSEL=null,LCON=null,LADD=false,LSUP=0,LRO=null;
const XICON={switch:'🔀',router:'🌐',ap:'📡',device:'📟'},XKIND={switch:'Switch',router:'Router or modem',ap:'Wi-Fi access point',device:'Other device'};
function layOf(d){const L=(d&&d.layout)||{};return {areas:[...(L.areas||[])],extra:[...(L.extra||[])],place:{...(L.place||{})},names:{...(L.names||{})},cables:[...(L.cables||[])]}}
function netItems(){const A=(NETD&&NETD.map&&NETD.map.areas)||{};return Object.values(A).flat()}
function lDev(k){const it=netItems().find(i=>i.key===k),own=LAY.names[k];
 if(it)return {key:k,name:own||netName(it),icon:NETICON[it.kind]||'📟',dot:netDot(it),item:it,tip:[own&&it.name?it.name:'',it.ip,it.vendor,it.up?'':'not found by the last scan'].filter(Boolean).join(' · ')};
 const x=k.startsWith('x:')&&LAY.extra.find(e=>'x:'+e.id===k);
 if(x)return {key:k,name:own||x.name,icon:XICON[x.kind]||'📟',dot:'unk',tip:XKIND[x.kind]+' you added. Lab Doctor can\'t check it.'};
 return {key:k,name:own||k.replace(/^(mac|ip|node):/,''),icon:'❔',dot:'off',tip:'Not seen by the last scan'}}
function lKeys(){const ks=[...netItems().map(i=>i.key),...LAY.extra.map(x=>'x:'+x.id)].filter(Boolean);return ks.filter((k,i)=>ks.indexOf(k)===i)}
function cState(c){const ds=[lDev(c.a).dot,lDev(c.b).dot];return ds.some(x=>x==='crit'||x==='off')?'crit':ds.includes('ok')?'ok':'unk'}
function lId(){return Math.random().toString(36).slice(2,10)}
function lChip(k){const d=lDev(k),sel=LSEL===k||(LCON&&(LCON.a===k||LCON.b===k)),down=d.dot==='crit'||d.dot==='off';
 const c=el('button',{type:'button',class:'lchip'+(sel?' sel':'')+(down?' down':'')+(LEDIT?' edit':''),'data-k':k,title:d.tip,'aria-pressed':LEDIT?(sel?'true':'false'):null,onclick:()=>lTap(k)},
  el('span',{class:'dot '+(d.dot==='unk'?'off':d.dot),role:'img','aria-label':down?'not answering':d.dot==='ok'?'answering':'not checked'}),el('span',{'aria-hidden':'true'},d.icon),el('span',{class:'lnm'},d.name),
  d.item&&d.item.guests&&d.item.guests.length?el('span',{class:'lg',title:d.item.guests.map(g=>g.name).join(', ')},'+'+d.item.guests.length):null);
 if(LEDIT)c.addEventListener('pointerdown',e=>lDragStart(e,k));return c}
function lDrop(aid){return e=>{if(LEDIT&&LSEL&&!LCON&&!e.target.closest('.lchip,.lact,summary'))lMove(LSEL,aid)}}
function lArea(a){const keys=Object.keys(LAY.place).filter(k=>LAY.place[k]===a.id);
 return el('section',{class:'larea'+(LEDIT&&LSEL?' target':''),'data-a':a.id,'aria-label':a.name,onclick:lDrop(a.id)},
  el('div',{class:'lah'},el('b',{},a.name),el('span',{class:'hint',style:'margin:0'},String(keys.length)),
   LEDIT?el('span',{class:'lact'},el('button',{class:'small',title:'Rename this area',onclick:()=>lRenameArea(a)},'✎'),el('button',{class:'small',title:'Remove this area',onclick:()=>lDelArea(a)},'✕')):null),
  el('div',{class:'lchips'},...keys.map(lChip),keys.length?null:el('span',{class:'hint',style:'margin:0'},LEDIT?'Empty: tap a device, then tap here':'Empty')))}
function lLoose(){const ks=lKeys().filter(k=>!LAY.place[k]);if(!ks.length&&!LEDIT)return null;
 const d=el('details',{class:'larea loose'+(LEDIT&&LSEL?' target':''),'data-a':'',open:LEDIT||!LAY.areas.length?'':null,onclick:lDrop('')},
  el('summary',{},'Not placed yet ('+ks.length+')'),el('div',{class:'lchips'},...ks.map(lChip),ks.length?null:el('span',{class:'hint',style:'margin:0'},'Every device has its place.')));
 d.addEventListener('toggle',()=>lWires());return d}
function lCables(){const C=LAY.cables;if(!C.length)return null;
 return el('details',{class:'lcabs',open:LEDIT?'':null},el('summary',{},'🔌 Cables and links you know ('+C.length+')'),
  ...C.map((c,i)=>{const st=cState(c);return el('div',{class:'nrow'},el('span',{class:'dot '+(st==='unk'?'off':st)}),el('span',{class:'nn'},lDev(c.a).name+(c.kind==='wifi'?' ⇢ ':' ⇄ ')+lDev(c.b).name),
   el('span',{class:'hint',style:'margin:0'},[c.kind==='wifi'?'Wi-Fi':'cable',c.label].filter(Boolean).join(' · ')),LEDIT?el('button',{class:'small',title:'Remove this cable',onclick:()=>{C.splice(i,1);laySave()}},'✕'):null)}))}
function lWires(){const wrap=$('lay-wrap');if(!wrap)return;const old=wrap.querySelector('svg.lwires');if(old)old.remove();
 const r=wrap.getBoundingClientRect(),NS='http://www.w3.org/2000/svg',svg=document.createElementNS(NS,'svg');
 svg.setAttribute('class','lwires');svg.setAttribute('width',r.width);svg.setAttribute('height',r.height);svg.setAttribute('aria-hidden','true');
 const box=k=>{const e=wrap.querySelector('.lchip[data-k="'+CSS.escape(k)+'"]');if(!e)return null;const b=e.getBoundingClientRect();if(!b.width||!b.height)return null;return {x:b.left-r.left,y:b.top-r.top,w:b.width,h:b.height}};
 const edge=(b,tx,ty)=>{const cx=b.x+b.w/2,cy=b.y+b.h/2,dx=tx-cx,dy=ty-cy;if(!dx&&!dy)return [cx,cy];const s=Math.min(dx?(b.w/2)/Math.abs(dx):1e9,dy?(b.h/2)/Math.abs(dy):1e9);return [cx+dx*s,cy+dy*s]};
 for(const c of LAY.cables){const p=box(c.a),q=box(c.b);if(!p||!q)continue;
  const [x1,y1]=edge(p,q.x+q.w/2,q.y+q.h/2),[x2,y2]=edge(q,p.x+p.w/2,p.y+p.h/2),st=cState(c);
  const ln=document.createElementNS(NS,'line');for(const[a,v]of Object.entries({x1,y1,x2,y2}))ln.setAttribute(a,v.toFixed(1));ln.setAttribute('class','lw '+st+(c.kind==='wifi'?' wifi':''));svg.append(ln);
  for(const[x,y]of[[x1,y1],[x2,y2]]){const o=document.createElementNS(NS,'circle');o.setAttribute('cx',x.toFixed(1));o.setAttribute('cy',y.toFixed(1));o.setAttribute('r','3.5');o.setAttribute('class','le '+st);svg.append(o)}
  if(c.label&&Math.hypot(x2-x1,y2-y1)>70){const t=document.createElementNS(NS,'text');t.setAttribute('x',((x1+x2)/2).toFixed(1));t.setAttribute('y',((y1+y2)/2-4).toFixed(1));t.setAttribute('class','lt');t.textContent=c.label;svg.append(t)}}
 wrap.append(svg)}
function lTap(k){if(Date.now()-LSUP<400)return;const d=lDev(k);
 if(!LEDIT)return toast(d.name+(d.tip?' · '+d.tip:''));
 if(LCON){if(LCON.a===k)LCON={a:null};else if(!LCON.a)LCON={a:k};else LCON.b=k;return layDraw()}
 LSEL=LSEL===k?null:k;layDraw()}
function lMove(k,aid){if(aid)LAY.place[k]=aid;else delete LAY.place[k];LSEL=null;laySave()}
function lRenameArea(a){const n=prompt('New name for this area',a.name);if(n==null)return;if(!n.trim())return toast('An area needs a name');a.name=n.trim().slice(0,40);laySave()}
function lDelArea(a){if(!confirm('Remove the area "'+a.name+'"? Its devices go back to "Not placed yet". The cables stay.'))return;
 LAY.areas=LAY.areas.filter(x=>x.id!==a.id);for(const k of Object.keys(LAY.place))if(LAY.place[k]===a.id)delete LAY.place[k];laySave()}
function lDragStart(e,k){if(!LEDIT||LCON||e.button>0)return;const t=e.currentTarget,s={x:e.clientX,y:e.clientY,moved:false,ghost:null};
 const clean=()=>{t.onpointermove=t.onpointerup=t.onpointercancel=null;if(s.ghost)s.ghost.remove();for(const a of document.querySelectorAll('.larea.over'))a.classList.remove('over')};
 try{t.setPointerCapture(e.pointerId)}catch(x){}
 t.onpointermove=ev=>{if(!s.moved&&Math.hypot(ev.clientX-s.x,ev.clientY-s.y)<8)return;
  if(!s.moved){s.moved=true;s.ghost=t.cloneNode(true);s.ghost.classList.add('ghost');document.body.append(s.ghost)}
  s.ghost.style.left=(ev.clientX+10)+'px';s.ghost.style.top=(ev.clientY+10)+'px';
  for(const a of document.querySelectorAll('.larea.over'))a.classList.remove('over');const o=document.elementFromPoint(ev.clientX,ev.clientY),a=o&&o.closest('.larea');if(a)a.classList.add('over')};
 t.onpointerup=ev=>{const moved=s.moved;clean();if(!moved)return;LSUP=Date.now();const o=document.elementFromPoint(ev.clientX,ev.clientY),a=o&&o.closest('.larea');if(a)lMove(k,a.dataset.a)};
 t.onpointercancel=clean}
async function laySave(){const[ok,d]=await api('/api/netmap/layout',{layout:LAY});
 if(!ok){const login=(d.error||'').includes('log in');toast(login?'Log in to Settings first, then edit again':(d.error||'Not saved'));if(login)LEDIT=false;LAY=layOf(NETD);LSEL=null;LCON=null;return layDraw()}
 NETD.layout=d.layout;LAY=layOf(NETD);layDraw()}
function layTools(){if(!LEDIT)return el('div',{class:'ltools'},el('button',{class:'small primary',onclick:()=>{LEDIT=true;LSEL=null;LCON=null;layDraw()}},'✏️ Edit layout'));
 const T=el('div',{class:'ltools'},el('button',{class:'small',onclick:()=>{const n=prompt('Name of the area or room (for example: Office rack, Living room, Garage)');if(n&&n.trim()){LAY.areas.push({id:lId(),name:n.trim().slice(0,40)});laySave()}}},'＋ Area'),
  el('button',{class:'small'+(LADD?' on':''),onclick:()=>{LADD=!LADD;LCON=null;layDraw()}},'＋ Device by hand'),
  el('button',{class:'small'+(LCON?' on':''),'aria-pressed':LCON?'true':'false',onclick:()=>{LCON=LCON?null:{a:null};LSEL=null;LADD=false;layDraw()}},'🔌 Connect two'),
  el('button',{class:'small primary',style:'margin-left:auto',onclick:()=>{LEDIT=false;LSEL=null;LCON=null;LADD=false;layDraw()}},'✓ Done'));
 const rows=[T];
 if(LADD){const nm=el('input',{placeholder:'e.g. 8-port switch, ISP router 2','aria-label':'Name of the device',maxlength:'40',style:'flex:1;min-width:150px'}),kd=el('select',{'aria-label':'What it is'},...Object.entries(XKIND).map(([v,t])=>el('option',{value:v},XICON[v]+' '+t)));
  rows.push(el('div',{class:'lbar'},el('span',{class:'hint',style:'margin:0;flex-basis:100%'},'For things Lab Doctor can\'t find by itself: a simple switch, a modem, a second router…'),nm,kd,
   el('button',{class:'small primary',onclick:()=>{if(!nm.value.trim())return toast('Give it a name');LAY.extra.push({id:lId(),name:nm.value.trim().slice(0,40),kind:kd.value});LADD=false;laySave()}},'Add'),el('button',{class:'small',onclick:()=>{LADD=false;layDraw()}},'Cancel')))}
 if(LCON&&LCON.a&&LCON.b){const lb=el('input',{placeholder:'optional: port 3, blue cable…','aria-label':'Note for this cable',maxlength:'30',style:'flex:1;min-width:140px'}),kd=el('select',{'aria-label':'Kind of link'},el('option',{value:'cable'},'🔌 Cable'),el('option',{value:'wifi'},'📶 Wi-Fi'));
  rows.push(el('div',{class:'lbar'},el('b',{style:'flex-basis:100%'},lDev(LCON.a).name+' ⇄ '+lDev(LCON.b).name),lb,kd,
   el('button',{class:'small primary',onclick:()=>{LAY.cables.push({a:LCON.a,b:LCON.b,label:lb.value.trim().slice(0,30),kind:kd.value});LCON={a:null};laySave()}},'Add cable'),el('button',{class:'small',onclick:()=>{LCON={a:null};layDraw()}},'Cancel')))}
 else if(LCON)rows.push(el('div',{class:'lbar hint'},LCON.a?'Now tap the device at the other end of the cable.':'Tap the device at one end of a cable.'));
 else if(LSEL){const d=lDev(LSEL),x=LSEL.startsWith('x:');
  rows.push(el('div',{class:'lbar'},el('span',{style:'flex-basis:100%'},el('b',{},d.name),' selected. Tap an area to move it there, or drag it.'),
   el('button',{class:'small',onclick:()=>{const n=prompt('Your name for this device (empty: back to the name Lab Doctor found)',LAY.names[LSEL]||d.name);if(n==null)return;if(n.trim())LAY.names[LSEL]=n.trim().slice(0,40);else delete LAY.names[LSEL];laySave()}},'✎ Rename'),
   LAY.place[LSEL]?el('button',{class:'small',onclick:()=>lMove(LSEL,'')},'Take out of its area'):null,
   x?el('button',{class:'small',onclick:()=>{if(!confirm('Remove "'+d.name+'" and its cables?'))return;const k=LSEL;LAY.extra=LAY.extra.filter(e=>'x:'+e.id!==k);delete LAY.place[k];delete LAY.names[k];LAY.cables=LAY.cables.filter(c=>c.a!==k&&c.b!==k);LSEL=null;laySave()}},'Remove'):null,
   el('button',{class:'small',onclick:()=>{LSEL=null;layDraw()}},'Cancel')))}
 else rows.push(el('div',{class:'lbar hint'},'Tap a device to select it, then tap an area to put it there (or drag it). Changes are saved at once and written in the audit log.'));
 return el('div',{},...rows)}
function layDraw(){const box=$('lay-box');if(!box)return;if(!LAY)LAY=layOf(NETD);
 const empty=!LAY.areas.length&&!LAY.cables.length&&!LEDIT;
 box.replaceChildren(layTools(),
  empty?el('div',{class:'empty'},'Make your own picture of the lab: add areas or rooms, put each device in its place and draw the cables you know. Lab Doctor keeps the colours live. Press Edit layout to start.'):'',
  el('p',{class:'hint',style:'margin:6px 0'},'Green: answers · red: not answering · grey: added by you, Lab Doctor can\'t check it. A cable turns red when a device at either end stops answering; a dashed line is Wi-Fi.'),
  el('div',{id:'lay-wrap',class:'lwrap'},el('div',{class:'lgrid'},...LAY.areas.map(lArea)),lLoose()),lCables()||'');
 if(window.ResizeObserver){if(LRO)LRO.disconnect();LRO=new ResizeObserver(()=>lWires());LRO.observe($('lay-wrap'))}
 requestAnimationFrame(lWires)}
// ---- Links (1.8.0): every page of the lab as tiles in groups. Found ones first come from Proxmox, Services, the printer and Home Assistant.
function linkTile(t){const ok=/^https?:\/\//i.test(t.url||''),st=t.state==='up'?'Answering':t.state==='down'?'Not answering':'';
 return el(ok?'a':'div',{class:'ltile'+(t.state==='down'?' down':''),href:ok?t.url:null,target:ok?'_blank':null,rel:ok?'noopener noreferrer':null,title:t.url+(st?' · '+st:'')},
  el('span',{class:'li','aria-hidden':'true'},t.icon||'🔗'),el('span',{class:'ln'},t.name),st?el('span',{class:'dot '+t.state,role:'img','aria-label':st}):null)}
function linksTab(){const box=$('tab-links'),G=(R.links&&R.links.groups)||[];
 if(!G.length){box.replaceChildren(panel('🔗 Links','No links yet. They fill in by themselves after the first check (Proxmox nodes and your apps), or add your own in Settings → Links.'));return}
 box.replaceChildren(el('p',{class:'hint',style:'margin:4px 0 0'},'Tap a tile to open it in a new tab. A green dot: it answers; red: it doesn\'t. Add or change your own links in Settings → 🔗 Links.'),
  ...G.map(g=>el('section',{class:'lgroup','aria-label':g.name},el('h2',{},g.name),el('div',{class:'links'},...g.tiles.map(linkTile)))))}
function linkRow(l){const icons=(S&&S.link_icons)||['🔗'],sel=el('select',{class:'k-icon','aria-label':'Icon'});for(const i of icons){const o=el('option',{value:i},i);if(i===(l.icon||'🔗'))o.selected=true;sel.append(o)}
 const w=el('input',{class:'k-watch',type:'checkbox'});w.checked=!!l.watch;
 return el('tr',{},el('td',{},sel),el('td',{},el('input',{class:'k-name',value:l.name||'',placeholder:'e.g. TrueNAS',style:'width:130px'})),
  el('td',{},el('input',{class:'k-url',value:l.url||'',placeholder:'http://192.0.2.10:8080',style:'width:220px'})),
  el('td',{},el('input',{class:'k-group',value:l.group||'',placeholder:'e.g. Storage',list:'k-groups',style:'width:120px'})),
  el('td',{},el('label',{class:'hint',style:'margin:0',title:'Check it like an app and alert when it stops answering'},w,' watch')),
  el('td',{},el('button',{title:'Remove',onclick:e=>e.target.closest('tr').remove()},'✕')))}
// ---- Look closer (1.5.0): one node, guest or storage over a day, week or month, from Proxmox's own history ----
const CLOSER=el('div',{class:'ccard',id:'ch-closer',style:'margin-top:14px'});let LC={item:null,range:'day',data:null,busy:false,at:0};
try{const v=JSON.parse(localStorage.getItem('ld_closer')||'{}');if(typeof v.item==='string')LC.item=v.item;if(['day','week','month'].includes(v.range))LC.range=v.range}catch(e){}
function closerSave(){try{localStorage.setItem('ld_closer',JSON.stringify({item:LC.item,range:LC.range}))}catch(e){}}
function fmtRate(b){return fmtSize(b)+'/s'}
function monthTicks(x0,x1){const out=[],d=new Date(x0*1000);d.setHours(24,0,0,0);for(let t=d/1000;t<=x1;t+=86400){const dt=new Date(t*1000);if(dt.getDay()===1)out.push([t,dt.getDate()+' '+MO[dt.getMonth()]])}return out}
async function closerLoad(){if(!MAPD||!MAPD.at){const[ok,m]=await api('/api/depmap');if(ok)MAPD=m}
 if(!LC.item){closerDraw();return}LC.busy=true;closerDraw();const want=LC.item+'|'+LC.range;
 const[ok,d]=await api('/api/history?item='+encodeURIComponent(LC.item)+'&range='+LC.range);if(want!==LC.item+'|'+LC.range)return;
 LC.busy=false;LC.at=Date.now();LC.data=ok?d:{error:d.error||'Could not read the history.'};closerDraw()}
function closerDraw(){const M=MAPD,W=Math.max(260,(CLOSER.clientWidth||DASH.clientWidth||600)-26),RN={day:'Day',week:'Week',month:'Month'};
 const sel=el('select',{'aria-label':'What to look at',onchange:e=>{LC.item=e.target.value||null;LC.data=null;closerSave();closerLoad()}},el('option',{value:''},'Choose a node, guest or storage…'));
 if(M&&M.at){const grp=(label,items)=>{if(!items.length)return;const g=el('optgroup',{label});for(const[v,t]of items)g.append(el('option',{value:v,selected:v===LC.item?'selected':null},t));sel.append(g)};
  grp('Nodes',M.nodes.slice().sort((a,b)=>a.name.localeCompare(b.name)).map(n=>['node:'+n.name,n.name]));
  grp('Guests',M.guests.slice().sort((a,b)=>a.vmid-b.vmid).map(g=>['guest:'+g.vmid,(g.type==='lxc'?'CT ':'VM ')+g.vmid+' '+g.name]));
  grp('Storage',M.storages.slice().sort((a,b)=>a.name.localeCompare(b.name)).map(s=>['storage:'+s.name,s.name+(s.shared?' (shared)':'')]))}
 const ranges=el('div',{class:'filters',role:'group','aria-label':'How far back',style:'margin:0'},...Object.keys(RN).map(r=>el('button',{class:LC.range===r?'on':'','aria-pressed':LC.range===r?'true':'false',onclick:()=>{LC.range=r;closerSave();closerLoad()}},RN[r])));
 const head=[el('div',{class:'ct'},'🔎 Look closer'),el('div',{class:'cs'},'One node, guest or storage over a day, week or month, from Proxmox\'s own history. A shaded part means a problem was open then.'),
  el('div',{style:'display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:8px 0'},sel,ranges)];
 const d=LC.data;let body;
 if(!LC.item)body=[el('p',{class:'hint'},'Choose something above to see its CPU, memory, network and disk.')];
 else if(LC.busy&&!d)body=[el('p',{class:'hint'},'Reading the history from Proxmox…')];
 else if(!d)body=[];
 else if(d.error)body=[el('p',{class:'hint'},'⚠️ '+d.error)];
 else if(!d.rows.length)body=[el('p',{class:'hint'},'Proxmox has no history for this yet.')];
 else{const ix=k=>d.cols.indexOf(k),col=k=>d.rows.map(r=>[r[0],r[ix(k)]]),n=d.rows.length,gap=(n>2?(d.rows[n-1][0]-d.rows[0][0])/(n-1):1800)*2.5;
  const xt=d.range==='day'?hourTicks(d.x0,d.x1):d.range==='week'?dayTicks(d.x0,d.x1):monthTicks(d.x0,d.x1),tf=t=>d.range==='day'?hm(t):dn(t)+' '+hm(t),mk=(d.marks||[]).filter(m=>m.t);
  const chart=(title,series,pct,fmt)=>{const top=Math.max(1024,...series.flatMap(s=>s.pts.map(p=>p[1]||0))),u=Math.pow(1024,Math.floor(Math.log(top)/Math.log(1024))),mx=pct?100:niceMax(top/u,1)*u,f=pct?(v=>v+' %'):fmt;
   return el('div',{class:'mini'},el('div',{class:'mt'},el('b',{},title)),series.length>1?legendOf(series.map(s=>[s.color,s.name,'line'])):null,
    lineChart({w:W,h:130,x0:d.x0,x1:d.x1,ymax:mx,yticks:[0,mx/2,mx],yfmt:f,xticks:xt,gap,series,vfmt:f,tfmt:tf,label:d.name+': '+title,marks:mk}))};
  const two=(a,b,ka,kb)=>[{name:a,color:C1,pts:col(ka)},{name:b,color:C2,pts:col(kb)}];
  const charts=d.kind==='storage'?[chart('Space used',[{name:'Used',color:C1,pts:col('used_pct')}],true)]:
   [chart('CPU and memory',two('CPU','Memory','cpu','mem'),true),chart('Network',two('In','Out','netin','netout'),false,fmtRate),
    d.kind==='guest'?chart('Disk',two('Read','Write','diskread','diskwrite'),false,fmtRate):null].filter(Boolean);
  const pc=v=>v==null?'—':v+' %',rt=v=>v==null?'—':fmtRate(v);
  const table=d.kind==='storage'?tableView(['Time','Used','Used space','Size'],d.rows.slice().reverse().map(r=>[tf(r[0]),pc(r[1]),r[2]==null?'—':fmtSize(r[2]),r[3]==null?'—':fmtSize(r[3])])):
   tableView(['Time','CPU','Memory','Network in','Network out',...(d.kind==='guest'?['Disk read','Disk write']:[])],d.rows.slice().reverse().map(r=>[tf(r[0]),pc(r[1]),pc(r[2]),rt(r[3]),rt(r[4]),...(d.kind==='guest'?[rt(r[5]),rt(r[6])]:[])]));
  const marks=mk.length?el('div',{style:'margin-top:8px'},el('b',{},'Problems in this time'),...mk.map(m=>el('div',{class:'row',style:'border-top:0;padding:2px 0'},el('span',{class:'dot '+m.level}),
    el('span',{class:'muted',style:'min-width:96px'},dn(m.t)+' '+hm(m.t)),el('span',{},m.title+' · '+(m.end?'lasted '+fmtDur(Math.max(60,Math.round(m.end-m.t))):'still open'))))):el('p',{class:'hint'},'No problems on it in this time.');
  body=[d.via||LC.busy?el('div',{class:'muted',style:'font-size:13px'},[d.via?'Read on '+d.via:'',LC.busy?'updating…':''].filter(Boolean).join(' · ')):null,...charts,marks,table]}
 CLOSER.replaceChildren(...head,...body.filter(Boolean))}
function closerGo(item){LC.item=item;LC.range='day';LC.data=null;closerSave();if(TAB!=='day'){TAB='day';location.hash='day';render()}closerLoad();
 setTimeout(()=>{CLOSER.scrollIntoView({behavior:'smooth',block:'start'});CLOSER.classList.add('flash');setTimeout(()=>CLOSER.classList.remove('flash'),1600)},150)}
function dayTab(){const box=$('tab-day');if(DASH.parentNode!==box)box.replaceChildren(DASH);drawDash();dashLoad()}
// On a phone a value box stays after a tap; a tap anywhere else closes it.
document.addEventListener('pointerdown',ev=>{if(ev.target.closest&&ev.target.closest('.chart,.hrow'))return;document.querySelectorAll('.ctip').forEach(t=>t.style.display='none');document.querySelectorAll('.chart .cross').forEach(c=>c.setAttribute('visibility','hidden'))});
function dashGo(target){if(target.startsWith('closer:'))return closerGo(target.slice(7));if(target.startsWith('#')){if(TAB!=='day'){TAB='day';location.hash='day';render()}const e=document.querySelector(target);if(e){e.scrollIntoView({behavior:'smooth',block:'center'});e.classList.add('flash');setTimeout(()=>e.classList.remove('flash'),1600)}}
 else{TAB=target;location.hash=target;render()}}
// ---- Ticker: live facts about the lab plus tips. Problems never go here (they stay in "Needs attention"). ----
const TIPS=[['💡','Tap a tile at the top to jump to its checks.',null],['💡','🛠 Maintenance silences alerts while you restart something.',null],
 ['🗺️','The Map tab shows what depends on what.','map'],['🔏','A weekly proof on Telegram shows the audit log was not changed.','audit'],
 ['⚙️','Switch off checks you don\'t need in Settings.','settings'],['📈','New in 1.2: charts of your lab in the Day to day tab.','day'],
 ['🤝','Lab Doctor never changes your lab without your OK.',null],['🧩','Build. Break. Learn.',null]];
let TK_KEY='',TK_I=0,TK_PAUSED=false,TK_STRUCT='',TK_TRACK=null;const RM=window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches;
function tickerItems(){const it=[],u=R.findings.filter(f=>f.level==='update').length;
 if(u)it.push(['⬆️',`${u} update${u>1?'s':''} available`,'updates']);
 if(D){if(D.uptime.pct!=null)it.push(['🩺',`Lab Doctor ran ${D.uptime.pct} % of the last 30 days`,'#ch-up']);
  const sp=D.speed[D.speed.length-1];if(sp)it.push(['🌐',`Internet test download ${fmtSpeed(sp[1])}, ${agoD(sp[0])}`,'#ch-speed']);
  const b=D.backups.reduce((a,x)=>x.time>(a?a.time:0)?x:a,null);if(b)it.push(['💾',`Newest backup finished ${agoD(b.time)}`,'#ch-bak']);
  let busy=null;for(const[n,p]of Object.entries(D.nodes)){const l=p[p.length-1];if(l&&l[1]!=null&&(!busy||l[1]>busy[1]))busy=[n,l[1]]}
  if(busy)it.push(['🖥️',`Busiest node now: ${busy[0]}, CPU ${busy[1]} %`,'#ch-nodes'])}
 return it.concat(TIPS)}
function drawTicker(){const t=$('ticker');const on=R&&R.ticker!==false&&TAB==='overview'&&!WIZ;t.classList.toggle('hide',!on);if(!on)return;
 const items=tickerItems(),key=JSON.stringify(items);if(key===TK_KEY)return;
 const struct=items.map(i=>i[0]+'|'+(i[2]||'')).join('~');
 if(!RM&&TK_TRACK&&struct===TK_STRUCT&&t.contains(TK_TRACK)){TK_KEY=key;const sp=TK_TRACK.children;items.forEach((it,k)=>{sp[k].textContent=sp[k+items.length].textContent=it[0]+' '+it[1]});return}
 TK_KEY=key;TK_STRUCT=struct;
 const one=(it,hidden)=>el('span',{class:'tk'+(it[2]?' go':''),role:it[2]&&!hidden?'button':null,tabindex:it[2]&&!hidden?'0':null,'aria-hidden':hidden?'true':null,
  onclick:it[2]?()=>dashGo(it[2]):null,onkeydown:it[2]?e=>{if(e.key==='Enter')dashGo(it[2])}:null},it[0]+' '+it[1]);
 const pb=el('button',{class:'tk-pause','aria-label':TK_PAUSED?'Play the strip':'Pause the strip',title:TK_PAUSED?'Play':'Pause',onclick:e=>{TK_PAUSED=!TK_PAUSED;t.classList.toggle('paused',TK_PAUSED);const b=e.currentTarget;b.textContent=TK_PAUSED?'▶':'⏸';b.title=TK_PAUSED?'Play':'Pause';b.setAttribute('aria-label',TK_PAUSED?'Play the strip':'Pause the strip')}},TK_PAUSED?'▶':'⏸');
 t.classList.toggle('paused',TK_PAUSED);
 if(RM){TK_I%=items.length;t.replaceChildren(pb,el('div',{class:'tk-still tk-view'},one(items[TK_I])));return}
 const track=el('div',{class:'tk-track'},...items.map(i=>one(i)),...items.map(i=>one(i,true)));TK_TRACK=track;t.replaceChildren(pb,el('div',{class:'tk-view'},track));
 requestAnimationFrame(()=>{track.style.animationDuration=Math.max(20,track.scrollWidth/2/45)+'s'})}
if(RM)setInterval(()=>{if(R&&TAB==='overview'&&!TK_PAUSED){TK_I++;TK_KEY='';drawTicker()}},7000);
let RS_T=0;window.addEventListener('resize',()=>{clearTimeout(RS_T);RS_T=setTimeout(()=>{if(D&&TAB==='day')drawDash()},250)});
function render(){if(!R)return;header();tabs();drawTicker();if(TAB==='overview'){overview();dashLoad()}if(TAB==='apps')appsTab();if(TAB==='links')linksTab();if(TAB==='day')dayTab();if(TAB==='updates')updates();if(TAB==='history')history();if(TAB==='audit'&&!$('tab-audit').dataset.loaded)auditTab();if(TAB==='tools')tools();if(TAB==='map')mapTab();if(TAB==='settings'&&!$('tab-settings').dataset.loaded)settingsTab()}
// When the page can't reach Lab Doctor. The usual cause after an update or a new certificate: the browser accepted
// the OLD certificate for this tab and silently refuses the new one for background requests. Only a reload shows
// its warning (with Proceed), so say that plainly instead of "retrying" forever.
const LOST={since:0};
function lostBar(show){let b=$('lostbar');if(!show){if(b)b.remove();return}if(b)return;
 b=el('div',{class:'panel lostbar',id:'lostbar'},el('b',{},'⚠️ This tab can\'t reach Lab Doctor'),
  el('p',{class:'hint',style:'margin:6px 0'},'If Lab Doctor just restarted (an update or a new certificate), your browser has to accept its certificate again: reload the page. If the browser then warns "Your connection is not private", check the fingerprint and choose Advanced → Proceed. Installing the Lab Doctor CA (Settings → Access) stops this for good.'),
  el('p',{class:'hint',style:'margin:0 0 8px'},'If reloading shows "This site can\'t be reached", Lab Doctor itself is down: check the Lab Doctor machine.'),
  el('button',{class:'primary',onclick:()=>location.reload()},'Reload page'));document.querySelector('main').prepend(b)}
function tryReload(){try{const t=+sessionStorage.getItem('ld_reload')||0;if(Date.now()-t<120000)return false;sessionStorage.setItem('ld_reload',String(Date.now()))}catch(e){}location.reload();return true}
async function load(){try{const r=await fetch("/api/report");if(r.status===401){showLogin();return}R=await r.json();LOST.since=0;lostBar(false);render();if(R.wizard&&!WIZ&&!sessionStorage.getItem('ld_wiz_later'))wizOpen()}
 catch(e){if(!LOST.since)LOST.since=Date.now();$('meta').textContent='Lab Doctor not reachable — retrying…';if(Date.now()-LOST.since>5000)lostBar(true)}
 clearTimeout(load._t);load._t=setTimeout(load,LOST.since?3000:(R&&R.running?3000:30000))}
setInterval(()=>{if(R&&!R.running){R.now+=1;header()}},1000);load();
