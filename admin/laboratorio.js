(() => {
"use strict";
const $=id=>document.getElementById(id), f=new Intl.NumberFormat("es-CL");
const dates=new Intl.DateTimeFormat("es-CL",{dateStyle:"short",timeStyle:"short",timeZone:"America/Santiago"});
const region={1:"Tarapacá",2:"Antofagasta",3:"Atacama",4:"Coquimbo",5:"Valparaíso",6:"O’Higgins",7:"Maule",8:"Biobío",9:"Araucanía",10:"Los Lagos",11:"Aysén",12:"Magallanes",13:"Metropolitana",14:"Los Ríos",15:"Arica y Parinacota",16:"Ñuble"};
const states={coincidencia:"Coincidencia",pendiente_detalle:"Pendiente con señal",sin_senal:"Sin señal",no_coincide:"No coincide",detalle_vacio:"Detalle vacío",descartada:"Descartada"};
const signals={productos:"Productos completos",rubros:"Rubros",alternativas:"Señales alternativas",parciales:"Palabras de productos",codigos:"UNSPSC en título"};
const el=(tag,text,cls)=>{const x=document.createElement(tag);if(text!=null)x.textContent=text;if(cls)x.className=cls;return x};
const normalize=v=>String(v||"").normalize("NFD").replace(/\p{M}/gu,"").toLowerCase();
const badge=k=>el("span",states[k]||k,"pill "+(Object.hasOwn(states,k)?k:""));
const date=v=>dates.format(new Date(v));
const selected=id=>[...$(id).selectedOptions].map(x=>x.value);
const terms=id=>$(id).value.split(/[\n;,]/).map(x=>x.trim()).filter(Boolean);
const amount=id=>$(id).value===""?null:Number($(id).value);
let options,result,page=0,pageSize=15,loading=false;
async function api(path,body){
 const r=await fetch(path,body===undefined?{cache:"no-store"}:{method:"POST",headers:{"Content-Type":"application/json"},cache:"no-store",body:JSON.stringify(body)});
 if(r.status===401){location.assign("/login");throw Error("Acceso requerido")}
 const x=await r.json();if(!r.ok)throw Error(x.error||"No fue posible completar la consulta.");return x;
}
function fail(e){$("lab-error").textContent=e.message||"No fue posible completar la consulta.";$("lab-error").hidden=false;}
function setView(lab){
 $("view-admin").hidden=lab;$("view-lab").hidden=!lab;
 $("nav-admin").setAttribute("aria-pressed",String(!lab));$("nav-lab").setAttribute("aria-pressed",String(lab));
 if(lab&&!options&&!loading)load();
}
async function load(){
 loading=true;$("lab-error").hidden=true;$("lab-run").disabled=true;
 try{options=await api("/api/laboratorio/catalogo");$("lab-rubros").replaceChildren();
 for(const group of options.grupos){const g=el("optgroup");g.label=group.nombre;for(const r of group.rubros){const o=el("option",r.nombre);o.value=r.id;o.selected=r.id==="ferreteria";g.append(o)}$("lab-rubros").append(g)}
 $("lab-region").replaceChildren();for(const [n,r] of Object.entries(region)){const o=el("option",r);o.value=n;o.selected=n==="14";$("lab-region").append(o)}
 $("lab-notice").textContent=(options.real?"Modo privado, solo lectura. ":"Datos ficticios; sin conexión a Supabase. ")+"Catálogo "+options.version+" verificado contra el motor. No reserva consultas ni envía correos.";
 }catch(e){fail(e);options=null;}finally{loading=false;$("lab-run").disabled=!options}
}
function readConfig(){
 const regs=$("lab-all").checked?[]:selected("lab-region").map(Number);
 if(!$("lab-all").checked&&!regs.length)throw Error("Selecciona una región o marca Todo Chile.");
 return {rubros:[...selected("lab-rubros"),...terms("lab-manual")],productos:terms("lab-products"),exclusiones:terms("lab-exclude"),
 regiones:regs,monto_min:amount("lab-min"),monto_max:amount("lab-max"),alternativas:terms("lab-alts"),refresh:$("lab-refresh").checked};
}
function rowTitle(r){const a=el("button",r.titulo||"Sin título","client");a.type="button";a.addEventListener("click",()=>detail(r));return a}
function td(row,node){const c=el("td");c.append(typeof node==="object"?node:document.createTextNode(String(node)));row.append(c);return c}
function paintRows(){
 if(!result)return;
 const q=normalize($("lab-query").value),state=$("lab-status").value;
 const rows=result.resultados.filter(r=>(!q||normalize(r.codigo+" "+r.titulo).includes(q))&&(!state||r.antes.estado===state));
 const pages=Math.max(1,Math.ceil(rows.length/pageSize));page=Math.min(page,pages-1);
 $("lab-rows").replaceChildren();for(const r of rows.slice(page*pageSize,(page+1)*pageSize)){
  const tr=el("tr");const cell=td(tr,rowTitle(r));cell.append(el("span",r.codigo+" · Llamado "+r.convocatoria,"small"));td(tr,region[r.region]||"—");td(tr,badge(r.antes.estado));td(tr,r.antes.prioridad+" → "+r.despues.prioridad);$("lab-rows").append(tr);
 }
 if(!rows.length){const tr=el("tr"),c=el("td","No hay oportunidades para este filtro.","sub");c.colSpan=4;tr.append(c);$("lab-rows").append(tr)}
 $("lab-count").textContent=f.format(rows.length)+" de "+f.format(result.total);$("lab-page").textContent="Página "+(page+1)+" de "+pages;$("lab-prev").disabled=page===0;$("lab-next").disabled=page>=pages-1;
}
function metric(container,title,n,total){const line=el("div",null,"metric");line.append(el("span",title),el("strong",f.format(n)));container.append(line);const bar=el("progress",null,"bar");bar.max=Math.max(1,total);bar.value=n;bar.setAttribute("aria-label",title);container.append(bar)}
function render(x){
 result=x;page=0;$("lab-welcome").hidden=true;$("lab-result").hidden=false;
 $("lab-cut").textContent="Corte "+date(x.corte)+" (Chile) · "+f.format(x.total)+" oportunidades · "+f.format(x.cache)+" fichas en caché"+(x.demo?" · Ficticio":"");
 $("lab-partial").hidden=!x.parcial;const c=x.conteos,d=x.comparacion;
 const missing=x.regiones_sin_filas||[];
 $("lab-coverage").hidden=!missing.length;
 $("lab-coverage").textContent="Sin filas almacenadas en la muestra para: "+missing.map(r=>region[r]).join(", ")+". No significa que no exista demanda; el monitor puede no haber cubierto esas regiones.";
 $("lab-matches").textContent=f.format(c.coincidencia);$("lab-pending").textContent=f.format(c.pendiente_detalle);$("lab-nosignal").textContent=f.format(c.sin_senal);$("lab-gained").textContent=f.format(d.nuevas_priorizadas);
 $("lab-compare").textContent=x.alternativas.length?"Propuesta: "+x.alternativas.join(" · ")+". "+f.format(d.coincidencias_antes)+" coincidencias verificadas antes y después.":"Sin nuevas señales; se muestra la referencia.";
 const b=$("lab-bars");b.replaceChildren();metric(b,"Sin señal · referencia",d.sin_senal_antes,x.total);metric(b,"Sin señal · propuesta",d.sin_senal_despues,x.total);
 $("lab-cache-rescue").textContent=f.format(d.cache_sin_titulo)+" coincidencias verificadas cuyo título no daba señal (ya evaluables gracias a la caché).";
 const suggestions=$("lab-suggestions");suggestions.replaceChildren();
 for(const s of x.sugerencias||[]){const item=el("div",null,"suggestion"),body=el("div");body.append(el("strong",s.termino),el("p",f.format(s.cache_compatibles)+" ficha(s) compatibles · "+f.format(s.cache_no_coinciden)+" no coincidentes · "+f.format(s.sin_detalle_sin_senal)+" sin señal ni ficha","sub"),el("p","Ejemplo verificado: "+s.ejemplo_cache,"small"));item.append(body);
 if(!$("lab-alts").disabled){const add=el("button","Probar señal","secondary");add.type="button";add.addEventListener("click",()=>{const t=terms("lab-alts");if(!t.includes(s.termino))$("lab-alts").value=[...t,s.termino].join("\n");$("lab-progress").textContent="Señal añadida al experimento. Pulsa Simular perfil."});item.append(add)}suggestions.append(item)}
 if(!suggestions.children.length)suggestions.append(el("p","Sin evidencia suficiente para sugerir frases en esta muestra.","sub"));
 $("lab-audit-summary").textContent=f.format(x.auditoria_total)+" oportunidades en grupos de revisión · "+x.muestra.length+" ejemplos.";
 const a=$("lab-audit");a.replaceChildren();for(const r of x.muestra){const item=el("div",null,"audit-item"),body=el("div");body.append(rowTitle(r),el("p",r.codigo+" · "+r.auditoria,"small"));item.append(body);a.append(item)}
 if(!x.muestra.length)a.append(el("p","No hay ejemplos en los grupos de revisión de esta muestra.","sub"));
 paintRows();
}
function detail(r){
 $("lab-dialog-title").textContent=r.titulo||"Oportunidad";const b=$("lab-dialog-body");b.replaceChildren();
 const top=el("div",null,"lab-result-top");top.append(badge(r.antes.estado),el("span",r.codigo+" · Llamado "+r.convocatoria,"small"));b.append(top);
 const info=el("div",null,"lab-details");for(const line of ["Región: "+(region[r.region]||"Sin informar"),"Cierre: "+date(r.antes.fecha_cierre),"Monto: "+(r.monto==null?"Sin informar":f.format(r.monto)+" "+(r.moneda||"")),"Organismo: "+(r.organismo||"Sin informar"),"Prioridad de título: "+r.antes.prioridad+" → "+r.despues.prioridad])info.append(el("p",line));b.append(info);
 if(r.auditoria)b.append(el("p",r.auditoria,"notice"));
 b.append(el("h3","Comprobaciones del motor"));const ul=el("ul",null,"evidence-list");for(const check of r.antes.checks){const li=el("li");li.append(el("span",check.ok?"✓":"×",check.ok?"yes":"no"),el("span",check.label));ul.append(li)}b.append(ul);
 const ss=el("div",null,"lab-details");ss.append(el("h3","Señales encontradas en el título"));let any=false;for(const [k,v] of Object.entries(r.despues.senales)){if(v.length){ss.append(el("p",signals[k]+": "+v.join(" · ")));any=true}}if(!any)ss.append(el("p","Sin señales explícitas de título.","sub"));
 if(!r.antes.detalle)ss.append(el("p","No hay detalle en caché. Una señal no confirma coincidencia.","sub"));if(r.antes.coincidentes.length){ss.append(el("h3","Productos coincidentes (hasta 20)"));for(const v of r.antes.coincidentes)ss.append(el("p",(v.codigo||"Sin código")+" · "+(v.nombre||"Sin descripción")))}b.append(ss);
 $("lab-dialog").showModal();
}
$("nav-admin").addEventListener("click",()=>setView(false));$("nav-lab").addEventListener("click",()=>setView(true));
$("lab-all").addEventListener("change",()=>{$("lab-region").disabled=$("lab-all").checked});
$("lab-form").addEventListener("submit",async e=>{e.preventDefault();$("lab-error").hidden=true;$("lab-run").disabled=true;$("lab-progress").textContent="Evaluando la muestra…";try{const c=readConfig();render(await api("/api/laboratorio/simular",c));$("lab-refresh").checked=false;$("lab-progress").textContent="Simulación completada. No se guardaron cambios.";}catch(err){fail(err);$("lab-progress").textContent="Simulación no completada; cualquier resultado visible corresponde a la anterior."}finally{$("lab-run").disabled=!options}});
for(const id of ["lab-query","lab-status"])$(id).addEventListener(id==="lab-query"?"input":"change",()=>{page=0;paintRows()});
$("lab-prev").addEventListener("click",()=>{page=Math.max(0,page-1);paintRows()});$("lab-next").addEventListener("click",()=>{page++;paintRows()});
$("lab-close").addEventListener("click",()=>$("lab-dialog").close());
})();
