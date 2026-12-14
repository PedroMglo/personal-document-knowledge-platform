let token = "";
let cachedInventory = null;
let searchOffset = 0;
let lastSearch = null;
let domainCatalog = [];
let sessionScopes = new Set();
let viewGeneration = 0;
const $ = id => document.getElementById(id);
const message = text => { $("status").textContent = text; };
const states = {proposed:"Por rever",confirmed:"Confirmado",documentary_confirmed:"Evidência revista",rejected:"Rejeitado",conflict:"Em conflito",outdated:"Desatualizado",pending:"Por verificar",documented:"Documentado",planned:"Previsto no documento",unknown:"Sem evidência suficiente",physically_confirmed:"Verificado no local",active:"Disponível",running:"Em processamento",queued:"A aguardar",succeeded:"Concluído",failed:"Requer atenção",cancelled:"Cancelado",partially_succeeded:"Incompleto",deferred:"A aguardar o documento"};
const can = scope => sessionScopes.has(scope);
const domainName = id => id==="home"?"Casa":id==="personal"?"Documentos pessoais":id.replaceAll("_"," ");
async function api(path, options = {}) {
  let r;
  try{r=await fetch(path, {...options, headers: {Authorization: `Bearer ${token}`, "Content-Type": "application/json"}});}
  catch{throw new Error("Não foi possível contactar a plataforma. Verifica a ligação e tenta novamente.");}
  if (!r.ok) throw new Error(({401:"Liga-te novamente para continuar.",403:"Não tens permissão para esta operação.",422:"Verifica os campos e tenta novamente.",429:"Aguarda um momento antes de tentar novamente.",503:"O serviço está temporariamente indisponível. Tenta novamente mais tarde."})[r.status] || "Não foi possível concluir a operação.");
  try{return await r.json();}catch{throw new Error("A plataforma devolveu uma resposta inesperada. Tenta novamente.");}
}
function node(tag, text) { const el = document.createElement(tag); el.textContent = text; return el; }
function sourceLink(url, label) {
  try {
    const parsed = new URL(url);
    if (!["http:", "https:"].includes(parsed.protocol) || parsed.username || parsed.password) return node("span", label);
    const a = node("a", label); a.href = parsed.href; a.rel = "noreferrer"; return a;
  } catch { return node("span", label); }
}
function details(data) {
  const labels={manufacturer:"Fabricante",model:"Modelo",brand:"Marca",product_reference:"Referência",reference:"Referência",value:"Valor",unit:"Unidade",area:"Área",area_m2:"Área (m²)",material_type:"Material",location:"Local",room:"Divisão",room_label:"Divisão",category:"Categoria",documentary_status:"Estado documental",description:"Descrição",recommendation:"Recomendação",frequency:"Periodicidade",energy_class:"Classe energética",system:"Sistema",equipment:"Equipamento",subject_label:"Assunto",predicate:"Propriedade",name:"Nome",care_instructions:"Conservação",warranty_until:"Garantia até",performed_on:"Data",label:"Descrição"};
  const list=node("dl","");
  for(const [key,value] of Object.entries(data || {})) {
    if(value==null || value==="" || /(^id$|_id$|_key$|^pif_|hash|fingerprint|^source_|^evidence_|^extraction_|^provenance|^confidence|^physical_confirmation|^untrusted_|^verification|^label$)/.test(key)) continue;
    const label=Object.hasOwn(labels,key)?labels[key]:key.replaceAll("_"," ");
    const term=node("dt",label), definition=node("dd","");
    if(typeof value==="object") definition.append(details(Array.isArray(value)?Object.fromEntries(value.map((v,i)=>[String(i+1),v])):value));
    else definition.textContent=Object.hasOwn(states,String(value))?states[value]:(typeof value==="boolean"?(value?"Sim":"Não"):String(value));
    list.append(term,definition);
  }
  return list;
}
function sourceButton(documentId) {
  const button=node("button","Consultar fonte"), domain=$("domain").value, generation=viewGeneration;
  button.type="button";
  button.onclick=async()=>{button.disabled=true;try{
    const data=await api(`/v1/domains/${encodeURIComponent(domain)}/sources/${Number(documentId)}`);
    if(generation!==viewGeneration)return;
    $("pagination").hidden=true;$("results").replaceChildren(node("h2",data.title));
    if(data.source_url)$("results").append(sourceLink(data.source_url,"Abrir original no Paperless"));
    for(const chunk of data.chunks){const card=node("article","");card.append(node("h3",chunk.page?`Página ${chunk.page}`:"Excerto"),node("blockquote",chunk.excerpt));$("results").append(card);}
    message("Fonte consultada com as tuas permissões atuais.");
  }catch(e){message(e.message);}finally{button.disabled=false;}};
  return button;
}
function showAnswer(data) {
  $("results").replaceChildren(node("h2","Resposta às tuas fontes"));
  $("results").append(node("p",states[data.status] || "Por verificar"),node("p",data.answer));
  if(data.citations.length)$("results").append(node("h3","Fontes da resposta"));
  for(const citation of data.citations){const card=node("article","");card.append(node("p",`Documento ${citation.paperless_document_id} · ${citation.page?`página ${citation.page}`:"página por verificar"}`),node("blockquote",citation.quote),sourceButton(citation.paperless_document_id));$("results").append(card);}
}
function showStatus(data) {
  $("results").replaceChildren(node("h2","Estado do conhecimento"));
  for(const [key,label] of [["routes","Documentos"],["pif_runs","Processamento"],["jobs","Tarefas"]]) {
    const card=node("article","");card.append(node("h3",label));
    for(const row of data[key] || [])card.append(node("p",`${domainName(row.domain_id)} · ${states[row.state] || "A verificar"}: ${row.count}`));
    if(!data[key]?.length)card.append(node("p","Sem operações registadas."));
    $("results").append(card);
  }
  for(const check of data.last_checks || [])$("results").append(node("p",`${domainName(check.domain_id)} · última verificação: ${check.last_verified_at?new Date(check.last_verified_at).toLocaleString("pt-PT"):"por realizar"}`));
  if(data.failures?.length)$("results").append(node("p","Existem documentos que requerem atenção. Os resultados incompletos continuam por verificar."));
}
function field(form, label, type="text", required=false) {
  const wrapper=node("label",label), input=document.createElement("input");
  input.type=type; input.required=required; wrapper.append(input); form.append(wrapper); return input;
}
function showInventory(data) {
  cachedInventory=data; $("results").replaceChildren(node("h2","Inventário por divisão"));
  for (const room of data.rooms) {
    const card=node("article",""); card.append(node("h3",room.display_name));
    const assets=data.assets.filter(a=>a.room_id===room.id), finishes=data.finishes.filter(f=>f.room_id===room.id);
    for (const asset of assets) {
      card.append(node("p",`${asset.name} · ${asset.category} · ${[asset.manufacturer,asset.model].filter(Boolean).join(" ")} · ${states[asset.verification_status] || asset.verification_status}`));
      if(asset.warranty_until) card.append(node("p",`Garantia até ${asset.warranty_until}`));
      for(const fact of data.facts.filter(f=>f.entity_id===asset.id)) card.append(node("p",`${fact.predicate}: ${fact.value} (${states[fact.state] || fact.state})`));
    }
    for(const finish of finishes) card.append(node("p",`${finish.location}: ${finish.material_type || "Material por identificar"} ${finish.brand || ""}`));
    if(!assets.length&&!finishes.length) card.append(node("p","Sem registos nesta página."));
    $("results").append(card);
  }
  if(can("write")) {
  const section=node("article","");section.append(node("h3","Adicionar equipamento"));
  const form=document.createElement("form");
  const name=field(form,"Nome","text",true),category=field(form,"Categoria","text",true);
  const manufacturer=field(form,"Fabricante"),model=field(form,"Modelo"),warranty=field(form,"Garantia até","date");
  const room=document.createElement("select");room.setAttribute("aria-label","Divisão");
  for(const r of data.rooms){const option=node("option",r.display_name);option.value=r.id;room.append(option);}
  form.append(room,node("button","Guardar"));
  form.onsubmit=async e=>{e.preventDefault();try{
    await api(`/v1/domains/${$("domain").value}/assets`,{method:"POST",body:JSON.stringify({room_id:room.value,name:name.value,category:category.value,manufacturer:manufacturer.value||null,model:model.value||null,warranty_until:warranty.value||null})});
    showInventory(await api(`/v1/domains/${$("domain").value}/inventory?limit=100`));message("Equipamento guardado.");
  }catch(error){message(error.message);}};
  section.append(form);$("results").append(section);
  }
  $("results").append(node("p","A mostrar até 100 equipamentos e materiais. A informação dos documentos mantém a sua própria revisão."));
}
function show(data) {
  if(data && !Array.isArray(data) && Array.isArray(data.assets)) return showInventory(data);
  $("results").replaceChildren();
  if (!Array.isArray(data)) {
    if(typeof data?.answer==="string")return showAnswer(data);
    if(Array.isArray(data?.routes))return showStatus(data);
    $("results").append(node("p","Não há informação disponível para esta vista."));return;
  }
  for (const row of data) {
    const card = node("article", "");
    if(row.record_type && row.entity_id) {
      card.append(node("h2",row.payload.label || "Informação documental"),details(row.payload),node("blockquote",row.evidence_quote));
      card.append(node("p",`Paperless #${row.paperless_document_id} · página física ${row.physical_page} · ${states[row.human_decision || row.validation_state] || row.validation_state}`));
      card.append(node("p","A revisão confirma a evidência documental. A instalação física exige verificação própria."));
      card.append(sourceButton(row.paperless_document_id));
      for(const [decision,label] of can("review")?[["documentary_confirmed","Validar evidência"],["conflict","Assinalar conflito"],["rejected","Rejeitar"]]:[]) {
        const button=node("button",label);
        button.disabled=decision==="documentary_confirmed" && ["unknown","conflict"].includes(row.documentary_status);
        button.onclick=async()=>{try {
          const fields=row.index_batch_id?["record_type","index_batch_id"]:["record_type","pif_project","pif_pipeline","pif_target","extraction_run_id"];
          const body=Object.fromEntries(fields.map(k=>[k,row[k]]));
          await api(`/v1/domains/${$("domain").value}/documented-entities/${row.entity_id}/review`,{method:"POST",body:JSON.stringify({...body,decision})});
          message(states[decision]);show(await api(`/v1/domains/${$("domain").value}/documented-entities?limit=100`));
        } catch(e){message(e.message);}};
        card.append(button);
      }
      $("results").append(card);continue;
    }
    card.append(node("h2", row.title || (row.entity_kind ? "Proposta de facto" : row.name) || "Intervenção"));
    if(row.excerpt || row.description)card.append(node("p",row.excerpt || row.description));
    else card.append(details(row.proposed_data || row));
    if(row.performed_on) card.append(node("p",`Realizada em ${row.performed_on}`));
    if (row.source_url) {
      card.append(sourceLink(row.source_url,`Paperless #${row.paperless_document_id}`));
      card.append(node("p", `Página: ${row.page ?? "não verificada"} · Fonte verificada; factos sujeitos a revisão.`));
    }
    if (row.proposed_data) {
      card.append(node("p", `Estado: ${states[row.state] || row.state}`), node("blockquote", row.evidence.excerpt || ""));
      card.append(node("p",`Fonte Paperless #${row.evidence.paperless_document_id} · Página ${row.evidence.page ?? "não verificada"}`));
      if(!can("review")){$("results").append(card);continue;}
      const asset=document.createElement("select");asset.setAttribute("aria-label","Equipamento associado");
      const empty=node("option","Escolher equipamento para confirmar");empty.value="";asset.append(empty);
      for(const a of cachedInventory?.assets || []){const option=node("option",a.name);option.value=a.id;asset.append(option);}
      const hasInventory=domainCatalog.find(d=>d.id===$("domain").value)?.capabilities.includes("inventory");
      if(hasInventory)card.append(asset);
      const conflictLabel=node("label","Substituir explicitamente um facto em conflito");
      const conflict=document.createElement("input");conflict.type="checkbox";conflictLabel.prepend(conflict);if(hasInventory)card.append(conflictLabel);
      for (const [decision, label] of [["confirm", "Confirmar"], ["reject", "Rejeitar"]]) {
        const b = node("button", label); b.onclick = async () => {
          try { const r = await api(`/v1/domains/${$("domain").value}/proposals/${row.id}/review`, {method:"POST", body:JSON.stringify({decision, asset_id:asset.value || null,resolve_conflict:conflict.checked,index_batch_id:row.index_batch_id})});
            message(`Proposta: ${states[r.state] || r.state}`); b.disabled=true; }
          catch(e) { message(e.message); }
        }; card.append(b);
      }
    }
    $("results").append(card);
  }
  if (!data.length) $("results").append(node("p", "Sem resultados autorizados."));
}
$("login").onsubmit = async e => { e.preventDefault();const supplied=$("token").value;resetSession();token=supplied;$("token").value="";
  try { const [domains,session]=await Promise.all([api("/v1/domains"),api("/v1/session")]);domainCatalog=domains;sessionScopes=new Set(session.scopes);$("domain").replaceChildren(...domains.map(d=>{const o=node("option",domainName(d.id));o.value=d.id;return o;}));$("workspace").hidden=!domains.length;$("platform").hidden=!can("admin");
    const link=sourceLink(session.paperless_url,"Abrir arquivo de documentos");if(link.tagName==="A"){$("archive").href=link.href;$("archive").hidden=false;}
    updateCapabilities();$("results").replaceChildren(node("h2",domains.length?"O teu conhecimento":"Sem áreas disponíveis"),node("p",domains.length?"Pesquisa os documentos ou escolhe uma das consultas acima.":"Ainda não existem áreas de conhecimento autorizadas para esta conta."));message("Ligado. O token fica apenas na memória desta página."); }
  catch(e) { resetSession();message(e.message); }
};
function resetSession(){token="";sessionScopes=new Set();domainCatalog=[];cachedInventory=null;lastSearch=null;viewGeneration++;$("domain").replaceChildren();$("results").replaceChildren();$("workspace").hidden=true;$("pagination").hidden=true;$("archive").hidden=true;$("archive").removeAttribute("href");}
$("logout").onclick = () => {resetSession();message("Sessão terminada.");};
function updateCapabilities(){
  const capabilities=domainCatalog.find(d=>d.id===$("domain").value)?.capabilities || [];
  for(const action of ["inventory","maintenance","documented","facts"]) $(action).hidden=!capabilities.includes(action==="documented"?"inventory":action);
}
$("domain").onchange=()=>{viewGeneration++;cachedInventory=null;lastSearch=null;$("pagination").hidden=true;$("results").replaceChildren();updateCapabilities();};
async function runSearch(){
  if(!lastSearch)return;
  const generation=viewGeneration;
  try{const rows=await api(`/v1/domains/${$("domain").value}/search`,{method:"POST",body:JSON.stringify({...lastSearch,offset:searchOffset,limit:20})});if(generation!==viewGeneration)return;show(rows);$("pagination").hidden=!rows.length;$("previous").disabled=searchOffset===0;$("next").disabled=rows.length<20 || searchOffset>=1000;message(rows.length?`A mostrar ${searchOffset+1}–${searchOffset+rows.length}, com as tuas permissões atuais.`:"Sem resultados autorizados para esta pesquisa.");}catch(e){message(e.message);}
}
$("search").onsubmit = async e => { e.preventDefault();searchOffset=0;lastSearch={query:$("query").value,mode:$("mode").value};await runSearch();};
$("previous").onclick=async()=>{searchOffset=Math.max(0,searchOffset-20);await runSearch();};
$("next").onclick=async()=>{searchOffset=Math.min(1000,searchOffset+20);await runSearch();};
$("answer").onclick=async()=>{
  if(!$("query").value.trim())return;
  const generation=viewGeneration;$("pagination").hidden=true;$("answer").disabled=true;message("A consultar as fontes com IA local…");
  try{const data=await api(`/v1/domains/${$("domain").value}/answer`,{method:"POST",body:JSON.stringify({question:$("query").value})});if(generation!==viewGeneration)return;show(data);message("Resposta sujeita às fontes e permissões atuais.");}catch(e){message(e.message);}finally{$("answer").disabled=false;}
};
for (const action of ["inventory","maintenance","proposals","documented","facts","platform"]) $(action).onclick = async () => {
  const generation=viewGeneration;$("pagination").hidden=true;
  try {
    if(action==="proposals" && domainCatalog.find(d=>d.id===$("domain").value)?.capabilities.includes("inventory")) cachedInventory=await api(`/v1/domains/${$("domain").value}/inventory?limit=100`);
    const endpoint=action==="documented"?"documented-entities":action;
    const data=await api(action === "platform" ? "/v1/status" : `/v1/domains/${$("domain").value}/${endpoint}?limit=100${action==="facts"?"&state=any":""}`);if(generation!==viewGeneration)return;show(data);
  } catch(e) {message(e.message);}
};
