// Loaded inside the Home panel. User content only enters text/value properties.
function manualDesigns(root) {
  const endpoint = "/ops/home/manual-designs";
  const list = root.querySelector(".sc-manual-list");
  const message = root.querySelector(":scope > [role=status]");
  const reload = root.querySelector(":scope > button");
  const add = list.querySelector(".sc-manual-new");
  const loadStatus = add.querySelector("[role=status]");
  const retry = add.querySelector("button");
  const template = panel.querySelector("template.sc-manual-template");
  let ready = false;
  let busy = false;

  async function request(body) {
    const response = await fetch(endpoint, {
      credentials:"same-origin", cache:"no-store", signal:AbortSignal.timeout(20000),
      ...(body && {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)})
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.error || "Unable to confirm. Reload Home.");
    return result;
  }

  async function run(operation) {
    if (busy) return;
    busy = true;
    root.setAttribute("aria-busy", "true");
    root.querySelectorAll("button").forEach(button => button.disabled = true);
    try {
      await operation();
    } catch (error) {
      message.textContent = error.name === "Error" ? error.message :
        "Outcome unknown. Reload Home to check before retrying.";
      reload.hidden = false;
    } finally {
      busy = false;
      root.removeAttribute("aria-busy");
      root.querySelectorAll("button").forEach(button => button.disabled = false);
    }
  }

  // Reconcile server order after concurrent appends. Preserve other open forms
  // with their original revisions so stale saves still produce a conflict.
  function render(drafts, savedId) {
    const existing = new Map([...list.children].map(row => [row.dataset.id, row]));
    const rows = drafts.map(draft => {
      const old = existing.get(draft.id);
      if (old && draft.id !== savedId &&
          (old.dataset.revision === String(draft.revision) || !old.querySelector("form").hidden)) return old;
      return article(draft);
    });
    // Keep the add form mounted while the initial read resolves.
    for (const old of existing.values()) if (old !== add) old.remove();
    add.before(...rows);
    add.querySelector("summary span").textContent = (rows.length + 5) + ".";
    add.querySelector("summary").setAttribute("aria-label", (rows.length + 5) + ". Add a new design");
    rows.forEach((row, i) => {
      row.querySelector("summary span").textContent = (i + 5) + ". " + row.dataset.label;
    });
  }

  function article(draft) {
    const row = draft ? document.createElement("article") : add;
    if (draft) {
      row.className = "sc-brief-row";
      row.dataset.label = draft.title + " (" + draft.market + ")";
      row.append(template.content.cloneNode(true));
      row.dataset.id = draft.id;
      row.dataset.revision = draft.revision;
    } else {
      row.querySelector(".sc-brief-body").append(template.content.querySelector("form").cloneNode(true));
    }
    const details = row.querySelector("details");
    const form = row.querySelector("form");
    // Streamlit sanitizes form names such as "title" when it mounts the template.
    for (const field of form.querySelectorAll("[data-field]")) field.name = field.dataset.field;
    const copy = row.querySelector(".sc-brief-copy");
    const actions = row.querySelector(".sc-brief-actions");
    const target = draft && {id:draft.id, revision:draft.revision};
    let requestId = draft ? null : crypto.randomUUID();
    function edit(active) {
      form.hidden = !active;
      copy.hidden = actions.hidden = active;
      if (active && draft) {
        for (const field of ["title", "hook", "market", "details"]) form.elements[field].value = draft[field];
        form.elements.title.focus();
      }
    }
    if (draft) {
      edit(false);
      copy.children[0].textContent = "Moment or hook: " + draft.hook;
      copy.children[1].textContent = draft.details;
      copy.querySelector("button").onclick = () => edit(true);
      actions.querySelector("button").onclick = () => run(async () => {
        message.textContent = "Checking Design Studio acceptance…";
        const result = await request({action:"enqueue", ...target});
        if (result.job_id !== draft.id || typeof result.added !== "boolean") throw Error("Queue unconfirmed. Reload Home.");
        const index = [...list.children].indexOf(row);
        render(result.drafts);
        (list.children[index] || list.lastElementChild).querySelector("summary").focus();
        message.textContent = (result.added ? "Added to Design Studio" : "Already accepted") + " · " + result.stage;
      });
    }
    form.querySelector('[type=button]').onclick = () => {
      if (draft) edit(false);
      else { form.reset(); details.open = false; }
      row.querySelector("summary").focus();
    };
    form.onsubmit = event => {
      event.preventDefault();
      if (!ready) return;
      run(async () => {
        message.textContent = "Saving draft…";
        const payload = draft ? {action:"update", ...target} : {action:"create", request_id:requestId};
        const result = await request({...payload, ...Object.fromEntries(new FormData(form))});
        if (!result.draft?.id || result.queued !== false) throw Error("Save unconfirmed. Reload Home.");
        if (!draft) {
          form.reset();
          details.open = false;
          requestId = crypto.randomUUID();
        }
        render(result.drafts, result.draft.id);
        list.querySelector('[data-id="' + result.draft.id + '"] summary').focus();
        message.textContent = "Draft saved.";
      });
    };
    return row;
  }

  reload.onclick = () => location.reload();
  article();
  const save = add.querySelector("[type=submit]");
  async function load() {
    save.disabled = true;
    retry.hidden = true;
    loadStatus.textContent = "Checking saved designs...";
    try {
      const result = await request();
      render(result.drafts);
      ready = true;
      save.disabled = false;
      loadStatus.textContent = "";
    } catch {
      loadStatus.textContent = "Could not read saved designs. Retry before saving.";
      retry.hidden = false;
    }
  }
  retry.onclick = load;
  load();
}
manualDesigns(panel.querySelector(".sc-manual"));
