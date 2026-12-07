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
$("prepare").addEventListener("submit",async event=>{
  event.preventDefault();
  const button=event.currentTarget.querySelector("button");button.disabled=true;
  try {
    if($("selectedOnly").checked && !selected.size) throw new Error("Marque pelo menos um arquivo.");
    const result=await post("/api/jobs",{folder,files:$("selectedOnly").checked?[...selected]:[],category:$("category").value,
      advanced:$("advanced").checked,privacy:$("privacy").checked,whatsapp:$("whatsapp").checked,
      near_duplicates:$("near").checked,quality:$("quality").checked,split:$("split").checked,
      validation_fraction:Number($("fraction").value)/100,field:$("field").value});
    message("Tarefa criada: "+result.id);await refreshJobs();
  }catch(error){message(error.message,true);}
  finally {button.disabled=false;}
});
let polling=false;
async function refreshJobs() {
  if(polling)return;
  polling=true;
  try {
    const jobs=await api("/api/jobs");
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
        const links=document.createElement("div");links.className="downloads";
        const add=(name,label)=>{const a=document.createElement("a");a.href="/api/jobs/"+job.id+"/download/"+name;a.textContent=label;links.append(a);};
        add("train.jsonl","Baixar dataset");if(job.report.split)add("validation.jsonl","Validação");if(job.report.quality)add("quality.jsonl","Qualidade");card.append(links);
      }
      $("jobs").append(card);
    }
  }catch(error){message(error.message,true);}
  finally{polling=false;}
}
(async()=>{
  try{
    const categories=await api("/api/categories");
    for(const id of ["category","textCategory"]) {
      for(const [key,label] of Object.entries(categories)){const opt=document.createElement("option");opt.value=key;opt.textContent=label;$(id).append(opt);}
      $(id).value="other";
    }
    await browse();await refreshJobs();setInterval(refreshJobs,3000);
  }catch(error){message(error.message,true);}
})();
