// mirror-likes.js — Espeja "Canciones que te gustan" a una playlist normal
// pulsetop:generado — Lo genera e instala PulseTop (`pulsetop spicetify`).
// Si lo editas a mano, PulseTop lo sobrescribirá la próxima vez: cambia la
// playlist o el sync completo desde el panel de PulseTop.
// ─────────────────────────────────────────────────────────────────────────
const PLAYLIST_ID = "__PLAYLIST_ID__";
// true: al abrir Spotify (y cada 30 min) repasa TODOS tus ❤ y añade los que
// falten; así también llegan los que diste desde el móvil con el PC apagado.
const FULL_SYNC = __FULL_SYNC__;
// ─────────────────────────────────────────────────────────────────────────

(function MirrorLikes() {
  const PLAYLIST_URI = `spotify:playlist:${PLAYLIST_ID}`;

  // Esperar a que Spicetify cargue sus APIs internas
  if (
    !window.Spicetify ||
    !Spicetify.Platform?.LibraryAPI ||
    !Spicetify.Platform?.PlaylistAPI ||
    !Spicetify.showNotification
  ) {
    setTimeout(MirrorLikes, 500);
    return;
  }

  const LibraryAPI = Spicetify.Platform.LibraryAPI;
  const PlaylistAPI = Spicetify.Platform.PlaylistAPI;

  // ── Utilidades ──────────────────────────────────────────────────────────

  async function getPlaylistUris() {
    const contents = await PlaylistAPI.getContents(PLAYLIST_URI);
    return new Set((contents.items || []).map((t) => t.uri));
  }

  async function getLikedUris() {
    // Pedir en bloques por si la biblioteca es muy grande
    const uris = [];
    const limit = 500;
    let offset = 0;
    while (true) {
      const res = await LibraryAPI.getTracks({ offset, limit });
      const items = res.items || [];
      uris.push(...items.map((t) => t.uri));
      if (items.length < limit) break;
      offset += limit;
    }
    return uris;
  }

  async function addMissing(candidateUris) {
    const existing = await getPlaylistUris();
    const toAdd = candidateUris.filter(
      (u) => u && u.startsWith("spotify:track:") && !existing.has(u)
    );
    if (toAdd.length === 0) return 0;
    // Añadir en bloques de 100 (límite habitual por petición)
    for (let i = 0; i < toAdd.length; i += 100) {
      await PlaylistAPI.add(PLAYLIST_URI, toAdd.slice(i, i + 100), {
        after: "end",
      });
    }
    return toAdd.length;
  }

  // ── Sincronización completa (captura likes del móvil) ───────────────────

  async function fullSync() {
    try {
      const liked = await getLikedUris();
      const added = await addMissing(liked);
      if (added > 0) {
        Spicetify.showNotification(
          `Favoritas ♥ sincronizadas: +${added} canciones`
        );
      }
      console.log(`[mirror-likes] Sync completo. Añadidas: ${added}`);
    } catch (e) {
      console.error("[mirror-likes] Error en sync completo:", e);
    }
  }

  // ── Escucha de likes en tiempo real ─────────────────────────────────────

  try {
    const events = LibraryAPI.getEvents();
    events.addListener("operation", async (ev) => {
      try {
        const data = ev?.data;
        if (!data || data.operation !== "add") return;
        const uris = data.uris || [];
        const added = await addMissing(uris);
        if (added > 0) {
          Spicetify.showNotification("Añadida a Favoritas ♥");
        }
      } catch (e) {
        console.error("[mirror-likes] Error al espejar like:", e);
      }
    });
  } catch (e) {
    console.error(
      "[mirror-likes] No se pudo registrar el listener de likes:",
      e
    );
  }

  if (FULL_SYNC) {
    // Sync inicial unos segundos tras arrancar y luego cada 30 min.
    setTimeout(fullSync, 5000);
    setInterval(fullSync, 30 * 60 * 1000);
  }
})();
