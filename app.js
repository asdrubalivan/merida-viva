async function boot() {
  const [manifest, heroesData, layersData] = await Promise.all([
    fetch("data/manifest.json").then((r) => r.json()),
    fetch("data/heroes.json").then((r) => r.json()),
    fetch("data/layers.json").then((r) => r.json()),
  ]);

  const { width, height, tileSize, maxZoom } = manifest.canvas;

  const map = L.map("map", {
    crs: L.CRS.Simple,
    minZoom: 0,
    maxZoom,
    zoomControl: false,
    attributionControl: false,
  });

  L.control.zoom({ position: "bottomleft" }).addTo(map);

  const sw = map.unproject([0, height], maxZoom);
  const ne = map.unproject([width, 0], maxZoom);
  const bounds = L.latLngBounds(sw, ne);

  L.tileLayer(manifest.pyramids.day.baseUrl, {
    tileSize,
    minZoom: 0,
    maxZoom,
    noWrap: true,
    bounds,
  }).addTo(map);

  map.setMaxBounds(bounds.pad(0.15));
  map.fitBounds(bounds);

  const card = document.getElementById("hero-card");
  const cardPhoto = document.getElementById("card-photo");
  const cardCat = document.getElementById("card-cat");
  const cardTitle = document.getElementById("card-title");
  const cardSummary = document.getElementById("card-summary");
  const cardCredit = document.getElementById("card-credit");

  function openHero(hero) {
    cardCat.textContent = hero.category || "Héroe";
    cardTitle.textContent = hero.name;
    cardSummary.textContent = hero.summary;
    cardCredit.textContent = hero.sourceCredit ? `Foto: ${hero.sourceCredit}` : "";
    if (hero.photo) {
      cardPhoto.src = hero.photo;
      cardPhoto.alt = hero.name;
      cardPhoto.style.display = "block";
    } else {
      cardPhoto.style.display = "none";
    }
    card.classList.remove("hidden");
  }

  document.getElementById("card-close").addEventListener("click", () => {
    card.classList.add("hidden");
  });

  // Héroes: sprite ilustrado sobre el mapa + hit-testing
  const heroes = heroesData.heroes || [];
  heroes.forEach((hero) => {
    const [hx, hy] = hero.anchorPx;
    if (hero.sprite) {
      const [swPx, shPx] = hero.sizePx || [320, 320];
      const [ox, oy] = hero.offsetPx || [0, 0];
      const x0 = hx + ox - swPx / 2;
      const y0 = hy + oy - shPx / 2;
      const sSw = map.unproject([x0, y0 + shPx], maxZoom);
      const sNe = map.unproject([x0 + swPx, y0], maxZoom);
      L.imageOverlay(hero.sprite, L.latLngBounds(sSw, sNe), {
        interactive: true,
        zIndex: 500,
      })
        .addTo(map)
        .on("click", () => openHero(hero));
    } else {
      const ll = map.unproject(hero.anchorPx, maxZoom);
      L.circleMarker(ll, {
        radius: 10,
        color: "#b84b2c",
        fillColor: "#f7b267",
        fillOpacity: 0.9,
        weight: 2,
      })
        .addTo(map)
        .on("click", () => openHero(hero));
    }
  });

  map.on("click", (ev) => {
    const pt = map.project(ev.latlng, maxZoom);
    for (const hero of heroes) {
      const [hx, hy] = hero.anchorPx;
      const dist = Math.hypot(pt.x - hx, pt.y - hy);
      if (dist <= (hero.radiusPx || 65)) {
        openHero(hero);
        return;
      }
    }
  });

  // Hitos con resolución de colisiones escalada al zoom actual (anclados siempre a su posición real)
  const labelLayer = L.layerGroup().addTo(map);
  const heroByName = new Map(heroes.map((h) => [h.name, h]));

  function layoutLabels() {
    labelLayer.clearLayers();
    const zoomScale = map.getZoomScale(map.getZoom(), maxZoom);
    const placedBoxes = [];

    for (const hero of heroes) {
      if (!hero.sprite) continue;
      const [hx, hy] = hero.anchorPx;
      const [swPx, shPx] = hero.sizePx || [240, 240];
      const [ox, oy] = hero.offsetPx || [0, 0];
      const p = map.latLngToLayerPoint(map.unproject([hx + ox, hy + oy], maxZoom));
      const hw = (swPx * zoomScale) / 2;
      const hh = (shPx * zoomScale) / 2;
      placedBoxes.push({ x1: p.x - hw, y1: p.y - hh, x2: p.x + hw, y2: p.y + hh });
    }

    const overlapsAny = (box) =>
      placedBoxes.some((b) => !(box.x2 < b.x1 || box.x1 > b.x2 || box.y2 < b.y1 || box.y1 > b.y2));

    for (const layer of layersData.layers || []) {
      if (!layer.defaultVisible) continue;
      for (const item of layer.items || []) {
        const heroMatch = heroByName.get(item.name);
        let ax = item.anchorPx[0];
        let ay = item.anchorPx[1];
        if (heroMatch && heroMatch.sizePx) {
          const oy = (heroMatch.offsetPx && heroMatch.offsetPx[1]) || 0;
          ay = heroMatch.anchorPx[1] + oy + heroMatch.sizePx[1] / 2 + 8 / zoomScale;
        }
        const ll = map.unproject([ax, ay], maxZoom);
        const pt = map.latLngToLayerPoint(ll);
        const estW = Math.max(90, item.name.length * 6.8 + 16);
        const estH = 22;
        let shiftY = 0;
        while (overlapsAny({ x1: pt.x - estW / 2, y1: pt.y + shiftY, x2: pt.x + estW / 2, y2: pt.y + shiftY + estH })) {
          shiftY += 24;
          if (shiftY > 96) break;
        }
        placedBoxes.push({ x1: pt.x - estW / 2, y1: pt.y + shiftY, x2: pt.x + estW / 2, y2: pt.y + shiftY + estH });

        const finalLl = map.layerPointToLatLng([pt.x, pt.y + shiftY]);
        L.marker(finalLl, {
          icon: L.divIcon({
            className: "",
            html: `<div class="landmark-label" data-landmark="${item.id}" data-anchor-x="${item.anchorPx[0]}" data-anchor-y="${item.anchorPx[1]}">${item.name}</div>`,
            iconSize: [estW, estH],
            iconAnchor: [estW / 2, 0],
          }),
          interactive: false,
        }).addTo(labelLayer);
      }
    }
  }

  window.__meridaMap = map;
  window.__meridaMaxZoom = maxZoom;
  layoutLabels();
  map.on("zoomend", layoutLabels);

  document.getElementById("btn-fit").addEventListener("click", () => {
    map.fitBounds(bounds);
  });
  const kmSide = Math.round((manifest.canvas.width * manifest.canvas.mpp) / 1000);
  const badge = document.getElementById("area-badge");
  if (badge) {
    badge.textContent = kmSide > 1 ? `Ciudad ${kmSide}×${kmSide} km` : "Fase 0 · Casco Central 1×1 km";
  }
  const controls = document.getElementById("hero-controls");
  const btnCat = document.getElementById("btn-catedral");
  if (btnCat) {
    btnCat.addEventListener("click", () => {
      if (heroes[0]) {
        map.setView(map.unproject(heroes[0].anchorPx, maxZoom), maxZoom);
        openHero(heroes[0]);
      }
    });
  }
  if (controls) {
    heroes.slice(1).forEach((hero) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = hero.name.replace(" de Mérida", "");
      btn.addEventListener("click", () => {
        map.setView(map.unproject(hero.anchorPx, maxZoom), maxZoom);
        openHero(hero);
      });
      controls.appendChild(btn);
    });
  }
}

boot().catch((err) => console.error("Error iniciando Mérida Viva:", err));
