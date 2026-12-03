/**
 * Shared AP-to-Room Clustering Modal UI (Mohottige et al., IEEE Sensors J. 2022)
 * Mounted into both 2D Monitor (/) and Campus Flow 3D (/movement).
 */

(function initApClusteringDrawer() {
    let modalEl = null;

    function buildModalHtml() {
        return `
        <div id="ap-mapping-modal" class="modal-backdrop" style="display:none;">
            <div class="modal-card ap-map-card">
                <div class="modal-header">
                    <div>
                        <h3>AP-to-Room Clustering (Mohottige et al. 2022)</h3>
                        <span class="modal-subtitle">
                            <strong>SYNTHETIC PROTOTYPE:</strong> Institutional Wi-Fi logs were not provided.
                            Clustering (<code class="font-mono">fracClass</code>, <code class="font-mono">classFrac</code>) is separate from DBSCAN visit filtering.
                        </span>
                    </div>
                    <button id="ap-map-close" class="btn btn-sm btn-secondary" type="button">✕</button>
                </div>
                <div class="modal-body ap-map-body">
                    <div class="ap-map-toolbar">
                        <label class="ap-ctrl-label">
                            <span>Model:</span>
                            <select id="ap-map-model" class="select-control font-mono">
                                <option value="kmeans">K-Means (k=2 Baseline)</option>
                                <option value="agglomerative">Agglomerative</option>
                                <option value="gmm">EM-GMM</option>
                            </select>
                        </label>
                        <label class="toggle-chip" title="Simulate L1 & L2 hosting simultaneous overlapping cohorts">
                            <input type="checkbox" id="ap-map-ambiguity">
                            <span>Overlap Cohort Ambiguity</span>
                        </label>
                        <button id="ap-map-run" class="btn btn-sm btn-primary" type="button">Run Clustering</button>
                        <span id="ap-map-source-badge" class="badge font-mono">SYNTHETIC</span>
                    </div>

                    <div id="ap-map-kpis" class="ap-map-kpis"></div>

                    <div class="ap-map-subhead">
                        <span>Algorithm Comparators (Same Synthetic Session Corpus)</span>
                    </div>
                    <div id="ap-map-comparators" class="ap-map-comparators"></div>

                    <div class="ap-map-subhead">
                        <span>Many-to-Many Room &harr; AP Cluster Assignments</span>
                    </div>
                    <div class="table-container ap-map-table-wrap">
                        <table class="visits-table">
                            <thead>
                                <tr>
                                    <th>Class / Slot</th>
                                    <th>Room</th>
                                    <th>AP</th>
                                    <th>N_en / N_tot</th>
                                    <th>fracClass</th>
                                    <th>classFrac</th>
                                    <th>Status</th>
                                    <th>Conf</th>
                                </tr>
                            </thead>
                            <tbody id="ap-map-tbody">
                                <tr><td colspan="8" class="table-empty">Loading clustering output...</td></tr>
                            </tbody>
                        </table>
                    </div>
                </div>
            </div>
        </div>`;
    }

    function ensureModal() {
        if (modalEl) return modalEl;
        const wrap = document.createElement("div");
        wrap.innerHTML = buildModalHtml().trim();
        modalEl = wrap.firstElementChild;
        document.body.appendChild(modalEl);

        document.getElementById("ap-map-close").addEventListener("click", () => {
            modalEl.style.display = "none";
        });
        modalEl.addEventListener("click", (e) => {
            if (e.target.id === "ap-mapping-modal") modalEl.style.display = "none";
        });
        document.getElementById("ap-map-run").addEventListener("click", () => loadApMapping(true));
        document.getElementById("ap-map-model").addEventListener("change", () => loadApMapping(false));
        return modalEl;
    }

    function renderPayload(data) {
        const kpisEl = document.getElementById("ap-map-kpis");
        const compEl = document.getElementById("ap-map-comparators");
        const tbody = document.getElementById("ap-map-tbody");
        const o = data.overall || {};
        const corr = data.corridor_ap || {};
        const labs = data.adjacent_labs || {};

        kpisEl.innerHTML = `
            <div class="ap-kpi"><span class="ap-kpi-lbl">Precision</span><strong class="font-mono">${((o.precision || 0) * 100).toFixed(1)}%</strong></div>
            <div class="ap-kpi"><span class="ap-kpi-lbl">Recall</span><strong class="font-mono">${((o.recall || 0) * 100).toFixed(1)}%</strong></div>
            <div class="ap-kpi"><span class="ap-kpi-lbl">F1-Score</span><strong class="font-mono">${((o.f1 || 0) * 100).toFixed(1)}%</strong></div>
            <div class="ap-kpi"><span class="ap-kpi-lbl">TP / FP / FN / TN</span><strong class="font-mono">${o.tp || 0}/${o.fp || 0}/${o.fn || 0}/${o.tn || 0}</strong></div>
            <div class="ap-kpi"><span class="ap-kpi-lbl">Corridor AP F1</span><strong class="font-mono">${((corr.f1 || 0) * 100).toFixed(1)}%</strong></div>
            <div class="ap-kpi"><span class="ap-kpi-lbl">Adjacent Labs F1</span><strong class="font-mono">${((labs.f1 || 0) * 100).toFixed(1)}%</strong></div>
            <div class="ap-kpi"><span class="ap-kpi-lbl">Ambiguous</span><strong class="font-mono">${data.ambiguous_count || 0}</strong></div>
        `;

        compEl.innerHTML = (data.comparators || [])
            .map((c) => {
                const co = c.overall || {};
                const active = c.model === data.model ? "ap-comp-chip active" : "ap-comp-chip";
                return `<div class="${active} font-mono">
                    <strong>${c.model.toUpperCase()}</strong>
                    F1 ${((co.f1 || 0) * 100).toFixed(1)}% · Corr ${(((c.corridor_ap || {}).f1 || 0) * 100).toFixed(1)}% · Amb ${c.ambiguous_count || 0}
                </div>`;
            })
            .join("");

        const rows = (data.mappings || []).filter((r) => r.n_tot > 0 || r.mapping_status !== "NOT_MAPPED");
        if (!rows.length) {
            tbody.innerHTML = `<tr><td colspan="8" class="table-empty">No AP sessions available</td></tr>`;
            return;
        }
        tbody.innerHTML = rows
            .map((r) => {
                const stCls =
                    r.mapping_status === "MAPPED"
                        ? "tag-present"
                        : r.mapping_status === "AMBIGUOUS"
                            ? "tag-ambiguous"
                            : "tag-filtered";
                return `<tr>
                    <td class="font-mono">${r.class_id} (${r.start_time}-${r.end_time})</td>
                    <td><span class="room-badge font-mono">${r.room_id}</span></td>
                    <td class="font-mono"><strong>${r.ap_id}</strong>${r.is_corridor_ap ? " <small>(Corridor)</small>" : ""}</td>
                    <td class="font-mono">${r.n_en} / ${r.n_tot}</td>
                    <td class="font-mono">${Number(r.frac_class).toFixed(3)}</td>
                    <td class="font-mono">${Number(r.class_frac).toFixed(3)}</td>
                    <td><span class="${stCls}">${r.mapping_status}</span></td>
                    <td class="font-mono">${Number(r.mapping_confidence).toFixed(2)}</td>
                </tr>`;
            })
            .join("");
    }

    async function loadApMapping(regenerate = false) {
        const modelSel = document.getElementById("ap-map-model");
        const ambChk = document.getElementById("ap-map-ambiguity");
        const runBtn = document.getElementById("ap-map-run");
        const model = modelSel ? modelSel.value : "kmeans";
        const amb = ambChk ? ambChk.checked : false;
        if (runBtn) runBtn.disabled = true;
        try {
            const path = regenerate ? "/api/ap-mapping/run" : "/api/ap-mapping";
            const resp = await fetch(
                `${path}?model=${encodeURIComponent(model)}&include_ambiguous=${amb}`,
                { method: regenerate ? "POST" : "GET" }
            );
            if (!resp.ok) throw new Error("Failed AP mapping fetch");
            const data = await resp.json();
            renderPayload(data);
        } catch (err) {
            console.error("AP mapping load error:", err);
        } finally {
            if (runBtn) runBtn.disabled = false;
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        const openBtn = document.getElementById("btn-ap-clustering");
        if (!openBtn) return;
        openBtn.addEventListener("click", () => {
            const modal = ensureModal();
            modal.style.display = "flex";
            loadApMapping(false);
        });
    });
})();
