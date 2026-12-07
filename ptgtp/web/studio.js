"use strict";
const $ = id => document.getElementById(id);
let folder = ".";
let selected = new Set();
let browsing = false;
const states = {queued:"Na fila", running:"Processando", completed:"Concluído", failed:"Falhou", cancelled:"Cancelado"};
function message(text, error=false) {
  $("message").textContent = text;
  $("message").classList.toggle("error",error);
}
async function api(path, options={}) {
  const headers = new Headers(options.headers || {});
  if (options.method && options.method !== "GET") headers.set("X-PTGTP-Request","1");
  const response = await fetch(path, {...options, headers, cache:"no-store", credentials:"same-origin"});
  if (!response.ok) {
    let info;
    try {info = await response.json();} catch (_) {}
    throw new Error(typeof info?.detail === "string" ? info.detail : "Falha HTTP " + response.status);
  }
  return response.json();
}
function post(path, body) {
  return api(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
}
async function browse(next=folder) {
  if (browsing) return;
  browsing=true;
  try {
    const data=await api("/api/files?folder="+encodeURIComponent(next));
    if(folder!==next) selected.clear();
    folder=next;
    $("folder").textContent=folder==="."?"/":"/"+folder;
    $("parent").disabled=folder===".";
    $("files").replaceChildren();
    for (const item of data.entries) {
      const row=document.createElement("div");row.className="file";
      if(item.folder) {
        const button=document.createElement("button");button.type="button";button.textContent="Pasta: "+item.name;
        button.addEventListener("click",()=>browse(item.path));row.append(button);
      } else {
        const label=document.createElement("label");label.className="file";
        const checkbox=document.createElement("input");checkbox.type="checkbox";checkbox.checked=selected.has(item.path);
        checkbox.addEventListener("change",()=>checkbox.checked?selected.add(item.path):selected.delete(item.path));
        label.append(checkbox,document.createTextNode(item.name));row.append(label);
      }
      $("files").append(row);
    }
    if(!data.entries.length) $("files").textContent="Pasta vazia. Envie um documento ou cole um texto.";
  } catch(error){message(error.message,true);}
  finally {browsing=false;}
}
$("parent").addEventListener("click",()=>browse(folder.includes("/")?folder.slice(0,folder.lastIndexOf("/")):"."));
$("refresh").addEventListener("click",()=>browse());
$("mkdir").addEventListener("click",async()=>{
  try {await post("/api/folders",{parent:folder,name:$("folderName").value.trim()});$("folderName").value="";await browse();}
  catch(error){message(error.message,true);}
});
$("upload").addEventListener("submit",async event=>{
  event.preventDefault();
  const button=event.currentTarget.querySelector("button");
  const destination=folder;button.disabled=true;
  try {
    for(const file of $("uploads").files) {
      message("Enviando "+file.name);
      await api("/api/upload?folder="+encodeURIComponent(destination)+"&filename="+encodeURIComponent(file.name),{method:"POST",body:file});
    }
    $("uploads").value="";message("Arquivos enviados.");
  }catch(error){message(error.message,true);}
  finally {button.disabled=false;await browse();}
});
$("paste").addEventListener("submit",async event=>{
  event.preventDefault();
  try {
    await post("/api/texts",{folder,title:$("title").value,category:$("textCategory").value,origin:$("origin").value,text:$("body").value});
    $("title").value="";$("body").value="";$("origin").value="";message("Texto salvo.");await browse();
  }catch(error){message(error.message,true);}
});
async function refreshHardware(){
  const data=await api("/api/hardware");
  const old=$("device").value;
  $("device").replaceChildren();
  for(const entry of data.devices){
    const option=document.createElement("option");option.value=entry.id;option.textContent=entry.label;$("device").append(option);
  }
  if(old && !data.devices.some(x=>x.id===old)){
    const option=document.createElement("option");option.value=old;option.textContent="Indisponível: "+old;option.disabled=true;$("device").append(option);$("device").value=old;
    message("O dispositivo selecionado não está disponível. Escolha outro.",true);
  }else if(old){$("device").value=old;}
}
async function refreshTokenizers(preferred=$("tokenizer").value){
  const items=await api("/api/tokenizers");
  $("tokenizer").replaceChildren();
  const placeholder=document.createElement("option");placeholder.value="";placeholder.textContent="Selecione um tokenizer";$("tokenizer").append(placeholder);
  for(const item of items){
    const opt=document.createElement("option");opt.value=item.id;opt.textContent=item.id.slice(0,16)+" · "+(item.bytes/1048576).toFixed(2)+" MiB";$("tokenizer").append(opt);
  }
  if(items.some(item=>item.id===preferred))$("tokenizer").value=preferred;
}
$("profile").addEventListener("change",()=>{
  const enabled=$("profile").value==="tokens";
  $("tokenizerSettings").hidden=!enabled;
  $("tokenizer").required=enabled;
});
$("refreshHardware").addEventListener("click",async()=>{
  try{await refreshHardware();}catch(error){message(error.message,true);}
});
$("registerTokenizer").addEventListener("click",async()=>{
  const file=$("tokenizerUpload").files[0];
  if(!file){message("Selecione tokenizer.json.",true);return;}
  $("registerTokenizer").disabled=true;
  try{
    const result=await api("/api/tokenizers",{method:"POST",body:file});
    await refreshTokenizers(result.id);$("tokenizerUpload").value="";
    message("Tokenizer registrado: "+result.id.slice(0,16));
  }catch(error){message(error.message,true);}
  finally{$("registerTokenizer").disabled=false;}
});
$("prepare").addEventListener("submit",async event=>{
  event.preventDefault();
  const button=event.currentTarget.querySelector("button");button.disabled=true;
  try {
    if($("selectedOnly").checked && !selected.size) throw new Error("Marque pelo menos um arquivo.");
    if($("advanced").checked && (!$("device").value || $("device").selectedOptions[0]?.disabled)) throw new Error("Selecione um dispositivo neural disponível.");
    const result=await post("/api/jobs",{folder,files:$("selectedOnly").checked?[...selected]:[],category:$("category").value,
      advanced:$("advanced").checked,privacy:$("privacy").checked,whatsapp:$("whatsapp").checked,
      near_duplicates:$("near").checked,quality:$("quality").checked,split:$("split").checked,
      validation_fraction:Number($("fraction").value)/100,field:$("field").value,
      device:$("advanced").checked?$("device").value:"cpu",batch_size:Number($("batchSize").value),profile:$("profile").value,
      tokenizer_id:$("profile").value==="tokens"?$("tokenizer").value:null,max_tokens:Number($("maxTokens").value)});
    message("Tarefa criada: "+result.id);await refreshJobs();
  }catch(error){message(error.message,true);}
  finally {button.disabled=false;}
});
let polling=false;
async function refreshJobs() {
  if(polling)return;
  polling=true;
  try {
    const [jobs,health]=await Promise.all([api("/api/jobs"),api("/api/health")]);
    const w=health.worker;
    $("serverStatus").textContent=w && w.release===health.release && w.age_seconds<=30 && w.state!=="stopped"?"Worker: "+(w.state==="working"?"processando":"disponível"):"Worker: atividade não confirmada";
    $("jobs").replaceChildren();
    if(!jobs.length){$("jobs").textContent="Nenhuma tarefa criada.";return;}
    for(const job of jobs) {
      const card=document.createElement("article");card.className="job";
      const head=document.createElement("div");head.className="job-head";
      const title=document.createElement("strong");title.textContent=(states[job.state]||job.state)+" · "+job.id.slice(0,8);
      head.append(title);
      const date=document.createElement("span");date.className="note";date.textContent=job.created+" UTC";head.append(date);card.append(head);
      if(job.state==="running"||job.state==="queued"){
        const bar=document.createElement("progress");bar.max=Math.max(1,job.total);if(job.total)bar.value=job.done;card.append(bar);
        const cancel=document.createElement("button");cancel.textContent=job.cancel_requested?"Cancelamento solicitado":"Cancelar";cancel.disabled=job.cancel_requested;
        cancel.addEventListener("click",async()=>{try{await post("/api/jobs/"+job.id+"/cancel",{});await refreshJobs();}catch(error){message(error.message,true);}});card.append(cancel);
      }
      if(job.error){const p=document.createElement("p");p.className="error";p.textContent=job.error;card.append(p);}
      if(job.state==="completed"){
        const stats=document.createElement("div");stats.textContent="Registros: "+job.report.accepted+" · Duplicatas: "+job.report.duplicates;card.append(stats);
        if(job.report.neural_device){const p=document.createElement("div");p.className="note";p.textContent="Dispositivo neural: "+job.report.neural_device;card.append(p);}
        if(job.report.tokens){const p=document.createElement("div");p.textContent="Tokens: "+Object.values(job.report.tokens).reduce((a,b)=>a+b,0)+" · Sequências: "+Object.values(job.report.output_rows).reduce((a,b)=>a+b,0);card.append(p);}
        const links=document.createElement("div");links.className="downloads";
        const add=(name,label)=>{const a=document.createElement("a");a.href="/api/jobs/"+job.id+"/download/"+name;a.textContent=label;links.append(a);};
        add("train.jsonl","Baixar dataset");if(job.report.split)add("validation.jsonl","Validação");if(job.report.quality)add("quality.jsonl","Qualidade");if(job.report.profile==="tokens")add("train.manifest.json","Manifesto");card.append(links);
      }
      $("jobs").append(card);
    }
  }catch(error){$("serverStatus").textContent="Servidor: atividade não confirmada";message(error.message,true);}
  finally{polling=false;}
}
(async()=>{
  try{
    const categories=await api("/api/categories");
    for(const id of ["category","textCategory"]) {
      for(const [key,label] of Object.entries(categories)){const opt=document.createElement("option");opt.value=key;opt.textContent=label;$(id).append(opt);}
      $(id).value="other";
    }
    await browse();await Promise.all([refreshHardware(),refreshTokenizers()]);await refreshJobs();setInterval(refreshJobs,3000);
  }catch(error){message(error.message,true);}
})();
