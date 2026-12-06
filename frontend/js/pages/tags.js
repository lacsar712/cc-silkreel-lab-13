/* 缫丝茧检台 · 公检标签（sr13 作废三肢） */
(function () {
  const api = "/api/tags";
  const title = "公检标签";
  async function refresh() {
    const rows = await SR.get(api);
    // 后端 list_items 默认摘除废签；页面在仓列表不再点得到废签
    SR.renderTagTable(document.getElementById("data-table"), rows.items || [], api);
    const sum = await SR.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
    const gate = await SR.get("/api/gate/snapshot?ref=tags");
    SR.renderVoidEdges(document.getElementById("void-edges"), gate.void_audit_edges || []);
    SR.renderShipmentLights(document.getElementById("shipment-box"), gate.shipment_lights || []);
    const recon = await SR.get(api + "/reconcile");
    document.getElementById("reconcile-box").textContent =
      (recon.balanced ? "双轨对账平衡，无漂移。\n" : "双轨对账发现漂移：\n") + JSON.stringify(recon.drift, null, 2);
  }
  function bind() {
    SR.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => SR.flash(e, true));
    document.getElementById("data-table").addEventListener("sr:voided", () => refresh().catch((e) => SR.flash(e, true)));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await SR.post(api, body);
        SR.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) { SR.flash(ex, true); }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await SR.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        SR.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { SR.flash(ex, true); }
    };
    const shadowBtn = document.getElementById("btn-shadow-void");
    if (shadowBtn) {
      shadowBtn.onclick = async () => {
        const id = document.getElementById("shadow-tag-id").value.trim();
        if (!id) { SR.flash(new Error("请填标签 id"), true); return; }
        try {
          const r = await SR.post(`${api}/${id}/shadow-void`, {});
          SR.flash("影子废签已入旁路账册，正式轨零改（shadow_id=" + r.shadow_id + "）", false);
          await refresh();
        } catch (ex) { SR.flash(ex, true); }
      };
    }
    const promoteBtn = document.getElementById("btn-shadow-promote");
    if (promoteBtn) {
      promoteBtn.onclick = async () => {
        const id = document.getElementById("shadow-tag-id").value.trim();
        if (!id) { SR.flash(new Error("请填标签 id"), true); return; }
        try {
          await SR.post(`${api}/${id}/shadow-promote`, {});
          SR.flash("影子废签已升正，三肢落正式", false);
          await refresh();
        } catch (ex) { SR.flash(ex, true); }
      };
    }
  }
  function start() {
    bind();
    setTimeout(async () => {
      try { await SR.boot(title); await refresh(); }
      catch (e) { SR.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
