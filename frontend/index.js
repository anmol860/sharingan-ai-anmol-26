    const API = "https://vistet94k4.execute-api.us-west-2.amazonaws.com/uploads";
    const LOGIN_URL = "https://sharingan-ai-anmol-26.auth.us-west-2.amazoncognito.com/login?client_id=5b1gnt1p17h5ve1rk83g0k0uks&response_type=token&scope=email+openid&redirect_uri=https://d2sjhbw2mydv2l.cloudfront.net";


    //saving token
    if(location.hash.includes("id_token=")){
        const urlData = new URLSearchParams(location.hash.slice(1));
        localStorage.setItem("token_id", urlData.get("id_token"));
        location.hash = "";
    }

    //getting token
    const token = localStorage.getItem("token_id");
    if(token){
        document.getElementById("guest-badge").classList.add("hidden");
        document.getElementById("login-btn").classList.add("hidden");
        document.getElementById("logout-btn").classList.remove("hidden");
    }

    const PAGE_SIZE = 10;
    let historyItems = [];
    let currentPage = 1;

    function renderHistoryPage() {
        const section = document.getElementById("history-section");
        const tbody = document.getElementById("history-body");
        const pagination = document.getElementById("history-pagination");
        const prevBtn = document.getElementById("prev-page");
        const nextBtn = document.getElementById("next-page");
        const pageInfo = document.getElementById("page-info");

        tbody.textContent = "";

        if (historyItems.length === 0) {
            section.classList.add("hidden");
            return;
        }

        const totalPages = Math.ceil(historyItems.length / PAGE_SIZE);
        currentPage = Math.min(Math.max(1, currentPage), totalPages);

        const start = (currentPage - 1) * PAGE_SIZE;
        const pageRows = historyItems.slice(start, start + PAGE_SIZE);

        for (const item of pageRows) {
            const tr = document.createElement("tr");

            const modelLabel = item.model_source === "gemini"
                ? "Gemini"
                : item.model_source === "local model"
                    ? (item.confidence !== null ? `Local Model (${item.confidence}%)` : "Local Model")
                    : item.model_source;

            const dateLabel = item.created_at
                ? new Date(item.created_at * 1000).toLocaleDateString()
                : "-";

            for (const val of [item.character_name, modelLabel, dateLabel]) {
                const td = document.createElement("td");
                td.textContent = val;
                tr.appendChild(td);
            }
            tbody.appendChild(tr);
        }

        section.classList.remove("hidden");

        if (totalPages > 1) {
            pageInfo.textContent = `Page ${currentPage} of ${totalPages}`;
            prevBtn.disabled = currentPage === 1;
            nextBtn.disabled = currentPage === totalPages;
            pagination.classList.remove("hidden");
        } else {
            pagination.classList.add("hidden");
        }
    }

    document.getElementById("prev-page").onclick = () => {
        if (currentPage > 1) {
            currentPage--;
            renderHistoryPage();
        }
    };

    document.getElementById("next-page").onclick = () => {
        const totalPages = Math.ceil(historyItems.length / PAGE_SIZE);
        if (currentPage < totalPages) {
            currentPage++;
            renderHistoryPage();
        }
    };

    async function loadHistory() {
        if (!token) return;

        const res = await fetch(API, { headers: { Authorization: "Bearer " + token } });
        if (!res.ok) return;

        const { items } = await res.json();
        historyItems = items || [];
        currentPage = 1;
        renderHistoryPage();
    }

    if (token) {
        loadHistory();
    }


    //login/logout buttons
    document.getElementById("login-btn").onclick = () => location.href = LOGIN_URL;
    document.getElementById("logout-btn").onclick = () => {
        localStorage.removeItem("token_id");
        location.reload();
    }

    //select image button
    const fileInput = document.getElementById("file");
    const selectBtn = document.getElementById("select-btn");
    const preview = document.getElementById("preview");
    selectBtn.onclick = () => fileInput.click();
    fileInput.onchange = () => {
        const file = fileInput.files[0];
        selectBtn.textContent = file ? file.name : "Select Image";
        if (preview.src.startsWith("blob:")) URL.revokeObjectURL(preview.src);
        if (file) {
            preview.src = URL.createObjectURL(file);
            preview.classList.remove("hidden");
        } else {
            preview.removeAttribute("src");
            preview.classList.add("hidden");
        }
    }


    document.getElementById("btn-upload").onclick = async() => {
        const file = fileInput.files[0];
        const status = document.getElementById("status");
        if(!file) {
            status.className = "status error";
            status.textContent = "Pick a file first";
            return;
        }

        const headers = token ? {Authorization: "Bearer " + token} : {};

        status.className = "status";
        status.innerHTML = `<div class="spinner"></div> Uploading...`;
        const res = await fetch(API, {method:"POST", headers});
        if (!res.ok){
            const err = await res.json().catch(() => ({}));
            status.className = "status error";
            status.textContent = err.error || "Upload failed";
            return;
        }
        const {image_id, upload_url} = await res.json();

        status.innerHTML = `<div class="spinner"></div> Uploading to S3...`;
        const put = await fetch(upload_url, {
            method: "PUT",
            body: file
        })

        if(put.ok){
            status.innerHTML = `<div class="spinner"></div> Uploaded! Waiting for Ai worker...`;

          for (let i=0; i<15;i++){
            await new Promise((resolve) => setTimeout(resolve, 2000));

            const res = await fetch(`${API}/${image_id}`, {headers})
            const data = await res.json();

            if(data.status == "Done"){
                status.className = "status result";
                const tag = data.model_source === "gemini" ? "Gemini" : `Local model - ${data.confidence}%`;
                
                status.textContent = `Your character is ${data.character_name} (${tag})`;
                loadHistory();
                return;
            }
            status.innerHTML = `<div class="spinner"></div> Looking for a character...`;
            }
            status.className = "status error";
            status.textContent = "Character not found.";

        } else{
            status.className = "status error";
            status.textContent = "Upload failed";
        }
    }