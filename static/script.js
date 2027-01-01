/* ============================================================
   AI Pharmacy Assistant
   script.js
   Upgraded Premium Version
============================================================ */

// DOM Elements
const startBtn = document.getElementById("startBtn");
const stopBtn = document.getElementById("stopBtn");
const clearBtn = document.getElementById("clearBtn");
const chatContainer = document.getElementById("chatContainer");
const thinkingIndicator = document.getElementById("thinkingIndicator");
const connectionStatus = document.getElementById("connectionStatus");
const voiceStatus = document.getElementById("voiceStatus");
const waveform = document.getElementById("waveform");
const audioPlayer = document.getElementById("audioPlayer");
const textInput = document.getElementById("textInput");
const sendBtn = document.getElementById("sendBtn");
const voiceStrip = document.querySelector(".voice-strip");
const language = document.getElementById("language");
const requestedLanguage = new URLSearchParams(location.search).get("lang");
if (requestedLanguage && Array.from(language.options).some(option => option.value === requestedLanguage)) {
    language.value = requestedLanguage;
    localStorage.setItem("pharm_language", requestedLanguage);
    history.replaceState(null, "", location.pathname + location.hash);
} else {
    language.value = localStorage.getItem("pharm_language") || "auto";
}
language.onchange = async () => {
    localStorage.setItem("pharm_language", language.value);
    if (socket && socket.readyState < 2) {
        await stopVoiceChat();
        startVoiceChat();
    }
    if (!document.body.classList.contains("in-chat")) welcomeMessage();
};
const logoutBtn = document.getElementById("logoutBtn");


// Web Audio & WebSocket Globals
let socket = null;
let audioContext = null;
let processor = null;
let source = null;
let mediaStream = null;

// Audio Visualizer Globals
let visualizerId = null;
let micAnalyser = null;
let assistantAnalyser = null;
let currentAnalyser = null;
let playbackContext = null;
const waveformSpans = document.querySelectorAll("#waveform span");

// Conversation State
let SESSION_ID = "default";
let lastTranscript = "";
const compactScreen = window.matchMedia("(max-width: 650px)");
function updatePlaceholder() {
    textInput.placeholder = compactScreen.matches ? "Ask PharmAssist…" : "Ask about medicines, stock, or reservations...";
}
compactScreen.addEventListener("change", updatePlaceholder);
updatePlaceholder();

// Dynamic WebSocket URL
function getWebSocketUrl() {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${protocol}//${window.location.host}/ws/audio?language=${language.value}`;
}


/* ============================================================
    TIME HELPERS
============================================================ */
function currentTime() {
    return new Date().toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit"
    });
}

/* ============================================================
    AUTO SCROLL
============================================================ */
function scrollBottom() {
    chatContainer.scrollTo({
        top: chatContainer.scrollHeight,
        behavior: "smooth"
    });
}

/* ============================================================
    UI STATUS & BADGES
============================================================ */
function setStatus(text) {
    voiceStatus.textContent = text;
    voiceStrip.hidden = !text;
}

function setConnection(text, colorClass) {
    connectionStatus.className = `status-badge ${colorClass}`;
    let dotColor = "var(--muted)";
    if (colorClass === "connected" || colorClass === "listening") dotColor = "var(--success)";
    else if (colorClass === "speaking") dotColor = "var(--primary)";
    else if (colorClass === "thinking-state") dotColor = "#f59e0b"; // amber/warning
    else if (colorClass === "disconnected") dotColor = "var(--danger)";
    
    connectionStatus.innerHTML = `
        <span class="dot" style="background-color: ${dotColor}"></span>
    `;
    connectionStatus.append(document.createTextNode(text));
}

/* ============================================================
    THINKING INDICATOR
============================================================ */
function showThinking() {
    thinkingIndicator.classList.add("show");
    clearBtn.disabled = true;
    scrollBottom();
}

function hideThinking() {
    thinkingIndicator.classList.remove("show");
    clearBtn.disabled = false;
}

/* ============================================================
    CHAT BUBBLES
============================================================ */
function addAssistantMessage(text) {
    const wrapper = document.createElement("div");
    wrapper.className = "assistant-row";
    wrapper.innerHTML = `
        <div class="avatar assistant-avatar" aria-hidden="true"></div>
        <div>
            <div class="message-head">PharmAssist <span class="time">${currentTime()}</span>
                <button class="msg-copy-btn" title="Copy message" aria-label="Copy message">
                    <svg><use href="#copy"/></svg>
                </button>
            </div>
            <div class="message assistant-message"><p dir="auto"></p></div>
        </div>`;
    wrapper.querySelector("p").textContent = text;
    if (text.includes("Confirm reservation") || text.includes("Medicines")) {
        const review = document.createElement("button");
        review.type = "button";
        review.className = "chat-review";
        const cart = text.includes("Confirm reservation");
        const labels = {
            gu:["કાર્ટ જુઓ", "દવાઓ જુઓ"], hi:["कार्ट देखें", "दवाएँ देखें"],
            mr:["कार्ट पहा", "औषधे पहा"], hinglish:["Cart dekhein", "Dawa dekhein"]
        };
        review.textContent = (labels[language.value] || ["Review cart", "Browse medicines"])[cart ? 0 : 1];
        review.onclick = () => document.querySelector(cart ? '[data-panel="cart"]' : '[data-panel="catalog"]').click();
        wrapper.querySelector(".assistant-message").appendChild(review);
    }
    if (/pharmacist chat/i.test(text)) {
        const help = document.createElement("button");
        help.className="chat-review";
        help.textContent="Open pharmacist chat";
        help.onclick=()=>document.getElementById("helpDesk").click();
        wrapper.querySelector(".assistant-message").append(help);
    }
    const copyBtn = wrapper.querySelector(".msg-copy-btn");
    copyBtn.onclick = async () => {
        try {
            await navigator.clipboard.writeText(text);
            copyBtn.innerHTML = '<svg><use href="#tick"/></svg>';
            setTimeout(() => {
                copyBtn.innerHTML = '<svg><use href="#copy"/></svg>';
            }, 1400);
        } catch (err) {
            console.error("Copy failed:", err);
        }
    };
    chatContainer.appendChild(wrapper);
    scrollBottom();
}

function addUserMessage(text) {
    const wrapper = document.createElement("div");
    wrapper.className = "user-row";
    document.body.classList.add("in-chat");
    wrapper.innerHTML = `
        <div>
            <div class="message-head"><span class="time">${currentTime()}</span> You</div>
            <div class="message user-message"><p dir="auto"></p></div>
        </div>
        <div class="avatar user-avatar" aria-hidden="true"></div>`;
    wrapper.querySelector(".user-avatar").textContent = firstInitial(SESSION_ID);
    wrapper.querySelector("p").textContent = text;
    chatContainer.appendChild(wrapper);
    scrollBottom();
}

/* ============================================================
    WELCOME MESSAGE
============================================================ */
function welcomeMessage() {
    document.body.classList.remove("in-chat");
    chatContainer.replaceChildren();
    const greeting = {
        auto: "Hi! I’m PharmAssist. You can type or speak in English, Hindi, Gujarati, Marathi or Hinglish.",
        en: "Hello! Ask me about medicines, stock, prices or reservations.",
        hi: "नमस्ते! आप दवाओं की उपलब्धता, कीमत और बुकिंग के बारे में पूछ सकते हैं।",
        gu: "નમસ્તે! તમે દવાઓની ઉપલબ્ધતા, કિંમત અને બુકિંગ વિશે પૂછી શકો છો.",
        mr: "नमस्कार! तुम्ही औषधांची उपलब्धता, किंमत आणि आरक्षण याबद्दल विचारू शकता.",
        hinglish: "Namaste! Aap medicines ki availability, price aur booking ke baare mein pooch sakte hain."
    };
    addAssistantMessage(greeting[language.value]);
    window.dispatchEvent(new Event("pharmacy:refresh"));
}

/* ============================================================
    CLEAR CHAT
============================================================ */
const clearAction = async () => {
    if (sessionStorage.getItem("session_id")) {
        if (!confirm("Delete assistant conversation memory from this account? Your orders and pharmacist messages will remain.")) return;
        if(socket)stopVoiceChat();
        try {
            if(!(await fetch("/api/account/memory",{method:"DELETE"})).ok)throw new Error();
        } catch {return alert("Unable to delete chat history. Try signing in again.");}
    }
    welcomeMessage();
};

clearBtn.onclick = clearAction;


/* ============================================================
    AUDIO VISUALIZATION (REAL-TIME)
============================================================ */
function startVisualizer() {
    if (visualizerId) cancelAnimationFrame(visualizerId);

    const bufferLength = currentAnalyser ? currentAnalyser.frequencyBinCount : 0;
    const dataArray = new Uint8Array(bufferLength);

    function draw() {
        if (!currentAnalyser) {
            resetWaveformHeights();
            return;
        }
        visualizerId = requestAnimationFrame(draw);
        currentAnalyser.getByteFrequencyData(dataArray);

        for (let i = 0; i < waveformSpans.length; i++) {
            const dataIndex = Math.floor((i / waveformSpans.length) * bufferLength);
            const value = dataArray[dataIndex] || 0;
            const percent = value / 255;
            const height = Math.max(6, percent * 38);
            waveformSpans[i].style.height = `${height}px`;
        }
    }
    draw();
}

function stopVisualizer() {
    if (visualizerId) {
        cancelAnimationFrame(visualizerId);
        visualizerId = null;
    }
    resetWaveformHeights();
}

function resetWaveformHeights() {
    waveformSpans.forEach(span => {
        span.style.height = "6px";
    });
}

function setupAssistantAnalyser() {
    if (playbackContext) {
        playbackContext.resume();
        return;
    }
    try {
        playbackContext = new AudioContext();
        const sourceNode = playbackContext.createMediaElementSource(audioPlayer);
        assistantAnalyser = playbackContext.createAnalyser();
        assistantAnalyser.fftSize = 32;
        sourceNode.connect(assistantAnalyser);
        assistantAnalyser.connect(playbackContext.destination);
    } catch (e) {
        console.error("Error setting up assistant analyser:", e);
    }
}

/* ============================================================
    AUDIO PLAYER EVENT HANDLERS
============================================================ */
audioPlayer.onplay = () => {
    setStatus("Speaking");
    setConnection("Speaking", "speaking");
    waveform.style.opacity = "1";
    
    // Switch visualizer to assistant audio
    if (assistantAnalyser) {
        currentAnalyser = assistantAnalyser;
        startVisualizer();
    }
};

audioPlayer.onended = () => {
    setStatus("Listening");
    setConnection("Listening", "listening");
    waveform.style.opacity = "0.7";
    
    // Revert visualizer to microphone audio
    if (micAnalyser) {
        currentAnalyser = micAnalyser;
        startVisualizer();
    } else {
        stopVisualizer();
    }
};

/* ============================================================
    BARGE-IN / INTERRUPT SPEECH
============================================================ */
function interruptAssistantSpeech() {
    if (!audioPlayer.paused) {
        audioPlayer.pause();
        audioPlayer.currentTime = 0;
        
        // Revert UI to listening state
        setStatus("Listening");
        setConnection("Listening", "listening");
        waveform.style.opacity = "0.7";
        
        if (micAnalyser) {
            currentAnalyser = micAnalyser;
            startVisualizer();
        } else {
            stopVisualizer();
        }
        console.log("Barge-in: Assistant speech interrupted.");
    }
}


/* ============================================================
    WEBSOCKET (VOICE CHAT)
============================================================ */
async function startVoiceChat() {
    if (!requireSession(startVoiceChat)) return;
    document.body.classList.add("in-chat");
    if (socket && socket.readyState < 2) return;
    startBtn.disabled = true;
    stopBtn.disabled = false;
    setStatus("Connecting...");
    setConnection("Connecting...", "thinking-state");

    const wsUrl = getWebSocketUrl();
    const active = socket = new WebSocket(wsUrl);
    socket.binaryType = "arraybuffer";

    socket.onopen = async () => {
        try {
            const mic = await navigator.mediaDevices.getUserMedia({
                audio: true
            });

            if (socket !== active) {
                mic.getTracks().forEach(track => track.stop());
                return;
            }
            mediaStream = mic;
            audioContext = new AudioContext({
                sampleRate: 16000
            });

            await audioContext.audioWorklet.addModule("/static/processor.js");

            if (socket !== active) return;
            // Setup Assistant Analyser for TTS response visualization
            setupAssistantAnalyser();

            source = audioContext.createMediaStreamSource(mediaStream);
            
            // Setup Mic Analyser for user voice visualization
            micAnalyser = audioContext.createAnalyser();
            micAnalyser.fftSize = 32;
            source.connect(micAnalyser);

            processor = new AudioWorkletNode(audioContext, "pcm-processor");

            processor.port.onmessage = (event) => {
                if (socket && socket.readyState === WebSocket.OPEN) {
                    socket.send(event.data);
                }
            };

            source.connect(processor);
            processor.connect(audioContext.destination);

            // State changes
            startBtn.disabled = true;
            stopBtn.disabled = false;
            
            setStatus("Listening");
            setConnection("Listening", "listening");
            waveform.style.opacity = "0.7";

            // Run visualizer pointing to microphone input
            currentAnalyser = micAnalyser;
            startVisualizer();

        } catch (err) {
            if (socket !== active) return;
            console.error("Microphone or AudioContext Error:", err);
            await stopVoiceChat();
            setStatus("Microphone unavailable. Check browser permissions or use text.");
        }
    };

    socket.onmessage = async (event) => {
        if (socket !== active) return;
        // String messages = Transcription and Assistant response texts
        if (typeof event.data === "string") {
            const message = JSON.parse(event.data);

            if (message.type === "transcript") {
                if (message.text && message.text.trim()) {
                    interruptAssistantSpeech();
                }
                lastTranscript = message.text;
                setStatus(`You: "${message.text}..."`);
            }


            if (message.type === "assistant") {
                // Post user text and assistant text to bubbles
                if (message.transcript || lastTranscript) {
                    addUserMessage(message.transcript || lastTranscript);
                    lastTranscript = "";
                }
                addAssistantMessage(message.text);
                window.dispatchEvent(new Event("pharmacy:refresh"));
            }
            return;
        }

        // Binary messages = Audio response (MP3 bytes)
        console.log("Received audio chunk:", event.data.byteLength, "bytes");
        const blob = new Blob([event.data], { type: "audio/mpeg" });
        const url = URL.createObjectURL(blob);
        if (audioPlayer.src) URL.revokeObjectURL(audioPlayer.src);
        audioPlayer.src = url;
        try {
            await audioPlayer.play();
        } catch (err) {
            console.error("Audio playback error:", err);
        }
    };

    socket.onerror = (err) => {
        if (active !== socket) return;
        console.error("WebSocket Voice Error:", err);
        stopVoiceChat();
        setStatus("Voice connection failed. You can still type a message.");
    };

    socket.onclose = () => {
        if (active === socket) stopVoiceChat();
    };
}

async function stopVoiceChat() {
    const previous = socket;
    socket = null;
    previous?.close();
    setStatus("");
    if (!chatContainer.querySelector(".user-row")) document.body.classList.remove("in-chat");
    setConnection("Chat ready", "connected");
    lastTranscript = "";
    audioPlayer.pause();
    if (audioPlayer.src) URL.revokeObjectURL(audioPlayer.src);
    audioPlayer.removeAttribute("src");
    stopVisualizer();

    if (processor) {
        processor.disconnect();
        processor = null;
    }
    if (source) {
        source.disconnect();
        source = null;
    }
    if (audioContext) {
        if (audioContext.state !== "closed") {
            await audioContext.close();
        }
        audioContext = null;
    }
    if (mediaStream) {
        mediaStream.getTracks().forEach(track => track.stop());
        mediaStream = null;
    }

    micAnalyser = null;
    currentAnalyser = null;

    startBtn.disabled = false;
    stopBtn.disabled = true;
    waveform.style.opacity = "0.3";
}

startBtn.onclick = startVoiceChat;
stopBtn.onclick = stopVoiceChat;


/* ============================================================
    TEXT CHAT (HTTP POST)
============================================================ */
let isSending = false;

async function sendTextMessage(messageText) {
    if (isSending || !messageText.trim()) return;

    if (!requireSession(() => sendTextMessage(messageText))) return;
    isSending = true;
    sendBtn.disabled = true;

    // Stop any playing assistant voice
    interruptAssistantSpeech();

    const senderProfile = SESSION_ID;
    // Render User bubble
    addUserMessage(messageText);

    textInput.value = "";

    // Show Thinking indicator
    showThinking();
    let draft;
    try {
        const response = await fetch("/chat/stream", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                language: language.value,
                message: messageText
            })
        });

        if(response.status===401){sessionStorage.removeItem("session_id");location.reload();return;}
        if (!response.ok) {
            throw new Error(`Server returned code ${response.status}`);
        }

        const reader=response.body.pipeThrough(new TextDecoderStream()).getReader();
        let pending="",partial="",final=null;
        while(true){
            const {done,value}=await reader.read();
            if(done)break;
            if(SESSION_ID!==senderProfile){await reader.cancel();return;}
            pending+=value;
            const frames=pending.split("\n");
            pending=frames.pop();
            for(const frame of frames){
                if(!frame.trim())continue;
                const event=JSON.parse(frame);
                if(event.reset){draft?.remove();partial="";continue;}
                if(event.delta){
                    if(!partial){
                        thinkingIndicator.classList.remove("show");
                        addAssistantMessage("");
                        draft=chatContainer.lastElementChild;
                        draft.querySelector("button").hidden=true;
                    }
                    partial+=event.delta;
                    draft.querySelector("p").textContent=partial;
                    scrollBottom();
                }
                if(event.response!==undefined)final=event.response;
            }
        }
        if(!final)throw new Error("Incomplete reply");
        draft?.remove();
        hideThinking();
        if(SESSION_ID!==senderProfile)return;
        addAssistantMessage(final);
        window.dispatchEvent(new Event("pharmacy:refresh"));

    } catch (err) {
        draft?.remove();
        console.error("Text chat error:", err);
        hideThinking();
        if (SESSION_ID === senderProfile) addAssistantMessage("I couldn’t send that message. Please try again.");
    } finally {
        isSending = false;
        sendBtn.disabled = false;
        textInput.focus();
    }
}

// Trigger text chat on button click or Enter key
sendBtn.onclick = () => {
    sendTextMessage(textInput.value);
};

textInput.onkeydown = (event) => {
    if (event.key === "Enter" && !event.isComposing) {
        sendTextMessage(textInput.value);
    }
};

/* ============================================================
    SUGGESTION CHIPS
============================================================ */
document.querySelectorAll(".suggestion-chip").forEach(chip => {
    chip.onclick = () => {
        const msg = chip.getAttribute("data-msg");
        sendTextMessage(msg);
    };
});

/* ============================================================
    SESSION ID MODAL & BADGE LOGIC
============================================================ */
const sessionModal = document.getElementById("sessionModal");
const sessionInput = document.getElementById("sessionInput");
const sessionSubmitBtn = document.getElementById("sessionSubmitBtn");
const sessionBadge = document.getElementById("sessionBadge");
const sessionNameText = document.getElementById("sessionNameText");

let pendingAction = null;

function firstInitial(name) {
    return Array.from(name.trim())[0]?.toLocaleUpperCase() || "";
}

function renderProfile() {
    const name = sessionStorage.getItem("session_id");
    SESSION_ID = name || "default";
    sessionNameText.textContent = name || "Sign in";
    sessionBadge.title = name ? "Manage session" : "Sign in";
    sessionBadge.setAttribute("aria-label", name ? "Manage session for " + name : "Sign in");
    const initial = document.getElementById("initial");
    if (name) initial.textContent = firstInitial(name);
    else initial.innerHTML = '<svg><use href="#profile"/></svg>';
    document.getElementById("greeting").textContent = name ? "Hello, " + name + "!" : "Your pharmacy assistant";
    welcomeMessage();
}

const accountForm=document.getElementById("sessionForm"), password=document.getElementById("accountPassword");
const changeMode=document.getElementById("changeMode"),accountError=document.getElementById("accountError");
const mobileInput=document.getElementById("mobileInput"), mobileRow=document.getElementById("mobileRow");
const otpForm=document.getElementById("otpForm"), otpInput=document.getElementById("otpInput");
const resendCode=document.getElementById("resendCode"), verifyCode=document.getElementById("verifyCode");
const sessionTitle=document.getElementById("sessionTitle"), accountHint=document.getElementById("accountHint");
const defaultHint=accountHint.textContent;
let registering=false, otpEnabled=false, verifiedMobile=null, otpTimer, accountBusy=false;
function phoneField(show){
    mobileRow.hidden=!show;
    mobileInput.disabled=!show;
    mobileInput.required=show;
    if(!show)mobileInput.value="";
}
function accountMode(create){
    clearInterval(otpTimer);
    registering=create;
    otpInput.value="";
    otpForm.hidden=true;
    accountForm.hidden=false;
    accountHint.textContent=otpEnabled
        ?"Use a password of at least 10 characters. Continue to receive an SMS verification code. Pharmacy staff can review assistant chats."
        :defaultHint;
    phoneField(create&&otpEnabled);
    sessionTitle.textContent=create?"Create an account":"Sign in";
    sessionSubmitBtn.textContent=otpEnabled?(create?"Send code":"Continue"):(create?"Create account":"Sign in");
    password.autocomplete=create?"new-password":"current-password";
    changeMode.textContent=create?"Already registered? Sign in":"Create an account";
    accountError.textContent="";
}
changeMode.onclick=()=>accountMode(!registering);
function showSessionModal(action=null){
    const current=sessionStorage.getItem("session_id");
    pendingAction=action;
    accountMode(false);
    accountForm.hidden=!!current;
    accountHint.hidden=!!current&&!verifiedMobile;
    if(current){
        sessionTitle.textContent="Signed in as "+current;
        if(verifiedMobile)accountHint.textContent="Verified mobile · "+verifiedMobile;
    }
    logoutBtn.hidden=!current;
    password.value="";
    if(!sessionModal.open)sessionModal.showModal();
}
function requireSession(action){
    if(sessionStorage.getItem("session_id"))return true;
    showSessionModal(action);
    return false;
}
function showCode(data){
    password.value="";
    mobileInput.value="";
    otpInput.value="";
    accountForm.hidden=true;
    otpForm.hidden=false;
    sessionTitle.textContent="Verify your mobile";
    accountHint.textContent="Enter the code sent by SMS to "+data.mobile+". Never share it with anyone.";
    const expires=Date.now()+data.expires_in*1000;
    const retry=Date.now()+data.resend_in*1000;
    clearInterval(otpTimer);
    function updateTimer(){
        const wait=Math.max(0,Math.ceil((retry-Date.now())/1000));
        const left=Math.max(0,Math.ceil((expires-Date.now())/1000));
        document.getElementById("codeTime").textContent=left
            ?"Time remaining · "+Math.floor(left/60)+":"+String(left%60).padStart(2,"0")
            :"Code expired. Start again to request another.";
        resendCode.disabled=!left||wait>0||accountBusy;
        resendCode.textContent=wait?"Resend in "+wait+"s":"Resend code";
        verifyCode.disabled=!left||accountBusy;
        if(!left)clearInterval(otpTimer);
    }
    otpTimer=setInterval(updateTimer,500);
    updateTimer();
    otpInput.focus();
}
async function submitAccount(path,body){
    if(accountBusy)return;
    accountBusy=true;
    accountError.textContent="";
    sessionSubmitBtn.disabled=verifyCode.disabled=resendCode.disabled=changeMode.disabled=true;
    document.getElementById("restartSignIn").disabled=true;
    try{
        const res=await fetch("/api/account/"+path,{method:"POST",
            headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
        const data=await res.json();
        if(!res.ok){
            if(res.status===410)accountMode(registering);
            if(path==="otp/verify"){otpInput.value="";otpInput.focus();}
            throw new Error(typeof data.detail==="string"?data.detail:"Please check your account details.");
        }
        if(data.step==="phone"){
            otpEnabled=true;
            phoneField(true);
            sessionTitle.textContent="Link your mobile";
            accountHint.textContent="Enter your Indian mobile number to receive a verification code by SMS. This number will be used for future sign-ins and pickup reservations.";
            sessionSubmitBtn.textContent="Send code";
            mobileInput.focus();
            return;
        }
        if(data.step==="otp"){
            showCode(data);
            return;
        }
        const resume=pendingAction;
        sessionStorage.setItem("session_id",data.username);
        verifiedMobile=data.mobile||null;
        password.value=otpInput.value=mobileInput.value="";
        sessionModal.close();
        renderProfile();
        accountChannel?.postMessage("changed");
        resume?.();
    }catch(err){accountError.textContent=err.message;}
    finally{
        accountBusy=false;
        sessionSubmitBtn.disabled=changeMode.disabled=false;
        document.getElementById("restartSignIn").disabled=false;
    }
}
accountForm.onsubmit=e=>{
    e.preventDefault();
    const body={username:sessionInput.value.trim(),password:password.value};
    if(!mobileInput.disabled)body.phone=mobileInput.value.trim();
    submitAccount(registering?"register":"login",body);
};
otpForm.onsubmit=e=>{e.preventDefault();submitAccount("otp/verify",{code:otpInput.value.trim()});};
resendCode.onclick=()=>submitAccount("otp/resend",{});
document.getElementById("restartSignIn").onclick=()=>{accountMode(registering);password.focus();};
const accountChannel=window.BroadcastChannel?new BroadcastChannel("pharmassist-account"):null;
if(accountChannel)accountChannel.onmessage=()=>location.reload();
sessionBadge.onclick=()=>showSessionModal();
document.getElementById("cancelSession").onclick=()=>{if(!accountBusy)sessionModal.close();};
sessionModal.oncancel=e=>{if(accountBusy)e.preventDefault();};
sessionModal.onclose=()=>{clearInterval(otpTimer);pendingAction=null;password.value=otpInput.value=mobileInput.value="";};
logoutBtn.onclick=async()=>{
    if(socket)stopVoiceChat();
    try{
        const res=await fetch("/api/account/logout",{method:"POST"});
        if(!res.ok)throw new Error();
        accountChannel?.postMessage("changed");
        sessionStorage.removeItem("session_id");
        location.reload();
    }catch{accountError.textContent="Sign out failed. Try again.";}
};
sessionStorage.removeItem("session_id");
renderProfile();
window.accountReady=fetch("/api/account").then(r=>r.json()).then(data=>{
    otpEnabled=!!data.otp_enabled;
    verifiedMobile=data.mobile||null;
    if(sessionModal.open&&!accountBusy&&otpForm.hidden)accountMode(registering);
    if(data.username){
        sessionStorage.setItem("session_id",data.username);
        if(sessionModal.open)sessionModal.close();
        renderProfile();
    }
}).catch(()=>{});
