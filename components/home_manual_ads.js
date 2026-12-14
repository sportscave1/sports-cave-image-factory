// Mounted inside the Home brief. Product selection and draft saves never submit an ad.
function manualAds(table) {
  const list = table.querySelector(".sc-manual-ads");
  if (!list) return;
  const add = list.querySelector(".sc-manual-new");
  const status = list.querySelector(":scope > [role=status]");
  const retry = list.querySelector(":scope > button");
  const start = table.querySelectorAll(":scope > article").length + 1;
  const accepted = new Set();
  let catalogue, busy = false, generation = 0;

  async function request(url, body) {
    const response = await fetch(url, {
      credentials:"same-origin", cache:"no-store", signal:AbortSignal.timeout(20000),
      ...(body && {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)})
    });
    const data = await response.json();
    if (!response.ok) throw Error(data.error || "Could not confirm the request.");
    return data;
  }

  const normal = text => text.normalize("NFKD").replace(/\p{M}/gu,"").toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu," ").trim();
  async function products() {
    const data = await request("/api/staff-product-uploads/ad-quick-add");
    const items = data.products.filter(p => /^id::(?:gid:\/\/shopify\/Product\/)?[1-9]\d{0,19}$/.test(p.id));
    const counts = new Map();
    for (const p of items) {
      p.pid = p.id.split(/::|\//).pop();
      counts.set(p.pid, (counts.get(p.pid) || 0) + 1);
      p.search = normal([p.name, p.sport, p.country, p.pid].join(" "));
    }
    return items.filter(p => counts.get(p.pid) === 1).sort((a,b) => a.name.localeCompare(b.name));
  }

  function number() {
    let n = start;
    for (const row of list.querySelectorAll(":scope > article")) {
      const summary = row.querySelector("summary");
      summary.querySelector("span").textContent = n + "." + (row === add ? "" : " " + row.dataset.label);
      if (row === add) summary.setAttribute("aria-label", n + ". Add a new ad");
      n++;
    }
  }

  function article(draft) {
    const row = document.createElement("article");
    row.className = "sc-brief-row";
    row.dataset.id = draft.id;
    row.dataset.revision = draft.revision;
    row.dataset.label = draft.title + " (" + draft.market + ")";
    row.append(panel.querySelector("template.sc-ad-saved-template").content.cloneNode(true));
    row.querySelector("p").textContent = draft.details || draft.market;
    row.querySelector(".sc-brief-copy button").onclick = () => edit(row, draft);
    Object.assign(row.querySelector(".sc-brief-actions button").dataset, {
      adProduct:draft.product_id, adCountry:draft.market, adDraft:draft.id, adRevision:draft.revision
    });
    return row;
  }

  function reconcile(drafts, savedId) {
    const old = new Map([...list.querySelectorAll("article[data-id]")].map(row => [row.dataset.id,row]));
    for (const draft of drafts) {
      if (accepted.has(draft.id)) continue;
      let row = old.get(draft.id);
      old.delete(draft.id);
      if (!row || draft.id === savedId || (!row.querySelector("form") && Number(row.dataset.revision) !== draft.revision)) {
        row?.remove();
        row = article(draft);
      }
      add.before(row);
    }
    for (const row of old.values()) row.remove();
    number();
  }

  async function sync(body) {
    if (busy) return;
    const current = ++generation;
    busy = Boolean(body);
    retry.hidden = true;
    status.textContent = "";
    try {
      const data = await request("/ops/home/manual-ads", body);
      if (generation !== current) return;
      if (!Array.isArray(data.drafts) || (body && (!data.draft?.id || data.queued !== false)))
        throw Error("Draft save unconfirmed.");
      reconcile(data.drafts, data.draft?.id);
      return data.draft;
    } catch(error) {
      if (generation !== current) return;
      status.textContent = error.name === "Error" ? error.message : "Ad drafts unavailable. Retry to check.";
      retry.hidden = false;
    } finally {
      if (generation === current) busy = false;
    }
  }

  function edit(row, draft) {
    const details = row.querySelector("details");
    const form = panel.querySelector("template.sc-ad-draft-template").content.querySelector("form").cloneNode(true);
    const field = form.querySelector("input");
    const market = form.querySelector("select");
    const notes = form.querySelector("textarea");
    const options = form.querySelector("[role=listbox]");
    const message = form.querySelector("[role=status]");
    const submit = form.querySelector("[type=submit]");
    const cancel = form.querySelector("[type=button]");
    const requestId = crypto.randomUUID();
    options.id = "ad-options-" + requestId;
    field.setAttribute("aria-controls", options.id);
    if (draft) {
      field.value = draft.title;
      market.value = draft.market;
      notes.value = draft.details;
      row.querySelector(".sc-brief-copy").hidden = row.querySelector(".sc-brief-actions").hidden = true;
    }
    row.querySelector(".sc-brief-body").append(form);
    let items, selected, active = -1, matches = [], changed = false;
    function close() {
      options.hidden = true;
      field.setAttribute("aria-expanded","false");
      field.removeAttribute("aria-activedescendant");
      active = -1;
    }
    function choose(p) {
      selected = p;
      field.value = p.name;
      if (!draft && !changed && [...market.options].some(o => o.value === p.country)) market.value = p.country;
      message.textContent = "";
      close();
    }
    function show() {
      if (!items) return;
      const terms = normal(selected ? "" : field.value).split(" ");
      matches = items.filter(p => terms.every(t => p.search.includes(t))).slice(0,80);
      close();
      options.replaceChildren();
      matches.forEach((p,i) => {
        const option = document.createElement("div");
        option.id = options.id + "-" + i;
        option.setAttribute("role","option");
        option.textContent = p.name + " · " + p.pid;
        option.onmousedown = event => event.preventDefault();
        option.onclick = () => choose(p);
        options.append(option);
      });
      message.textContent = matches.length ? "" : "No matching products.";
      options.hidden = !matches.length;
      field.setAttribute("aria-expanded",String(!options.hidden));
    }
    async function load() {
      if (items) return show();
      try {
        items = await (catalogue ||= products());
        if (!items.length) throw Error();
        if (draft && field.value === draft.title) selected = items.find(p => p.pid === draft.product_id);
        if (document.activeElement === field) show();
      } catch {
        items = catalogue = null;
        message.textContent = "Products unavailable. Click the product field to retry.";
      }
    }
    market.onchange = () => { changed = true; };
    field.oninput = () => { selected = null; show(); };
    field.onfocus = load;
    field.onclick = load;
    field.onblur = close;
    field.onkeydown = event => {
      if (event.key === "Escape") { close(); return; }
      if (event.key === "Enter" && !options.hidden) {
        event.preventDefault();
        if (active >= 0) choose(matches[active]);
      }
      if (!["ArrowUp","ArrowDown"].includes(event.key)) return;
      event.preventDefault();
      if (options.hidden) show();
      if (options.hidden) return;
      active = Math.min(matches.length-1, Math.max(0, active + (event.key === "ArrowDown" ? 1 : -1)));
      [...options.children].forEach((node,i) => node.setAttribute("aria-selected",String(i === active)));
      field.setAttribute("aria-activedescendant",options.children[active].id);
      options.children[active].scrollIntoView({block:"nearest"});
    };
    function finish() {
      form.remove();
      if (draft) row.querySelector(".sc-brief-copy").hidden = row.querySelector(".sc-brief-actions").hidden = false;
      else details.open = false;
      row.querySelector("summary").focus();
    }
    cancel.onclick = finish;
    form.onsubmit = async event => {
      event.preventDefault();
      if (!selected) { message.textContent = "Select a product from the list."; return; }
      if (busy) { message.textContent = "Please retry after the current request finishes."; return; }
      const target = draft ? {action:"update", id:draft.id, revision:draft.revision}
                           : {action:"create", request_id:requestId};
      for (const control of form.elements) control.disabled = true;
      const saved = await sync({...target, product:selected.id, market:market.value, details:notes.value});
      for (const control of form.elements) control.disabled = false;
      if (saved) {
        finish();
        [...list.children].find(r => r.dataset.id === saved.id)?.querySelector("summary").focus();
      }
    };
    field.focus();
  }

  add.querySelector("details").ontoggle = event => {
    if (event.target.open && !add.querySelector("form")) edit(add);
  };
  table.addEventListener("click", async event => {
    const button = event.target.closest("button[data-ad-product]");
    if (!button || button.disabled) return;
    event.stopPropagation();
    const row = button.closest("article");
    const result = row.querySelector(".sc-ad-result");
    const editButton = row.querySelector(".sc-brief-copy button");
    const draft = button.dataset.adDraft && {
      id:button.dataset.adDraft, revision:Number(button.dataset.adRevision)
    };
    const pick = button.dataset.adPick;
    const payload = draft ? {draft} : {pick};
    button.disabled = true;
    if (editButton) editButton.disabled = true;
    result.textContent = "Adding to Ads queue…";
    try {
      const data = await request("/ops/home/manual-ads", {action:"queue_pick", ...payload});
      const receipt = data.home_draft;
      if (!data.id || (draft
          ? receipt?.job_id !== data.id || receipt.id !== draft.id || receipt.revision !== draft.revision
          : data.pick !== pick)) throw Error("Queue receipt unconfirmed. Retry this row to check.");
      if (draft) {
        accepted.add(draft.id);
        status.textContent = row.dataset.label + " added to Ads queue.";
        row.remove();
        number();
        add.querySelector("summary").focus();
      } else {
        result.textContent = "Added to Ads queue.";
      }
    } catch (error) {
      result.textContent = error.name === "Error" ? error.message : "Queue status unknown. Retry this row to check.";
      button.disabled = false;
      if (editButton) editButton.disabled = false;
    }
  });
  retry.onclick = () => sync();
  void sync();
}
const adTable = panel.querySelector(".sc-home-ads");
if (adTable) manualAds(adTable);
