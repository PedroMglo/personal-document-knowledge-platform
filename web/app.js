let token = "";
let cachedInventory = null;
let searchOffset = 0;
let lastSearch = null;
let domainCatalog = [];
const $ = id => document.getElementById(id);
const message = text => { $("status").textContent = text; };
const states = {proposed:"Proposto",confirmed:"Confirmado",documentary_confirmed:"Evidência documental revista",rejected:"Rejeitado",conflict:"Em conflito",outdated:"Desatualizado",pending:"Por verificar"};
async function api(path, options = {}) {
  const r = await fetch(path, {...options, headers: {Authorization: `Bearer ${token}`, "Content-Type": "application/json"}});
  if (!r.ok) throw new Error(`${r.status}: ${(await r.json()).detail || "Operação recusada"}`);
  return r.json();
}
function node(tag, text) { const el = document.createElement(tag); el.textContent = text; return el; }
function sourceLink(url, label) {
  const parsed = new URL(url);
  if (!["http:", "https:"].includes(parsed.protocol)) return node("span", label);
  const a = node("a", label); a.href = parsed.href; a.rel = "noreferrer"; return a;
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
  $("results").append(node("p","A consulta mostra até 100 equipamentos/materiais; a API oferece paginação para inventários maiores."));
}
function show(data) {
  if(data && !Array.isArray(data) && Array.isArray(data.assets)) return showInventory(data);
  $("results").replaceChildren();
  if (!Array.isArray(data)) { $("results").append(node("pre", JSON.stringify(data, null, 2))); return; }
  for (const row of data) {
    const card = node("article", "");
    if(row.record_type && row.entity_id) {
      card.append(node("h2",row.payload.label),node("p",JSON.stringify(row.payload)),node("blockquote",row.evidence_quote));
      card.append(node("p",`Paperless #${row.paperless_document_id} · página física ${row.physical_page} · ${states[row.human_decision || row.validation_state] || row.validation_state}`));
      card.append(node("p","A revisão confirma a evidência documental. A instalação física exige verificação própria."));
      for(const [decision,label] of [["documentary_confirmed","Validar evidência"],["conflict","Assinalar conflito"],["rejected","Rejeitar"]]) {
        const button=node("button",label);
        button.disabled=decision==="documentary_confirmed" && ["unknown","conflict"].includes(row.documentary_status);
        button.onclick=async()=>{try {
          const body=Object.fromEntries(["record_type","pif_project","pif_pipeline","pif_target","extraction_run_id"].map(k=>[k,row[k]]));
          await api(`/v1/domains/${$("domain").value}/documented-entities/${row.entity_id}/review`,{method:"POST",body:JSON.stringify({...body,decision})});
          message(states[decision]);show(await api(`/v1/domains/${$("domain").value}/documented-entities?limit=100`));
        } catch(e){message(e.message);}};
        card.append(button);
      }
      $("results").append(card);continue;
    }
    card.append(node("h2", row.title || (row.entity_kind ? "Proposta de facto" : row.name) || "Intervenção"));
    card.append(node("p", row.excerpt || row.description || JSON.stringify(row.proposed_data || row)));
    if(row.performed_on) card.append(node("p",`Realizada em ${row.performed_on}`));
    if (row.source_url) {
      card.append(sourceLink(row.source_url,`Paperless #${row.paperless_document_id}`));
      card.append(node("p", `Página: ${row.page ?? "não verificada"} · Fonte verificada; factos sujeitos a revisão.`));
    }
    if (row.proposed_data) {
      card.append(node("p", `Estado: ${states[row.state] || row.state}`), node("blockquote", row.evidence.excerpt || ""));
      card.append(node("p",`Fonte Paperless #${row.evidence.paperless_document_id} · Página ${row.evidence.page ?? "não verificada"}`));
      const asset=document.createElement("select");asset.setAttribute("aria-label","Equipamento associado");
      const empty=node("option","Escolher equipamento para confirmar");empty.value="";asset.append(empty);
      for(const a of cachedInventory?.assets || []){const option=node("option",a.name);option.value=a.id;asset.append(option);}
      const hasInventory=domainCatalog.find(d=>d.id===$("domain").value)?.capabilities.includes("inventory");
      if(hasInventory)card.append(asset);
      const conflictLabel=node("label","Substituir explicitamente um facto em conflito");
      const conflict=document.createElement("input");conflict.type="checkbox";conflictLabel.prepend(conflict);if(hasInventory)card.append(conflictLabel);
      for (const [decision, label] of [["confirm", "Confirmar"], ["reject", "Rejeitar"]]) {
        const b = node("button", label); b.onclick = async () => {
          try { const r = await api(`/v1/domains/${$("domain").value}/proposals/${row.id}/review`, {method:"POST", body:JSON.stringify({decision, asset_id:asset.value || null,resolve_conflict:conflict.checked})});
            message(`Proposta: ${states[r.state] || r.state}`); b.disabled=true; }
          catch(e) { message(e.message); }
        }; card.append(b);
      }
    }
    $("results").append(card);
  }
  if (!data.length) $("results").append(node("p", "Sem resultados autorizados."));
}
$("login").onsubmit = async e => { e.preventDefault(); token = $("token").value; $("token").value = "";
  try { const domains = await api("/v1/domains");domainCatalog=domains; $("domain").replaceChildren(...domains.map(d => {const o=node("option", d.id); o.value=d.id; return o;}));updateCapabilities(); message("Ligado. O token fica apenas na memória desta página."); }
  catch(e) { token=""; message(e.message); }
};
$("logout").onclick = () => { token="";cachedInventory=null;lastSearch=null; $("domain").replaceChildren(); $("results").replaceChildren(); message("Sessão terminada."); };
function updateCapabilities(){
  const capabilities=domainCatalog.find(d=>d.id===$("domain").value)?.capabilities || [];
  for(const action of ["inventory","maintenance","documented","facts"]) $(action).hidden=!capabilities.includes(action==="documented"?"inventory":action);
}
$("domain").onchange=()=>{cachedInventory=null;lastSearch=null;$("results").replaceChildren();updateCapabilities();};
async function runSearch(){
  if(!lastSearch)return;
  try{show(await api(`/v1/domains/${$("domain").value}/search`,{method:"POST",body:JSON.stringify({...lastSearch,offset:searchOffset,limit:20})}));message(`Resultados ${searchOffset+1}–${searchOffset+20}, sujeitos às permissões atuais.`);}catch(e){message(e.message);}
}
$("search").onsubmit = async e => { e.preventDefault();searchOffset=0;lastSearch={query:$("query").value,mode:$("mode").value};await runSearch();};
$("previous").onclick=async()=>{searchOffset=Math.max(0,searchOffset-20);await runSearch();};
$("next").onclick=async()=>{searchOffset=Math.min(1000,searchOffset+20);await runSearch();};
$("answer").onclick=async()=>{
  if(!$("query").value.trim())return;
  $("answer").disabled=true;message("A consultar as fontes com IA local…");
  try{show(await api(`/v1/domains/${$("domain").value}/answer`,{method:"POST",body:JSON.stringify({question:$("query").value})}));message("Resposta sujeita às fontes e permissões atuais.");}catch(e){message(e.message);}finally{$("answer").disabled=false;}
};
for (const action of ["inventory","maintenance","proposals","documented","facts","platform"]) $(action).onclick = async () => {
  try {
    if(action==="proposals" && domainCatalog.find(d=>d.id===$("domain").value)?.capabilities.includes("inventory")) cachedInventory=await api(`/v1/domains/${$("domain").value}/inventory?limit=100`);
    const endpoint=action==="documented"?"documented-entities":action;
    show(await api(action === "platform" ? "/v1/status" : `/v1/domains/${$("domain").value}/${endpoint}?limit=100${action==="facts"?"&state=any":""}`));
  } catch(e) {message(e.message);}
};
