export interface Song {
  uid: string
  source: string
  song_id: number
  album_id: number
  album_uid: string
  display_order: number
  title: string
  artist: string
  album_title: string
  primary_genre: string
  genres: string[]
  filename?: string
  comment?: string
  duration_ms: number
  play_count: number
  last_played?: string
  rating?: number
  song_type?: string
  your_record?: boolean
  is_favorite?: boolean
  artwork_url?: string
  track_row_id?: number
  position?: number
  queue_id?: string
}

export interface Album {
  uid: string
  source: string
  album_id: number
  display_order: number
  title: string
  subtitle?: string
  comment?: string
  song_count: number
  primary_artist: string
  primary_genre: string
  play_count: number
  last_played?: string
  songs_synced?: number
  artwork_url?: string
}

export interface ArtistSummary {
  artist: string
  song_count: number
  album_count: number
  primary_genre: string
  total_plays: number
  artwork_url?: string
}

export interface GenreInfo {
  id: string
  name: string
  color: string
  accent: string
  song_count?: number
}

export interface CustomPlaylist {
  id: number
  name: string
  description: string
  color: string
  created_at: number
  updated_at: number
  song_count: number
  cover_urls?: string[]
  songs?: Song[]
}

export interface PianoState {
  connected: boolean
  authenticated: boolean
  ip: string
  friendly_name: string
  model_name: string
  power: 'on' | 'standby'
  playback_status: string
  source_id: string
  album_id: number
  sel_song_no: number
  song_id: number
  time_ms: number
  quiet_mode: 'acoustic' | 'quiet'
  volumes: {
    main_acoustic: number
    main_quiet: number
    main_headphone: number
    voice: number
    tg: number
    audio: number
    mic: number
  }
  playfunc: {
    trans: number
    repeat: string
    tempo: number
    right_hand: boolean
    left_hand: boolean
    pedal: boolean
    accompaniment: boolean
  }
  last_message: string
  last_error?: string
  scanning?: boolean
  last_updated: number
  current_song?: Song | null
}

export interface QueueState {
  context_name: string
  context_type: string
  current_index: number
  total: number
  shuffle: boolean
  repeat_mode: 'off' | 'all' | 'one'
  current: Song | null
  up_next: Song[]
  items: Song[]
}

export interface SyncStatus {
  running: boolean
  phase: string
  albums_done: number
  albums_total: number
  songs_synced: number
  current_source: string
  error: string
}

export interface LibraryStats {
  total_albums: number
  synced_albums: number
  total_songs: number
  custom_playlists: number
  favorites_count: number
  by_source: Record<string, { albums: number; songs: number }>
}

export interface NetworkInfo {
  lan_ip: string
  port: number
  url: string
  hostname_url: string
}

export interface SearchResults {
  query: string
  top_result: { type: string; item: any } | null
  songs: Song[]
  artists: ArtistSummary[]
  albums: Album[]
  playlists: any[]
  genres: GenreInfo[]
}
