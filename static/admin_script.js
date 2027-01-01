// Admin Portal State
let adminData = {
    medicines: [],
    customers: [],
    orders: [],
    chats: {}
};

// DOM elements
function safeText(value) {
    const el = document.createElement("span");
    el.textContent = value;
    return el.innerHTML.replaceAll("'", "&#39;").replaceAll('"', "&quot;");
}
const medicinesTableBody = document.getElementById("medicinesTableBody");
const customersTableBody = document.getElementById("customersTableBody");
const ordersTableBody = document.getElementById("ordersTableBody");
const sessionList = document.getElementById("sessionList");
const chatViewerHeader = document.getElementById("chatViewerHeader");
const chatViewerMessages = document.getElementById("chatViewerMessages");

// Search Inputs
const medicinesSearch = document.getElementById("medicinesSearch");
const customersSearch = document.getElementById("customersSearch");
const ordersSearch = document.getElementById("ordersSearch");

// Initialize Data Load
async function loadAdminData() {
    try {
        const res = await fetch("/api/admin/data?_=" + new Date().getTime());
        if (res.status === 401) {
            window.location.href = "/login";
            return;
        }
        const data = await res.json();
        if (!res.ok) {
            throw new Error(data.detail || `Failed to load admin data (${res.status})`);
        }
        adminData = data;
        
        renderMedicines(adminData.medicines);
        renderCustomers(adminData.customers);
        renderOrders(adminData.orders);
        renderSessions(adminData.chats);

        const kpiMedicines = document.getElementById("kpiMedicines");
        const kpiLowStock = document.getElementById("kpiLowStock");
        const kpiOrders = document.getElementById("kpiOrders");
        const kpiChats = document.getElementById("kpiChats");
        if (kpiMedicines) kpiMedicines.textContent = adminData.medicines.length;
        if (kpiLowStock) kpiLowStock.textContent = adminData.medicines.filter(m => m.stock <= 10).length;
        if (kpiOrders) kpiOrders.textContent = adminData.orders.length;
        if (kpiChats) kpiChats.textContent = Object.keys(adminData.chats || {}).length;

        // Populate dropdowns in addOrderModal
        const orderCustomerSelect = document.getElementById("orderCustomerSelect");
        const orderMedicineSelect = document.getElementById("orderMedicineSelect");
        if (orderCustomerSelect) {
            orderCustomerSelect.innerHTML = `<option value="" disabled selected>Choose a customer...</option>` + 
                adminData.customers.map(c => `<option value="${c.id}">${safeText(c.name)} (${safeText(c.phone)})</option>`).join("");
        }
        if (orderMedicineSelect) {
            orderMedicineSelect.innerHTML = `<option value="" disabled selected>Choose a medicine...</option>` + 
                adminData.medicines.map(m => `<option value="${m.id}">${safeText(m.name)} (Stock: ${m.stock})</option>`).join("");
        }
    } catch (err) {
        console.error("Failed to load admin data:", err);
    }
}

// ------------------------------------------------------------
// MEDICINES RENDER & FILTER
// ------------------------------------------------------------
function renderMedicines(list) {
    medicinesTableBody.innerHTML = list.map(m => `
        <tr>
            <td><strong>${m.id}</strong></td>
            <td><span class="text-primary fw-bold">${safeText(m.name)}</span></td>
            <td>${safeText(m.generic_name)}</td>
            <td><span class="badge strength">${safeText(m.strength)}</span></td>
            <td>${safeText(m.manufacturer)}</td>
            <td>₹${m.price.toFixed(2)}</td>
            <td>
                <span class="fw-bold ${m.stock > 0 ? 'text-success' : 'text-danger'}">
                    ${m.stock}
                </span>
            </td>
            <td style="text-align: center; white-space: nowrap;">
                <button class="btn btn-outline-primary btn-sm me-1" onclick="openEditMedicine(${m.id})" style="border-radius: 50px; font-weight: 600; padding: 4px 12px; font-size: 13px;">
                    <i class="bi bi-pencil-fill"></i> Edit
                </button>
                <button class="btn btn-outline-danger btn-sm" onclick="confirmDeleteMedicine(${m.id},this.dataset.name)" data-name="${safeText(m.name)}" style="border-radius: 50px; font-weight: 600; padding: 4px 12px; font-size: 13px;">
                    <i class="bi bi-trash-fill"></i> Delete
                </button>
            </td>
        </tr>
    `).join("");
}

medicinesSearch.oninput = () => {
    const val = medicinesSearch.value.toLowerCase();
    const filtered = adminData.medicines.filter(m => 
        m.name.toLowerCase().includes(val) || 
        m.generic_name.toLowerCase().includes(val) || 
        m.manufacturer.toLowerCase().includes(val)
    );
    renderMedicines(filtered);
};

// ------------------------------------------------------------
// CUSTOMERS RENDER & FILTER
// ------------------------------------------------------------
function renderCustomers(list) {
    customersTableBody.innerHTML = list.map(c => `
        <tr>
            <td><strong>${c.id}</strong></td>
            <td><span class="fw-bold">${safeText(c.name)}</span></td>
            <td><i class="bi bi-telephone text-muted me-1"></i> ${safeText(c.phone)}</td>
            <td><span class="text-muted" style="font-size: 13px;">${formatDateTime(c.created_at)}</span></td>
            <td style="text-align: center; white-space: nowrap;">
                <button class="btn btn-outline-primary btn-sm me-1" onclick="openEditCustomer(${c.id})" style="border-radius: 50px; font-weight: 600; padding: 4px 12px; font-size: 13px;">
                    <i class="bi bi-pencil-fill"></i> Edit
                </button>
                <button class="btn btn-outline-danger btn-sm" onclick="confirmDeleteCustomer(${c.id}, this.dataset.name)" data-name="${safeText(c.name)}" style="border-radius: 50px; font-weight: 600; padding: 4px 12px; font-size: 13px;">
                    <i class="bi bi-trash-fill"></i> Delete
                </button>
            </td>
        </tr>
    `).join("");
}

customersSearch.oninput = () => {
    const val = customersSearch.value.toLowerCase();
    const filtered = adminData.customers.filter(c => 
        c.name.toLowerCase().includes(val) || 
        c.phone.toLowerCase().includes(val)
    );
    renderCustomers(filtered);
};

// ------------------------------------------------------------
// RESERVATIONS RENDER & FILTER
// ------------------------------------------------------------
function renderOrders(list) {
    ordersTableBody.innerHTML = list.map(o => `
        <tr>
            <td><strong>${o.id}</strong>${o.basket ? `<small class="d-block">Basket ${o.basket}</small>` : ""}</td>
            <td><span class="fw-bold">${safeText(o.customer_name)}</span></td>
            <td><i class="bi bi-telephone text-muted me-1"></i> ${safeText(o.customer_phone)}</td>
            <td><span class="text-primary fw-bold">${safeText(o.medicine_name)}</span></td>
            <td><span class="badge bg-secondary">${o.quantity}</span></td>
            <td><span class="badge-status ${o.status}">${o.status}</span></td>
            <td><span class="text-muted" style="font-size: 13px;">${formatDateTime(o.reserved_at)}</span></td>
            <td style="text-align: center; white-space: nowrap;">
                <button class="btn btn-outline-primary btn-sm me-1" onclick="openEditOrder(${o.id})" style="border-radius: 50px; font-weight: 600; padding: 4px 12px; font-size: 13px;">
                    <i class="bi bi-pencil-fill"></i> Edit
                </button>
                <button class="btn btn-outline-danger btn-sm" onclick="confirmDeleteOrder(${o.id})" style="border-radius: 50px; font-weight: 600; padding: 4px 12px; font-size: 13px;">
                    <i class="bi bi-trash-fill"></i> Delete
                </button>
            </td>
        </tr>
    `).join("");
}

ordersSearch.oninput = () => {
    const val = ordersSearch.value.toLowerCase();
    const filtered = adminData.orders.filter(o => 
        o.basket?.toLowerCase().includes(val) ||
        o.customer_name.toLowerCase().includes(val) || 
        o.customer_phone.toLowerCase().includes(val) || 
        o.medicine_name.toLowerCase().includes(val) || 
        o.status.toLowerCase().includes(val)
    );
    renderOrders(filtered);
};

// ------------------------------------------------------------
// CONVERSATION SESSIONS RENDER
// ------------------------------------------------------------
function renderSessions(chats) {
    const threadIds = Object.keys(chats);
    if (threadIds.length === 0) {
        sessionList.innerHTML = `<div class="text-muted text-center p-3">No sessions found</div>`;
        return;
    }
    
    sessionList.innerHTML = threadIds.map(tid => `
        <div class="session-item" data-id="${safeText(tid)}" onclick="selectSession(this.dataset.id)">
            <i class="bi bi-person-fill text-muted"></i>
            <span class="text-truncate">${safeText(tid)}</span>
        </div>
    `).join("");
}

let selectedThread;
async function selectSession(threadId) {
    selectedThread=threadId;
    // Set active item class
    document.querySelectorAll(".session-item").forEach(item => {
        item.classList.toggle("active", item.getAttribute("data-id") === threadId);
    });
    
    // Header with Delete Button
    chatViewerHeader.innerHTML = `
        <div class="d-flex align-items-center justify-content-between w-100" style="width: 100%;">
            <div>
                <i class="bi bi-person-fill text-primary"></i> Chat Log: <strong>${safeText(threadId)}</strong>
            </div>
            <button class="btn btn-outline-danger btn-sm" data-id="${safeText(threadId)}" onclick="confirmDeleteChat(this.dataset.id)" style="border-radius: 50px; font-weight: 600; padding: 4px 12px; font-size: 13px;">
                <i class="bi bi-trash-fill"></i> Delete Session
            </button>
        </div>
    `;
    
    // Messages
    chatViewerMessages.textContent="Loading messages…";
    let msgs;
    try{
        const res=await fetch("/api/admin/chats/"+encodeURIComponent(threadId));
        if(!res.ok)throw new Error();
        msgs=await res.json();
        if(selectedThread!==threadId)return;
    }catch{
        if(selectedThread===threadId)chatViewerMessages.textContent="Unable to open conversation.";
        return;
    }
    if (msgs.length === 0) {
        chatViewerMessages.innerHTML = `
            <div class="chat-empty-state">
                <i class="bi bi-chat-dots"></i>
                <p>No messages in this session.</p>
            </div>
        `;
        return;
    }
    
    // Render Dialogue Bubbles
    chatViewerMessages.innerHTML = msgs.map(m => {
        const isUser = m.role === "user";
        
        return `
            <div class="${isUser ? 'user-row' : 'assistant-row'}" style="display: flex; justify-content: ${isUser ? 'flex-end' : 'flex-start'}; margin-bottom: 10px;">
                <div class="message ${isUser ? 'user-message' : 'assistant-message'}" style="max-width: 80%; background: ${isUser ? 'var(--solid)' : 'var(--surface)'}; color: ${isUser ? 'white' : 'var(--ink)'}; padding: 12px 18px; border-radius: 16px; box-shadow: 0 4px 10px rgba(0,0,0,0.03); border: ${isUser ? 'none' : '1px solid rgba(0,0,0,0.05)'}">
                    <h6 style="margin-bottom: 4px; font-size: 11px; font-weight: 700; text-transform: uppercase; color: ${isUser ? 'rgba(255,255,255,0.7)' : 'var(--muted)'};">${isUser ? 'User' : 'Assistant'}</h6>
                    <p style="margin: 0; font-size: 14px; font-weight: 500; line-height: 1.5; white-space: pre-wrap;">${safeText(m.content)}</p>
                </div>
            </div>
        `;
    }).join("");
    
    // Scroll chat window to bottom
    chatViewerMessages.scrollTop = chatViewerMessages.scrollHeight;
}

// ------------------------------------------------------------
// DATE HELPER
// ------------------------------------------------------------
function formatDateTime(isoString) {
    if (!isoString) return "";
    const date = new Date(isoString);
    return date.toLocaleString();
}

// Load data on page entry
loadAdminData();

// Logout Handler
const adminLogoutBtn = document.getElementById("adminLogoutBtn");
if (adminLogoutBtn) {
    adminLogoutBtn.onclick = async () => {
        try {
            const res = await fetch("/api/admin/logout", { method: "POST" });
            if (res.ok) {
                window.location.href = "/login";
            }
        } catch (err) {
            console.error("Logout failed:", err);
        }
    };
}

// Delete Customer Handler
async function confirmDeleteCustomer(id, name) {
    if (confirm(`Are you sure you want to delete customer "${name}"? This will also delete all reservations associated with this customer.`)) {
        try {
            const res = await fetch(`/api/admin/customers/${id}`, {
                method: "DELETE"
            });
            const data = await res.json();
            if (res.ok) {
                alert("Customer deleted successfully.");
                loadAdminData(); // Refresh UI tables
            } else {
                alert("Error deleting customer: " + (data.detail || "Unknown error"));
            }
        } catch (err) {
            console.error("Delete customer error:", err);
            alert("Failed to delete customer.");
        }
    }
}

// Add Customer Form Handler
const addCustomerForm = document.getElementById("addCustomerForm");
const addCustomerError = document.getElementById("addCustomerError");

if (addCustomerForm) {
    addCustomerForm.onsubmit = async (e) => {
        e.preventDefault();
        addCustomerError.classList.add("d-none");
        
        const name = document.getElementById("customerName").value;
        const phone = document.getElementById("customerPhone").value;
        
        try {
            const res = await fetch("/api/admin/customers", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify({ name, phone })
            });
            
            const data = await res.json();
            
            if (res.ok) {
                // Clear and hide modal
                addCustomerForm.reset();
                const modalEl = document.getElementById("addCustomerModal");
                const modal = bootstrap.Modal.getInstance(modalEl);
                if (modal) modal.hide();
                
                alert("Customer added successfully!");
                loadAdminData(); // Refresh UI tables
            } else {
                addCustomerError.textContent = data.detail || "An error occurred.";
                addCustomerError.classList.remove("d-none");
            }
        } catch (err) {
            console.error("Add customer error:", err);
            addCustomerError.textContent = "Failed to add customer. Please try again.";
            addCustomerError.classList.remove("d-none");
        }
    };
}

// Delete Medicine Handler
async function confirmDeleteMedicine(id, name) {
    if (confirm(`Are you sure you want to delete medicine "${name}"? This will also delete all reservations associated with this medicine.`)) {
        try {
            const res = await fetch(`/api/admin/medicines/${id}`, {
                method: "DELETE"
            });
            const data = await res.json();
            if (res.ok) {
                alert("Medicine deleted successfully.");
                loadAdminData(); // Refresh UI tables
            } else {
                alert("Error deleting medicine: " + (data.detail || "Unknown error"));
            }
        } catch (err) {
            console.error("Delete medicine error:", err);
            alert("Failed to delete medicine.");
        }
    }
}

// Delete Reservation (Order) Handler
async function confirmDeleteOrder(id) {
    if (confirm(`Are you sure you want to delete reservation ID ${id}? This will restore the reserved stock.`)) {
        try {
            const res = await fetch(`/api/admin/orders/${id}`, {
                method: "DELETE"
            });
            const data = await res.json();
            if (res.ok) {
                alert("Reservation deleted successfully and stock restored.");
                loadAdminData(); // Refresh UI tables
            } else {
                alert("Error deleting reservation: " + (data.detail || "Unknown error"));
            }
        } catch (err) {
            console.error("Delete reservation error:", err);
            alert("Failed to delete reservation.");
        }
    }
}

// Delete Chat Session Handler
async function confirmDeleteChat(threadId) {
    if (confirm(`Are you sure you want to delete the entire conversation history for session "${threadId}"? This action cannot be undone.`)) {
        try {
            const res = await fetch(`/api/admin/chats/${threadId}`, {
                method: "DELETE"
            });
            const data = await res.json();
            if (res.ok) {
                alert("Conversation log deleted successfully.");
                
                // Clear the chat viewer right panel
                chatViewerHeader.innerHTML = `<i class="bi bi-chat-left-text"></i> Select a conversation log`;
                chatViewerMessages.innerHTML = `
                    <div class="chat-empty-state">
                        <i class="bi bi-chat-square-dots"></i>
                        <h5>No Session Selected</h5>
                        <p>Select a thread ID from the list on the left to review the conversation log history.</p>
                    </div>
                `;
                
                loadAdminData(); // Refresh UI tables
            } else {
                alert("Error deleting conversation log: " + (data.detail || "Unknown error"));
            }
        } catch (err) {
            console.error("Delete chat error:", err);
            alert("Failed to delete conversation log.");
        }
    }
}

// Add Medicine Form Handler
const addMedicineForm = document.getElementById("addMedicineForm");
const addMedicineError = document.getElementById("addMedicineError");

if (addMedicineForm) {
    addMedicineForm.onsubmit = async (e) => {
        e.preventDefault();
        addMedicineError.classList.add("d-none");
        
        const name = document.getElementById("medicineName").value;
        const generic_name = document.getElementById("medicineGenericName").value;
        const strength = document.getElementById("medicineStrength").value;
        const manufacturer = document.getElementById("medicineManufacturer").value;
        const price = parseFloat(document.getElementById("medicinePrice").value);
        const stock = parseInt(document.getElementById("medicineStock").value);
        
        try {
            const res = await fetch("/api/admin/medicines", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify({ name, generic_name, strength, manufacturer, price, stock })
            });
            
            const data = await res.json();
            
            if (res.ok) {
                addMedicineForm.reset();
                const modalEl = document.getElementById("addMedicineModal");
                const modal = bootstrap.Modal.getInstance(modalEl);
                if (modal) modal.hide();
                
                alert("Medicine added successfully!");
                loadAdminData();
            } else {
                addMedicineError.textContent = data.detail || "An error occurred.";
                addMedicineError.classList.remove("d-none");
            }
        } catch (err) {
            console.error("Add medicine error:", err);
            addMedicineError.textContent = "Failed to add medicine.";
            addMedicineError.classList.remove("d-none");
        }
    };
}

// Add Order Form Handler
const addOrderForm = document.getElementById("addOrderForm");
const addOrderError = document.getElementById("addOrderError");

if (addOrderForm) {
    addOrderForm.onsubmit = async (e) => {
        e.preventDefault();
        addOrderError.classList.add("d-none");
        
        const customer_id = parseInt(document.getElementById("orderCustomerSelect").value);
        const medicine_id = parseInt(document.getElementById("orderMedicineSelect").value);
        const quantity = parseInt(document.getElementById("orderQuantity").value);
        
        try {
            const res = await fetch("/api/admin/orders", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify({ customer_id, medicine_id, quantity })
            });
            
            const data = await res.json();
            
            if (res.ok) {
                addOrderForm.reset();
                const modalEl = document.getElementById("addOrderModal");
                const modal = bootstrap.Modal.getInstance(modalEl);
                if (modal) modal.hide();
                
                alert("Reservation created successfully!");
                loadAdminData();
            } else {
                addOrderError.textContent = data.detail || "An error occurred.";
                addOrderError.classList.remove("d-none");
            }
        } catch (err) {
            console.error("Add reservation error:", err);
            addOrderError.textContent = "Failed to create reservation.";
            addOrderError.classList.remove("d-none");
        }
    };
}

// ============================================================
// EDIT Handlers
// ============================================================

// --- CUSTOMER EDIT ---
function openEditCustomer(id) {
    const customer = adminData.customers.find(c => c.id === id);
    if (!customer) return;
    
    document.getElementById("editCustomerId").value = customer.id;
    document.getElementById("editCustomerName").value = customer.name;
    document.getElementById("editCustomerPhone").value = customer.phone;
    document.getElementById("editCustomerError").classList.add("d-none");
    
    const modal = new bootstrap.Modal(document.getElementById("editCustomerModal"));
    modal.show();
}

const editCustomerForm = document.getElementById("editCustomerForm");
if (editCustomerForm) {
    editCustomerForm.onsubmit = async (e) => {
        e.preventDefault();
        const id = document.getElementById("editCustomerId").value;
        const name = document.getElementById("editCustomerName").value;
        const phone = document.getElementById("editCustomerPhone").value;
        const errorEl = document.getElementById("editCustomerError");
        
        try {
            const res = await fetch(`/api/admin/customers/${id}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ name, phone })
            });
            const data = await res.json();
            
            if (res.ok) {
                const modal = bootstrap.Modal.getInstance(document.getElementById("editCustomerModal"));
                if (modal) modal.hide();
                alert("Customer updated successfully!");
                loadAdminData();
            } else {
                errorEl.textContent = data.detail || "Error updating customer.";
                errorEl.classList.remove("d-none");
            }
        } catch (err) {
            errorEl.textContent = "Failed to update customer.";
            errorEl.classList.remove("d-none");
        }
    };
}

// --- MEDICINE EDIT ---
function openEditMedicine(id) {
    const medicine = adminData.medicines.find(m => m.id === id);
    if (!medicine) return;
    
    document.getElementById("editMedicineId").value = medicine.id;
    document.getElementById("editMedicineName").value = medicine.name;
    document.getElementById("editMedicineGenericName").value = medicine.generic_name;
    document.getElementById("editMedicineStrength").value = medicine.strength;
    document.getElementById("editMedicineManufacturer").value = medicine.manufacturer;
    document.getElementById("editMedicinePrice").value = medicine.price;
    document.getElementById("editMedicineStock").value = medicine.stock;
    document.getElementById("editMedicineError").classList.add("d-none");
    
    const modal = new bootstrap.Modal(document.getElementById("editMedicineModal"));
    modal.show();
}

const editMedicineForm = document.getElementById("editMedicineForm");
if (editMedicineForm) {
    editMedicineForm.onsubmit = async (e) => {
        e.preventDefault();
        const id = document.getElementById("editMedicineId").value;
        const name = document.getElementById("editMedicineName").value;
        const generic_name = document.getElementById("editMedicineGenericName").value;
        const strength = document.getElementById("editMedicineStrength").value;
        const manufacturer = document.getElementById("editMedicineManufacturer").value;
        const price = parseFloat(document.getElementById("editMedicinePrice").value);
        const stock = parseInt(document.getElementById("editMedicineStock").value);
        const errorEl = document.getElementById("editMedicineError");
        
        try {
            const res = await fetch(`/api/admin/medicines/${id}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ name, generic_name, strength, manufacturer, price, stock })
            });
            const data = await res.json();
            
            if (res.ok) {
                const modal = bootstrap.Modal.getInstance(document.getElementById("editMedicineModal"));
                if (modal) modal.hide();
                alert("Medicine updated successfully!");
                loadAdminData();
            } else {
                errorEl.textContent = data.detail || "Error updating medicine.";
                errorEl.classList.remove("d-none");
            }
        } catch (err) {
            errorEl.textContent = "Failed to update medicine.";
            errorEl.classList.remove("d-none");
        }
    };
}

// --- ORDER EDIT ---
function openEditOrder(id) {
    const order = adminData.orders.find(o => o.id === id);
    if (!order) return;
    
    document.getElementById("editOrderId").value = order.id;
    document.getElementById("editOrderStatus").value = order.status;
    document.getElementById("editOrderQuantity").value = order.quantity;
    document.getElementById("editOrderError").classList.add("d-none");
    
    const modal = new bootstrap.Modal(document.getElementById("editOrderModal"));
    modal.show();
}

const editOrderForm = document.getElementById("editOrderForm");
if (editOrderForm) {
    editOrderForm.onsubmit = async (e) => {
        e.preventDefault();
        const id = document.getElementById("editOrderId").value;
        const status = document.getElementById("editOrderStatus").value;
        const quantity = parseInt(document.getElementById("editOrderQuantity").value);
        const errorEl = document.getElementById("editOrderError");
        
        try {
            const res = await fetch(`/api/admin/orders/${id}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ status, quantity })
            });
            const data = await res.json();
            
            if (res.ok) {
                const modal = bootstrap.Modal.getInstance(document.getElementById("editOrderModal"));
                if (modal) modal.hide();
                alert("Reservation updated successfully!");
                loadAdminData();
            } else {
                errorEl.textContent = data.detail || "Error updating reservation.";
                errorEl.classList.remove("d-none");
            }
        } catch (err) {
            errorEl.textContent = "Failed to update reservation.";
            errorEl.classList.remove("d-none");
        }
    };
}


async function loadReviews() {
    const list = document.getElementById("reviewList");
    list.textContent = "Loading…";
    try {
        const res = await fetch("/api/admin/prescriptions", {cache:"no-store"});
        if (!res.ok) throw new Error("Sign in with a configured staff account to review photos.");
        const entries = await res.json();
        list.textContent = entries.length ? "" : "No pending photos.";
        for (const entry of entries) {
            const card = document.createElement("article");
            card.className = "card p-3 mb-3";
            card.innerHTML = `<h6>Submission #${entry.id} · ${new Date(entry.created*1000).toLocaleString()}</h6>
                <details><summary>View photo</summary></details>
                <div class="my-3"></div>
                <label>Note to customer<input type="text" maxlength="500" class="form-control my-2"></label>
                <footer><button class="btn btn-primary" disabled value="verified">Verify transcription</button>
                <button class="btn btn-outline-danger" value="rejected">Reject</button></footer>`;
            const details = card.querySelector("details");
            details.ontoggle = () => {
                if (!details.open || details.querySelector("img")) return;
                const photo = new Image();
                photo.alt = "Prescription photo";
                photo.className = "img-fluid";
                photo.onload = () => {card.querySelector("[value=verified]").disabled = false;};
                photo.src = "/api/admin/prescriptions/"+entry.id+"/photo";
                details.append(photo);
            };
            const rows=card.querySelector("div");
            function addEntry(line,hint){
                const row=document.createElement("fieldset");
                row.className="border rounded p-2 mb-2";
                row.innerHTML=`<div class="d-flex gap-2 flex-wrap">
                    <label>Medicine<input name="medicine" maxlength="120" class="form-control"></label>
                    <label>Strength<input name="strength" maxlength="60" class="form-control"></label>
                    <label>Written quantity<input name="quantity" maxlength="40" class="form-control"></label>
                </div><label><input type="checkbox" name="unclear"> Unclear</label>
                <button type="button" class="btn btn-sm btn-link">Remove line</button><small class="d-block"></small>`;
                for(const k of ["medicine","strength","quantity"])row.querySelector('[name='+k+']').value=line[k]||"";
                row.querySelector("[name=unclear]").checked=!!line.unclear;
                row.querySelector("button").onclick=()=>row.remove();
                row.querySelector("small").textContent=hint?"Original reading · "+[...hint.warnings,...hint.variants].join(" · "):"Added by staff";
                rows.append(row);
            }
            const add=document.createElement("button");
            add.className="btn btn-sm btn-outline-primary mb-2";
            add.textContent="Add missing line";
            add.onclick=()=>addEntry({unclear:true});
            rows.after(add);
            entry.lines.forEach((line,i)=>addEntry(line,entry.hints[i]));
            card.querySelectorAll("footer button").forEach(btn=>btn.onclick=async()=>{
                const lines=[...rows.querySelectorAll("fieldset")].map(row=>({
                    medicine:row.querySelector("[name=medicine]").value.trim(),
                    strength:row.querySelector("[name=strength]").value.trim(),
                    quantity:row.querySelector("[name=quantity]").value.trim(),
                    unclear:row.querySelector("[name=unclear]").checked
                }));
                if(btn.value==="verified" && (!lines.length || lines.some(l=>l.unclear||!l.medicine)))return alert("Resolve unclear entries or reject the reading.");
                if (!confirm("Submit this decision and remove the photo?")) return;
                try {
                    const result = await fetch("/api/admin/prescriptions/"+entry.id, {
                        method:"PUT",headers:{"Content-Type":"application/json"},
                        body:JSON.stringify({status:btn.value,note:card.querySelector("label > input[maxlength='500']").value,
                            lines:btn.value==="verified"?lines:null})
                    });
                    if (!result.ok) throw new Error();
                    await loadReviews();
                } catch {alert("Unable to save. Refresh the queue and try again.");}
            });
            list.append(card);
        }
    } catch(error) {list.textContent = error.message;}
}
document.getElementById("reviews-tab").onclick = loadReviews;
document.getElementById("reloadReviews").onclick = loadReviews;
