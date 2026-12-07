"use strict";
const $ = id => document.getElementById(id);
let folder = ".";
let selected = new Set();
let browsing = false;
let editor = null, editorDirty = false, editorBusy = false;
let libraryOffset = 0, libraryData = null, libraryRequest = 0;
let categoryLabels = {};
const states = {queued:"Na fila", running:"Processando", completed:"Concluído", failed:"Falhou", cancelled:"Cancelado",purging:"Exclusão incompleta",purged:"Resultados excluídos"};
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
    if(folder!==next){selected.clear();libraryOffset=0;}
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
    updateEditorLocation();await refreshLibrary();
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
function editorStatus(text, error=false){
  $("editorStatus").textContent=text;
  $("editorStatus").classList.toggle("error",error);
}
function updateEditorLocation(){
  $("editorLocation").textContent=editor?editor.path:(folder==="."?"/":"/"+folder);
}
function clearPreview(){
  $("previewPanel").hidden=true;$("cleanedPreview").value="";$("previewCounts").textContent="";
}
function displayPreview(records, counts, saved=false){
  $("cleanedPreview").value=records.join("\n\n");
  $("previewCounts").textContent=saved?"Versão limpa salva.":records.length+" registro(s) · "+(Object.entries(counts).map(([k,v])=>k+": "+v).join(", ")||"sem ocorrências");
  $("previewPanel").hidden=false;
}
function setEditorBusy(value){
  editorBusy=value;
  for(const node of $("paste").querySelectorAll("input,textarea,select,button"))node.disabled=value;
  $("newText").disabled=value;
}
function allowDiscard(){
  return !editorBusy && (!editorDirty || confirm("Descartar alterações não salvas?"));
}
function resetEditor(){
  editor=null;editorDirty=false;$("paste").reset();$("textCategory").value="other";
  $("editorTitle").textContent="Novo documento";$("deleteText").hidden=true;
  clearPreview();updateEditorLocation();
}
function editorPayload(clean){
  return {folder,title:$("title").value,category:$("textCategory").value,
    origin:$("origin").value,text:$("body").value,clean};
}
async function openEditor(path){
  if(!allowDiscard())return;
  setEditorBusy(true);
  try{
    const data=await api("/api/library/document?path="+encodeURIComponent(path));
    editor={path,revision:data.revision};editorDirty=false;
    $("title").value=data.title;$("textCategory").value=data.category;$("origin").value=data.origin;$("body").value=data.text;
    $("editorTitle").textContent="Editar documento";$("deleteText").hidden=false;
    $("editorImport").value="";clearPreview();updateEditorLocation();
    if(data.cleaned_records)displayPreview(data.cleaned_records,{},true);
    editorStatus("Documento aberto. Salve para aplicar alterações.");
  }catch(error){editorStatus(error.message,true);}
  finally{setEditorBusy(false);}
}
function renderLibrary(){
  if(!libraryData)return;
  const {items,total,offset,page_size}=libraryData;
  const query=$("libraryFilter").value.trim().toLocaleLowerCase("pt-BR");
  $("libraryCount").textContent=total+" documento(s) na pasta";
  $("libraryPage").textContent="Página "+(Math.floor(offset/page_size)+1)+" de "+Math.max(1,Math.ceil(total/page_size));
  $("libraryPrev").disabled=offset===0;$("libraryNext").disabled=offset+page_size>=total;
  $("libraryList").replaceChildren();
  for(const item of items){
    const category=categoryLabels[item.category]||item.category||"";
    if(query && !(item.title+" "+category).toLocaleLowerCase("pt-BR").includes(query))continue;
    const row=document.createElement("div");row.className="library-item";
    const info=document.createElement("div");
    const title=document.createElement("strong");title.textContent=item.title;
    const meta=document.createElement("p");meta.className="note";
    meta.textContent=item.valid?category+" · "+item.words+" palavras · "+(item.cleaned?"Limpo":"Original"):"Registro inválido ou acima do limite";
    info.append(title,meta);row.append(info);
    const button=document.createElement("button");button.type="button";button.textContent="Abrir";button.disabled=!item.valid;
    button.addEventListener("click",()=>openEditor(item.path));row.append(button);$("libraryList").append(row);
  }
  if(!$("libraryList").children.length)$("libraryList").textContent="Nenhum documento nesta página.";
}
async function refreshLibrary(){
  const seq=++libraryRequest,current=folder;
  try{
    const data=await api("/api/library?folder="+encodeURIComponent(current)+"&offset="+libraryOffset);
    if(seq!==libraryRequest||current!==folder)return;
    if(data.offset>0 && data.offset>=data.total){libraryOffset=Math.max(0,Math.floor((data.total-1)/data.page_size)*data.page_size);await refreshLibrary();return;}
    libraryData=data;renderLibrary();
  }catch(error){
    if(seq===libraryRequest){libraryData=null;$("libraryList").textContent="Não foi possível carregar a biblioteca.";editorStatus(error.message,true);}
  }
}
$("libraryFilter").addEventListener("input",renderLibrary);
$("libraryPrev").addEventListener("click",()=>{if(libraryData){libraryOffset=Math.max(0,libraryOffset-libraryData.page_size);refreshLibrary();}});
$("libraryNext").addEventListener("click",()=>{if(libraryData&&libraryOffset+libraryData.page_size<libraryData.total){libraryOffset+=libraryData.page_size;refreshLibrary();}});
$("newText").addEventListener("click",()=>{if(allowDiscard()){resetEditor();editorStatus("Novo texto.");}});
for(const id of ["title","textCategory","origin","body"]){
  $(id).addEventListener("input",()=>{editorDirty=true;clearPreview();});
}
$("editorImport").addEventListener("change",async()=>{
  const file=$("editorImport").files[0];
  if(!file)return;
  if(editorDirty && !confirm("Substituir o conteúdo atual pelo arquivo?")){$("editorImport").value="";return;}
  setEditorBusy(true);
  try{
    if(file.size>2097152||!/\.(txt|md)$/i.test(file.name))throw new Error("Selecione TXT ou Markdown de até 2 MiB.");
    const text=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
    $("body").value=text;
    if(!$("title").value)$("title").value=file.name.replace(/\.(txt|md)$/i,"").slice(0,200);
    if(!$("origin").value)$("origin").value=file.name.slice(0,300);
    editorDirty=true;clearPreview();editorStatus("Arquivo importado para o editor.");
  }catch(error){editorStatus(error.message,true);}
  finally{$("editorImport").value="";setEditorBusy(false);}
});
$("previewText").addEventListener("click",async()=>{
  if(editorBusy)return;
  const body={text:$("body").value,category:$("textCategory").value};
  setEditorBusy(true);clearPreview();
  try{
    const result=await post("/api/library/preview",body);
    displayPreview(result.records,result.counts);editorStatus("Prévia concluída. Nenhum arquivo foi alterado.");
  }catch(error){editorStatus(error.message,true);}
  finally{setEditorBusy(false);}
});
$("paste").addEventListener("submit",async event=>{
  event.preventDefault();if(editorBusy)return;
  const clean=event.submitter?.id!=="saveRaw",body=editorPayload(clean);
  setEditorBusy(true);
  try{
    if(editor){
      body.revision=editor.revision;
      await api("/api/library/document?path="+encodeURIComponent(editor.path),{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    }else{await post("/api/texts",body);}
    resetEditor();editorStatus(clean?"Texto original e versão limpa salvos.":"Original salvo; o worker fará a limpeza na exportação.");
    await browse();
  }catch(error){editorStatus(error.message,true);}
  finally{setEditorBusy(false);}
});
$("deleteText").addEventListener("click",async()=>{
  if(!editor||editorBusy||!confirm("Excluir definitivamente este documento e sua versão limpa?"))return;
  setEditorBusy(true);
  try{
    await post("/api/library/delete?path="+encodeURIComponent(editor.path),{revision:editor.revision});
    selected.delete(editor.path);resetEditor();editorStatus("Documento excluído.");await browse();
  }catch(error){editorStatus(error.message,true);}
  finally{setEditorBusy(false);}
});
window.addEventListener("beforeunload",event=>{if(editorDirty){event.preventDefault();event.returnValue="";}});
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
let resultOffset=0,resultPage=null,storageBusy=false;
function bytesLabel(n){
  if(!Number.isFinite(n))return "—";
  if(n<1024)return n+" B";
  let value=n/1024,unit="KiB";
  for(const next of ["MiB","GiB","TiB"]){if(value<1024)break;value/=1024;unit=next;}
  return value.toLocaleString("pt-BR",{maximumFractionDigits:1})+" "+unit;
}
async function refreshStorage(){
  try{
    const data=await api("/api/storage");
    $("diskUsage").value=data.total_bytes?100*data.used_bytes/data.total_bytes:0;
    $("diskStatus").textContent=bytesLabel(data.free_bytes)+" livres de "+bytesLabel(data.total_bytes)+" · Reserva: "+bytesLabel(data.reserve_bytes)+(data.low_space?" · Espaço insuficiente":"")+(data.complete?"":" · Inventário parcial");
    $("diskStatus").classList.toggle("error",data.low_space);
    $("storageAreas").replaceChildren();
    for(const [key,label] of Object.entries({inputs:"Documentos",outputs:"Resultados",tokenizers:"Tokenizers",scratch:"Temporários",backups:"Backups"})){
      const area=data.areas[key],card=document.createElement("div");card.className="storage-metric";
      const heading=document.createElement("span");heading.className="note";heading.textContent=label;
      const size=document.createElement("strong");size.textContent=bytesLabel(area.bytes);
      const count=document.createElement("span");count.className="note";count.textContent=area.files+" arquivo(s)";
      card.append(heading,size,count);$("storageAreas").append(card);
    }
  }catch(error){$("diskStatus").textContent="Não foi possível medir o armazenamento.";message(error.message,true);}
}
async function refreshResults(){
  if(storageBusy)return;storageBusy=true;
  try{
    let data=await api("/api/results?offset="+resultOffset);
    if(data.offset>0&&data.offset>=data.total){
      resultOffset=Math.max(0,Math.floor((data.total-1)/data.limit)*data.limit);
      data=await api("/api/results?offset="+resultOffset);
    }
    resultPage=data;$("storedResults").replaceChildren();
    $("resultsPage").textContent="Página "+(Math.floor(data.offset/data.limit)+1)+" de "+Math.max(1,Math.ceil(data.total/data.limit));
    $("resultsPrev").disabled=data.offset===0;$("resultsNext").disabled=data.offset+data.limit>=data.total;
    for(const job of data.items){
      const row=document.createElement("div");row.className="stored-result";
      const info=document.createElement("div"),heading=document.createElement("strong");
      heading.textContent=job.id.slice(0,8)+" · "+job.created+" UTC";
      const desc=document.createElement("div");desc.className="note";desc.textContent=bytesLabel(Object.values(job.artifacts).reduce((a,b)=>a+b,0))+" · "+(states[job.state]||job.state);
      info.append(heading,desc);
      if(job.state==="completed"){
        const links=document.createElement("div");links.className="downloads";
        for(const [file,size] of Object.entries(job.artifacts)){
          const link=document.createElement("a");link.href="/api/jobs/"+job.id+"/download/"+file;link.textContent=file+" ("+bytesLabel(size)+")";links.append(link);
        }
        info.append(links);
      }
      const remove=document.createElement("button");remove.type="button";remove.textContent=job.state==="purging"?"Repetir exclusão":"Excluir resultados";
      remove.addEventListener("click",async()=>{
        if(!confirm("Excluir definitivamente os resultados desta tarefa? Os documentos originais serão preservados."))return;
        remove.disabled=true;
        try{await post("/api/results/"+job.id+"/purge",{});message("Resultados excluídos.");}
        catch(error){message(error.message,true);}
        finally{remove.disabled=false;await Promise.all([refreshStorage(),refreshResults(),refreshJobs()]);}
      });
      row.append(info,remove);$("storedResults").append(row);
    }
    if(!data.items.length)$("storedResults").textContent="Nenhum resultado armazenado.";
  }catch(error){message(error.message,true);}
  finally{storageBusy=false;}
}
$("storageRefresh").addEventListener("click",()=>Promise.all([refreshStorage(),refreshResults()]));
$("resultsPrev").addEventListener("click",()=>{if(resultPage){resultOffset=Math.max(0,resultOffset-resultPage.limit);refreshResults();}});
$("resultsNext").addEventListener("click",()=>{if(resultPage&&resultOffset+resultPage.limit<resultPage.total){resultOffset+=resultPage.limit;refreshResults();}});
let backupBusy=false, backupActive=false;
const backupStates={queued:"Na fila",running:"Criando e verificando",ready:"Disponível",failed:"Falhou"};
function updateBackupButton(){
  $("backupCreate").disabled=backupBusy||backupActive||!$("backupConsent").checked;
}
async function refreshBackups(){
  if(backupBusy)return;
  backupBusy=true;updateBackupButton();
  try{
    const data=await api("/api/backups");
    backupActive=data.active;
    $("backupStatus").textContent=data.active?"Backup pendente ou em execução. Alterações temporariamente bloqueadas.":"";
    $("backupList").replaceChildren();
    for(const item of data.items){
      const row=document.createElement("div");row.className="stored-result";
      const info=document.createElement("div"),title=document.createElement("strong"),detail=document.createElement("p");
      title.textContent="Backup "+item.id.slice(0,8);detail.className="note";
      detail.textContent=(backupStates[item.state]||item.state)+" · "+item.created+" UTC"+(item.state==="ready"?" · "+bytesLabel(item.bytes):"");
      info.append(title,detail);
      if(item.error){const p=document.createElement("p");p.className="error";p.textContent=item.error;info.append(p);}
      const actions=document.createElement("div");actions.className="downloads";
      if(item.state==="ready"){
        const link=document.createElement("a");link.href="/api/backups/"+item.id+"/download";link.textContent="Baixar ZIP";actions.append(link);
      }
      if(item.state!=="running"){
        const remove=document.createElement("button");remove.type="button";remove.textContent=item.state==="queued"?"Cancelar solicitação":"Excluir backup";
        remove.disabled=data.active&&item.state!=="queued";
        remove.addEventListener("click",async()=>{
          if(!confirm(item.state==="queued"?"Cancelar este backup ainda na fila?":"Excluir definitivamente este backup do servidor?"))return;
          remove.disabled=true;
          try{await post("/api/backups/"+item.id+"/delete",{});}
          catch(error){message(error.message,true);}
          finally{await Promise.all([refreshBackups(),refreshStorage()]);}
        });
        actions.append(remove);
      }
      row.append(info,actions);$("backupList").append(row);
    }
    if(!data.items.length)$("backupList").textContent="Nenhum backup criado pelo painel.";
  }catch(error){$("backupStatus").textContent="Não foi possível consultar os backups.";message(error.message,true);}
  finally{backupBusy=false;updateBackupButton();}
}
$("backupConsent").addEventListener("change",updateBackupButton);
$("backupRefresh").addEventListener("click",refreshBackups);
$("backupCreate").addEventListener("click",async()=>{
  if(backupBusy||backupActive||!$("backupConsent").checked)return;
  backupBusy=true;updateBackupButton();
  try{
    await post("/api/backups",{include_credentials:true});backupActive=true;$("backupConsent").checked=false;
    message("Backup solicitado ao worker. Você pode fechar o navegador.");
  }catch(error){message(error.message,true);}
  finally{backupBusy=false;await refreshBackups();}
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
    const categories=await api("/api/categories");categoryLabels=categories;
    for(const id of ["category","textCategory"]) {
      for(const [key,label] of Object.entries(categories)){const opt=document.createElement("option");opt.value=key;opt.textContent=label;$(id).append(opt);}
      $(id).value="other";
    }
    await browse();await Promise.all([refreshHardware(),refreshTokenizers()]);await refreshJobs();await Promise.all([refreshStorage(),refreshResults(),refreshBackups()]);setInterval(refreshJobs,3000);setInterval(refreshBackups,5000);
  }catch(error){message(error.message,true);}
})();
