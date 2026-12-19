import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
const html=fs.readFileSync(new URL("./index.html",import.meta.url),"utf8");
const source=fs.readFileSync(new URL("./laboratorio.js",import.meta.url),"utf8");
class Elem {
 constructor(tag="div"){this.tagName=tag;this.children=[];this.handlers={};this.value="";this.textContent="";this.checked=false;this.hidden=false;this.attributes={};}
 append(...args){this.children.push(...args)}
 replaceChildren(...args){this.children=[...args]}
 setAttribute(k,v){this.attributes[k]=v}
 addEventListener(k,fn){this.handlers[k]=fn}
 get selectedOptions(){return this.children.flatMap(x=>x.tagName==="optgroup"?x.children:[x]).filter(x=>x.selected)}
 showModal(){this.open=true}
 close(){this.open=false}
 async fire(k){await this.handlers[k]?.({preventDefault(){}})}
}
const row={id:"1",codigo:"DEMO-1",titulo:"Pernos",region:14,monto:120000,moneda:"CLP",convocatoria:"1",
 antes:{estado:"coincidencia",prioridad:0,fecha_cierre:"2026-12-19T18:00:00Z",detalle:true,checks:[{ok:true,label:"Región compatible"}],coincidentes:[{codigo:"31161601",nombre:"Pernos"}]},
 despues:{prioridad:0,senales:{productos:[],rubros:[],alternativas:[],parciales:[],codigos:[]}},auditoria:"Coincidencia por ficha"};
const result={demo:true,parcial:false,corte:"2026-12-18T17:00:00Z",total:1,cache:1,regiones_sin_filas:[5],
 conteos:{coincidencia:1,pendiente_detalle:0,sin_senal:0},comparacion:{nuevas_priorizadas:0,coincidencias_antes:1,coincidencias_despues:1,sin_senal_antes:0,sin_senal_despues:0,cache_sin_titulo:1},alternativas:[],auditoria_total:1,muestra:[row],resultados:[row]};
function fixture(){
 const nodes=Object.fromEntries([...html.matchAll(/\bid="([^"]+)"/g)].map(x=>[x[1],new Elem()]));
 const calls=[];
 const document={getElementById(id){assert.ok(nodes[id],id);return nodes[id]},createElement(tag){return new Elem(tag)},createTextNode(s){return s}};
 const fetch=async(path,options)=>{calls.push({path,options});let data=path.endsWith("catalogo")?{grupos:[{nombre:"Construcción",rubros:[{id:"ferreteria",nombre:"Ferretería"}]}],real:false,version:"4"}:result;return {status:200,ok:true,json:async()=>data}};
 vm.runInNewContext(source,{document,fetch,console,location:{assign(){}},Intl,Error,Number,Object,String,Math});
 return {nodes,calls};
}
test("navigation loads catalog, submits a simulated profile, renders counts and explains",async()=>{
 const {nodes:n,calls}=fixture();
 await n["nav-lab"].fire("click");
 // load() is invoked asynchronously by click.
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(n["view-admin"].hidden,true);assert.equal(n["view-lab"].hidden,false);
 assert.equal(n["lab-rubros"].selectedOptions[0].value,"ferreteria");
 n["lab-products"].value="Pernos\nTornillos";n["lab-exclude"].value="usados";n["lab-alts"].value="fijaciones";
 await n["lab-form"].fire("submit");
 assert.equal(calls[1].path,"/api/laboratorio/simular");
 assert.deepEqual(JSON.parse(calls[1].options.body).regiones,[14]);
 assert.equal(n["lab-matches"].textContent,"1");assert.equal(n["lab-result"].hidden,false);
 assert.match(n["lab-coverage"].textContent,/Valparaíso/);
 const title=n["lab-rows"].children[0].children[0].children[0];await title.fire("click");
 assert.equal(n["lab-dialog"].open,true);assert.equal(n["lab-dialog-title"].textContent,"Pernos");
 await n["lab-close"].fire("click");assert.equal(n["lab-dialog"].open,false);
 n["lab-query"].value="inexistente";await n["lab-query"].fire("input");
 assert.match(n["lab-count"].textContent,/0 de 1/);
 await n["nav-admin"].fire("click");assert.equal(n["view-admin"].hidden,false);
});
test("national requires explicit toggle; empty regions do not contact server",async()=>{
 const {nodes:n,calls}=fixture();await n["nav-lab"].fire("click");await new Promise(resolve=>setImmediate(resolve));
 for(const x of n["lab-region"].children)x.selected=false;
 n["lab-products"].value="Pernos";await n["lab-form"].fire("submit");
 assert.equal(calls.length,1);assert.match(n["lab-error"].textContent,/Selecciona una región/);
 n["lab-all"].checked=true;await n["lab-all"].fire("change");await n["lab-form"].fire("submit");
 assert.deepEqual(JSON.parse(calls[1].options.body).regiones,[]);
 assert.equal(n["lab-region"].disabled,true);
});
