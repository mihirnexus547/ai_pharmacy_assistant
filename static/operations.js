(() => {
    const el=id=>document.getElementById(id);
    const escape=safeText;
    async function api(path,method="GET",body){
        const options={method,cache:"no-store"};
        if(body instanceof FormData)options.body=body;
        else if(body){options.headers={"Content-Type":"application/json"};options.body=JSON.stringify(body);}
        const res=await fetch("/api/admin/"+path,options);
        if(res.status===401){location.replace("/login");throw new Error("Sign in again.");}
        const result=await res.json();
        if(!res.ok)throw new Error(typeof result.detail==="string"?result.detail:"Check the submitted values.");
        return result;
    }

    let forecasts=[];
    function filter(){
        const query=el("forecastQuery").value.trim().toLowerCase();
        const matches=forecasts.filter(m=>(!el("shortOnly").checked||m.shortage>0)&&
            [m.name,m.strength,m.manufacturer,m.id].join(" ").toLowerCase().includes(query));
        el("forecastRows").innerHTML=matches.map(m=>`<tr><td><strong>${escape(m.name)} · ${escape(m.strength)}</strong>
            <small class="d-block">#${m.id} · ${escape(m.manufacturer)}</small></td><td>${m.stock}</td>
            <td>${m.forecast??"—"}</td><td class="${m.shortage?"text-danger fw-bold":""}">${m.shortage??"—"}</td>
            <td>${escape(m.evidence)}<small class="d-block">Newest first · ${m.weekly.join(" / ")}</small></td></tr>`).join("")||'<tr><td colspan="5">No matching products.</td></tr>';
    }
    async function insights(){
        try{
            const data=await api("analytics");
            forecasts=data.forecasts;
            const max=Math.max(1,...data.trend.map(d=>d.units));
            const metrics={"Collected units":data.units,"Reserved":data.orders.Reserved||0,"Cancelled":data.orders.Cancelled||0,
                "Open reviews":data.pending,"Waiting for staff":data.waiting,"Assistant turns":data.turns,
                "Failed turns":data.failures,"Median · ms":data.p50??"—","P95 · ms":data.p95??"—"};
            el("insightStats").innerHTML=`<div class="metric-strip">${Object.entries(metrics).map(([k,v])=>`<div><strong>${v}</strong>${k}</div>`).join("")}</div>
                <p class="mt-3 small">Assistant routes · ${Object.entries(data.routes).map(([k,v])=>escape(k)+" "+v).join(" · ")||"No recorded turns"}</p>
                <h6>Collected units by reservation day</h6>
                <div class="trend">${data.trend.map(d=>`<i title="${d.day} · ${d.units} units" style="height:${100*d.units/max}%"></i>`).join("")}</div>
                <div class="d-flex justify-content-between small"><span>${data.trend[0].day}</span><span>Today · ${data.trend.at(-1).units} units</span></div>`;
            filter();
        }catch(e){el("insightStats").textContent=e.message;}
    }
    el("insights-tab").onclick=el("reloadInsights").onclick=insights;
    el("forecastQuery").oninput=el("shortOnly").onchange=filter;

    async function library(){
        const list=el("libraryRows");
        try{
            const docs=await api("knowledge");
            list.innerHTML=docs.map(d=>`<article class="p-3 mb-2 border rounded-3">
                <button data-key="${escape(d.key)}" class="btn btn-sm btn-outline-danger float-end">Remove</button>
                <strong>${escape(d.name)}</strong><p class="small">${escape(d.source)} · ${new Date(d.updated*1000).toLocaleDateString()}</p>
                <small>${d.sections.includes("INDICATIONS & USES")?(d.semantic?"Hybrid search":"Keyword search only"):"Name lookup only"} · ${d.sections.map(escape).join(" · ")}</small>
                </article>`).join("")||"No uploads yet. Bundled factsheets are available.";
        }catch(e){list.textContent=e.message;}
    }
    el("knowledge-tab").onclick=library;
    el("publishSheet").onsubmit=async e=>{
        e.preventDefault();
        const form=e.target,button=form.querySelector("button"),status=el("libraryStatus");
        button.disabled=true;
        status.textContent="Validating and indexing…";
        try{
            const result=await api("knowledge","POST",new FormData(form));
            form.reset();
            status.textContent=result.name+" is searchable now."+(result.semantic?"":" Embeddings unavailable. Re-upload with Replace to retry.");
            await library();
        }catch(e){status.textContent=e.message;}
        finally{button.disabled=false;}
    };
    el("libraryRows").onclick=async e=>{
        if(!e.target.dataset.key||!confirm("Remove this uploaded factsheet? A bundled version, if present, will become active again."))return;
        try{await api("knowledge/"+encodeURIComponent(e.target.dataset.key),"DELETE");await library();}
        catch(err){el("libraryStatus").textContent=err.message;}
    };

    let loading=false;
    async function refreshQueue(){
        if(loading||document.hidden)return;
        loading=true;
        try{
            const queue=await api("support");
            el("queueCount").textContent=queue.length||"";
            el("inboxStatus").textContent=queue.length?"":"No open requests.";
            const list=el("requests");
            for(const row of [...list.children])if(!queue.some(q=>String(q.id)===row.dataset.id))row.remove();
            for(const q of queue){
                let row=list.querySelector('[data-id="'+q.id+'"]');
                if(!row){
                    row=document.createElement("article");
                    row.className="p-3 border rounded-4 mb-3";
                    row.dataset.id=q.id;
                    row.innerHTML=`<button data-action="close" class="btn btn-sm btn-outline-danger float-end">Close request</button>
                        <h6></h6><div class="thread my-3"></div>
                        <button data-action="accept" class="btn btn-primary">Accept</button>
                        <form><textarea aria-label="Reply to customer" placeholder="Write a private reply" class="form-control mb-2" required maxlength="2000"></textarea><button class="btn btn-primary">Send reply</button></form>`;
                    list.append(row);
                }
                row.querySelector("h6").textContent="Request #"+q.id+" · "+q.status;
                row.querySelector("form").hidden=q.status!=="connected";
                row.querySelector("[data-action=accept]").hidden=q.status!=="waiting";
                const thread=row.querySelector(".thread");
                if(thread.dataset.latest!==String(q.messages.at(-1)?.id)){
                    thread.dataset.latest=q.messages.at(-1)?.id;
                    thread.innerHTML=q.messages.map(m=>`<p><strong>${m.staff?"Staff":"Customer"}</strong> · ${new Date(m.created*1000).toLocaleTimeString()}<br>${escape(m.text)}</p>`).join("");
                    thread.scrollTop=thread.scrollHeight;
                }
            }
        }catch(e){el("inboxStatus").textContent=e.message;}
        finally{loading=false;}
    }
    async function action(row,verb){
        const input=row.querySelector("textarea");
        if(verb==="close"&&!confirm("Close this conversation?"))return;
        try{
            await api("support/"+row.dataset.id+"/"+verb,"POST",verb==="reply"?{text:input.value}:null);
            input.value="";
            await refreshQueue();
        }catch(e){alert(e.message);}
    }
    el("requests").onclick=e=>{if(e.target.dataset.action)action(e.target.closest("article"),e.target.dataset.action);};
    el("requests").onsubmit=e=>{e.preventDefault();action(e.target.closest("article"),"reply");};
    el("inbox-tab").onclick=refreshQueue;
    setInterval(refreshQueue,6000);
    refreshQueue();
})();
