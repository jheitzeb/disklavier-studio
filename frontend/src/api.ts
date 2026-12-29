import type {
  Album,
  ArtistSummary,
  CustomPlaylist,
  GenreInfo,
  LibraryStats,
  NetworkInfo,
  PianoState,
  QueueState,
  SearchResults,
  Song,
  SyncStatus,
} from './types'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController()
  const timeoutMs = path.includes('/upload/') || path.includes('/sync') || path.includes('/youtube/') ? 60000 : 8000
  const timer = window.setTimeout(() => controller.abort(), timeoutMs)
  let res: Response
  try {
    res = await fetch(path, {
      headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
      signal: init?.signal || controller.signal,
      ...init,
    })
  } catch (err: any) {
    if (err?.name === 'AbortError') {
      throw new Error('Request timed out reaching Disklavier server')
    }
    throw err
  } finally {
    window.clearTimeout(timer)
  }
  if (!res.ok) {
    let msg = `Request failed (${res.status})`
    try {
      const body = await res.json()
      if (body?.detail) msg = body.detail
    } catch {
      // ignore
    }
    throw new Error(msg)
  }
  return res.json()
}

export const api = {
  getStatus: () =>
    request<{
      state: PianoState
      queue: QueueState
      sync: SyncStatus
      stats: LibraryStats
      network: NetworkInfo
      app?: { version: string; commit: string; update_available: boolean }
      update?: any
    }>('/api/status'),

  discoverPiano: () =>
    request<{ found: boolean; ip: string; friendly_name?: string; error?: string }>('/api/discover', { method: 'POST' }),
  reconnectPiano: () => request<{ ok: boolean; ip: string }>('/api/reconnect', { method: 'POST' }),
  setPianoHost: (ip: string) => request('/api/piano/host', { method: 'POST', body: JSON.stringify({ ip }) }),
  triggerSync: (force = false) => request<{ started: boolean; sync: SyncStatus }>(`/api/sync?force=${force}`, { method: 'POST' }),

  getHome: () =>
    request<{
      stats: LibraryStats
      genres: GenreInfo[]
      custom_playlists: CustomPlaylist[]
      native_playlists: Album[]
      recent_songs: Song[]
      most_played: Song[]
      top_artists: ArtistSummary[]
      family_albums: Album[]
      favorites_count: number
    }>('/api/home'),

  search: (q: string, source = 'all', genre = 'all', limit = 60) =>
    request<SearchResults>(
      `/api/search?q=${encodeURIComponent(q)}&source=${encodeURIComponent(source)}&genre=${encodeURIComponent(genre)}&limit=${limit}`
    ),

  getGenres: () => request<{ genres: GenreInfo[] }>('/api/genres'),
  getGenreDetail: (id: string, limit = 250, sort = 'popular', source = 'all') =>
    request<{
      genre: GenreInfo
      albums: Album[]
      total: number
      all_total?: number
      added_count?: number
      sort?: string
      source?: string
      songs: Song[]
    }>(`/api/genres/${encodeURIComponent(id)}?limit=${limit}&sort=${encodeURIComponent(sort)}&source=${encodeURIComponent(source)}`),

  getArtists: (q = '') => request<{ artists: ArtistSummary[] }>(`/api/artists?q=${encodeURIComponent(q)}&limit=300`),
  getArtistDetail: (artist: string) =>
    request<{
      artist: string
      primary_genre: string
      song_count: number
      album_count: number
      songs: Song[]
      albums: Album[]
    }>(`/api/artists/${encodeURIComponent(artist)}`),

  getAlbums: (source = 'all', sort = 'title', genre = 'all') =>
    request<{ albums: Album[] }>(
      `/api/albums?source=${encodeURIComponent(source)}&sort=${encodeURIComponent(sort)}&genre=${encodeURIComponent(genre)}&limit=500`
    ),

  getAlbumDetail: (source: string, albumId: number) =>
    request<{ album: Album; songs: Song[] }>(`/api/albums/${encodeURIComponent(source)}/${albumId}`),

  getFavorites: () => request<{ songs: Song[] }>('/api/favorites'),
  getRecentlyAdded: (limit = 40) => request<{ songs: Song[] }>(`/api/songs/recently-added?limit=${limit}`),
  deleteSong: (song_uid: string) =>
    request<{ ok: boolean; title: string; deleted_from_piano: boolean; remote_path: string }>(
      `/api/songs/${encodeURIComponent(song_uid)}`,
      { method: 'DELETE' }
    ),
  toggleFavorite: (song_uid: string) =>
    request<{ song_uid: string; is_favorite: boolean }>('/api/favorites/toggle', {
      method: 'POST',
      body: JSON.stringify({ song_uid }),
    }),

  getPlaylists: () => request<{ custom: CustomPlaylist[]; native: Album[] }>('/api/playlists'),
  createPlaylist: (name: string, description = '', color = '#10b981', song_uids: string[] = []) =>
    request<CustomPlaylist>('/api/playlists', {
      method: 'POST',
      body: JSON.stringify({ name, description, color, song_uids }),
    }),
  getPlaylist: (id: number) => request<CustomPlaylist>(`/api/playlists/${id}`),
  updatePlaylist: (id: number, patch: { name?: string; description?: string; color?: string }) =>
    request<CustomPlaylist>(`/api/playlists/${id}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  deletePlaylist: (id: number) => request(`/api/playlists/${id}`, { method: 'DELETE' }),
  addSongsToPlaylist: (id: number, song_uids: string[]) =>
    request<CustomPlaylist>(`/api/playlists/${id}/songs`, { method: 'POST', body: JSON.stringify({ song_uids }) }),
  removeTrackFromPlaylist: (id: number, trackRowId: number) =>
    request<CustomPlaylist>(`/api/playlists/${id}/tracks/${trackRowId}`, { method: 'DELETE' }),
  reorderPlaylist: (id: number, track_row_ids: number[]) =>
    request<CustomPlaylist>(`/api/playlists/${id}/reorder`, {
      method: 'POST',
      body: JSON.stringify({ track_row_ids }),
    }),
  cloneNativePlaylist: (albumId: number) =>
    request<CustomPlaylist>(`/api/playlists/clone-native/${albumId}`, { method: 'POST' }),
  savePlaylistToPiano: (id: number) =>
    request<{ ok: boolean; piano_album_id: number; songs_added: number }>(`/api/playlists/${id}/save-to-piano`, {
      method: 'POST',
    }),

  playSong: (song_uid: string) => request('/api/play/song', { method: 'POST', body: JSON.stringify({ song_uid }) }),
  playContext: (payload: {
    context_type: 'album' | 'custom_playlist' | 'artist' | 'genre' | 'favorites' | 'source'
    source?: string
    album_id?: number
    playlist_id?: number
    artist?: string
    genre_id?: string
    sort?: string
    start_song_uid?: string
    start_song_filename?: string
    shuffle?: boolean
  }) => request('/api/play/context', { method: 'POST', body: JSON.stringify(payload) }),

  addToQueue: (song_uid: string, play_next = false) =>
    request<QueueState>('/api/queue/add', { method: 'POST', body: JSON.stringify({ song_uid, play_next }) }),
  removeFromQueue: (queueId: string) => request<QueueState>(`/api/queue/${queueId}`, { method: 'DELETE' }),
  jumpQueue: (queueId: string) => request(`/api/queue/jump/${queueId}`, { method: 'POST' }),
  clearQueue: () => request<QueueState>('/api/queue/clear', { method: 'POST' }),
  setShuffle: (on: boolean) =>
    request<QueueState>('/api/queue/shuffle', { method: 'POST', body: JSON.stringify({ mode: on ? 'on' : 'off' }) }),
  setRepeat: (mode: 'off' | 'all' | 'one') =>
    request<QueueState>('/api/queue/repeat', { method: 'POST', body: JSON.stringify({ mode }) }),

  play: () => request('/api/control/play', { method: 'POST' }),
  pause: () => request('/api/control/pause', { method: 'POST' }),
  stop: () => request('/api/control/stop', { method: 'POST' }),
  next: () => request('/api/control/next', { method: 'POST' }),
  prev: () => request('/api/control/prev', { method: 'POST' }),
  seek: (position_ms: number) => request('/api/control/seek', { method: 'POST', body: JSON.stringify({ position_ms }) }),
  setVolume: (kind: string, value: number) =>
    request('/api/control/volume', { method: 'POST', body: JSON.stringify({ kind, value }) }),
  setQuietMode: (mode: 'acoustic' | 'quiet') =>
    request('/api/control/quiet', { method: 'POST', body: JSON.stringify({ mode }) }),
  setTempo: (value: number) => request('/api/control/tempo', { method: 'POST', body: JSON.stringify({ value }) }),
  setTranspose: (value: number) => request('/api/control/transpose', { method: 'POST', body: JSON.stringify({ value }) }),
  setPart: (part: string, enabled: boolean) =>
    request('/api/control/part', { method: 'POST', body: JSON.stringify({ part, enabled }) }),
  setPower: (mode: 'on' | 'standby') =>
    request('/api/control/power', { method: 'POST', body: JSON.stringify({ mode }) }),
}

export function formatDuration(ms?: number): string {
  if (!ms || ms <= 0) return '--:--'
  const totalSec = Math.floor(ms / 1000)
  const m = Math.floor(totalSec / 60)
  const s = totalSec % 60
  return `${m}:${s.toString().padStart(2, '0')}`
}

export function sourceLabel(source: string): string {
  const map: Record<string, string> = {
    pianosoft: 'PianoSoft',
    user: 'User Library',
    playlist: 'Piano Playlist',
    audio: 'CD / Audio',
    network: 'From/To PC',
    demo: 'Demo',
  }
  return map[source] || source
}
