window.SR = {
  tokenKey: "silkreel_token",
  getToken() { try { return sessionStorage.getItem(this.tokenKey) || ""; } catch (_) { return ""; } },
  setToken(token) {
    try {
      if (token) sessionStorage.setItem(this.tokenKey, token);
      else sessionStorage.removeItem(this.tokenKey);
    } catch (_) {}
  },
  headers(extra) {
    const h = Object.assign({}, extra || {});
    const token = this.getToken();
    if (token) h["X-Silkreel-Token"] = token;
    return h;
  },
  wireChrome() {
    const btn = document.getElementById("btn-logout");
    if (btn && !btn.dataset.bound) {
      btn.dataset.bound = "1";
      btn.onclick = async () => {
        try { await this.post("/api/logout", {}); } catch (_) {}
        this.setToken("");
        location.href = "/login";
      };
    }
  },
  async boot(title) {
    this.wireChrome();
    let me = null;
    try { me = await this.get("/api/me"); } catch (_) { me = null; }
    if (!me || !me.user) { location.href = "/login"; return; }
    const banner = document.getElementById("session-banner");
    if (banner) banner.textContent = me.user.username + " · " + me.user.role + (title ? " · " + title : "");
    if (me.user.role !== "dispatcher") {
      document.querySelectorAll("[data-write-only]").forEach((el) => {
        el.style.opacity = .5;
        el.querySelectorAll("input,button,select").forEach(i => i.disabled = true);
      });
    }
    this.renderChainHint();
  },
  renderChainHint() {
    const box = document.getElementById("triage-hint");
    if (!box) return;
    this.get("/api/gate/triage").then((data) => {
      if (!data.items || !data.items.length) {
        box.innerHTML = '<span class="chip ok">当前无阻断提示</span>';
        return;
      }
      box.innerHTML = `<p class="muted">共 ${data.count} 条</p><ul>` +
        data.items.slice(0, 12).map(i => `<li><span class="chip warn">${i.kind}</span> ${i.ref} · ${i.text}</li>`).join("") +
        "</ul>";
    }).catch((e) => { box.textContent = e.message || String(e); });
  },
  renderReadiness(el, readiness) {
    if (!el || !readiness) return;
    el.innerHTML = `<p>${readiness.summary_zh || ""}</p>` + (readiness.checks || []).map(c =>
      `<div class="chip ${c.ok ? "ok" : "warn"}">${c.title}: ${c.ok ? "可继续" : "阻断"}</div> <span class="muted">${c.detail}</span><br/>`
    ).join("");
  },
  async get(url) {
    const r = await fetch(url, { credentials: "same-origin", headers: this.headers() });
    if (r.status === 401) { this.setToken(""); location.href = "/login"; throw new Error("未登录"); }
    return r.json();
  },
  async post(url, body) {
    const r = await fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: this.headers({ "Content-Type": "application/json" }),
      body: JSON.stringify(body || {})
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || ("HTTP " + r.status));
    return data;
  },
  async api(method, url, body) {
    if (method === "GET") return this.get(url);
    const data = await this.post(url, body);
    if (data.token) this.setToken(data.token);
    return data;
  },
  renderTable(el, rows, prefer) {
    if (!el) return;
    if (!rows || !rows.length) { el.innerHTML = "<p class=\"muted\">暂无数据</p>"; return; }
    const keys = prefer && prefer.length ? [...new Set([...prefer, ...Object.keys(rows[0])])] : Object.keys(rows[0]);
    el.innerHTML = "<table><thead><tr>" + keys.map(k => `<th>${k}</th>`).join("") + "</tr></thead><tbody>" +
      rows.map(r => "<tr>" + keys.map(k => `<td>${r[k] ?? ""}</td>`).join("") + "</tr>").join("") + "</tbody></table>";
  },
  // sr13：公检标签作废（甲路径三肢同事务）。api 形如 /api/tags
  renderTagTable(el, rows, api) {
    if (!el) return;
    if (!rows || !rows.length) { el.innerHTML = "<p class=\"muted\">暂无数据（废签已从在仓列表摘除）</p>"; return; }
    const keys = [...new Set(["id", "tag_no", "reel_no", "tag_code", "status", "note"])];
    el.innerHTML = "<table><thead><tr>" + keys.map(k => `<th>${k}</th>`).join("") + "<th>作废/详情</th></tr></thead><tbody>" +
      rows.map(r => "<tr>" + keys.map(k => `<td>${r[k] ?? ""}</td>`).join("") +
        `<td><button type="button" class="btn-void" data-void="${r.id}">作废</button>
             <button type="button" class="btn-detail" data-detail="${r.id}">详情</button></td></tr>`
      ).join("") + "</tbody></table>";
    el.querySelectorAll(".btn-void").forEach(btn => {
      btn.onclick = async () => {
        if (!window.confirm("确认作废该公检标签？三肢同事务：废签、清籰外挂键、写审计边。")) return;
        try {
          await this.post(`${api}/${btn.dataset.void}/void`, {});
          this.flash("作废三肢已同事务落账", false);
          el.dispatchEvent(new CustomEvent("sr:voided", { bubbles: true }));
        } catch (e) { this.flash(e, true); }
      };
    });
    el.querySelectorAll(".btn-detail").forEach(btn => {
      btn.onclick = async () => {
        try {
          const data = await this.get(`${api}/${btn.dataset.detail}/detail`);
          this.renderTagDiagnosis(document.getElementById("void-detail"), data.item);
        } catch (e) { this.flash(e, true); }
      };
    });
  },
  renderTagDiagnosis(el, item) {
    if (!el || !item) return;
    const d = item.void_diagnosis || {};
    const chip = d.voided
      ? (d.reject_reason ? '<span class="chip warn">作废缺肢</span>' : '<span class="chip ok">作废三肢齐套</span>')
      : '<span class="chip ok">未作废</span>';
    el.innerHTML = `<p>${chip} <b>#${item.id}</b> ${item.tag_no || ""} → ${item.reel_no || ""}（当前状态：${item.status || ""}）</p>` +
      `<ul class="mono">
        <li>肢1 废签状态：${item.status || ""}</li>
        <li>肢2 小籰外挂键残留：${(d.reel_tag_key && d.reel_tag_key.length) ? d.reel_tag_key.join(",") : "已清空"}</li>
        <li>肢3 审计边：${d.audit_edge ? "已写可核" : "缺失"}</li>
        <li>影子轨：${d.shadow_state || "无"}</li>
      </ul>` +
      (d.reject_reason ? `<p class="flash err">${d.reject_reason}</p>` : "");
  },
  renderShipmentLights(el, lights) {
    if (!el) return;
    if (!lights || !lights.length) { el.innerHTML = '<p class="muted">暂无小籰</p>'; return; }
    el.innerHTML = lights.map(l =>
      `<div class="chip ${l.ship_green ? "ok" : "warn"}">${l.reel_no}：${l.ship_green ? "可出厂绿" : "红"}` +
      (l.reasons && l.reasons.length ? ` · ${l.reasons.join("；")}` : "") + "</div>"
    ).join("<br/>");
  },
  renderVoidEdges(el, edges) {
    if (!el) return;
    if (!edges || !edges.length) { el.innerHTML = '<p class="muted">尚无作废审计边</p>'; return; }
    el.innerHTML = "<table><thead><tr><th>id</th><th>轨</th><th>row_id</th><th>action</th><th>detail</th><th>actor</th><th>时间</th></tr></thead><tbody>" +
      edges.map(e => `<tr><td>${e.id}</td><td>${e.track || "正式"}</td><td>${e.row_id}</td><td>${e.action}</td><td>${e.detail || ""}</td><td>${e.actor || ""}</td><td>${e.created_at || ""}</td></tr>`).join("") +
      "</tbody></table>";
  },
  flash(msg, err) {
    const bar = document.getElementById("flash-bar");
    if (!bar) { alert(msg); return; }
    bar.classList.remove("hidden");
    bar.classList.toggle("err", !!err);
    bar.textContent = String(msg && msg.message ? msg.message : msg);
  }
};
SR.wireChrome();
