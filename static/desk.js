(() => {
    const el=id=>document.getElementById(id);
    const desk=el("desk"), body=el("deskBody"), status=el("deskStatus"), form=el("deskForm");
    let mode,ticket,last="",busy=false;
    async function request(url,data){
        const options=data?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)}:{};
        const response=await fetch("/api/"+url,options);
        const result=await response.json();
        if(response.status===401){location.reload();throw new Error("Please sign in.");}
        if(!response.ok)throw new Error(typeof result.detail==="string"?result.detail:"Please check your message.");
        return result;
    }
    function display(data){
        ticket=data;
        el("endDesk").hidden=!data||data.status==="closed";
        status.textContent=!data?"Send a message to join the queue. Only messages sent here go to staff. Replies may take time.":
            "Request #"+data.id+" · "+({waiting:"Waiting for pharmacy staff",connected:"Accepted by pharmacy staff",closed:"Closed. Send another message to start a new request."})[data.status];
        const key=JSON.stringify(data);
        if(last===key)return;
        last=key;
        body.replaceChildren();
        for(const msg of data?.messages||[]){
            const row=document.createElement("p");
            const label=document.createElement("strong");
            label.textContent=msg.staff?"Pharmacy team":"You";
            row.append(label,document.createElement("br"),document.createTextNode(msg.text));
            body.append(row);
        }
        body.scrollTop=body.scrollHeight;
    }
    async function check(){
        if(!sessionStorage.getItem("session_id")||busy||document.hidden)return;
        try{
            const data=await request("support");
            if(busy)return;
            const latest=data?.messages.filter(m=>m.staff).at(-1)?.id;
            if(desk.open&&mode==="support"){
                display(data);
                if(latest)sessionStorage.setItem("lastStaffReply",String(latest));
            }
            el("helpBadge").textContent=latest&&String(latest)!==sessionStorage.getItem("lastStaffReply")?"• New reply":"";
        }catch(e){if(desk.open&&mode==="support")status.textContent=e.message;}
    }
    async function open(next){
        if(!requireSession(()=>open(next)))return;
        mode=next;
        last="";
        body.replaceChildren();
        form.hidden=mode!=="support";
        el("endDesk").hidden=true;
        el("deskTitle").textContent=form.hidden?"My orders":"Pharmacist chat";
        status.textContent="Loading…";
        if(!desk.open)desk.showModal();
        if(!form.hidden)return check();
        try{
            const orders=await request("account/orders");
            if(mode!=="orders")return;
            status.textContent=orders.length?"Recent pickup reservations on your account.":"You have no reservations on this account.";
            for(const item of orders){
                const p=document.createElement("p");
                p.textContent="#"+item.id+" · "+item.name+" "+item.strength+" · "+item.manufacturer+" × "+item.quantity+" · "+item.status;
                if(item.status==="Reserved"){
                    const button=document.createElement("button");
                    button.textContent="Cancel reservation";
                    button.onclick=async()=>{
                        if(!confirm("Cancel reservation #"+item.id+"?"))return;
                        try{await request("account/orders/"+item.id+"/cancel",{});open("orders");window.dispatchEvent(new Event("pharmacy:refresh"));}
                        catch(e){status.textContent=e.message;}
                    };
                    p.append(document.createElement("br"),button);
                }
                body.append(p);
            }
        }catch(e){status.textContent=e.message;}
    }
    async function send(close){
        if(busy)return;
        busy=true;
        try{
            if(close)await request("support/"+ticket.id+"/close",{});
            else{
                const input=el("requestMessage");
                if(!input.value.trim())return;
                display(await request("support",{text:input.value}));
                input.value="";
            }
        }catch(e){status.textContent=e.message;return;}
        finally{busy=false;}
        check();
    }
    form.onsubmit=e=>{e.preventDefault();send(false);};
    el("endDesk").onclick=()=>send(true);
    el("closeDesk").onclick=()=>desk.close();
    el("myOrders").onclick=()=>open("orders");
    el("helpDesk").onclick=()=>open("support");
    setInterval(check,6000);
    window.accountReady.then(check);
})();
