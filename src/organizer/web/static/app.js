const state = {
  view: "all",
  event: "ALL",
  personId: null,
  relationship: "ALL",
  mediaType: "ALL",
  date: "ALL",
  location: "ALL",
  camera: "ALL",
  orientation: "ALL",
  albumId: null,
  groupBy: "none",
  sortBy: "taken_at",
  relationships: [],
  editingPersonId: null,
  currentItems: [],
  selectedIds: new Set(),
};

const qs = (id) => document.getElementById(id);

function thumbUrl(path) {
  if (!path) return "";
  const parts = path.replace(/\\/g, "/").split("/");
  return `/api/thumbs/${encodeURIComponent(parts[parts.length - 1])}`;
}

async function loadMeta() {
  const res = await fetch("/api/config/meta");
  const data = await res.json();
  state.relationships = data.relationships || [];
  const relFilter = qs("relFilter");
  state.relationships.forEach((rel) => {
    relFilter.add(new Option(rel, rel));
  });
}

async function refreshAll() {
  await Promise.all([loadStats(), loadPeople(), loadAlbums(), loadMedia()]);
}

async function loadAlbums() {
  const res = await fetch("/api/albums");
  const data = await res.json();
  const albums = data.albums || [];
  const list = qs("albumList");
  list.innerHTML = "";
  const addSel = qs("addToAlbumSelect");
  const expSel = qs("exportAlbumSelect");
  addSel.innerHTML = `<option value="">+ Add to Album...</option>`;
  expSel.innerHTML = `<option value="">All Custom Albums</option>`;

  albums.forEach((a) => {
    addSel.add(new Option(`${a.name} (${a.item_count})`, a.id));
    expSel.add(new Option(`${a.name} (${a.item_count})`, a.id));
    const row = document.createElement("div");
    row.className = "input-row";
    const btn = document.createElement("button");
    btn.className = `nav-item ${state.albumId === a.id ? "active" : ""}`;
    btn.style.flex = "1";
    btn.innerHTML = `<span>📁 ${a.name}</span><span class="badge">${a.item_count}</span>`;
    btn.onclick = () => {
      state.albumId = state.albumId === a.id ? null : a.id;
      loadAlbums();
      loadMedia();
    };
    const expBtn = document.createElement("button");
    expBtn.className = "person-edit-btn";
    expBtn.title = `Export ${a.name} to folder`;
    expBtn.textContent = "📤";
    expBtn.onclick = () => {
      qs("exportStructure").value = "album";
      qs("exportAlbumSelect").classList.remove("hidden");
      qs("exportAlbumSelect").value = String(a.id);
      qs("exportModal").classList.remove("hidden");
    };
    const delAlbBtn = document.createElement("button");
    delAlbBtn.className = "person-edit-btn";
    delAlbBtn.title = `Delete album ${a.name} (keeps original files)`;
    delAlbBtn.textContent = "🗑";
    delAlbBtn.onclick = async () => {
      if (!confirm(`Delete album "${a.name}"? Original files are NOT deleted.`)) return;
      await fetch(`/api/albums/${a.id}`, { method: "DELETE" });
      if (state.albumId === a.id) state.albumId = null;
      await loadAlbums();
      await loadMedia();
    };
    row.appendChild(btn);
    row.appendChild(expBtn);
    row.appendChild(delAlbBtn);
    list.appendChild(row);
  });
}

async function loadStats() {
  const res = await fetch("/api/stats");
  const s = await res.json();
  qs("statTotal").textContent = s.total;
  qs("statBest").textContent = s.best_picks;
  qs("statSocial").textContent = s.social_picks;
  qs("statBlurry").textContent = s.blurry_count || 0;
  qs("statNeedsReview").textContent = s.needs_review_count || 0;
  qs("statDups").textContent = s.redundant_duplicates;

  const evList = qs("eventList");
  evList.innerHTML = "";
  const allBtn = document.createElement("button");
  allBtn.className = `nav-item ${state.event === "ALL" ? "active" : ""}`;
  allBtn.innerHTML = `<span>All Events</span><span class="badge">${s.total}</span>`;
  allBtn.onclick = () => { state.event = "ALL"; loadMedia(); loadStats(); };
  evList.appendChild(allBtn);

  (s.events || []).forEach((ev) => {
    const btn = document.createElement("button");
    btn.className = `nav-item ${state.event === ev.name ? "active" : ""}`;
    btn.innerHTML = `<span>${ev.name}</span><span class="badge">${ev.count}</span>`;
    btn.onclick = () => { state.event = ev.name; loadMedia(); loadStats(); };
    evList.appendChild(btn);
  });

  const fillSelect = (id, label, list, currentVal) => {
    const sel = qs(id);
    sel.innerHTML = "";
    sel.add(new Option(label, "ALL"));
    (list || []).forEach((entry) => {
      sel.add(new Option(`${entry.name} (${entry.count})`, entry.name));
    });
    sel.value = currentVal;
  };
  fillSelect("dateFilter", "All Dates", s.dates, state.date);
  fillSelect("locationFilter", "All Locations", s.locations, state.location);
  fillSelect("cameraFilter", "All Cameras / Devices", s.cameras, state.camera);
}

async function loadPeople() {
  const res = await fetch("/api/people");
  const data = await res.json();
  const container = qs("peopleList");
  container.innerHTML = "";
  const dl = qs("knownPeopleDatalist");
  if (dl) {
    dl.innerHTML = "";
    (data.people || []).forEach((p) => {
      if (p.name && !p.name.startsWith("Person ")) {
        const opt = document.createElement("option");
        opt.value = p.name;
        dl.appendChild(opt);
      }
    });
  }
  (data.people || []).forEach((p) => {
    const chip = document.createElement("div");
    chip.className = `person-chip ${state.personId === p.id ? "active" : ""}`;
    const imgSrc = thumbUrl(p.cover_thumb);
    chip.innerHTML = `
      ${imgSrc ? `<img src="${imgSrc}" alt="${p.name}"/>` : ""}
      <div class="p-info">
        <div class="p-name">${p.name}</div>
        <div class="p-rel">${p.face_count} photo(s)</div>
      </div>
      <button class="person-edit-btn" title="Rename / Tag">✎</button>
    `;
    chip.onclick = () => {
      state.personId = state.personId === p.id ? null : p.id;
      loadPeople();
      loadMedia();
    };
    const editBtn = chip.querySelector(".person-edit-btn");
    editBtn.onclick = (e) => {
      e.stopPropagation();
      state.editingPersonId = p.id;
      qs("personNameInput").value = p.name;
      const mergeSel = qs("mergeTargetSelect");
      mergeSel.innerHTML = `<option value="">Select person to merge into...</option>`;
      (data.people || []).forEach((other) => {
        if (other.id !== p.id) mergeSel.add(new Option(`${other.name} (${other.face_count})`, other.id));
      });
      qs("personModal").classList.remove("hidden");
    };
    container.appendChild(chip);
  });
}

async function loadMedia() {
  const params = new URLSearchParams();
  if (state.event !== "ALL") params.set("event", state.event);
  if (state.personId) params.set("person_id", state.personId);
  if (state.relationship !== "ALL") params.set("relationship", state.relationship);
  if (state.mediaType !== "ALL") params.set("media_type", state.mediaType);
  if (state.date !== "ALL") params.set("date", state.date);
  if (state.location !== "ALL") params.set("location", state.location);
  if (state.camera !== "ALL") params.set("camera", state.camera);
  if (state.orientation !== "ALL") params.set("orientation", state.orientation);
  if (state.albumId !== null) params.set("album_id", state.albumId);
  if (state.view === "best") params.set("only_best", "true");
  if (state.view === "social") params.set("only_social", "true");
  if (state.view === "blurry") params.set("only_blurry", "true");
  if (state.view === "needs_review") params.set("only_needs_review", "true");
  if (state.view === "duplicates") params.set("only_duplicates", "true");
  params.set("sort_by", state.sortBy);

  const res = await fetch(`/api/media?${params.toString()}`);
  const data = await res.json();
  renderGallery(data.items || []);
}

function updateSelectionUI() {
  const count = state.selectedIds.size;
  qs("selectedCountLabel").textContent = `${count} selected`;
  qs("delCount").textContent = count;
  qs("deleteSelectedBtn").classList.toggle("hidden", count === 0);
  qs("addToAlbumSelect").classList.toggle("hidden", count === 0);
  qs("addToAlbumBtn").classList.toggle("hidden", count === 0);
}

function _getGroupKey(item, groupBy) {
  if (groupBy === "date") return (item.taken_at || "").slice(0, 10) || "Unknown Date";
  if (groupBy === "location") return item.location_label || "Unknown Location";
  if (groupBy === "event") return item.event_name || "Uncategorized";
  if (groupBy === "camera") return item.camera_model || "Unknown Camera";
  if (groupBy === "orientation") return (item.orientation || "landscape").toUpperCase();
  return "All";
}

function _buildMediaCard(item) {
  const card = document.createElement("div");
  const isSel = state.selectedIds.has(item.id);
  card.className = `media-card ${isSel ? "selected" : ""}`;
  const tUrl = thumbUrl(item.thumb_path) || `/api/media/${item.id}/file`;
  let badge = "";
  if (item.has_closed_eyes) badge = `<span class="pill pill-dup">Closed Eyes</span>`;
  else if (item.is_blurry) badge = `<span class="pill pill-dup">Blurry</span>`;
  else if (item.exposure_score > 0 && item.exposure_score < 42) badge = `<span class="pill pill-dup">Low Visibility</span>`;
  else if (item.is_social_pick) badge = `<span class="pill pill-right">★ Social ${item.social_score}</span>`;
  else if (item.is_best_pick) badge = `<span class="pill pill-right pill-good">✓ Best ${item.quality_score}</span>`;
  if (item.duplicate_group_id && !item.is_duplicate_best) {
    badge += `<span class="pill pill-dup">Duplicate #${item.duplicate_group_id}</span>`;
  } else if (item.media_type === "video") {
    badge += `<span class="pill">🎬 Video</span>`;
  }

  card.innerHTML = `
    <div class="thumb-wrap">
      <img src="${tUrl}" loading="lazy" alt="${item.file_name}" onerror="this.style.opacity=0.25" />
      <input type="checkbox" class="card-check" ${isSel ? "checked" : ""} aria-label="Select ${item.file_name}" />
      ${badge}
    </div>
    <div class="card-body">
      <div class="card-title">${item.file_name}</div>
      <div class="card-sub">
        <span>${item.event_name}</span>
        <span>${item.face_count} face(s)</span>
      </div>
      <div class="scores-row">
        <span>Q: ${item.quality_score}</span>
        <span>S: ${item.social_score}</span>
        <span>${(item.taken_at || "").slice(0, 10)}</span>
      </div>
    </div>
  `;
  const chk = card.querySelector(".card-check");
  chk.onclick = (e) => {
    e.stopPropagation();
    if (chk.checked) state.selectedIds.add(item.id);
    else state.selectedIds.delete(item.id);
    card.classList.toggle("selected", chk.checked);
    updateSelectionUI();
  };
  card.onclick = () => openLightbox(item);
  return card;
}

function renderGallery(items) {
  state.currentItems = items;
  const grid = qs("galleryGrid");
  grid.innerHTML = "";
  if (!items.length) {
    grid.innerHTML = `<p class="muted">No media found for this filter. Scan a folder on the left to begin.</p>`;
    updateSelectionUI();
    return;
  }

  if (state.groupBy === "none") {
    items.forEach((item) => grid.appendChild(_buildMediaCard(item)));
  } else {
    const groups = new Map();
    items.forEach((item) => {
      const k = _getGroupKey(item, state.groupBy);
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(item);
    });
    groups.forEach((groupItems, groupName) => {
      const header = document.createElement("div");
      header.className = "group-header";
      header.innerHTML = `
        <span>${groupName} <span class="badge">${groupItems.length}</span></span>
        <button class="btn-secondary btn-xs">Select Group</button>
      `;
      header.querySelector("button").onclick = () => {
        groupItems.forEach((it) => state.selectedIds.add(it.id));
        renderGallery(state.currentItems);
      };
      grid.appendChild(header);
      groupItems.forEach((item) => grid.appendChild(_buildMediaCard(item)));
    });
  }
  updateSelectionUI();
}

async function openLightbox(item) {
  const mediaEl = qs("lightboxMedia");
  const fileUrl = `/api/media/${item.id}/file`;
  if (item.media_type === "video") {
    mediaEl.innerHTML = `<video src="${fileUrl}" controls autoplay></video>`;
  } else {
    mediaEl.innerHTML = `
      <img id="lbZoomImg" src="${fileUrl}" alt="${item.file_name}" />
      <div class="zoom-controls">
        <button id="zoomOutBtn" title="Zoom Out">−</button>
        <span id="zoomLevelLabel">1.0x</span>
        <button id="zoomInBtn" title="Zoom In">+</button>
        <button id="zoomResetBtn" title="Reset Zoom">Reset</button>
      </div>
    `;
    const img = qs("lbZoomImg");
    let scale = 1.0;
    let tx = 0;
    let ty = 0;
    let dragging = false;
    let startX = 0;
    let startY = 0;

    const applyTransform = () => {
      if (scale <= 1.0) {
        scale = 1.0;
        tx = 0;
        ty = 0;
        img.classList.remove("zoomed");
      } else {
        img.classList.add("zoomed");
      }
      img.style.transform = `translate(${tx}px, ${ty}px) scale(${scale})`;
      qs("zoomLevelLabel").textContent = `${scale.toFixed(1)}x`;
    };

    mediaEl.onwheel = (e) => {
      e.preventDefault();
      const factor = e.deltaY < 0 ? 1.25 : 0.8;
      scale = Math.min(12.0, Math.max(1.0, scale * factor));
      applyTransform();
    };
    img.ondblclick = () => {
      scale = scale > 1.0 ? 1.0 : 4.0;
      tx = 0;
      ty = 0;
      applyTransform();
    };
    img.onmousedown = (e) => {
      if (scale <= 1.0) return;
      dragging = true;
      startX = e.clientX - tx;
      startY = e.clientY - ty;
    };
    window.onmousemove = (e) => {
      if (!dragging) return;
      tx = e.clientX - startX;
      ty = e.clientY - startY;
      applyTransform();
    };
    window.onmouseup = () => { dragging = false; };
    qs("zoomInBtn").onclick = () => { scale = Math.min(12.0, scale * 1.4); applyTransform(); };
    qs("zoomOutBtn").onclick = () => { scale = Math.max(1.0, scale / 1.4); applyTransform(); };
    qs("zoomResetBtn").onclick = () => { scale = 1.0; tx = 0; ty = 0; applyTransform(); };
  }

  const relOptions = (state.relationships || [])
    .map((r) => `<option value="${r}">${r}</option>`)
    .join("");

  qs("lightboxMeta").innerHTML = `
    <h3>${item.file_name}</h3>
    <p class="muted">${item.taken_at || ""}</p>
    <p><strong>Category / Event:</strong> ${item.event_name}</p>
    <p><strong>Location:</strong> ${item.location_label || "Unknown"} · <strong>Camera:</strong> ${item.camera_model || "Unknown"}</p>
    <p><strong>People:</strong> <span id="lbPeopleText">${item.person_names.length ? item.person_names.join(", ") : "Unlabeled / None"}</span></p>
    <p><strong>Quality Score:</strong> ${item.quality_score} (Sharpness ${item.sharpness_score}, Color ${item.color_score})</p>
    <p><strong>Social Media Score:</strong> ${item.social_score}</p>
    ${item.raw_pair_path ? `<p class="muted small"><strong>RAW Master:</strong> ${item.raw_pair_path}</p>` : ""}
    ${item.ai_caption ? `<p><strong>AI Understanding:</strong> ${item.ai_caption}</p>` : ""}
    ${item.social_caption_suggestion ? `<p><strong>Suggested Caption:</strong> <em>${item.social_caption_suggestion}</em></p>` : ""}
    <div class="tag-form-row">
      <button id="lbFindSimilarBtn" class="btn-secondary btn-xs">🔍 Find Similar</button>
      ${item.duplicate_group_id ? `<button id="lbCompareGroupBtn" class="btn-secondary btn-xs">⚖ Compare Burst #${item.duplicate_group_id}</button>` : ""}
    </div>
    <div class="face-tag-box">
      <strong>Tag Face / Person / Couple</strong>
      <div id="lbFacesRow" class="faces-row"><span class="muted small">Loading faces...</span></div>
      <div class="tag-form-row">
        <input id="lbTagName" type="text" list="knownPeopleDatalist" placeholder="Person name (e.g. Pooja, Rahul)" />
        <button id="lbSaveTagBtn" class="btn-primary btn-xs">Save Name</button>
        <button id="lbAddNewBtn" class="btn-secondary btn-xs" title="Add another person to this photo">+ Add New</button>
      </div>
    </div>
    <div class="face-tag-box">
      <strong>Group / Relationship Tags</strong>
      <div id="lbGroupTagsRow" class="faces-row"></div>
    </div>
    <p class="muted small">${item.file_path}</p>
  `;
  qs("lightbox").classList.remove("hidden");

  let selectedFaceId = null;
  const facesRes = await fetch(`/api/media/${item.id}/faces`);
  const facesData = await facesRes.json();
  const row = qs("lbFacesRow");
  row.innerHTML = "";
  const faces = facesData.faces || [];
  if (!faces.length) {
    row.innerHTML = `<span class="muted small">No auto-detected faces — tag will attach to this item.</span>`;
  } else {
    faces.forEach((f, idx) => {
      const pill = document.createElement("div");
      pill.className = `face-pill ${idx === 0 ? "active" : ""}`;
      if (idx === 0) selectedFaceId = f.id;
      const fImg = thumbUrl(f.thumb_path);
      pill.innerHTML = `
        ${fImg ? `<img src="${fImg}" />` : ""}
        <span>${f.person_name}</span>
        ${f.person_id ? `<button class="face-remove-btn" title="Remove ${f.person_name} from this image" style="background:transparent;color:#ef4444;padding:0 4px;font-size:13px;">×</button>` : ""}
      `;
      pill.onclick = () => {
        selectedFaceId = f.id;
        row.querySelectorAll(".face-pill").forEach((b) => b.classList.remove("active"));
        pill.classList.add("active");
        qs("lbTagName").value = f.person_name === "Unlabeled Face" ? "" : f.person_name;
      };
      const remBtn = pill.querySelector(".face-remove-btn");
      if (remBtn) {
        remBtn.onclick = async (e) => {
          e.stopPropagation();
          const dr = await fetch(`/api/media/${item.id}/faces/${f.id}`, { method: "DELETE" });
          if (dr.ok) {
            await refreshAll();
            const updated = state.currentItems.find((x) => x.id === item.id) || item;
            openLightbox(updated);
          }
        };
      }
      row.appendChild(pill);
    });
  }

  qs("lbAddNewBtn").onclick = () => {
    selectedFaceId = null;
    row.querySelectorAll(".face-pill").forEach((b) => b.classList.remove("active"));
    qs("lbTagName").value = "";
    qs("lbTagName").focus();
  };

  // Group / Relationship Tags (Family, Couple, Friends, etc.)
  const groupTagOptions = ["Family", "Couple", "Friends", "Group Photo", "VIP", "Candid", "Selfie", "Kids"];
  const activeGroupTags = new Set(item.group_tags || []);
  const gtRow = qs("lbGroupTagsRow");
  gtRow.innerHTML = "";
  groupTagOptions.forEach((tag) => {
    const btn = document.createElement("button");
    btn.className = `face-pill ${activeGroupTags.has(tag) ? "active" : ""}`;
    btn.textContent = activeGroupTags.has(tag) ? `✓ ${tag}` : `+ ${tag}`;
    btn.onclick = async () => {
      if (activeGroupTags.has(tag)) activeGroupTags.delete(tag);
      else activeGroupTags.add(tag);
      const nextTags = Array.from(activeGroupTags);
      await fetch(`/api/media/${item.id}/group-tags`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tags: nextTags }),
      });
      item.group_tags = nextTags;
      btn.classList.toggle("active", activeGroupTags.has(tag));
      btn.textContent = activeGroupTags.has(tag) ? `✓ ${tag}` : `+ ${tag}`;
      await refreshAll();
    };
    gtRow.appendChild(btn);
  });

  qs("lbFindSimilarBtn").onclick = async () => {
    const r = await fetch(`/api/media/${item.id}/similar`);
    const d = await r.json();
    qs("lightbox").classList.add("hidden");
    qs("curatorAnswer").textContent = `Showing visually similar items to ${item.file_name}`;
    qs("curatorBanner").classList.remove("hidden");
    renderGallery(d.items || []);
  };
  const cmpBtn = qs("lbCompareGroupBtn");
  if (cmpBtn) {
    cmpBtn.onclick = () => openCompareModal(item.duplicate_group_id);
  }

  qs("lbSaveTagBtn").onclick = async () => {
    const name = qs("lbTagName").value.trim();
    if (!name) return alert("Enter a person name.");
    const relationship = "Person";
    const url = selectedFaceId ? `/api/faces/${selectedFaceId}/tag` : `/api/media/${item.id}/tag`;
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, relationship }),
    });
    if (res.ok) {
      const info = await res.json();
      await refreshAll();
      if (info.face_backend_active === false) {
        qs("curatorAnswer").textContent =
          `Tagged "${name}" on this photo. Install face recognition (.\\setup_gpu.ps1) and click Reindex to auto-match "${name}" across all other photos.`;
      } else {
        qs("curatorAnswer").textContent =
          `Matched "${name}": found ${info.media_count || 1} photo(s)/video(s) (${info.matched_faces || 0} additional face matches). Click "${name}" in the sidebar or "👤 ${name}" album to view all.`;
      }
      qs("curatorBanner").classList.remove("hidden");
      const updated = state.currentItems.find((x) => x.id === item.id) || item;
      openLightbox(updated);
    }
  };
}

async function pollScan() {
  const res = await fetch("/api/scan/status");
  const st = await res.json();
  qs("scanProgress").classList.remove("hidden");
  qs("scanStage").textContent = st.stage;
  const pct = st.total > 0 ? Math.min(100, Math.round((st.current / st.total) * 100)) : 0;
  qs("scanPct").textContent = `${pct}%`;
  qs("scanBarFill").style.width = `${pct}%`;
  qs("scanMsg").textContent = st.message || "";
  const agentList = qs("agentStatusList");
  if (agentList && st.agents) {
    agentList.innerHTML = "";
    const labels = {
      done: "✓ Done",
      running: "🔄 Running",
      pending: "⏳ Pending",
      skipped: "— Skipped",
      error: "✕ Error",
    };
    Object.entries(st.agents).forEach(([name, stateVal]) => {
      const row = document.createElement("div");
      row.className = "agent-row";
      row.innerHTML = `<span>${name}</span><span class="agent-state ${stateVal}">${labels[stateVal] || stateVal}</span>`;
      agentList.appendChild(row);
    });
  }
  qs("stopScanBtn").classList.toggle("hidden", !st.running);
  qs("resumeScanBtn").classList.toggle("hidden", st.running || !st.can_resume);
  if (st.running) {
    setTimeout(pollScan, 1000);
  } else {
    qs("scanBtn").disabled = false;
    qs("reindexBtn").disabled = false;
    await refreshAll();
    if (!st.stopped && st.open_faces_when_done) {
      await setLayoutMode("faces");
      qs("curatorAnswer").textContent = "Reindex complete! Assign names to extracted faces below to group all photos & videos.";
      qs("curatorBanner").classList.remove("hidden");
    }
  }
}

qs("stopScanBtn").onclick = async () => {
  qs("stopScanBtn").disabled = true;
  await fetch("/api/scan/stop", { method: "POST" });
  qs("stopScanBtn").disabled = false;
};

qs("resumeScanBtn").onclick = async () => {
  qs("resumeScanBtn").classList.add("hidden");
  qs("scanBtn").disabled = true;
  qs("reindexBtn").disabled = true;
  const res = await fetch("/api/scan/resume", { method: "POST" });
  if (!res.ok) {
    const err = await res.json();
    qs("scanBtn").disabled = false;
    qs("reindexBtn").disabled = false;
    return alert(err.detail || "Failed to resume");
  }
  pollScan();
};

function getSelectedAgents() {
  return Array.from(document.querySelectorAll(".agent-check:checked")).map((el) => el.value);
}

qs("scanBtn").onclick = async () => {
  const folder = qs("folderInput").value.trim();
  if (!folder) return alert("Please enter a local folder path.");
  const agents = getSelectedAgents();
  if (!agents.length) return alert("Select at least one agent to run.");
  const includePhotos = qs("scanPhotosCheck").checked;
  const includeVideos = qs("scanVideosCheck").checked;
  if (!includePhotos && !includeVideos) return alert("Select at least Photos or Videos to scan.");
  qs("scanBtn").disabled = true;
  const res = await fetch("/api/scan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      folder_path: folder,
      recursive: qs("recursiveCheck").checked,
      include_photos: includePhotos,
      include_videos: includeVideos,
      use_vlm: qs("useVlmCheck").checked,
      agents,
    }),
  });
  if (!res.ok) {
    const err = await res.json();
    qs("scanBtn").disabled = false;
    return alert(err.detail || "Failed to start scan");
  }
  pollScan();
};

qs("reindexBtn").onclick = async () => {
  const agents = getSelectedAgents().filter((a) => a !== "MediaAgent");
  if (!agents.length) return alert("Select at least one of Faces, Quality, Vision, or Curator to reindex.");
  qs("reindexBtn").disabled = true;
  qs("scanBtn").disabled = true;
  const res = await fetch("/api/reindex", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ agents }),
  });
  if (!res.ok) {
    const err = await res.json();
    qs("reindexBtn").disabled = false;
    qs("scanBtn").disabled = false;
    return alert(err.detail || "Failed to start reindex");
  }
  pollScan();
};

qs("resetBtn").onclick = () => {
  qs("resetModal").classList.remove("hidden");
};
qs("cancelResetBtn").onclick = () => qs("resetModal").classList.add("hidden");
qs("confirmResetBtn").onclick = async () => {
  const keepFaces = qs("resetKeepFacesCheck").checked;
  const res = await fetch(`/api/reset?keep_faces=${keepFaces}`, { method: "POST" });
  qs("resetModal").classList.add("hidden");
  if (!res.ok) {
    const err = await res.json();
    return alert(err.detail || "Reset failed");
  }
  state.view = "all";
  state.event = "ALL";
  state.personId = null;
  state.relationship = "ALL";
  state.mediaType = "ALL";
  state.date = "ALL";
  state.location = "ALL";
  state.camera = "ALL";
  state.orientation = "ALL";
  state.albumId = null;
  state.groupBy = "none";
  state.selectedIds.clear();
  qs("relFilter").value = "ALL";
  qs("typeFilter").value = "ALL";
  qs("orientationFilter").value = "ALL";
  qs("groupBySelect").value = "none";
  qs("curatorBanner").classList.add("hidden");
  qs("scanProgress").classList.add("hidden");
  document.querySelectorAll("#smartViews .nav-item").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === "all");
  });
  await refreshAll();
  if (keepFaces) {
    qs("curatorAnswer").textContent = "Index reset — your tagged faces & person names were preserved! Click 🔄 Reindex to re-score quality & albums.";
    qs("curatorBanner").classList.remove("hidden");
  }
};

document.querySelectorAll("#smartViews .nav-item").forEach((btn) => {
  btn.onclick = () => {
    document.querySelectorAll("#smartViews .nav-item").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.view = btn.dataset.view;
    loadMedia();
  };
});

qs("relFilter").onchange = (e) => { state.relationship = e.target.value; loadMedia(); };
qs("typeFilter").onchange = (e) => { state.mediaType = e.target.value; loadMedia(); };
qs("dateFilter").onchange = (e) => { state.date = e.target.value; loadMedia(); };
qs("locationFilter").onchange = (e) => { state.location = e.target.value; loadMedia(); };
qs("cameraFilter").onchange = (e) => { state.camera = e.target.value; loadMedia(); };
qs("orientationFilter").onchange = (e) => { state.orientation = e.target.value; loadMedia(); };
qs("groupBySelect").onchange = (e) => { state.groupBy = e.target.value; renderGallery(state.currentItems); };
qs("sortSelect").onchange = (e) => { state.sortBy = e.target.value; loadMedia(); };

qs("askBtn").onclick = async () => {
  const query = qs("curatorInput").value.trim();
  if (!query) return;
  const res = await fetch("/api/curator/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query }),
  });
  const data = await res.json();
  qs("curatorAnswer").textContent = data.answer;
  qs("curatorBanner").classList.remove("hidden");
  renderGallery(data.items || []);
};

qs("clearCuratorBtn").onclick = () => {
  qs("curatorBanner").classList.add("hidden");
  qs("curatorInput").value = "";
  loadMedia();
};

qs("cancelPersonBtn").onclick = () => qs("personModal").classList.add("hidden");
qs("savePersonBtn").onclick = async () => {
  if (!state.editingPersonId) return;
  const name = qs("personNameInput").value.trim() || "Unnamed";
  const res = await fetch(`/api/people/${state.editingPersonId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name,
      relationship: "Person",
    }),
  });
  qs("personModal").classList.add("hidden");
  if (res.ok) {
    const info = await res.json();
    await refreshAll();
    qs("curatorAnswer").textContent =
      `Re-indexed "${name}": ${info.media_count || 0} item(s) grouped (${info.matched_faces || 0} new face matches).`;
    qs("curatorBanner").classList.remove("hidden");
  }
};

function toggleProviderFields() {
  const p = qs("setProvider").value;
  qs("ollamaSettingsGroup").classList.toggle("hidden", p !== "ollama");
  qs("apiSettingsGroup").classList.toggle("hidden", p === "ollama");
}

qs("setProvider").onchange = toggleProviderFields;
qs("settingsBtn").onclick = async () => {
  const res = await fetch("/api/settings");
  const s = await res.json();
  qs("setProvider").value = s.llm_provider || "ollama";
  qs("setOllamaUrl").value = s.ollama_url || "http://localhost:11434";
  qs("setOllamaVision").value = s.ollama_vision_model || "qwen2.5vl:3b";
  qs("setOllamaText").value = s.ollama_text_model || "qwen2.5:7b";
  qs("setApiBase").value = s.api_base_url || "";
  qs("setApiKey").value = "";
  qs("setApiKeyHint").textContent = s.api_key_set ? `(Saved: ${s.api_key_masked})` : "(Not set)";
  qs("setApiModel").value = s.api_vision_model || "gpt-4o-mini";
  qs("setUseVlm").checked = Boolean(s.use_vlm);
  qs("setUseClip").checked = Boolean(s.use_clip_fallback);
  qs("setFaceEps").value = s.face_cosine_eps ?? 0.5;
  qs("setDupThresh").value = s.phash_duplicate_threshold ?? 6;
  toggleProviderFields();
  qs("settingsModal").classList.remove("hidden");
};
qs("cancelSettingsBtn").onclick = () => qs("settingsModal").classList.add("hidden");
qs("saveSettingsBtn").onclick = async () => {
  const payload = {
    llm_provider: qs("setProvider").value,
    ollama_url: qs("setOllamaUrl").value.trim(),
    ollama_vision_model: qs("setOllamaVision").value.trim(),
    ollama_text_model: qs("setOllamaText").value.trim(),
    api_base_url: qs("setApiBase").value.trim(),
    api_key: qs("setApiKey").value.trim(),
    api_vision_model: qs("setApiModel").value.trim(),
    use_vlm: qs("setUseVlm").checked,
    use_clip_fallback: qs("setUseClip").checked,
    face_cosine_eps: parseFloat(qs("setFaceEps").value) || 0.5,
    phash_duplicate_threshold: parseInt(qs("setDupThresh").value, 10) || 6,
  };
  const res = await fetch("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (res.ok) {
    qs("settingsModal").classList.add("hidden");
    qs("curatorAnswer").textContent = `Settings saved (provider: ${payload.llm_provider}).`;
    qs("curatorBanner").classList.remove("hidden");
  }
};

qs("exportModalBtn").onclick = () => qs("exportModal").classList.remove("hidden");
qs("closeExportBtn").onclick = () => qs("exportModal").classList.add("hidden");
qs("closeLightboxBtn").onclick = () => {
  qs("lightboxCard").classList.remove("is-fullscreen");
  qs("lightbox").classList.add("hidden");
};
qs("lbFullscreenBtn").onclick = () => {
  const card = qs("lightboxCard");
  const isFs = card.classList.toggle("is-fullscreen");
  qs("lbFullscreenBtn").textContent = isFs ? "🗗" : "⛶";
};
qs("cmpFullscreenBtn").onclick = () => {
  const card = qs("compareModal").querySelector(".compare-card");
  const isFs = card.classList.toggle("is-fullscreen");
  qs("cmpFullscreenBtn").textContent = isFs ? "🗗 Exit Fullscreen" : "⛶ Fullscreen";
};

async function openCompareModal(groupId) {
  const res = await fetch(`/api/duplicates/${groupId}`);
  const data = await res.json();
  const grid = qs("compareGrid");
  grid.innerHTML = "";
  const items = data.items || [];

  let cmpScale = 1.0;
  let cmpTx = 0;
  let cmpTy = 0;
  let isPanning = false;
  let panStartX = 0;
  let panStartY = 0;
  const imgEls = [];

  const applyCmpTransform = () => {
    if (cmpScale <= 1.0) {
      cmpScale = 1.0;
      cmpTx = 0;
      cmpTy = 0;
    }
    imgEls.forEach((im) => {
      im.style.transform = `translate(${cmpTx}px, ${cmpTy}px) scale(${cmpScale})`;
    });
    qs("cmpZoomLabel").textContent = `${cmpScale.toFixed(1)}x`;
  };

  let dragSrcCard = null;
  items.forEach((it) => {
    const card = document.createElement("div");
    card.className = "compare-item";
    const tUrl = `/api/media/${it.id}/file`;
    card.innerHTML = `
      <div class="compare-drag-handle" draggable="true" title="Drag header to reorder">
        <span>⠿ ${it.file_name}</span>
        <span>${it.is_duplicate_best ? "★ Keeper" : ""}</span>
      </div>
      <div class="compare-canvas-wrap">
        <img src="${tUrl}" draggable="false" alt="${it.file_name}" />
      </div>
      <div class="c-meta">
        <span>Quality: ${it.quality_score} · Sharpness: ${it.sharpness_score}</span>
        <span>Social: ${it.social_score} · ${it.is_blurry ? "Blurry" : "Sharp"}</span>
      </div>
    `;
    const handle = card.querySelector(".compare-drag-handle");
    const wrap = card.querySelector(".compare-canvas-wrap");
    const im = wrap.querySelector("img");
    imgEls.push(im);

    wrap.onwheel = (e) => {
      e.preventDefault();
      const factor = e.deltaY < 0 ? 1.25 : 0.8;
      cmpScale = Math.min(10.0, Math.max(1.0, cmpScale * factor));
      applyCmpTransform();
    };
    wrap.ondblclick = () => {
      cmpScale = cmpScale > 1.0 ? 1.0 : 3.5;
      cmpTx = 0;
      cmpTy = 0;
      applyCmpTransform();
    };
    wrap.onmousedown = (e) => {
      e.preventDefault();
      e.stopPropagation();
      isPanning = true;
      panStartX = e.clientX - cmpTx;
      panStartY = e.clientY - cmpTy;
    };

    handle.ondragstart = () => { dragSrcCard = card; };
    card.ondragover = (e) => { e.preventDefault(); };
    card.ondrop = (e) => {
      e.preventDefault();
      if (dragSrcCard && dragSrcCard !== card) {
        const children = Array.from(grid.children);
        const srcIdx = children.indexOf(dragSrcCard);
        const dstIdx = children.indexOf(card);
        if (srcIdx < dstIdx) grid.insertBefore(dragSrcCard, card.nextSibling);
        else grid.insertBefore(dragSrcCard, card);
      }
    };

    grid.appendChild(card);
  });

  const onCmpMove = (e) => {
    if (!isPanning) return;
    cmpTx = e.clientX - panStartX;
    cmpTy = e.clientY - panStartY;
    applyCmpTransform();
  };
  const onCmpUp = () => { isPanning = false; };
  document.addEventListener("mousemove", onCmpMove);
  document.addEventListener("mouseup", onCmpUp);
  qs("closeCompareBtn").onclick = () => {
    document.removeEventListener("mousemove", onCmpMove);
    document.removeEventListener("mouseup", onCmpUp);
    qs("compareModal").classList.add("hidden");
  };
  qs("cmpZoomInBtn").onclick = () => { cmpScale = Math.min(10.0, cmpScale * 1.35); applyCmpTransform(); };
  qs("cmpZoomOutBtn").onclick = () => { cmpScale = Math.max(1.0, cmpScale / 1.35); applyCmpTransform(); };
  qs("cmpResetBtn").onclick = () => { cmpScale = 1.0; cmpTx = 0; cmpTy = 0; applyCmpTransform(); };
  applyCmpTransform();

  qs("lightbox").classList.add("hidden");
  qs("compareModal").classList.remove("hidden");
}
qs("closeCompareBtn").onclick = () => qs("compareModal").classList.add("hidden");

qs("createAlbumBtn").onclick = async () => {
  const name = qs("newAlbumInput").value.trim();
  if (!name) return alert("Enter an album name.");
  const res = await fetch("/api/albums", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  if (res.ok) {
    qs("newAlbumInput").value = "";
    await loadAlbums();
  }
};

qs("addToAlbumBtn").onclick = async () => {
  const albumId = qs("addToAlbumSelect").value;
  if (!albumId) return alert("Choose an album first.");
  const ids = Array.from(state.selectedIds);
  if (!ids.length) return;
  const res = await fetch(`/api/albums/${albumId}/items`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ media_ids: ids }),
  });
  if (res.ok) {
    const d = await res.json();
    alert(`Added ${d.added} item(s) to album.`);
    await loadAlbums();
  }
};

qs("exportStructure").onchange = (e) => {
  qs("exportAlbumSelect").classList.toggle("hidden", e.target.value !== "album");
};

async function triggerExport(dryRun) {
  const dest = qs("exportDestInput").value.trim();
  if (!dest) return alert("Enter a destination folder path.");
  const structure = qs("exportStructure").value;
  const albumVal = qs("exportAlbumSelect").value;
  const res = await fetch("/api/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      destination_dir: dest,
      mode: qs("exportMode").value,
      structure,
      album_id: structure === "album" && albumVal ? Number(albumVal) : null,
      only_best_non_duplicates: qs("exportSkipDups").checked,
      include_xmp: qs("exportXmpCheck").checked,
      dry_run: dryRun,
    }),
  });
  const data = await res.json();
  const box = qs("exportResult");
  box.classList.remove("hidden");
  box.innerHTML = dryRun
    ? `<strong>Preview:</strong> ${data.planned_count} files ready to organize (${data.mode}).`
    : `<strong>Done!</strong> Organized ${data.executed_count} / ${data.planned_count} files.`;
}

qs("dryRunExportBtn").onclick = () => triggerExport(true);
qs("runExportBtn").onclick = () => triggerExport(false);

async function setLayoutMode(mode) {
  const grid = qs("galleryGrid");
  grid.classList.remove("compact", "large", "list-view");
  document.querySelectorAll(".view-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.mode === mode);
  });
  if (mode === "map") {
    await renderMapView();
    return;
  }
  if (mode === "faces") {
    await renderFacesView();
    return;
  }
  if (mode === "compact") grid.classList.add("compact");
  else if (mode === "large") grid.classList.add("large");
  else if (mode === "list") grid.classList.add("list-view");
  try { localStorage.setItem("vivaha_layout_mode", mode); } catch (_) {}
  renderGallery(state.currentItems);
}

async function renderFacesView() {
  const grid = qs("galleryGrid");
  const res = await fetch("/api/faces/overview");
  const data = await res.json();
  grid.innerHTML = "";

  // Section 1: Existing People Clusters with inline Rename & View Photos
  const people = data.people || [];
  if (people.length) {
    const pHeader = document.createElement("div");
    pHeader.className = "group-header";
    pHeader.innerHTML = `<span>👥 Named & Clustered People (${people.length})</span>`;
    grid.appendChild(pHeader);

    const relOpts = (state.relationships || []).map((r) => `<option value="${r}">${r}</option>`).join("");
    people.forEach((p) => {
      const card = document.createElement("div");
      card.className = "media-card";
      const tUrl = thumbUrl(p.cover_thumb);
      card.innerHTML = `
        <div class="thumb-wrap">${tUrl ? `<img src="${tUrl}" alt="${p.name}" />` : ""}</div>
        <div class="card-body" style="gap:6px">
          <input type="text" class="fp-name" list="knownPeopleDatalist" value="${p.name}" placeholder="Enter person name" />
          <div class="input-row">
            <button class="btn-primary btn-xs fp-save" style="flex:1">Save & Group</button>
            <button class="btn-secondary btn-xs fp-view">Photos (${p.face_count})</button>
          </div>
        </div>
      `;
      card.querySelector(".fp-save").onclick = async () => {
        const name = card.querySelector(".fp-name").value.trim() || "Unnamed";
        const relationship = "Person";
        const r = await fetch(`/api/people/${p.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, relationship }),
        });
        if (r.ok) {
          const info = await r.json();
          qs("curatorAnswer").textContent =
            `Grouped "${name}": ${info.media_count || 0} item(s) (${info.matched_faces || 0} newly matched faces).`;
          qs("curatorBanner").classList.remove("hidden");
          await refreshAll();
          await renderFacesView();
        }
      };
      card.querySelector(".fp-view").onclick = () => {
        state.personId = p.id;
        setLayoutMode("grid");
        loadPeople();
        loadMedia();
      };
      grid.appendChild(card);
    });
  }

  // Section 2: Unique Unlabeled Face Groups (deduplicated)
  const faces = data.faces || [];
  if (!faces.length) {
    if (!people.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.style.gridColumn = "1 / -1";
      empty.textContent = "No faces detected yet. Click 🔄 Reindex to extract and group unique faces.";
      grid.appendChild(empty);
    }
    return;
  }

  const fHeader = document.createElement("div");
  fHeader.className = "group-header";
  fHeader.innerHTML = `<span>🧑 Unique Unlabeled Faces (${faces.length})</span>`;
  grid.appendChild(fHeader);

  const relOpts = (state.relationships || []).map((r) => `<option value="${r}">${r}</option>`).join("");
  faces.forEach((f) => {
    const card = document.createElement("div");
    card.className = "media-card";
    const tUrl = thumbUrl(f.thumb_path || f.media_thumb);
    const sugLabel = f.suggested_name
      ? `<span class="small" style="color:var(--good)">Suggested: ${f.suggested_name} (${f.suggested_confidence}%)</span>`
      : "";
    card.innerHTML = `
      <div class="thumb-wrap">${tUrl ? `<img src="${tUrl}" alt="${f.person_name}" />` : ""}</div>
      <div class="card-body" style="gap:6px">
        <div class="card-sub"><span>${f.match_count || 1} similar photo(s)</span></div>
        ${sugLabel}
        <input type="text" class="f-name" list="knownPeopleDatalist" value="${f.suggested_name || ""}" placeholder="Person name..." />
        <button class="btn-primary btn-xs f-save">Save Name & Group All</button>
      </div>
    `;
    card.querySelector(".f-save").onclick = async () => {
      const name = card.querySelector(".f-name").value.trim();
      if (!name) return alert("Enter a name for this face.");
      const relationship = "Person";
      const r = await fetch(`/api/faces/${f.id}/tag`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, relationship }),
      });
      if (r.ok) {
        const info = await r.json();
        qs("curatorAnswer").textContent =
          `Named "${name}": grouped ${info.media_count || 0} item(s) (${info.matched_faces || 0} newly matched faces).`;
        qs("curatorBanner").classList.remove("hidden");
        await refreshAll();
        await renderFacesView();
      }
    };
    grid.appendChild(card);
  });
}

qs("quickTagSelectedBtn").onclick = async () => {
  const name = qs("quickPersonName").value.trim();
  if (!name) return alert("Enter a person or couple name first.");
  const ids = Array.from(state.selectedIds);
  if (!ids.length) return alert("Check one or more photos/videos first.");
  for (const mid of ids) {
    await fetch(`/api/media/${mid}/tag`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, relationship: "Other" }),
    });
  }
  qs("quickPersonName").value = "";
  qs("curatorAnswer").textContent = `Tagged ${ids.length} selected item(s) as "${name}" and updated album "👤 ${name}".`;
  qs("curatorBanner").classList.remove("hidden");
  await refreshAll();
};

async function renderMapView() {
  const grid = qs("galleryGrid");
  const res = await fetch("/api/map/points");
  const data = await res.json();
  const points = data.points || [];
  grid.innerHTML = "";
  if (!points.length) {
    grid.innerHTML = `<p class="muted">No GPS-tagged photos found yet. Photos with EXIF GPS will appear grouped by location here.</p>`;
    return;
  }
  const byLoc = new Map();
  points.forEach((p) => {
    const k = p.location_label || `${p.lat}, ${p.lon}`;
    if (!byLoc.has(k)) byLoc.set(k, []);
    byLoc.get(k).push(p);
  });
  byLoc.forEach((locPoints, locName) => {
    const header = document.createElement("div");
    header.className = "group-header";
    const sample = locPoints[0];
    header.innerHTML = `
      <span>📍 ${locName} (${sample.lat}, ${sample.lon}) <span class="badge">${locPoints.length}</span></span>
      <button class="btn-secondary btn-xs">Filter Location</button>
    `;
    header.querySelector("button").onclick = () => {
      state.location = locName;
      qs("locationFilter").value = locName;
      setLayoutMode("grid");
      loadMedia();
    };
    grid.appendChild(header);
    locPoints.slice(0, 12).forEach((pt) => {
      const fullItem = state.currentItems.find((x) => x.id === pt.id) || pt;
      const card = document.createElement("div");
      card.className = "media-card";
      const tUrl = thumbUrl(pt.thumb_path) || `/api/media/${pt.id}/file`;
      card.innerHTML = `
        <div class="thumb-wrap"><img src="${tUrl}" alt="${pt.file_name}" /></div>
        <div class="card-body">
          <div class="card-title">${pt.file_name}</div>
          <div class="card-sub"><span>${pt.location_label}</span><span>${pt.event_name}</span></div>
        </div>
      `;
      card.onclick = () => openLightbox(fullItem);
      grid.appendChild(card);
    });
  });
}

let isWatching = false;
qs("watchBtn").onclick = async () => {
  if (isWatching) {
    await fetch("/api/watch/stop", { method: "POST" });
    isWatching = false;
    qs("watchBtn").textContent = "👁 Watch";
    return;
  }
  const folder = qs("folderInput").value.trim();
  if (!folder) return alert("Enter or browse a folder first to watch.");
  const res = await fetch("/api/watch/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      folder_path: folder,
      recursive: qs("recursiveCheck").checked,
      use_vlm: qs("useVlmCheck").checked,
    }),
  });
  if (res.ok) {
    isWatching = true;
    qs("watchBtn").textContent = "⏹ Stop Watch";
  }
};

document.querySelectorAll(".view-btn").forEach((btn) => {
  btn.onclick = () => setLayoutMode(btn.dataset.mode || "grid");
});

let folderTargetInputId = "folderInput";
let folderParentPath = null;

async function openFolderBrowser(targetInputId, initialPath = "") {
  folderTargetInputId = targetInputId;
  try {
    const q = initialPath ? `?initial_dir=${encodeURIComponent(initialPath)}` : "";
    const res = await fetch(`/api/fs/pick-native${q}`, { method: "POST" });
    if (res.ok) {
      const data = await res.json();
      if (data.supported) {
        if (data.path) qs(targetInputId).value = data.path;
        return;
      }
    }
  } catch (_) {}
  qs("folderModal").classList.remove("hidden");
  await loadFolderList(initialPath);
}

async function loadFolderList(path) {
  const url = path ? `/api/fs/list?path=${encodeURIComponent(path)}` : "/api/fs/list";
  const res = await fetch(url);
  if (!res.ok) return;
  const data = await res.json();
  qs("folderCurrentPath").value = data.current || "";
  folderParentPath = data.parent;
  const list = qs("folderBrowserList");
  list.innerHTML = "";
  if (!data.folders.length) {
    list.innerHTML = `<div class="folder-item muted">No subfolders</div>`;
    return;
  }
  data.folders.forEach((f) => {
    const row = document.createElement("div");
    row.className = "folder-item";
    const label = f.split(/[\\/]/).filter(Boolean).pop() || f;
    row.innerHTML = `<span>📁</span><span>${data.current ? label : f}</span>`;
    row.onclick = () => loadFolderList(f);
    list.appendChild(row);
  });
}

qs("browseScanBtn").onclick = () => openFolderBrowser("folderInput", qs("folderInput").value.trim());
qs("browseExportBtn").onclick = () => openFolderBrowser("exportDestInput", qs("exportDestInput").value.trim());
qs("folderUpBtn").onclick = () => loadFolderList(folderParentPath || "");
qs("cancelFolderBtn").onclick = () => qs("folderModal").classList.add("hidden");
qs("selectFolderBtn").onclick = () => {
  const chosen = qs("folderCurrentPath").value.trim();
  if (chosen) qs(folderTargetInputId).value = chosen;
  qs("folderModal").classList.add("hidden");
};

const savedLayout = (() => {
  try { return localStorage.getItem("vivaha_layout_mode") || "grid"; } catch (_) { return "grid"; }
})();
setLayoutMode(savedLayout);

qs("selectBlurryBtn").onclick = () => {
  state.currentItems.forEach((it) => {
    if (it.is_blurry || it.has_closed_eyes || (it.quality_score > 0 && it.quality_score < 45)) {
      state.selectedIds.add(it.id);
    }
  });
  renderGallery(state.currentItems);
};
qs("selectDupsBtn").onclick = () => {
  state.currentItems.forEach((it) => {
    if (it.duplicate_group_id && !it.is_duplicate_best) state.selectedIds.add(it.id);
  });
  renderGallery(state.currentItems);
};
qs("selectAllBtn").onclick = () => {
  state.currentItems.forEach((it) => state.selectedIds.add(it.id));
  renderGallery(state.currentItems);
};
qs("clearSelBtn").onclick = () => {
  state.selectedIds.clear();
  renderGallery(state.currentItems);
};

async function openCleanupModal(target) {
  const res = await fetch(`/api/cleanup/preview?target=${target}`);
  if (!res.ok) return;
  const data = await res.json();
  if (!data.count) {
    return alert(target === "duplicates" ? "No redundant duplicates found!" : "No blurry / low-quality photos found!");
  }
  state.selectedIds = new Set(data.media_ids);
  updateSelectionUI();
  const label = target === "duplicates" ? "redundant duplicate(s) (keeping the sharpest shot in each group)" : "blurry / low-quality file(s)";
  qs("deleteSummaryText").textContent =
    `Found ${data.count} ${label} (~${data.total_mb} MB). Choose Soft Delete (Trash Bin) or Hard Delete (permanent).`;
  qs("deleteModal").classList.remove("hidden");
}

qs("cleanBlurryBtn").onclick = () => openCleanupModal("blurry");
qs("cleanDupsBtn").onclick = () => openCleanupModal("duplicates");

qs("deleteSelectedBtn").onclick = () => {
  qs("deleteSummaryText").textContent =
    `You have selected ${state.selectedIds.size} file(s). Choose Soft Delete (Trash Bin) or Hard Delete (permanent).`;
  qs("deleteModal").classList.remove("hidden");
};
qs("cancelDeleteBtn").onclick = () => qs("deleteModal").classList.add("hidden");
qs("confirmDeleteBtn").onclick = async () => {
  const ids = Array.from(state.selectedIds);
  if (!ids.length) return;
  const res = await fetch("/api/media/delete", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ media_ids: ids, delete_mode: qs("deleteModeSelect").value }),
  });
  if (res.ok) {
    const info = await res.json();
    state.selectedIds.clear();
    qs("deleteModal").classList.add("hidden");
    const modeText = info.mode === "trash"
      ? `Soft-deleted ${info.files_affected} file(s) to ${info.trash_dir}`
      : info.mode === "permanent"
        ? `Hard-deleted ${info.files_affected} file(s) permanently from disk`
        : `Removed ${info.deleted_from_index} item(s) from index (files kept on disk)`;
    qs("curatorAnswer").textContent = modeText;
    qs("curatorBanner").classList.remove("hidden");
    await refreshAll();
  }
};

qs("mergePersonBtn").onclick = async () => {
  const targetId = qs("mergeTargetSelect").value;
  if (!state.editingPersonId || !targetId) return alert("Select a target person to merge into.");
  const res = await fetch("/api/people/merge", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      source_person_id: state.editingPersonId,
      target_person_id: Number(targetId),
    }),
  });
  if (res.ok) {
    qs("personModal").classList.add("hidden");
    await refreshAll();
  }
};

// Keyboard culling shortcuts when Lightbox is open
let currentLightboxItemId = null;
const _origOpenLightbox = openLightbox;
openLightbox = async function (item) {
  currentLightboxItemId = item.id;
  return _origOpenLightbox(item);
};

window.addEventListener("keydown", (e) => {
  if (qs("lightbox").classList.contains("hidden")) return;
  if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
  const idx = state.currentItems.findIndex((x) => x.id === currentLightboxItemId);
  if (e.key === "Escape") {
    qs("lightbox").classList.add("hidden");
  } else if (e.key === "ArrowRight" && idx >= 0 && idx + 1 < state.currentItems.length) {
    openLightbox(state.currentItems[idx + 1]);
  } else if (e.key === "ArrowLeft" && idx > 0) {
    openLightbox(state.currentItems[idx - 1]);
  } else if ((e.key === "x" || e.key === "X" || e.key === "Delete") && currentLightboxItemId !== null) {
    if (state.selectedIds.has(currentLightboxItemId)) state.selectedIds.delete(currentLightboxItemId);
    else state.selectedIds.add(currentLightboxItemId);
    renderGallery(state.currentItems);
  }
});

async function checkOngoingScan() {
  try {
    const res = await fetch("/api/scan/status");
    if (!res.ok) return;
    const st = await res.json();
    if (st.running) {
      qs("scanBtn").disabled = true;
      qs("reindexBtn").disabled = true;
      qs("scanProgress").classList.remove("hidden");
      pollScan();
    } else if (st.can_resume) {
      qs("scanProgress").classList.remove("hidden");
      pollScan();
    }
  } catch (_) {}
}

loadMeta().then(async () => {
  await refreshAll();
  await checkOngoingScan();
});
