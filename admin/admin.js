(() => {
"use strict";
const $=id=>document.getElementById(id), fmt=new Intl.NumberFormat("es-CL");
const dates=new Intl.DateTimeFormat("es-CL",{dateStyle:"short",timeStyle:"short",timeZone:"America/Santiago"});
const stateLabel={activo:"Activo",pendiente_activacion:"Pendiente",vencido:"Vencido",no_vigente:"No vigente",pendiente:"Pendiente",preparada:"Preparada",aceptada:"Aceptada SMTP",fallida:"Fallida",incierta:"Incierta",util:"Sí, interesa",no_corresponde:"No corresponde"};
const reasons={producto:"Producto o servicio",ubicacion:"Ubicación / entrega",monto:"Monto",plazo:"Plazo",otro:"Otro"};
const regions={1:"Tarapacá",2:"Antofagasta",3:"Atacama",4:"Coquimbo",5:"Valparaíso",6:"O’Higgins",7:"Maule",8:"Biobío",9:"Araucanía",10:"Los Lagos",11:"Aysén",12:"Magallanes",13:"Metropolitana",14:"Los Ríos",15:"Arica y Parinacota",16:"Ñuble"};
let data, visible=[];
const make=(tag,text,cls)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e;};
const normalized=v=>String(v||"").normalize("NFD").replace(/\p{M}/gu,"").toLowerCase();
const date=v=>v?dates.format(new Date(v)):"—";
const label=v=>stateLabel[v]||v||"Sin informar";
const plan=v=>({gratuito:"Gratuito",prueba:"Gratuito","prueba gratuita":"Gratuito",pro:"Pro",premium:"Premium"}[v]||v||"—");
const array=a=>Array.isArray(a)&&a.length?a.join(" · "):"—";
function badge(value){return make("span",label(value),"pill "+(Object.hasOwn(stateLabel,value)?value:""))}
function cell(row,node){const td=make("td");td.append(typeof node==="object"?node:document.createTextNode(String(node)));row.append(td);return td}
function renderClients(){
 const q=normalized($("query").value),s=$("state").value,p=$("plan").value;
 visible=data.clientes.filter(c=>(!q||normalized([c.nombre_empresa,c.correo,...(c.rubros_macro||[])].join(" ")).includes(q))&&(!p||c.plan===p||(p==="gratuito"&&["prueba","prueba gratuita"].includes(c.plan)))&&(!s||(s==="otro"?!["activo","pendiente_activacion","vencido"].includes(c.estado_efectivo):c.estado_efectivo===s)));
 const rows=$("client-rows");rows.replaceChildren();
 for(const c of visible){
  const row=make("tr"), button=make("button",c.nombre_empresa||"Sin nombre","client");button.type="button";button.addEventListener("click",()=>openDetail(c));
  const company=cell(row,button);company.append(make("span",array(c.rubros_macro),"small"));
  if(c.piloto)company.append(make("span","Destinatario piloto","small"));
  cell(row,badge(c.estado_efectivo));cell(row,plan(c.plan));
  cell(row,c.dias_restantes==null?(c.estado_efectivo==="pendiente_activacion"?"Por activar":"Sin fecha fin"):c.dias_restantes===0?"Vencida":fmt.format(c.dias_restantes)+" días");
  cell(row,fmt.format(c.aceptadas));cell(row,date(c.ultima_aceptada));rows.append(row);
 }
 $("visible-count").textContent=fmt.format(visible.length)+" de "+fmt.format(data.clientes.length);
 $("empty").hidden=visible.length>0;
}
function openDetail(c){
 $("detail-title").textContent=c.nombre_empresa||"Cliente";
 const dl=make("dl",null,"details");
 const add=(key,value,wide=false)=>{const d=make("div",null,wide?"wide":"");d.append(make("dt",key),make("dd",value??"—"));dl.append(d)};
 add("Estado",label(c.estado_efectivo));add("Plan",plan(c.plan));add("Contacto",c.contacto);add("Correo",c.correo,true);
 add("Región",regions[c.region_empresa]||"—");add("Cobertura",c.cobertura_tipo==="NACIONAL"?"Nacional":array((c.cobertura||[]).map(r=>regions[r]||r)));
 add("Rubros",array(c.rubros_macro),true);add("Productos estrella",array(c.productos_estrella),true);add("Exclusiones",array(c.exclusiones),true);
 add("Monto mínimo",c.monto_min==null?"Sin límite":"$"+fmt.format(c.monto_min));add("Monto máximo",c.monto_max==null?"Sin límite":"$"+fmt.format(c.monto_max));
 add("Inicio",date(c.fecha_inicio));add("Fin",date(c.fecha_fin));add("Horarios",c.horarios_entrega?array(c.horarios_entrega):"Según plan (sin horario personalizado)",true);
 add("Consentimiento de alertas",c.acepta_alertas?"Sí":"No");add("Autorizado en piloto",c.piloto?"Sí":"No");
 add("Alertas aceptadas",fmt.format(c.aceptadas));add("Pendientes",fmt.format(c.pendientes));add("Última aceptación SMTP",date(c.ultima_aceptada),true);
 add("Valoraciones",data.valoraciones.disponible?fmt.format(c.valoraciones):"No habilitado");add("Útiles",data.valoraciones.disponible?fmt.format(c.utiles):"—");
 $("detail-body").replaceChildren(dl);$("detail").showModal();
}
function metric(container,title,n,total,extraClass=""){
 const row=make("div",null,"metric");row.append(make("span",title),make("strong",fmt.format(n)));container.append(row);
 const bar=make("progress",null,"bar"+(extraClass?" "+extraClass:""));bar.max=Math.max(1,total);bar.value=n;bar.setAttribute("aria-label",title);container.append(bar);
}
function render(){
 $("mode").textContent=data.demo?"Demostración":"Privado · Solo lectura";$("logout").hidden=data.demo||data.logout_local===false;
 $("updated").textContent="Actualizado "+date(data.actualizado_at)+" · Chile";
 $("notice").hidden=!data.demo&&!Object.values(data.limites).some(Boolean);
 $("notice").textContent=data.demo?"Datos ficticios para probar el panel. No hay conexión a Supabase.":"Se alcanzó el límite de filas; los totales son parciales.";
 for(const [id,key] of [["total","total"],["active","activos"],["pending","pendientes"],["accepted","aceptadas"]])$(id).textContent=fmt.format(data.totales[key]);
 renderClients();
 const delivery=$("delivery");delivery.replaceChildren();
 const total=Object.values(data.entregas).reduce((a,b)=>a+b,0);
 for(const k of ["aceptada","pendiente","preparada","fallida","incierta"])metric(delivery,label(k),data.entregas[k]||0,total);
 const feedback=$("feedback"), recent=$("feedback-recent");feedback.replaceChildren();recent.replaceChildren();
 const f=data.valoraciones;
 $("feedback-summary").textContent=!f.disponible?"Módulo aún no habilitado en la base.":f.total?fmt.format(f.total)+" valoraciones en los últimos 30 días":"Aún no hay valoraciones registradas.";
 if(f.disponible&&f.total){metric(feedback,"Sí, interesa",f.utiles,f.total);metric(feedback,"No corresponde",f.total-f.utiles,f.total);
  if(Object.keys(f.motivos).length){feedback.append(make("h3","Motivos informados"));for(const [k,n] of Object.entries(f.motivos))metric(feedback,reasons[k]||k,n,f.total);}
 }
 for(const v of f.recientes){const row=make("div",null,"vote"),body=make("div");body.append(make("strong",v.titulo||"Oportunidad"),make("p",v.codigo+" · "+date(v.respondida_at),"small"),make("p",v.empresa||"Cliente no disponible","vote-info"));if(v.codigos_coincidentes?.length)body.append(make("p","UNSPSC: "+array(v.codigos_coincidentes),"vote-info"));if(v.motivo)body.append(make("p",reasons[v.motivo]||v.motivo,"small"));row.append(body,badge(v.valor));recent.append(row)}
 if(!f.recientes.length)recent.append(make("p","Sin registros disponibles.","sub"));
 const informe=$("informe-feedback"), resumenInforme=$("informe-feedback-summary");
 informe.replaceChildren();
 const ratings=data.valoraciones_informes;
 if(!ratings?.disponible){
  resumenInforme.textContent="Estadísticas por informe no disponibles; módulo deshabilitado o fuente sin acceso.";
 }else if(!ratings.total){
  resumenInforme.textContent="Aún no hay informes valorados en esta ventana.";
 }else{
  resumenInforme.textContent=fmt.format(ratings.total)+" informes valorados";
  const percent=new Intl.NumberFormat("es-CL",{style:"percent",maximumFractionDigits:1});
  for(const [v,name] of [[1,"Insatisfecho"],[2,"Medianamente satisfecho"],[3,"Satisfecho"]]){
   const n=ratings.por_valor[String(v)]||0;
   metric(informe,name+" · "+percent.format(n/ratings.total),n,ratings.total,"rating-"+v);
  }
 }
 $("content").hidden=false;
}
async function refresh(){
 $("refresh").disabled=true;$("error").hidden=true;
 try{const response=await fetch("/api/resumen",{cache:"no-store"});if(response.status===401){location.assign("/login");return}if(!response.ok)throw Error();
 data=await response.json();render();
 }catch{$("error").hidden=false;$("error").textContent="No pudimos cargar los datos. Revisa la conexión o la configuración del servicio e inténtalo nuevamente.";}
 finally{$("refresh").disabled=false}
}
for(const id of ["query","state","plan"])$(id).addEventListener(id==="query"?"input":"change",()=>{if(data)renderClients()});
$("refresh").addEventListener("click",refresh);$("close-detail").addEventListener("click",()=>$("detail").close());
refresh();
})();
