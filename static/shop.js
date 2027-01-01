(() => {
    const byId = id => document.getElementById(id);
    const dialog = byId("shopDialog"), body = byId("shopBody"), feedback = byId("feedback");
    const banner = byId("alertBanner");
    const titles = {catalog:"Medicines", cart:"Your cart", alerts:"Your alerts", rx:"Prescription review",
        schedule:"Set a refill reminder", receipt:"Reservation confirmed"};
    let purchased = [], state, panel, busy = false, timer, searchId = 0, search = "", currentProduct;
    const escape = value => String(value).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
    const money = paise => (paise/100).toLocaleString("en-IN",{style:"currency",currency:"INR"});
    const when = seconds => new Date(seconds*1000).toLocaleString([], {dateStyle:"medium",timeStyle:"short"});
    const label = m => `<strong>${escape(m.name)} · ${escape(m.strength)}</strong><small>${escape(m.manufacturer)}</small>`;
    const button = (action, text, id="", css="") => `<button type="button" data-act="${action}" data-id="${id}" class="${css}">${text}</button>`;
    const quantity = id => state.cart.lines.find(m=>m.id===id)?.quantity || 0;

    async function api(path="", method="GET", payload) {
        const headers = {};
        if (payload && !(payload instanceof FormData)) {
            headers["Content-Type"] = "application/json";
            payload = JSON.stringify(payload);
        }
        const res = await fetch("/api/shop"+path, {method, headers, body:payload, cache:"no-store"});
        if(res.status===401){sessionStorage.removeItem("session_id");location.reload();throw new Error("Sign in again.");}
        const data = await res.json();
        if (!res.ok) throw new Error(typeof data.detail==="string" ? data.detail : "Please check the entered details and try again.");
        return data;
    }

    function setCartCount(count) {
        const badge = byId("cartCount");
        badge.textContent = count;
        badge.parentElement.setAttribute("aria-label", "Open cart, " + count + (count === 1 ? " item" : " items"));
    }

    let refreshId = 0;
    async function refresh() {
        if (!sessionStorage.getItem("session_id")) return;
        const seq = ++refreshId;
        const profile = SESSION_ID;
        const next = await api();
        if (SESSION_ID !== profile || seq !== refreshId) return;
        state = next;
        setCartCount(state.cart.lines.length);
        const count = state.alerts.filter(a=>a.unread).length;
        byId("unread").textContent = count || "";
        banner.hidden = !count;
        banner.textContent = count ? "You have new pharmacy alerts. View alerts →" : "";
    }

    function report(err) {
        feedback.textContent = err.message || "Please try again.";
    }

    async function results() {
        const seq = ++searchId;
        const list = await api("/catalog?q="+encodeURIComponent(search));
        if (seq !== searchId || panel !== "catalog") return;
        byId("results").innerHTML = list.map(m=>{
            const qty = quantity(m.id);
            const add = m.stock > 0 ?
                (qty >= m.stock ? button("cart","In cart",m.id) : button("add",qty ? `Add · ${qty} in cart` : "Add", m.id,"primary"))
                : button("watch","Notify me",m.id,"primary");
            const stockBadge = m.stock === 0
                ? '<span class="stock-pill stock-out">Out of stock</span>'
                : m.stock <= 10
                    ? `<span class="stock-pill stock-low">${m.stock} left</span>`
                    : `<span class="stock-pill stock-in">${m.stock} in stock</span>`;
            return `<div class="shop-row"><div>${label(m)}${money(m.paise)} per unit ${stockBadge}</div>
                <div class="shop-actions">${button("schedule","Remind me",m.id)}${add}</div></div>`;
        }).join("") || "<p>No matching product. Try the brand or generic name.</p>";
        if (list.length===100) byId("results").insertAdjacentHTML("beforeend","<p>Showing the first 100 matches. Search to narrow results.</p>");
    }

    function catalog() {
        body.innerHTML = `<input type="search" id="findMedicine" placeholder="Search brand, strength or manufacturer" aria-label="Search medicines">
            <div class="shop-line"><small>Choose a product to add or track.</small>${button("cart","Cart ("+state.cart.lines.length+")")}</div>
            <div id="results" aria-live="polite">Loading…</div>`;
        byId("findMedicine").value = search;
        byId("findMedicine").oninput = e=>{
            search = e.target.value;
            clearTimeout(timer);
            timer = setTimeout(()=>results().catch(report),200);
        };
        results().catch(report);
    }

    function cart() {
        const {lines,total} = state.cart;
        if (!lines.length) {
            const receipt = state.receipt;
            const previous = receipt ? '<div class="notice">Latest reservation · ' +
                receipt.orders.map(o => '#' + o.id + ' ' + escape(o.status)).join(' · ') + '</div>' : '';
            body.innerHTML = previous + "<p>Your cart is empty.</p>"+button("catalog","Browse medicines","","primary");
            return;
        }
        body.innerHTML = lines.map(m=>`<div class="shop-row"><div>${label(m)}${money(m.paise)} each · ${m.stock} available</div>
            <div class="shop-actions">
            ${button("minus","−",m.id)}<input type="number" aria-label="Quantity of ${escape(m.name)}" data-qty="${m.id}" value="${m.quantity}" min="1" max="${m.stock}">
            ${button("add","+",m.id)}${button("remove","Remove",m.id,"danger")}</div>
            <strong>${money(m.paise*m.quantity)}</strong></div>`).join("")+
            `<div class="shop-line">${button("catalog","Add another item")}<span class="money">Total ${money(total)}</span></div>
            <form id="checkout"><label>Name<input name="name" maxlength="100" autocomplete="name" required></label>
            ${state.verified_mobile?`<p>Verified mobile · ${escape(state.verified_mobile)}</p>`:
                '<label>Mobile number<input type="tel" name="phone" placeholder="10-digit Indian number" maxlength="25" autocomplete="tel" required></label>'}
            <p>Review the exact strengths and quantities. Pickup is subject to pharmacist checks. No payment is taken here.</p>
            <button class="primary wide" ${lines.some(m=>m.quantity>m.stock)?"disabled":""}>Confirm reservation · ${money(total)}</button></form>`;
    }

    function schedule() {
        const tomorrow = new Date(Date.now()+86400000);
        tomorrow.setHours(9,0,0,0);
        const local = new Date(tomorrow.getTime()-tomorrow.getTimezoneOffset()*60000).toISOString().slice(0,16);
        body.innerHTML = `${label(currentProduct)}
            <form id="schedule"><label>First reminder (local time)<input name="first" type="datetime-local" required value="${local}"></label>
            <label>Repeat every (days)<input name="interval" type="number" min="0" max="365" required value="30"></label>
            <p>Enter 0 for a one-time reminder. Saving replaces any existing refill schedule for this product. Reminders never place an order.</p>
            <button class="primary wide">Save reminder</button></form>`;
    }

    function alerts() {
        const canPush = state.push_key && "serviceWorker" in navigator && "PushManager" in window;
        body.innerHTML = `<p>Alerts appear here on this browser under your session name. Use Medicines to schedule a refill or follow an unavailable product.</p>
            <div class="shop-line">${button("catalog","Browse medicines")}
            ${canPush ? button("push",state.subscribed?"Turn off push":"Enable browser push") : ""}
            ${state.alerts.some(a=>a.unread)?button("seen","Mark all read"):""}</div>`+
            state.alerts.map(a=>{
                const refill = a.kind==="refill";
                const fired = a.fired_at ? `<div class="notice">${refill?"Refill reminder":"Back in stock"} · ${when(a.fired_at)}${a.unread?" · New":""}</div>`:"";
                const next = !a.next_due ? "Completed" : refill ?
                    "Next reminder "+when(a.next_due)+(a.interval_days ? " · Every "+a.interval_days+" days" : " · Once") :
                    "Waiting for stock";
                return `<div class="shop-row"><div>${label(a.product)}${fired}<small>${next}</small>
                    ${a.product.stock} available now</div><div class="shop-actions">
                    ${a.product.stock>0 ? button("add","Add",a.product.id):""}
                    ${refill ? button("schedule","Edit",a.product.id):""}
                    ${button("stop",a.next_due?"Cancel":"Dismiss",a.id,"danger")}</div></div>`;
            }).join("");
    }

    function rx() {
        body.innerHTML = (state.photos ?
            `<form id="upload"><p>Upload a clear photo of the medicine list. Cover personal details first. JPEG, PNG or WebP, up to 5 MB and 16 megapixels.</p>
            <input name="photo" type="file" aria-label="Prescription photo" accept="image/jpeg,image/png,image/webp" required>
            <label><input name="consent" type="checkbox" required>I consent to sending this image to Google Gemini for transcription and pharmacy staff for review.</label>
            <p>The pharmacy removes its image after review. Pending photos and results expire after seven days. You can delete your submission sooner. No automatic orders.</p>
            <button class="primary wide">Read and submit for review</button></form>` :
            '<p class="notice">Photo review is currently unavailable. Please contact the pharmacy.</p>')+
            `<div class="shop-line"><strong>Recent submissions</strong>${button("rx","Refresh")}</div>`+
            state.reviews.map(r=>`<section class="shop-row"><div><strong>#${r.id} · ${escape(r.status)}</strong>
            <p>${r.status==="verified"?"Transcription checked by pharmacy staff.":"Unverified transcription. Do not use it for treatment."}</p>
            ${r.lines.map(l=>`<p>${escape(l.medicine)} ${escape(l.strength)} ${l.quantity?" · Qty "+escape(l.quantity):""} ${l.unclear?" · Unclear":""}</p>`).join("")}
            ${r.note?`<p>Pharmacy note · ${escape(r.note)}</p>`:""}</div>
            <div class="shop-actions">${r.status==="verified"?button("catalog","Browse medicines"):""}${button("deleteRx","Delete",r.id,"danger")}</div></section>`).join("");
    }

    function show(next) {
        panel = next;
        feedback.textContent = "";
        byId("panelTitle").textContent = titles[next];
        document.querySelectorAll("#shopTabs [data-tab]").forEach(btn => {
            btn.classList.toggle("active", btn.dataset.tab === next);
            btn.setAttribute("aria-pressed", String(btn.dataset.tab === next));
        });
        ({catalog,cart,alerts,rx,schedule})[next]?.();
        if (!dialog.open) dialog.showModal();
        body.scrollTop=0;
    }

    async function push() {
        if (state.subscribed) return api("/device","DELETE");
        if (await Notification.requestPermission()!=="granted") throw new Error("Browser notifications are blocked. In-app alerts stay active.");
        await navigator.serviceWorker.register("/pharmacy-worker.js");
        const reg = await navigator.serviceWorker.ready;
        const sub = await reg.pushManager.getSubscription() || await reg.pushManager.subscribe({
            userVisibleOnly:true, applicationServerKey:state.push_key
        });
        await api("/device","PUT",sub.toJSON());
    }

    async function act(action,id,form) {
        if (busy) return;
        busy=true;
        feedback.textContent="";
        body.inert=true;
        try {
            let next=panel, msg="";
            if (["cart","catalog","rx","alerts"].includes(action)) next=action;
            else if (action==="schedule" && !form) {
                currentProduct = purchased.find(m=>m.id===id) || state.alerts.find(a=>a.product.id===id)?.product ||
                    (await api("/catalog?q="+encodeURIComponent(search))).find(m=>m.id===id);
                if (!currentProduct) throw new Error("Please search for this medicine again.");
                next="schedule";
            } else if (["add","minus","remove","qty"].includes(action)) {
                const qty = action==="qty"?Number(form.value):action==="remove"?0:quantity(id)+(action==="add"?1:-1);
                if (action==="qty" && (!Number.isInteger(qty)||qty<1)) throw new Error("Enter a whole number above zero.");
                await api("/cart/"+id,"PUT",{quantity:qty});
                if (panel!=="cart") msg="Cart updated.";
            } else if (action==="checkout") {
                const {lines,version} = state.cart;
                const order = await api("/checkout","POST",{...Object.fromEntries(new FormData(form)),version,
                    prices:Object.fromEntries(lines.map(m=>[m.id,m.paise])),confirmed:true});
                next="receipt";
                purchased = lines;
                body.innerHTML=`<div class="notice">Basket ${escape(order.reference)}</div><p>Save these order IDs for pickup or cancellations.</p>`+
                    lines.sort((a,b)=>a.id-b.id).map((m,i)=>`<div class="shop-row"><div>${label(m)}${m.quantity} units · Order #${order.orders[i]}</div>${button("schedule","Set reminder",m.id)}</div>`).join("")+
                    '<p>Total '+money(state.cart.total)+'</p>';
                show("receipt");
                currentProduct = null;
                search="";
                await refresh();
                return;
            } else if (action==="watch" || action==="schedule") {
                const data = action==="watch" ? {medicine_id:id,kind:"restock"} :
                    {medicine_id:currentProduct.id,kind:"refill",first:new Date(form.elements.first.value).toISOString(),
                    interval_days:Number(form.elements.interval.value)};
                await api("/alerts","POST",data);
                next="alerts";
                msg=action==="watch"?"We’ll let you know when this product returns.":"Refill reminder saved.";
            } else if (action==="stop") await api("/alerts/"+id,"DELETE");
            else if (action==="seen") await api("/seen","POST");
            else if (action==="push") await push();
            else if (action==="deleteRx") await api("/prescriptions/"+id,"DELETE");
            else if (action==="upload") {
                if (form.elements.photo.files[0].size>5*1024*1024) throw new Error("Choose a photo up to 5 MB.");
                feedback.textContent="Reading your prescription…";
                await api("/prescriptions","POST",new FormData(form));
                msg="Submitted for pharmacist review.";
            }
            await refresh();
            show(next);
            feedback.textContent=msg;
        } catch(err) {
            if (panel==="cart") {
                try {await refresh(); cart();} catch {}
            }
            report(err);
        } finally {
            body.inert=false;
            busy=false;
        }
    }

    function openPanel(name) {
        if (busy || !requireSession(() => openPanel(name))) return;
        byId("panelTitle").textContent=titles[name];
        feedback.textContent="";
        body.textContent="Loading…";
        dialog.showModal();
        refresh().then(()=>{ if (dialog.open && state) show(name); }).catch(report);
    }
    document.querySelectorAll("[data-panel]").forEach(btn=>btn.onclick=()=>openPanel(btn.dataset.panel));
    document.querySelectorAll("#shopTabs [data-tab]").forEach(btn=>btn.onclick=()=>{
        if (busy || !state) return;
        show(btn.dataset.tab);
    });
    byId("closeShop").onclick=()=>{if (!busy) dialog.close();};
    dialog.oncancel=e=>{if(busy)e.preventDefault();};
    body.onclick=e=>{
        const btn=e.target.closest("[data-act]");
        if (btn) act(btn.dataset.act,Number(btn.dataset.id));
    };
    body.onchange=e=>{if(e.target.dataset.qty)act("qty",Number(e.target.dataset.qty),e.target);};
    body.onsubmit=e=>{e.preventDefault();act(e.target.id,null,e.target);};
    banner.onclick=()=>openPanel("alerts");
    function update() {
        if (!busy && !dialog.open) refresh().catch(()=>{
            byId("cartCount").textContent = "–";
            byId("cartCount").parentElement.setAttribute("aria-label", "Open cart");
        });
    }
    window.addEventListener("pharmacy:refresh",update);
    window.addEventListener("pharmacy:logout",()=>{
        ++refreshId;
        state=null; purchased=[]; banner.hidden=true; byId("unread").textContent=""; setCartCount(0);
        search=""; body.replaceChildren(); dialog.close();
    });
    setInterval(()=>{if(!document.hidden && !busy && (!dialog.open || panel==="alerts")){
        refresh().then(()=>{if(dialog.open && panel==="alerts" && !busy)alerts();}).catch(()=>{});
    }},30000);
    window.addEventListener("focus",update);
    window.accountReady.then(()=>{
    const requestedPanel = location.hash.slice(1);
    if (["catalog", "rx", "alerts", "cart"].includes(requestedPanel)) {
        history.replaceState(null, "", location.pathname + location.search);
        openPanel(requestedPanel);
    } else {
        update();
    }
    });
})();
